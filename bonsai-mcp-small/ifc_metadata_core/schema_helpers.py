"""Resolve IFC value types per schema version.

IFC2x3, IFC4, and IFC4x3 differ in which value types exist and which
attributes accept what. This module:

- Coerces a Python value to the IFC value type (returning a tuple
  (ifc_type, coerced_value) ready to hand to ifcopenshell.api).
- Rejects type mismatches with a clear error before they reach the model.
"""

from __future__ import annotations

from typing import Any

from ifc_metadata_core.exceptions import InvalidValueTypeError, SchemaValidationError


# Value types we support for property writes. These exist in all three schemas
# we target (IFC2x3, IFC4, IFC4x3); schema-specific ones (e.g. IfcVolumeMeasure)
# are out of scope for v1.
SUPPORTED_VALUE_TYPES = frozenset(
    {
        "IfcText",
        "IfcLabel",
        "IfcIdentifier",
        "IfcReal",
        "IfcInteger",
        "IfcBoolean",
        "IfcLogical",
    }
)

SUPPORTED_SCHEMAS = frozenset({"IFC2X3", "IFC4", "IFC4X3", "IFC4X3_ADD2"})


def normalize_schema(schema: str) -> str:
    """Bonsai/ifcopenshell return schemas in different cases; normalize."""
    if not schema:
        raise SchemaValidationError("Model has no schema identifier")
    s = schema.upper().replace("-", "_")
    if s not in SUPPORTED_SCHEMAS:
        raise SchemaValidationError(
            f"Unsupported schema {schema!r}; supported: {sorted(SUPPORTED_SCHEMAS)}"
        )
    return s


def coerce_value(value_type: str, value: Any) -> Any:
    """Coerce a Python value to a form valid for the given IFC value type.

    Returns the coerced Python value. The caller passes (value_type, value)
    to ifcopenshell.api which wraps it in the correct entity instance.

    Raises InvalidValueTypeError on mismatch. We never silently truncate or
    coerce in surprising ways (e.g. "true" -> True is allowed; "yes" is not).
    """
    if value_type not in SUPPORTED_VALUE_TYPES:
        raise InvalidValueTypeError(
            value_type,
            value,
            reason=f"unsupported; expected one of {sorted(SUPPORTED_VALUE_TYPES)}",
        )

    if value is None:
        # Allowed: caller wants to clear the property. Writer decides whether
        # the underlying attribute is optional.
        return None

    if value_type in ("IfcText", "IfcLabel", "IfcIdentifier"):
        if not isinstance(value, str):
            raise InvalidValueTypeError(value_type, value, reason="expected string")
        # IfcIdentifier is bounded at 255 chars in the schema. IfcLabel too.
        # IfcText is unbounded. Enforce the bounds; better here than a cryptic
        # ifcopenshell error later.
        if value_type == "IfcIdentifier" and len(value) > 255:
            raise InvalidValueTypeError(
                value_type, value, reason="IfcIdentifier is limited to 255 characters"
            )
        if value_type == "IfcLabel" and len(value) > 255:
            raise InvalidValueTypeError(
                value_type, value, reason="IfcLabel is limited to 255 characters"
            )
        return value

    if value_type == "IfcReal":
        if isinstance(value, bool):
            # bool is a subclass of int in Python; reject explicitly to avoid
            # True silently becoming 1.0.
            raise InvalidValueTypeError(value_type, value, reason="expected number, got bool")
        if not isinstance(value, (int, float)):
            raise InvalidValueTypeError(value_type, value, reason="expected number")
        return float(value)

    if value_type == "IfcInteger":
        if isinstance(value, bool):
            raise InvalidValueTypeError(value_type, value, reason="expected integer, got bool")
        if not isinstance(value, int):
            raise InvalidValueTypeError(value_type, value, reason="expected integer")
        return value

    if value_type == "IfcBoolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        raise InvalidValueTypeError(
            value_type, value, reason="expected bool or 'true'/'false' string"
        )

    if value_type == "IfcLogical":
        # IfcLogical is True / False / UNKNOWN.
        if isinstance(value, bool):
            return value
        if value is None:
            return None
        if isinstance(value, str):
            v = value.upper()
            if v == "TRUE":
                return True
            if v == "FALSE":
                return False
            if v == "UNKNOWN":
                return None
        raise InvalidValueTypeError(
            value_type, value, reason="expected bool, None, or 'TRUE'/'FALSE'/'UNKNOWN'"
        )

    # Unreachable thanks to the SUPPORTED_VALUE_TYPES guard, but keep mypy happy.
    raise InvalidValueTypeError(value_type, value, reason="unhandled value type")


# Root attributes editable on IfcRoot subclasses (or, where noted, IfcObject).
# We expose only the safe ones for v1. ObjectType lives on IfcObject; Tag on
# IfcElement. The writer checks the entity type before allowing each.
ROOT_ATTRIBUTE_OWNERS = {
    "Name": "IfcRoot",
    "Description": "IfcRoot",
    "ObjectType": "IfcObject",
    "Tag": "IfcElement",
}


def attribute_is_allowed_on(entity, attribute_name: str) -> bool:
    """Check whether `attribute_name` is one we allow editing on `entity`."""
    if attribute_name not in ROOT_ATTRIBUTE_OWNERS:
        return False
    required_type = ROOT_ATTRIBUTE_OWNERS[attribute_name]
    return entity.is_a(required_type)
