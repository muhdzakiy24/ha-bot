"MCP server for Home Assistant."

import asyncio
import logging
import sys
from typing import Any

from aiohttp import ClientSession

from hass_client.client import HomeAssistantClient
from hass_client.exceptions import BaseHassClientError
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    TextContent,
    Tool,
    Prompt,
    GetPromptResult,
)

_LOGGER = logging.getLogger(__name__)

# Force logging to stderr
logging.basicConfig(level=logging.DEBUG, stream=sys.stderr)
_LOGGER.setLevel(logging.DEBUG)

# Security: Only allow control of these domains
SAFE_DOMAINS = {
    "light",
    "switch",
    "media_player",
    "fan",
    "climate",
    "humidifier",
    "dehumidifier",
    "input_boolean",
}

async def create_server(
    url: str | None, token: str | None, aiohttp_session: ClientSession | None = None
) -> Server:
    """Create the MCP server."""
    _LOGGER.info("Creating MCP server...")
    server = Server("mcp-home-assistant")

    client = HomeAssistantClient(url, token, aiohttp_session)
    _LOGGER.info(f"Connecting to HA at {url}...")
    await client.connect()
    _LOGGER.info("Connected to HA.")

    async def listener() -> None:
        """Start listening on the HA websockets."""
        try:
            # start listening will block until the connection is lost/closed
            await client.start_listening()
        except BaseHassClientError as err:
            _LOGGER.warning("Connection to HA lost due to error: %s", err)
        _LOGGER.info(
            "Connection to HA lost. Connection will be automatically retried later."
        )

    loop = asyncio.get_event_loop()
    loop.create_task(listener())

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        _LOGGER.info("list_tools called")
        try:
            tools = [
                Tool(
                    name="list_entities",
                    description="List available entities in Home Assistant. Optionally filter by domain (e.g., 'light', 'switch').",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "domain": {"type": "string", "description": "The domain to filter by (optional)."}
                        }
                    }
                ),
                Tool(
                    name="get_state",
                    description="Get the current state and attributes of an entity.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "entity_id": {"type": "string", "description": "The entity ID (e.g., light.kitchen_ceiling)."}
                        },
                        "required": ["entity_id"]
                    }
                ),
                Tool(
                    name="turn_on",
                    description="Turn on a device (light, switch, etc.).",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "entity_id": {"type": "string", "description": "The entity ID."}
                        },
                        "required": ["entity_id"]
                    }
                ),
                Tool(
                    name="turn_off",
                    description="Turn off a device.",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "entity_id": {"type": "string", "description": "The entity ID."}
                        },
                        "required": ["entity_id"]
                    }
                )
            ]
            _LOGGER.info(f"Returning {len(tools)} tools")
            return tools
        except Exception as e:
            _LOGGER.error(f"Error in list_tools: {e}")
            raise

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[TextContent]:
        _LOGGER.info(f"call_tool called: {name}")
        if name == "list_entities":
            states = await client.get_states()
            domain_filter = arguments.get("domain")
            lines = []
            # Sort for stability
            states.sort(key=lambda x: x["entity_id"])
            
            for state in states:
                if domain_filter and not state["entity_id"].startswith(domain_filter + "."):
                    continue
                
                # Limit output size for context window
                friendly_name = state.get("attributes", {}).get("friendly_name", state["entity_id"])
                
                # Exclude some noisy domains if not requested
                domain = state["entity_id"].split(".")[0]
                if not domain_filter and domain in ["persistent_notification", "automation", "scene", "script", "update", "zone", "person"]:
                   continue

                lines.append(f"{state['entity_id']} ({friendly_name}): {state['state']}")
            
            if len(lines) > 200:
                lines = lines[:200]
                lines.append("... (list truncated)")

            return [TextContent(type="text", text="\n".join(lines))]

        elif name == "get_state":
            entity_id = arguments["entity_id"]
            states = await client.get_states()
            for state in states:
                if state["entity_id"] == entity_id:
                    return [TextContent(type="text", text=str(state))]
            return [TextContent(type="text", text=f"Entity {entity_id} not found.")]

        elif name == "turn_on":
            entity_id = arguments["entity_id"]
            domain = entity_id.split(".")[0]
            
            if domain not in SAFE_DOMAINS:
                _LOGGER.warning(f"Blocked attempt to turn_on unsafe domain: {domain}")
                return [TextContent(type="text", text=f"Access Denied: The bot is not allowed to control devices in the '{domain}' domain.")]

            await client.call_service(domain, "turn_on", target={"entity_id": entity_id})
            return [TextContent(type="text", text=f"Turned on {entity_id}")]

        elif name == "turn_off":
            entity_id = arguments["entity_id"]
            domain = entity_id.split(".")[0]

            if domain not in SAFE_DOMAINS:
                _LOGGER.warning(f"Blocked attempt to turn_off unsafe domain: {domain}")
                return [TextContent(type="text", text=f"Access Denied: The bot is not allowed to control devices in the '{domain}' domain.")]

            await client.call_service(domain, "turn_off", target={"entity_id": entity_id})
            return [TextContent(type="text", text=f"Turned off {entity_id}")]
        
        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    @server.list_prompts()
    async def list_prompts() -> list[Prompt]:
        return []

    @server.get_prompt()
    async def get_prompt(name: str, arguments: dict[str, Any]) -> GetPromptResult:
        raise ValueError("Prompts not implemented")

    return server


async def serve(
    url: str | None, token: str | None, aiohttp_session: ClientSession | None = None
) -> None:
    """Serve the MCP server."""
    _LOGGER.info("Starting serve...")
    server = await create_server(url, token, aiohttp_session)
    options = server.create_initialization_options()
    async with stdio_server() as (read_stream, write_stream):
        _LOGGER.info("Running server...")
        await server.run(read_stream, write_stream, options, raise_exceptions=True)