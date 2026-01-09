import os
import sys
import asyncio
import shlex
import logging
from typing import List, Optional, Dict, Any, Deque
from collections import deque

import discord
from dotenv import load_dotenv
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionToolParam

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("ha_bot")

# Load environment variables
load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-5-mini")
SYSTEM_PROMPT = os.getenv("SYSTEM_PROMPT", "You are a helpful home assistant bot.")
MCP_COMMAND = os.getenv("MCP_COMMAND", "uvx")
MCP_ARGS = os.getenv("MCP_ARGS", "mcp-server-home-assistant")
HASS_URL = os.getenv("HASS_URL")
HASS_TOKEN = os.getenv("HASS_TOKEN")

if not DISCORD_TOKEN or not OPENAI_API_KEY:
    logger.error("Missing DISCORD_TOKEN or OPENAI_API_KEY in environment variables.")
    sys.exit(1)

# Initialize OpenAI Client
openai_client = AsyncOpenAI(api_key=OPENAI_API_KEY)

# Initialize Discord Client
intents = discord.Intents.default()
intents.message_content = True
discord_client = discord.Client(intents=intents)

# Global MCP Session
mcp_session: Optional[ClientSession] = None
mcp_lock = asyncio.Lock()

# Conversation History
# Key: User ID (int), Value: Deque of messages (dicts)
conversations: Dict[int, Deque[Dict[str, Any]]] = {}

async def get_mcp_tools() -> List[ChatCompletionToolParam]:
    """
    Fetches tools from the MCP server and converts them to OpenAI tool format.
    """
    if not mcp_session:
        return []

    async with mcp_lock:
        try:
            result = await mcp_session.list_tools()
            tools = []
            for tool in result.tools:
                tools.append({
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.inputSchema
                    }
                })
            return tools
        except Exception as e:
            logger.error(f"Error fetching MCP tools: {e}")
            return []

async def run_conversation(message: discord.Message):
    """
    Handles the conversation flow: User Msg -> OpenAI -> (Tool Calls -> MCP -> OpenAI) -> Discord Reply
    Supports multiple rounds of tool calls.
    """
    user_id = message.author.id
    user_input = message.content
    
    # Initialize history if not present
    if user_id not in conversations:
        conversations[user_id] = deque(maxlen=20)
    
    # Add user message to history
    conversations[user_id].append({"role": "user", "content": user_input})
    
    # 1. Prepare messages (System Prompt + History)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + list(conversations[user_id])

    try:
        max_iterations = 5
        iterations = 0
        
        while iterations < max_iterations:
            iterations += 1
            
            # 2. Fetch available tools
            tools = await get_mcp_tools()

            # 3. Call OpenAI
            response = await openai_client.chat.completions.create(
                model=OPENAI_MODEL,
                messages=messages,
                tools=tools if tools else None,
            )
            
            response_message = response.choices[0].message
            # Don't add partial tool call steps to long-term memory to avoid clutter,
            # but we MUST add them to current 'messages' context so the model knows what it just did.
            messages.append(response_message)
            
            # 4. Handle Tool Calls
            if response_message.tool_calls:
                logger.info(f"OpenAI requested {len(response_message.tool_calls)} tool calls.")
                
                for tool_call in response_message.tool_calls:
                    function_name = tool_call.function.name
                    function_args = tool_call.function.arguments
                    
                    logger.info(f"Executing tool: {function_name} with args: {function_args}")
                    
                    # Parse arguments
                    import json
                    try:
                        arguments = json.loads(function_args)
                    except json.JSONDecodeError:
                        arguments = {}

                    # Execute via MCP
                    tool_result_content = "Error executing tool."
                    if mcp_session:
                        try:
                            async with mcp_lock:
                                result = await mcp_session.call_tool(function_name, arguments)
                                tool_result_content = "\n".join(
                                    [c.text for c in result.content if c.type == 'text']
                                )
                        except Exception as e:
                            tool_result_content = f"Error calling tool {function_name}: {str(e)}"
                    else:
                        tool_result_content = "MCP Session not available."

                    # Append tool result to messages
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "name": function_name,
                        "content": tool_result_content,
                    })
                
                # Continue the loop to give results back to OpenAI
                continue
            
            else:
                # No more tool calls, send final content to Discord
                final_content = response_message.content
                if final_content:
                    # Add assistant response to long-term memory
                    conversations[user_id].append({"role": "assistant", "content": final_content})
                    
                    if len(final_content) > 2000:
                        for i in range(0, len(final_content), 2000):
                            await message.channel.send(final_content[i:i+2000])
                    else:
                        await message.channel.send(final_content)
                break

    except Exception as e:
        logger.error(f"Error during conversation: {e}")
        await message.channel.send("Sorry, I encountered an error processing your request.")

@discord_client.event
async def on_ready():
    logger.info(f'Logged in as {discord_client.user} (ID: {discord_client.user.id})')

@discord_client.event
async def on_message(message):
    logger.info(f"Message received from {message.author}: {message.content} (Channel: {message.channel})")
    if message.author == discord_client.user:
        return

    # Optional: Check if mentioned or in a specific channel
    # For now, we respond to DMs or mentions
    is_dm = isinstance(message.channel, discord.DMChannel)
    is_mentioned = discord_client.user in message.mentions
    
    logger.info(f"Is DM: {is_dm}, Is Mentioned: {is_mentioned}")
    
    if is_dm or is_mentioned:
        async with message.channel.typing():
            await run_conversation(message)

async def main():
    # Prepare environment for the subprocess (passing HASS creds)
    env = os.environ.copy()
    if HASS_URL:
        env["HOME_ASSISTANT_WEB_SOCKET_URL"] = HASS_URL
    if HASS_TOKEN:
        env["HOME_ASSISTANT_API_TOKEN"] = HASS_TOKEN
        
    # Prepare server parameters
    # Split args safely
    args = shlex.split(MCP_ARGS)
    
    server_params = StdioServerParameters(
        command=MCP_COMMAND,
        args=args,
        env=env
    )

    logger.info(f"Connecting to MCP server: {MCP_COMMAND} {args}")

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            global mcp_session
            mcp_session = session
            
            # Initialize MCP session
            await session.initialize()
            logger.info("MCP Session Initialized")
            
            # Start Discord Bot
            # We use start() instead of run() to keep the loop open for MCP
            try:
                logger.info("Starting Discord client...")
                await discord_client.start(DISCORD_TOKEN)
                logger.info("Discord client.start() returned normally.")
            except KeyboardInterrupt:
                logger.info("KeyboardInterrupt received.")
                await discord_client.close()
            except Exception as e:
                logger.error(f"Discord bot error: {e}")
            finally:
                logger.info("Discord client execution finished.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.exception("Fatal error in main loop")
        sys.exit(1)