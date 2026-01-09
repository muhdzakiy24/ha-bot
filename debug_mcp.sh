#!/bin/bash
# Wrapper to debug MCP server
export PYTHONUNBUFFERED=1
# Use the local, patched version of mcp_server_home_assistant
export PYTHONPATH=$PYTHONPATH:$(pwd)
exec python3 -m mcp_server_home_assistant "$@" 2>> mcp_error.log
