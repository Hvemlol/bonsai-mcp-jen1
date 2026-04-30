"""Threaded JSON-over-TCP server that runs inside Blender.

Wire format: each request and response is a single JSON object terminated by
a newline. Requests look like:

    {"id": "<opaque>", "tool": "<name>", "params": {...}}

Responses:

    {"id": "<opaque>", "ok": true,  "result": ...}
    {"id": "<opaque>", "ok": false, "error": {"error": "...", "message": "..."}}

Blender is not thread-safe, so the listener accepts connections in a worker
thread but defers the actual work to the main thread via a deferred queue
(see `_run_on_main_thread`). The dispatcher does the real work; this file
only handles transport.
"""

from __future__ import annotations

import json
import logging
import queue
import socket
import threading
from typing import Any

logger = logging.getLogger("bonsai_mcp_bridge.socket_server")


class BridgeServer:
    def __init__(self, host: str = "127.0.0.1", port: int = 9876) -> None:
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        # Requests pending main-thread execution.
        self._main_queue: "queue.Queue[tuple[dict, queue.Queue]]" = queue.Queue()
        self._timer_registered = False

    # --- lifecycle -------------------------------------------------------

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_running():
            return
        self._stop.clear()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.listen(4)
        self._sock.settimeout(0.5)
        self._thread = threading.Thread(target=self._serve, name="BonsaiMCPBridge", daemon=True)
        self._thread.start()
        self._register_main_thread_pump()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    # --- worker thread ---------------------------------------------------

    def _serve(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle_connection(conn)
            except Exception:  # pragma: no cover - defensive
                logger.exception("Connection handler crashed")
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def _handle_connection(self, conn: socket.socket) -> None:
        """Reads requests, dispatches them on the main thread, writes responses."""
        conn.settimeout(30.0)
        buffer = b""
        while not self._stop.is_set():
            try:
                chunk = conn.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                return
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                if not line.strip():
                    continue
                response = self._dispatch_line(line)
                conn.sendall(response.encode("utf-8") + b"\n")

    def _dispatch_line(self, line: bytes) -> str:
        try:
            request = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return json.dumps({"id": None, "ok": False,
                               "error": {"error": "bad_request",
                                         "message": f"invalid JSON: {e}"}})

        request_id = request.get("id")

        # Hand off to the main thread; block until it answers.
        result_queue: "queue.Queue[Any]" = queue.Queue(maxsize=1)
        self._main_queue.put((request, result_queue))
        try:
            outcome = result_queue.get(timeout=60.0)
        except queue.Empty:
            return json.dumps({"id": request_id, "ok": False,
                               "error": {"error": "timeout",
                                         "message": "main-thread dispatch timed out"}})
        outcome["id"] = request_id
        return json.dumps(outcome, default=_json_default)

    # --- main thread pump ------------------------------------------------

    def _register_main_thread_pump(self) -> None:
        """Register a Blender app timer that drains queued requests on the
        main thread. Blender's data-block APIs aren't thread-safe."""
        if self._timer_registered:
            return
        try:
            import bpy  # local import: only available inside Blender
        except ImportError:  # pragma: no cover - bpy required
            logger.warning("bpy not available; main-thread pump disabled")
            return

        def pump():
            try:
                while True:
                    try:
                        request, result_queue = self._main_queue.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        from bonsai_mcp_bridge.dispatcher import handle_request
                        result = handle_request(request)
                        result_queue.put({"ok": True, "result": result})
                    except Exception as exc:  # pylint: disable=broad-except
                        result_queue.put({"ok": False,
                                          "error": _exception_to_dict(exc)})
            except Exception:  # pragma: no cover - never let the timer die silently
                logger.exception("Main-thread pump crashed")
            return 0.05  # fire again in 50ms

        bpy.app.timers.register(pump, persistent=True)
        self._timer_registered = True


def _exception_to_dict(exc: Exception) -> dict:
    """Translate an exception to a structured error response."""
    if hasattr(exc, "to_dict") and callable(exc.to_dict):
        return exc.to_dict()
    return {"error": exc.__class__.__name__, "message": str(exc)}


def _json_default(obj: Any) -> Any:
    """Fallback for JSON serialization of unusual values (e.g. tuples from
    ifcopenshell). We never serialize entity instances directly — those are
    converted by the reader/writer layer."""
    if isinstance(obj, set):
        return sorted(obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    return repr(obj)
