"""FastMCP entry point.

Wires the tool functions in `tools.py` to FastMCP's decorator API and starts
the server. Configuration comes from environment variables — see
`socket_client.BridgeClient.from_env`.
"""

from __future__ import annotations

import logging

from fastmcp import FastMCP

from ifc_mcp_server.socket_client import BridgeClient
from ifc_mcp_server.tools import make_tools


def build_app(client: BridgeClient | None = None) -> FastMCP:
    """Construct a FastMCP app with all tools registered.

    Exposed separately from `main()` so tests / alt entry points can
    instantiate without launching the server loop.
    """
    client = client or BridgeClient.from_env()
    app = FastMCP("ifc-metadata-mcp")

    tools = make_tools(client)

    # Register tools directly (NO wrapping)
    # FastMCP must inspect real function signatures
    for name, fn in tools.items():
        app.tool(
            name=name,
            description=(fn.__doc__ or "").strip()
        )(fn)

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    app = build_app()
    app.run()


if __name__ == "__main__":
    main()
