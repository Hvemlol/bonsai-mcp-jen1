"""Read-only operations against an ifcopenshell.file.

These never mutate the model. Filtering on Pset properties is done in pure
Python so we don't depend on the host's selector implementation.
"""

from __future__ import annotations

from typing import Any, Iterable

import ifcopenshell
import ifcopenshell.util.element

from ifc_metadata_core.exceptions import ElementNotFoundError


def get_element_by_guid(model: ifcopenshell.file, guid: str):
    """Look up an element by GlobalId. Raises ElementNotFoundError."""
    if not guid:
        raise ElementNotFoundError(guid or "")
    try:
        entity = model.by_guid(guid)
    except RuntimeError as exc:
        # ifcopenshell raises RuntimeError for missing GUIDs.
        raise ElementNotFoundError(guid) from exc
    if entity is None:
        raise ElementNotFoundError(guid)
    return entity


def find_elements(
    model: ifcopenshell.file,
    ifc_class: str,
    filters: dict | None = None,
) -> list[dict]:
    """Return summaries for elements matching `ifc_class` and optional filters.

    Filters keys:
      - "name": exact match on the entity Name
      - "name_contains": substring match (case-insensitive) on Name
      - "pset": dict with {"set": <Pset name>, "property": <name>, "value": <value>}
        Matches when the element has that property set to that value.

    Unknown filter keys are rejected up-front rather than silently ignored.
    """
    filters = filters or {}
    allowed_keys = {"name", "name_contains", "pset"}
    bad = set(filters) - allowed_keys
    if bad:
        raise ValueError(f"Unknown filter keys: {sorted(bad)}")

    # by_type accepts a class name; ifcopenshell raises RuntimeError for an
    # unknown class. Convert to a clean error.
    try:
        candidates = model.by_type(ifc_class)
    except RuntimeError as e:
        raise ValueError(f"Unknown IFC class {ifc_class!r}: {e}") from e

    name_eq = filters.get("name")
    name_contains = filters.get("name_contains")
    pset_filter = filters.get("pset")
    if pset_filter is not None:
        if not (
            isinstance(pset_filter, dict)
            and {"set", "property"}.issubset(pset_filter)
        ):
            raise ValueError("'pset' filter requires keys 'set', 'property', and 'value'")

    results: list[dict] = []
    for entity in candidates:
        if name_eq is not None and getattr(entity, "Name", None) != name_eq:
            continue
        if name_contains is not None:
            n = getattr(entity, "Name", None) or ""
            if name_contains.lower() not in n.lower():
                continue
        if pset_filter is not None:
            psets = ifcopenshell.util.element.get_psets(entity)
            actual = psets.get(pset_filter["set"], {}).get(pset_filter["property"])
            if "value" in pset_filter:
                if actual != pset_filter["value"]:
                    continue
            else:
                if actual is None:
                    continue
        results.append(_summarize(entity))

    return results


def get_element(model: ifcopenshell.file, guid: str) -> dict:
    """Full dump: attributes, all Psets/Qtos, classifications, materials."""
    entity = get_element_by_guid(model, guid)
    return {
        "guid": entity.GlobalId,
        "ifc_class": entity.is_a(),
        "attributes": _attributes_dict(entity),
        "property_sets": ifcopenshell.util.element.get_psets(entity),
        "classifications": _classifications(entity),
        "materials": _materials(entity),
    }


def get_property_sets(model: ifcopenshell.file, guid: str) -> dict:
    """Just the Psets/Qtos for one element."""
    entity = get_element_by_guid(model, guid)
    return ifcopenshell.util.element.get_psets(entity)


def list_property_sets_in_model(model: ifcopenshell.file) -> dict[str, list[str]]:
    """Inventory: which Pset names exist, and which IFC classes use each.

    Useful before a mass-edit so Claude can confirm the Pset name with the
    user before proposing a write that creates a new (often misspelled) Pset.
    """
    inventory: dict[str, set[str]] = {}
    # IfcRelDefinesByProperties links elements to property sets.
    for rel in model.by_type("IfcRelDefinesByProperties"):
        pset = rel.RelatingPropertyDefinition
        if not pset or not pset.is_a("IfcPropertySet") and not pset.is_a("IfcElementQuantity"):
            continue
        pset_name = pset.Name or "<unnamed>"
        for obj in rel.RelatedObjects or []:
            inventory.setdefault(pset_name, set()).add(obj.is_a())
    return {name: sorted(classes) for name, classes in sorted(inventory.items())}


def get_model_info(model: ifcopenshell.file) -> dict:
    """Schema, project name, element counts by class."""
    project_name = None
    projects = model.by_type("IfcProject")
    if projects:
        project_name = projects[0].Name

    counts: dict[str, int] = {}
    # by_type("IfcRoot") returns every rooted entity; bucket by exact class.
    for entity in model.by_type("IfcRoot"):
        counts[entity.is_a()] = counts.get(entity.is_a(), 0) + 1

    return {
        "schema": model.schema,
        "project_name": project_name,
        "element_counts": dict(sorted(counts.items())),
        "total_elements": sum(counts.values()),
    }


# --- helpers ---------------------------------------------------------------


def _summarize(entity) -> dict:
    return {
        "guid": getattr(entity, "GlobalId", None),
        "ifc_class": entity.is_a(),
        "name": getattr(entity, "Name", None),
        "description": getattr(entity, "Description", None),
    }


def _attributes_dict(entity) -> dict:
    """The direct attributes of the entity as a JSON-friendly dict.

    We only include scalar attributes; references to other entities are
    represented as {"ref": "<ifc_class>", "guid": "..."} when they have a
    GlobalId, otherwise omitted. Geometry-bearing attributes are skipped.
    """
    out: dict[str, Any] = {}
    info = entity.get_info(recursive=False, include_identifier=False)
    for key, value in info.items():
        if key in ("type", "id"):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
        elif hasattr(value, "is_a"):
            ref = {"ref": value.is_a()}
            if hasattr(value, "GlobalId") and value.GlobalId:
                ref["guid"] = value.GlobalId
            out[key] = ref
        # Tuples (lists of references) and binary blobs (geometry) are skipped.
    return out


def _classifications(entity) -> list[dict]:
    """Classifications attached via IfcRelAssociatesClassification."""
    out: list[dict] = []
    for rel in getattr(entity, "HasAssociations", None) or []:
        if not rel.is_a("IfcRelAssociatesClassification"):
            continue
        ref = rel.RelatingClassification
        if ref is None:
            continue
        # Reference may be IfcClassificationReference or IfcClassification.
        item = {
            "system": _classification_system_name(ref),
            "code": getattr(ref, "Identification", None) or getattr(ref, "ItemReference", None),
            "name": getattr(ref, "Name", None),
        }
        out.append(item)
    return out


def _classification_system_name(ref) -> str | None:
    """Walk up to the IfcClassification to find the system name."""
    current = ref
    visited = set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        if current.is_a("IfcClassification"):
            return getattr(current, "Name", None)
        # IfcClassificationReference points to its classification via
        # ReferencedSource (IFC4) or ReferencedSource (IFC2x3, same).
        current = getattr(current, "ReferencedSource", None)
    return None


def _materials(entity) -> list[dict]:
    """Materials via IfcRelAssociatesMaterial. Includes layered sets."""
    out: list[dict] = []
    for rel in getattr(entity, "HasAssociations", None) or []:
        if not rel.is_a("IfcRelAssociatesMaterial"):
            continue
        mat = rel.RelatingMaterial
        if mat is None:
            continue
        out.extend(_flatten_material(mat))
    return out


def _flatten_material(mat) -> Iterable[dict]:
    if mat.is_a("IfcMaterial"):
        yield {"name": mat.Name, "kind": "material"}
    elif mat.is_a("IfcMaterialList"):
        for m in mat.Materials or []:
            yield {"name": m.Name, "kind": "material"}
    elif mat.is_a("IfcMaterialLayerSetUsage"):
        layer_set = mat.ForLayerSet
        if layer_set is not None:
            for layer in layer_set.MaterialLayers or []:
                yield {
                    "name": layer.Material.Name if layer.Material else None,
                    "kind": "layer",
                    "thickness": getattr(layer, "LayerThickness", None),
                }
    elif mat.is_a("IfcMaterialLayerSet"):
        for layer in mat.MaterialLayers or []:
            yield {
                "name": layer.Material.Name if layer.Material else None,
                "kind": "layer",
                "thickness": getattr(layer, "LayerThickness", None),
            }
    elif mat.is_a("IfcMaterialConstituentSet"):
        for c in mat.MaterialConstituents or []:
            yield {
                "name": c.Material.Name if c.Material else None,
                "kind": "constituent",
                "category": getattr(c, "Category", None),
            }
    else:
        yield {"name": getattr(mat, "Name", None), "kind": mat.is_a()}
