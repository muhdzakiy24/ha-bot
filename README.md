# Disclaimer
**This bot is entirely written by Gemini 3 based on user inputs. I am not liable for any damage, data loss, or unintended actions caused by this software. Use at your own risk.**

# Home Assistant Discord Bot (MCP + OpenAI)

This is a Discord bot that uses OpenAI's GPT models (defaulting to GPT-5 Mini) and the Model Context Protocol (MCP) to control your Home Assistant instance.

## Architecture Explained

This bot uses a **Local MCP Adapter** architecture. It does not require any special MCP integrations to be installed on your Home Assistant server.

1.  **Bot (`main.py`)**: Acts as a pure **MCP Client**. It speaks only the Model Context Protocol (JSON-RPC) and asks for tools like "list_devices" or "turn_on". It has no direct knowledge of Home Assistant's API.
2.  **Adapter (`mcp-server-home-assistant`)**: Runs as a subprocess. I have patched this library to act as a translation layer. It accepts standard MCP commands from the bot and **translates** them into standard Home Assistant WebSocket commands (like `get_states` and `call_service`).
3.  **Home Assistant**: Receives standard WebSocket commands, executes them, and returns the result.

This design ensures the bot remains a clean MCP implementation while being compatible with any standard Home Assistant installation out of the box.

## Features

-   **Natural Language Control**: "Turn off the lights in the kitchen" or "What is the temperature in the living room?"
-   **MCP Integration**: Automatically discovers tools (lights, switches, sensors) from your Home Assistant instance using standard WebSocket APIs.
-   **Multi-Step Actions**: Can search for devices and then control them in a single request.
-   **Context Aware**: Remembers the last 20 messages for more natural conversation.
-   **Secure**: Credentials are stored in a local `.env` file.

## Prerequisites

-   Python 3.10 or higher
-   A Discord Bot Token
-   An OpenAI API Key
-   A Home Assistant instance with a Long-Lived Access Token.

## Installation

### 1. Clone the repository
(If you haven't already)

### 2. Set up a Virtual Environment
It is highly recommended to use a virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies
Install the bot requirements and the Home Assistant MCP server.

```bash
pip install -r requirements.txt mcp-server-home-assistant
```

### 4. Configure Environment
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Edit `.env` and fill in your details:
-   `DISCORD_TOKEN`: From the Discord Developer Portal.
-   `OPENAI_API_KEY`: From OpenAI platform.
-   `HASS_URL`: **IMPORTANT:** Your Home Assistant **WebSocket** URL (e.g., `ws://192.168.1.10:8123/api/websocket` or `wss://ha.example.com/api/websocket`). *Note: HTTP/HTTPS URLs will not work.*
-   `HASS_TOKEN`: Create a Long-Lived Access Token in your HA User Profile.
-   `MCP_COMMAND`: Command to run the MCP server. usually `mcp-server-home-assistant` (if installed in venv) or `uvx` if using uv.
-   `MCP_ARGS`: Arguments for the command (e.g., `mcp-server-home-assistant` if using uvx, or empty if using direct binary).

### 5. Running the Bot

Ensure your virtual environment is activated:

```bash
source .venv/bin/activate
python main.py
```

## Troubleshooting

-   **Connection Closed / Handshake Error**: Ensure your `HASS_URL` starts with `ws://` or `wss://` and ends with `/api/websocket`.
-   **Bot outputs JSON instead of acting**: Ensure your `SYSTEM_PROMPT` in `.env` matches the example, specifically instructing the model to use tool calls and not output JSON text.
-   **"Unknown command" error**: This bot uses standard Home Assistant APIs (`get_states`, `call_service`). If you encounter errors about custom commands, ensure you are using the correct MCP server package or a patched version compatible with standard HA installations.