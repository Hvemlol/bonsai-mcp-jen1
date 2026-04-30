"""Routes incoming requests to the core module + viewport.

This is the only file that bridges core <-> viewport. It does NOT import bpy
itself; it calls into `viewport`, which does. The core module never sees
viewport state; the viewport never sees ifcopenshell.

A single ProposalStore is held per Blender process. It is rebound to the
current model whenever a request is handled, which invalidates pending
proposals if the user opens a different IFC file.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from ifc_metadata_core import reader, exceptions
from ifc_metadata_core.proposals import (
    ProposalStore,
    build_assign_material_proposal,
    build_set_attribute_proposal,
    build_set_classification_proposal,
    build_set_material_layers_proposal,
    build_set_property_proposal,
)
from ifc_metadata_core.writer import save_model

logger = logging.getLogger("bonsai_mcp_bridge.dispatcher")

_proposals = ProposalStore()


def _get_live_model():
    """Fetch the live ifcopenshell.file from Bonsai. Imported lazily so the
    module can still be imported in environments without Bonsai (e.g. for
    static checks)."""
    import bonsai.tool as tool  # type: ignore
    model = tool.Ifc.get()
    if model is None:
        raise RuntimeError("No IFC model is currently loaded in Bonsai")
    return model


# --- request handling ------------------------------------------------------


def handle_request(request: dict) -> Any:
    """Top-level dispatch. Always returns a JSON-friendly value or raises."""
    tool_name = request.get("tool")
    params = request.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("'params' must be an object")
    if tool_name not in _HANDLERS:
        raise ValueError(f"Unknown tool: {tool_name!r}")
    handler = _HANDLERS[tool_name]

    # Bind to the live model, except for tools that don't need one.
    if tool_name not in _NO_MODEL_TOOLS:
        model = _get_live_model()
        _proposals.bind_model(model)
        return _log_call(tool_name, params, lambda: handler(model, params))
    return _log_call(tool_name, params, lambda: handler(None, params))


def _log_call(tool_name: str, params: dict, fn: Callable[[], Any]) -> Any:
    started = time.time()
    try:
        result = fn()
    except exceptions.IFCMetadataError:
        # Structured errors are expected; let the socket server format them.
        raise
    except Exception:
        logger.exception("Tool %s failed", tool_name)
        raise
    finally:
        logger.info("tool=%s duration=%.3fs", tool_name, time.time() - started)
    return result


# --- read tools ------------------------------------------------------------


def _t_find_elements(model, params):
    return reader.find_elements(
        model,
        ifc_class=params["ifc_class"],
        filters=params.get("filters"),
    )


def _t_get_element(model, params):
    return reader.get_element(model, params["guid"])


def _t_get_property_sets(model, params):
    return reader.get_property_sets(model, params["guid"])


def _t_list_property_sets_in_model(model, params):
    return reader.list_property_sets_in_model(model)


def _t_get_model_info(model, params):
    return reader.get_model_info(model)


# --- viewport tools --------------------------------------------------------


def _t_highlight_elements(model, params):
    from bonsai_mcp_bridge import viewport
    return viewport.highlight(
        model,
        guids=params["guids"],
        color=params.get("color"),
        label=params.get("label"),
    )


def _t_clear_highlights(model, params):
    from bonsai_mcp_bridge import viewport
    return viewport.clear_highlights()


def _t_isolate_elements(model, params):
    from bonsai_mcp_bridge import viewport
    return viewport.isolate(model, guids=params["guids"])


def _t_show_all(model, params):
    from bonsai_mcp_bridge import viewport
    return viewport.show_all()


def _t_zoom_to(model, params):
    from bonsai_mcp_bridge import viewport
    return viewport.zoom_to(model, guids=params["guids"])


# --- write tools (proposal layer) ------------------------------------------


def _t_propose_set_attribute(model, params):
    guids, summary, apply = build_set_attribute_proposal(
        model,
        guids=params["guids"],
        attribute_name=params["attribute_name"],
        value=params.get("value"),
    )
    proposal = _proposals.add(
        tool_name="propose_set_attribute",
        inputs=params,
        affected_guids=guids,
        summary=summary,
        apply=apply,
    )
    _highlight_proposal(model, guids)
    return proposal.to_summary_dict()


def _t_propose_set_property(model, params):
    guids, summary, apply = build_set_property_proposal(
        model,
        guids=params["guids"],
        pset_name=params["pset_name"],
        prop_name=params["prop_name"],
        value=params.get("value"),
        value_type=params["value_type"],
    )
    proposal = _proposals.add(
        tool_name="propose_set_property",
        inputs=params,
        affected_guids=guids,
        summary=summary,
        apply=apply,
    )
    _highlight_proposal(model, guids)
    return proposal.to_summary_dict()


def _t_propose_set_classification(model, params):
    guids, summary, apply = build_set_classification_proposal(
        model,
        guids=params["guids"],
        system=params["system"],
        code=params["code"],
        description=params.get("description"),
    )
    proposal = _proposals.add(
        tool_name="propose_set_classification",
        inputs=params,
        affected_guids=guids,
        summary=summary,
        apply=apply,
    )
    _highlight_proposal(model, guids)
    return proposal.to_summary_dict()


def _t_propose_assign_material(model, params):
    guids, summary, apply = build_assign_material_proposal(
        model,
        guids=params["guids"],
        material_name=params["material_name"],
    )
    proposal = _proposals.add(
        tool_name="propose_assign_material",
        inputs=params,
        affected_guids=guids,
        summary=summary,
        apply=apply,
    )
    _highlight_proposal(model, guids)
    return proposal.to_summary_dict()


def _t_propose_set_material_layers(model, params):
    guids, summary, apply = build_set_material_layers_proposal(
        model,
        guids=params["guids"],
        layers=params["layers"],
        layer_set_name=params.get("layer_set_name"),
    )
    proposal = _proposals.add(
        tool_name="propose_set_material_layers",
        inputs=params,
        affected_guids=guids,
        summary=summary,
        apply=apply,
    )
    _highlight_proposal(model, guids)
    return proposal.to_summary_dict()


def _t_commit_proposal(model, params):
    return _proposals.commit(params["proposal_id"], model)


def _t_discard_proposal(model, params):
    return _proposals.discard(params["proposal_id"])


def _t_list_pending_proposals(model, params):
    return _proposals.list_pending()


def _t_save_model(model, params):
    return save_model(model, params["path"])


def _highlight_proposal(model, guids):
    """Best-effort viewport highlight when proposing a write. Failure to
    highlight (e.g. running headless) must not block the proposal."""
    try:
        from bonsai_mcp_bridge import viewport
        viewport.highlight(model, guids=guids, color=(1.0, 0.6, 0.0, 1.0),
                           label="proposed")
    except Exception:  # pragma: no cover
        logger.warning("highlight failed during propose", exc_info=True)


_NO_MODEL_TOOLS: set[str] = set()  # all tools currently need a live model

_HANDLERS: dict[str, Callable[[Any, dict], Any]] = {
    "find_elements": _t_find_elements,
    "get_element": _t_get_element,
    "get_property_sets": _t_get_property_sets,
    "list_property_sets_in_model": _t_list_property_sets_in_model,
    "get_model_info": _t_get_model_info,
    "highlight_elements": _t_highlight_elements,
    "clear_highlights": _t_clear_highlights,
    "isolate_elements": _t_isolate_elements,
    "show_all": _t_show_all,
    "zoom_to": _t_zoom_to,
    "propose_set_attribute": _t_propose_set_attribute,
    "propose_set_property": _t_propose_set_property,
    "propose_set_classification": _t_propose_set_classification,
    "propose_assign_material": _t_propose_assign_material,
    "propose_set_material_layers": _t_propose_set_material_layers,
    "commit_proposal": _t_commit_proposal,
    "discard_proposal": _t_discard_proposal,
    "list_pending_proposals": _t_list_pending_proposals,
    "save_model": _t_save_model,
}
