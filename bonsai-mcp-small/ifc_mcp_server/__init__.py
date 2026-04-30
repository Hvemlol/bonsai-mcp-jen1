"""FastMCP server exposing IFC metadata tools to Claude.

This package contains no IFC logic. It is a thin proxy that forwards each
MCP tool call to the Blender bridge over a socket and returns the response.
The actual edits run inside Blender, against the live Bonsai model.
"""
