"""Write operations. Always go through ifcopenshell.api so that ownership
history, change tracking, and relationship integrity stay correct.

Direct entity mutation (`wall.Name = "..."`) is forbidden in this module.
Bonsai relies on the api for change tracking; bypassing it produces files
that look fine but trip Bonsai and other tools later.

The functions here apply changes immediately. The proposal layer in
`proposals.py` is what defers application until the user confirms.
"""

from __future__ import annotations

from typing import Any

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.util.element

from ifc_metadata_core.exceptions import (
    ElementNotFoundError,
    InvalidValueTypeError,
    SchemaValidationError,
)
from ifc_metadata_core.reader import get_element_by_guid
from ifc_metadata_core.schema_helpers import (
    attribute_is_allowed_on,
    coerce_value,
    normalize_schema,
)


def _api_run(model: ifcopenshell.file, action: str, **kwargs):
    """Single chokepoint for ifcopenshell.api calls.

    Keeps every write going through the api and gives us one place to add
    logging or instrumentation later.
    """
    return ifcopenshell.api.run(action, model, **kwargs)


def set_attribute(
    model: ifcopenshell.file,
    guid: str,
    attribute_name: str,
    value: Any,
) -> dict:
    """Set a root attribute (Name, Description, ObjectType, Tag).

    Returns a record describing what changed (old -> new) so the caller can
    show a diff to the user.
    """
    entity = get_element_by_guid(model, guid)
    if not attribute_is_allowed_on(entity, attribute_name):
        raise SchemaValidationError(
            f"Attribute {attribute_name!r} is not editable on {entity.is_a()}"
        )

    if value is not None and not isinstance(value, str):
        raise InvalidValueTypeError("IfcLabel", value, reason="root attributes are strings")

    old_value = getattr(entity, attribute_name, None)
    _api_run(
        model,
        "attribute.edit_attributes",
        product=entity,
        attributes={attribute_name: value},
    )
    return {
        "guid": guid,
        "attribute": attribute_name,
        "old_value": old_value,
        "new_value": value,
    }


def set_property(
    model: ifcopenshell.file,
    guid: str,
    pset_name: str,
    prop_name: str,
    value: Any,
    value_type: str,
) -> dict:
    """Set a single property in a Pset, creating the Pset if needed.

    The property is created if it doesn't exist on this element. Coercion is
    handled by `coerce_value`; we never silently widen or narrow types.
    """
    normalize_schema(model.schema)  # validates schema is supported
    entity = get_element_by_guid(model, guid)

    coerced = coerce_value(value_type, value)

    # Find or create the Pset on this element.
    pset = _find_pset_on_element(entity, pset_name)
    created_pset = False
    if pset is None:
        pset = _api_run(
            model,
            "pset.add_pset",
            product=entity,
            name=pset_name,
        )
        created_pset = True

    old_value = _read_property(pset, prop_name)

    # ifcopenshell.api expects the value in a typed dict: {"PropName": value}.
    # The value type is conveyed via the api's edit_pset call, which under the
    # hood wraps in IfcPropertySingleValue with the correct nominal type.
    _api_run(
        model,
        "pset.edit_pset",
        pset=pset,
        properties={prop_name: coerced},
    )

    return {
        "guid": guid,
        "pset": pset_name,
        "property": prop_name,
        "value_type": value_type,
        "old_value": old_value,
        "new_value": coerced,
        "created_pset": created_pset,
    }


def set_classification(
    model: ifcopenshell.file,
    guid: str,
    system: str,
    code: str,
    description: str | None = None,
) -> dict:
    """Attach a classification reference to the element.

    If a classification with the same system already exists on the element,
    it's replaced rather than duplicated.
    """
    entity = get_element_by_guid(model, guid)

    existing_classification = _find_or_create_classification_system(model, system)

    # Remove any existing reference on this entity for the same system, so we
    # don't end up with duplicate references after repeated edits.
    _remove_classification_for_system(model, entity, system)

    reference = _api_run(
        model,
        "classification.add_reference",
        products=[entity],
        classification=existing_classification,
        identification=code,
        name=description or "",
    )

    return {
        "guid": guid,
        "system": system,
        "code": code,
        "description": description,
        "reference_id": getattr(reference, "id", lambda: None)() if hasattr(reference, "id") else None,
    }


# --- helpers ---------------------------------------------------------------


def _find_pset_on_element(entity, pset_name: str):
    """Return the IfcPropertySet entity attached to `entity` by name, or None."""
    for rel in getattr(entity, "IsDefinedBy", None) or []:
        if not rel.is_a("IfcRelDefinesByProperties"):
            continue
        defn = rel.RelatingPropertyDefinition
        if defn is not None and defn.is_a("IfcPropertySet") and defn.Name == pset_name:
            return defn
    return None


def _read_property(pset, prop_name: str):
    """Read the current value of a property in a Pset, or None if absent."""
    for prop in getattr(pset, "HasProperties", None) or []:
        if prop.Name != prop_name:
            continue
        if prop.is_a("IfcPropertySingleValue") and prop.NominalValue is not None:
            return prop.NominalValue.wrappedValue
        return None
    return None


def _find_or_create_classification_system(model, system: str):
    """Look up IfcClassification by Name, creating it if needed."""
    for c in model.by_type("IfcClassification"):
        if c.Name == system:
            return c
    return _api_run(model, "classification.add_classification", classification=system)


def _remove_classification_for_system(model, entity, system: str) -> None:
    """Remove any existing IfcRelAssociatesClassification on `entity` whose
    classification reference traces back to `system`."""
    for rel in list(getattr(entity, "HasAssociations", None) or []):
        if not rel.is_a("IfcRelAssociatesClassification"):
            continue
        ref = rel.RelatingClassification
        if ref is None:
            continue
        if _classification_root_name(ref) != system:
            continue
        _api_run(model, "classification.remove_reference", products=[entity], reference=ref)


def _classification_root_name(ref) -> str | None:
    current = ref
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if current.is_a("IfcClassification"):
            return getattr(current, "Name", None)
        current = getattr(current, "ReferencedSource", None)
    return None


def assign_material(
    model: ifcopenshell.file,
    guid: str,
    material_name: str,
) -> dict:
    """Assign a single IfcMaterial to one element.

    The material is created if no IfcMaterial with that name exists. Any
    pre-existing material association on the element (single material,
    layer set, profile set, ...) is removed first so we don't accumulate
    stacked associations.
    """
    if not isinstance(material_name, str) or not material_name.strip():
        raise InvalidValueTypeError(
            "IfcLabel", material_name, reason="material_name must be a non-empty string"
        )
    entity = get_element_by_guid(model, guid)

    had_prior = _unassign_existing_material(model, entity)
    material = _find_or_create_material(model, material_name)
    _api_run(
        model,
        "material.assign_material",
        products=[entity],
        type="IfcMaterial",
        material=material,
    )
    return {
        "guid": guid,
        "material_name": material_name,
        "kind": "IfcMaterial",
        "replaced_prior": had_prior,
    }


def assign_material_layer_set(
    model: ifcopenshell.file,
    guids: list[str],
    layers: list[dict],
    layer_set_name: str | None = None,
) -> dict:
    """Build one IfcMaterialLayerSet from `layers` and assign it (via
    IfcMaterialLayerSetUsage) to every element in `guids`.

    `layers` is a list of {"material": str, "thickness": number,
    "name": optional str}. Materials are looked up or created by name.
    Layer order in the list is preserved as layer order in the set.

    A single layer set is shared across all `guids`, which matches how a
    wall *type* would carry the layer definition in a properly typed
    model. v1 doesn't model types, so we share by reference instead.
    """
    if not layers:
        raise SchemaValidationError("At least one layer is required")

    # Validate everything before mutating the model. All-or-nothing semantics:
    # if any layer or guid is invalid, no entities are created.
    validated = _validate_layers(layers)
    entities = [get_element_by_guid(model, g) for g in guids]

    # Strip any pre-existing material associations from every target so we
    # don't end up with duplicate IfcRelAssociatesMaterial relationships.
    replaced = [bool(_unassign_existing_material(model, e)) for e in entities]

    layer_set = _api_run(
        model,
        "material.add_material_set",
        name=layer_set_name or "MCPLayerSet",
        set_type="IfcMaterialLayerSet",
    )

    layer_records = []
    for layer_input in validated:
        material = _find_or_create_material(model, layer_input["material"])
        layer = _api_run(
            model,
            "material.add_layer",
            layer_set=layer_set,
            material=material,
        )
        attributes = {"LayerThickness": layer_input["thickness"]}
        if layer_input.get("name") is not None:
            attributes["Name"] = layer_input["name"]
        _api_run(model, "material.edit_layer", layer=layer, attributes=attributes)
        layer_records.append({
            "material": layer_input["material"],
            "thickness": layer_input["thickness"],
            "name": layer_input.get("name"),
        })

    _api_run(
        model,
        "material.assign_material",
        products=entities,
        type="IfcMaterialLayerSetUsage",
        material=layer_set,
    )

    return {
        "guids": list(guids),
        "layer_set_name": layer_set_name or "MCPLayerSet",
        "layers": layer_records,
        "replaced_prior": replaced,
    }


# --- material helpers ------------------------------------------------------


def _find_or_create_material(model, name: str):
    """IfcMaterial lookup by name, creating if absent."""
    for material in model.by_type("IfcMaterial"):
        if material.Name == name:
            return material
    return _api_run(model, "material.add_material", name=name)


def _unassign_existing_material(model, entity) -> bool:
    """Remove any IfcRelAssociatesMaterial on `entity`. Returns True if any
    were removed.

    `material.unassign_material` handles all kinds of prior association
    (single material, layer set usage, profile set, list)."""
    has_any = any(
        rel.is_a("IfcRelAssociatesMaterial")
        for rel in getattr(entity, "HasAssociations", None) or []
    )
    if has_any:
        _api_run(model, "material.unassign_material", products=[entity])
    return has_any


def _validate_layers(layers: list[dict]) -> list[dict]:
    """Validate a layer list. Returns a list of canonicalized layer dicts."""
    if not isinstance(layers, list):
        raise InvalidValueTypeError("list", layers, reason="layers must be a list")

    out: list[dict] = []
    for i, layer in enumerate(layers):
        if not isinstance(layer, dict):
            raise InvalidValueTypeError(
                "dict", layer, reason=f"layer {i} must be a dict"
            )
        material = layer.get("material")
        thickness = layer.get("thickness")
        name = layer.get("name")
        if not isinstance(material, str) or not material.strip():
            raise InvalidValueTypeError(
                "IfcLabel", material,
                reason=f"layer {i}: 'material' must be a non-empty string",
            )
        if isinstance(thickness, bool) or not isinstance(thickness, (int, float)):
            raise InvalidValueTypeError(
                "IfcPositiveLengthMeasure", thickness,
                reason=f"layer {i}: 'thickness' must be a number",
            )
        if thickness <= 0:
            raise InvalidValueTypeError(
                "IfcPositiveLengthMeasure", thickness,
                reason=f"layer {i}: 'thickness' must be > 0 "
                       "(in the model's length unit, typically metres)",
            )
        if name is not None and not isinstance(name, str):
            raise InvalidValueTypeError(
                "IfcLabel", name,
                reason=f"layer {i}: 'name' must be a string or null",
            )
        out.append({"material": material, "thickness": float(thickness), "name": name})
    return out


def save_model(model: ifcopenshell.file, path: str) -> dict:
    """Explicit save. Never auto-saved elsewhere."""
    if not path:
        raise ValueError("save_model requires a path")
    model.write(path)
    return {"path": path, "schema": model.schema}
