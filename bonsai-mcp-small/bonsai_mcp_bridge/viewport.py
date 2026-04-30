"""Viewport feedback. The ONLY file in this codebase that imports `bpy`.

Highlighting strategy:
- Selection: each highlighted Blender object is selected, the first one is
  set as active. Cheap and immediately visible to the user.
- Color overlay: we store the proposed color on a custom property
  `bonsai_mcp_highlight_color` on each object. A material override or
  Geometry Nodes setup that reads this property is left as a Bonsai-side
  visualization concern; the data is the contract between bridge and
  add-on.

Isolation toggles `hide_viewport` on every Blender object linked to an IFC
element, restoring previous state on `show_all()`.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("bonsai_mcp_bridge.viewport")


# --- internal state --------------------------------------------------------

# Tracks objects we've hidden via isolate(), so show_all() can restore.
_isolated_hidden: list[str] = []
# Tracks objects we've highlighted, so clear_highlights() can wipe just our
# selection without trampling the user's other selections.
_highlighted: list[str] = []


def _bpy():
    import bpy  # imported lazily so dispatcher tests can run without Blender
    return bpy


def _bonsai_tool():
    import bonsai.tool as tool  # type: ignore
    return tool


def _resolve_objects(model, guids):
    """Map GUIDs to live Blender objects via Bonsai's mapping."""
    tool = _bonsai_tool()
    objects = []
    for guid in guids:
        try:
            entity = model.by_guid(guid)
        except Exception:
            logger.warning("highlight: guid %s not in model", guid)
            continue
        obj = tool.Ifc.get_object(entity)
        if obj is not None:
            objects.append(obj)
    return objects


# --- public viewport ops ---------------------------------------------------


def highlight(model, guids: list[str], color: tuple | None = None,
              label: str | None = None) -> dict:
    """Select highlighted objects and stamp a custom color attribute.

    color is (r, g, b, a) in 0..1; defaults to a Bonsai-ish orange.
    """
    bpy = _bpy()
    color = tuple(color) if color else (1.0, 0.6, 0.0, 1.0)

    # Don't accumulate highlights; if you want overlay, call clear first.
    clear_highlights()

    objects = _resolve_objects(model, guids)
    for obj in objects:
        obj.select_set(True)
        obj["bonsai_mcp_highlight_color"] = list(color)
        if label:
            obj["bonsai_mcp_highlight_label"] = label
        _highlighted.append(obj.name)

    if objects:
        bpy.context.view_layer.objects.active = objects[0]

    _redraw()
    return {"highlighted": len(objects), "requested": len(guids)}


def clear_highlights() -> dict:
    """Clear our prior highlight state. Leaves user's manual selection alone."""
    bpy = _bpy()
    cleared = 0
    for name in _highlighted:
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        obj.select_set(False)
        if "bonsai_mcp_highlight_color" in obj:
            del obj["bonsai_mcp_highlight_color"]
        if "bonsai_mcp_highlight_label" in obj:
            del obj["bonsai_mcp_highlight_label"]
        cleared += 1
    _highlighted.clear()
    _redraw()
    return {"cleared": cleared}


def isolate(model, guids: list[str]) -> dict:
    """Hide every other IFC-backed object so only `guids` are visible."""
    tool = _bonsai_tool()
    bpy = _bpy()

    keep = {obj.name for obj in _resolve_objects(model, guids)}

    show_all()  # reset prior isolation first
    for obj in bpy.data.objects:
        # Only hide objects that Bonsai knows about; otherwise we'd hide
        # cameras, lights, etc. the user explicitly placed.
        try:
            entity = tool.Ifc.get_entity(obj)
        except Exception:
            entity = None
        if entity is None:
            continue
        if obj.name in keep:
            continue
        if not obj.hide_viewport:
            _isolated_hidden.append(obj.name)
            obj.hide_viewport = True

    _redraw()
    return {"visible": len(keep), "hidden": len(_isolated_hidden)}


def show_all() -> dict:
    bpy = _bpy()
    restored = 0
    for name in _isolated_hidden:
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        obj.hide_viewport = False
        restored += 1
    _isolated_hidden.clear()
    _redraw()
    return {"restored": restored}


def zoom_to(model, guids: list[str]) -> dict:
    bpy = _bpy()
    objects = _resolve_objects(model, guids)
    # Select the targets so VIEW_SELECTED has something to focus on, then
    # restore prior selection — except we use highlight()'s state machine.
    for obj in bpy.data.objects:
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    if objects:
        bpy.context.view_layer.objects.active = objects[0]

    # Find a 3D viewport area to operate in.
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            with bpy.context.temp_override(window=window, area=area, region=area.regions[-1]):
                bpy.ops.view3d.view_selected()
            break

    _redraw()
    return {"zoomed_to": len(objects)}


# --- helpers ---------------------------------------------------------------


def _redraw() -> None:
    """Nudge Blender to redraw the viewport. Required after modifying
    selection or visibility outside of an operator context."""
    try:
        bpy = _bpy()
        for area in bpy.context.screen.areas:
            area.tag_redraw()
    except Exception:  # pragma: no cover - defensive in headless contexts
        pass
