"""MCP tool definitions.

Each tool is a thin pass-through: validate the inputs minimally, call the
bridge, return the result. The real validation lives in
`ifc_metadata_core` so that batch scripts and other hosts get the same
guarantees.

`fastmcp` decorators are applied in `server.py`; this module just defines
plain functions and the bridge client they share.
"""

from __future__ import annotations

from typing import Any

from ifc_mcp_server.socket_client import BridgeClient, BridgeError


def make_tools(client: BridgeClient) -> dict:
    """Return a dict of {tool_name: callable}. Each callable returns either
    the bridge's result or raises BridgeError."""

    def _call(name: str, **params) -> Any:
        # Drop None values so the bridge's required-key checks don't trip on
        # explicitly-omitted optionals.
        clean = {k: v for k, v in params.items() if v is not None}
        return client.call(name, clean)

    # --- read tools ----------------------------------------------------

    def find_elements(ifc_class: str, filters: dict | None = None) -> list[dict]:
        """Return GUIDs and basic info for elements matching `ifc_class`.

        Optional filters:
          - name (exact)
          - name_contains (substring, case-insensitive)
          - pset: {set, property, [value]}
        """
        return _call("find_elements", ifc_class=ifc_class, filters=filters)

    def get_element(guid: str) -> dict:
        """Full attribute dump, all Psets, classifications, materials."""
        return _call("get_element", guid=guid)

    def get_property_sets(guid: str) -> dict:
        """Psets and Qtos with values for one element."""
        return _call("get_property_sets", guid=guid)

    def list_property_sets_in_model() -> dict:
        """Inventory of which Psets exist and which classes use them."""
        return _call("list_property_sets_in_model")

    def get_model_info() -> dict:
        """Schema, project name, element counts."""
        return _call("get_model_info")

    # --- viewport tools ------------------------------------------------

    def highlight_elements(guids: list[str], color: list[float] | None = None,
                           label: str | None = None) -> dict:
        """Mark elements visually in the Bonsai viewport."""
        return _call("highlight_elements", guids=guids, color=color, label=label)

    def clear_highlights() -> dict:
        return _call("clear_highlights")

    def isolate_elements(guids: list[str]) -> dict:
        """Hide everything else; useful for review."""
        return _call("isolate_elements", guids=guids)

    def show_all() -> dict:
        return _call("show_all")

    def zoom_to(guids: list[str]) -> dict:
        return _call("zoom_to", guids=guids)

    # --- write tools (proposal layer) ---------------------------------

    def propose_set_attribute(guids: list[str], attribute_name: str,
                              value: str | None) -> dict:
        """Propose setting a root attribute (Name, Description, ObjectType, Tag).

        Returns a proposal_id and a summary; nothing is written yet. Call
        `commit_proposal` to apply.
        """
        return _call("propose_set_attribute",
                     guids=guids, attribute_name=attribute_name, value=value)

    def propose_set_property(guids: list[str], pset_name: str, prop_name: str,
                             value: Any, value_type: str) -> dict:
        """Propose setting a Pset property. Pset is created on each element
        if missing. value_type is one of: IfcText, IfcLabel, IfcIdentifier,
        IfcReal, IfcInteger, IfcBoolean, IfcLogical."""
        return _call("propose_set_property",
                     guids=guids, pset_name=pset_name, prop_name=prop_name,
                     value=value, value_type=value_type)

    def propose_set_classification(guids: list[str], system: str, code: str,
                                   description: str | None = None) -> dict:
        """Propose attaching a classification reference. Replaces any
        existing reference under the same `system` on each element."""
        return _call("propose_set_classification",
                     guids=guids, system=system, code=code, description=description)

    def propose_assign_material(guids: list[str], material_name: str) -> dict:
        """Propose assigning a single IfcMaterial to the given elements.

        The material is created if it doesn't exist. Any prior material
        association on each element (single material, layer set, profile
        set) is replaced — material associations don't accumulate."""
        return _call("propose_assign_material",
                     guids=guids, material_name=material_name)

    def propose_set_material_layers(guids: list[str], layers: list[dict],
                                    layer_set_name: str | None = None) -> dict:
        """Propose a layered material set on the given elements.

        `layers` is an ordered list of {"material": str, "thickness":
        number, "name": optional str}. Materials are looked up or created
        by name. Thickness is in the model's length unit (typically
        metres in IFC). One IfcMaterialLayerSet is shared across all
        `guids`, attached via IfcMaterialLayerSetUsage. Existing material
        associations are replaced."""
        return _call("propose_set_material_layers",
                     guids=guids, layers=layers, layer_set_name=layer_set_name)

    def commit_proposal(proposal_id: str) -> dict:
        """Apply a pending proposal."""
        return _call("commit_proposal", proposal_id=proposal_id)

    def discard_proposal(proposal_id: str) -> dict:
        """Drop a pending proposal without applying it."""
        return _call("discard_proposal", proposal_id=proposal_id)

    def list_pending_proposals() -> list[dict]:
        return _call("list_pending_proposals")

    # --- file ops ------------------------------------------------------

    def save_model(path: str) -> dict:
        """Explicit save. Never auto-saved elsewhere."""
        return _call("save_model", path=path)

    return {
        "find_elements": find_elements,
        "get_element": get_element,
        "get_property_sets": get_property_sets,
        "list_property_sets_in_model": list_property_sets_in_model,
        "get_model_info": get_model_info,
        "highlight_elements": highlight_elements,
        "clear_highlights": clear_highlights,
        "isolate_elements": isolate_elements,
        "show_all": show_all,
        "zoom_to": zoom_to,
        "propose_set_attribute": propose_set_attribute,
        "propose_set_property": propose_set_property,
        "propose_set_classification": propose_set_classification,
        "propose_assign_material": propose_assign_material,
        "propose_set_material_layers": propose_set_material_layers,
        "commit_proposal": commit_proposal,
        "discard_proposal": discard_proposal,
        "list_pending_proposals": list_pending_proposals,
        "save_model": save_model,
    }


__all__ = ["make_tools", "BridgeClient", "BridgeError"]
