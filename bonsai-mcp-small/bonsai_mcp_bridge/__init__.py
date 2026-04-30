"""Blender add-on entry point.

Registers a single operator pair (start/stop bridge) and a small panel in the
Bonsai sidebar. The socket server runs in a background thread and dispatches
incoming JSON requests to `dispatcher.handle_request`, which is the only
function that calls into `ifc_metadata_core` and `viewport`.
"""

from __future__ import annotations

import os
import sys

# Make `ifc_metadata_core` importable when it ships next to this add-on
# (e.g. extracted from the bundled zip into Blender's addons/ directory,
# or sitting next to it in the source tree). If it's already importable
# via a pip install in Blender's Python, this is a no-op.
_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
if os.path.isdir(os.path.join(_PARENT, "ifc_metadata_core")) and _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

bl_info = {
    "name": "Bonsai MCP Bridge",
    "author": "IFC Metadata MCP contributors",
    "version": (0, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Bonsai MCP",
    "description": "Socket bridge between an external MCP server and Bonsai for metadata edits.",
    "category": "Import-Export",
}

# bpy is only available inside Blender. Guard the import so the package can
# still be imported by tests for static checks (the operators won't register).
try:
    import bpy
    from bpy.props import IntProperty, StringProperty

    _HAS_BPY = True
except ImportError:  # pragma: no cover - Blender-only path
    _HAS_BPY = False

from bonsai_mcp_bridge.socket_server import BridgeServer

_server: BridgeServer | None = None


if _HAS_BPY:

    class BONSAI_MCP_OT_start_bridge(bpy.types.Operator):
        bl_idname = "bonsai_mcp.start_bridge"
        bl_label = "Start Bonsai MCP Bridge"

        def execute(self, context):
            global _server
            if _server is not None and _server.is_running():
                self.report({"INFO"}, "Bridge already running")
                return {"CANCELLED"}
            prefs = context.scene.bonsai_mcp_settings
            _server = BridgeServer(host=prefs.host, port=prefs.port)
            _server.start()
            self.report({"INFO"}, f"Bridge listening on {prefs.host}:{prefs.port}")
            return {"FINISHED"}

    class BONSAI_MCP_OT_stop_bridge(bpy.types.Operator):
        bl_idname = "bonsai_mcp.stop_bridge"
        bl_label = "Stop Bonsai MCP Bridge"

        def execute(self, context):
            global _server
            if _server is None or not _server.is_running():
                self.report({"INFO"}, "Bridge not running")
                return {"CANCELLED"}
            _server.stop()
            _server = None
            self.report({"INFO"}, "Bridge stopped")
            return {"FINISHED"}

    class BONSAI_MCP_PT_panel(bpy.types.Panel):
        bl_label = "Bonsai MCP Bridge"
        bl_idname = "BONSAI_MCP_PT_panel"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Bonsai MCP"

        def draw(self, context):
            layout = self.layout
            settings = context.scene.bonsai_mcp_settings
            layout.prop(settings, "host")
            layout.prop(settings, "port")
            running = _server is not None and _server.is_running()
            row = layout.row()
            if running:
                row.operator("bonsai_mcp.stop_bridge", icon="PAUSE")
            else:
                row.operator("bonsai_mcp.start_bridge", icon="PLAY")

    class BonsaiMCPSettings(bpy.types.PropertyGroup):
        host: StringProperty(name="Host", default="127.0.0.1")
        port: IntProperty(name="Port", default=9876, min=1, max=65535)

    _classes = (
        BonsaiMCPSettings,
        BONSAI_MCP_OT_start_bridge,
        BONSAI_MCP_OT_stop_bridge,
        BONSAI_MCP_PT_panel,
    )

    def register():
        for cls in _classes:
            bpy.utils.register_class(cls)
        bpy.types.Scene.bonsai_mcp_settings = bpy.props.PointerProperty(type=BonsaiMCPSettings)

    def unregister():
        global _server
        if _server is not None and _server.is_running():
            _server.stop()
            _server = None
        for cls in reversed(_classes):
            bpy.utils.unregister_class(cls)
        del bpy.types.Scene.bonsai_mcp_settings

else:

    def register():  # pragma: no cover
        raise RuntimeError("bonsai_mcp_bridge can only be registered inside Blender")

    def unregister():  # pragma: no cover
        pass
