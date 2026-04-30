"""Client side of the Blender bridge protocol.

One connection per request: Claude tool calls are sequential and infrequent,
so we pay the connect cost for simplicity. If latency becomes an issue, hold
a long-lived connection and add reconnect logic.

Wire format mirrors `bonsai_mcp_bridge.socket_server`: one JSON object per
line, in both directions.
"""

from __future__ import annotations

import json
import os
import socket
import uuid
from dataclasses import dataclass


class BridgeError(RuntimeError):
    """Raised when the bridge returns a structured error.

    `payload` is the {error, message, ...} dict from the bridge."""

    def __init__(self, payload: dict):
        self.payload = payload
        super().__init__(payload.get("message") or payload.get("error") or "bridge error")


@dataclass
class BridgeClient:
    host: str = "127.0.0.1"
    port: int = 9876
    timeout: float = 60.0

    @classmethod
    def from_env(cls) -> "BridgeClient":
        return cls(
            host=os.environ.get("BONSAI_MCP_HOST", "127.0.0.1"),
            port=int(os.environ.get("BONSAI_MCP_PORT", "9876")),
            timeout=float(os.environ.get("BONSAI_MCP_TIMEOUT", "60")),
        )

    def call(self, tool_name: str, params: dict | None = None):
        request = {
            "id": uuid.uuid4().hex[:8],
            "tool": tool_name,
            "params": params or {},
        }
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
            sock.sendall((json.dumps(request) + "\n").encode("utf-8"))
            response = _recv_one_json_line(sock)

        if not response.get("ok", False):
            raise BridgeError(response.get("error") or {"error": "unknown", "message": "no error payload"})
        return response.get("result")


def _recv_one_json_line(sock: socket.socket) -> dict:
    buffer = b""
    while b"\n" not in buffer:
        chunk = sock.recv(4096)
        if not chunk:
            raise BridgeError({"error": "connection_closed",
                               "message": "bridge closed connection before responding"})
        buffer += chunk
    line, _ = buffer.split(b"\n", 1)
    return json.loads(line.decode("utf-8"))
