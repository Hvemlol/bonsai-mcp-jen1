"""Writer tests. These exercise the actual ifcopenshell.api calls — direct
mutation is forbidden, so we verify writes by reading back via the reader."""

from __future__ import annotations

import ifcopenshell.util.element
import pytest

from ifc_metadata_core import reader, writer
from ifc_metadata_core.exceptions import (
    ElementNotFoundError,
    InvalidValueTypeError,
    SchemaValidationError,
)


def test_set_attribute_updates_name(model, guids):
    result = writer.set_attribute(model, guids["wall1"], "Name", "Renamed")
    assert result["old_value"] == "W1"
    assert result["new_value"] == "Renamed"
    info = reader.get_element(model, guids["wall1"])
    assert info["attributes"]["Name"] == "Renamed"


def test_set_attribute_rejects_unsupported_attribute(model, guids):
    with pytest.raises(SchemaValidationError):
        writer.set_attribute(model, guids["wall1"], "GlobalId", "new")


def test_set_attribute_rejects_non_string(model, guids):
    with pytest.raises(InvalidValueTypeError):
        writer.set_attribute(model, guids["wall1"], "Name", 42)


def test_set_attribute_rejects_unknown_guid(model):
    with pytest.raises(ElementNotFoundError):
        writer.set_attribute(model, "00000000000000000000XX", "Name", "x")


def test_set_property_creates_pset_when_missing(model, guids):
    result = writer.set_property(
        model, guids["wall3"], "Pset_WallCommon", "FireRating", "EI30", "IfcLabel"
    )
    assert result["created_pset"] is True
    assert result["old_value"] is None
    assert result["new_value"] == "EI30"
    psets = ifcopenshell.util.element.get_psets(model.by_guid(guids["wall3"]))
    assert psets["Pset_WallCommon"]["FireRating"] == "EI30"


def test_set_property_updates_existing_value(model, guids):
    result = writer.set_property(
        model, guids["wall1"], "Pset_WallCommon", "FireRating", "EI90", "IfcLabel"
    )
    assert result["old_value"] == "EI60"
    assert result["new_value"] == "EI90"
    assert result["created_pset"] is False


def test_set_property_rejects_wrong_value_type(model, guids):
    with pytest.raises(InvalidValueTypeError):
        writer.set_property(
            model, guids["wall1"], "Pset_WallCommon", "FireRating", 1234, "IfcLabel"
        )


def test_set_property_coerces_int_to_real(model, guids):
    result = writer.set_property(
        model, guids["wall1"], "Pset_WallCommon", "Thickness", 200, "IfcReal"
    )
    assert result["new_value"] == 200.0


def test_set_property_rejects_bool_for_real(model, guids):
    """bool is a subclass of int in Python; we must NOT silently let True
    become 1.0, since that's almost always a bug in the caller's prompt."""
    with pytest.raises(InvalidValueTypeError):
        writer.set_property(
            model, guids["wall1"], "Pset_WallCommon", "Thickness", True, "IfcReal"
        )


def test_set_classification_attaches_reference(model, guids):
    writer.set_classification(model, guids["wall3"], "Uniclass", "Pr_30",
                              description="Walls")
    info = reader.get_element(model, guids["wall3"])
    classifications = info["classifications"]
    assert any(c["system"] == "Uniclass" and c["code"] == "Pr_30" for c in classifications)


def test_set_classification_replaces_existing_in_same_system(model, guids):
    # wall2 already has TestSystem TS-001. Replacing should not duplicate.
    writer.set_classification(model, guids["wall2"], "TestSystem", "TS-NEW",
                              description="Updated")
    info = reader.get_element(model, guids["wall2"])
    test_system_refs = [c for c in info["classifications"] if c["system"] == "TestSystem"]
    assert len(test_system_refs) == 1
    assert test_system_refs[0]["code"] == "TS-NEW"


def test_save_and_reload_round_trip(tmp_path, model, guids):
    """The whole point of the project: writes must persist across save/load."""
    writer.set_property(
        model, guids["wall3"], "Pset_WallCommon", "FireRating", "EI30", "IfcLabel"
    )
    out = tmp_path / "out.ifc"
    writer.save_model(model, str(out))

    import ifcopenshell
    reloaded = ifcopenshell.open(str(out))
    info = reader.get_element(reloaded, guids["wall3"])
    assert info["property_sets"]["Pset_WallCommon"]["FireRating"] == "EI30"


def test_writer_does_not_use_direct_mutation():
    """Defensive grep: the writer must not contain a `entity.Attr = value`
    style assignment. The brief calls this out as a foot-gun.

    This is a structural check, not a runtime one — it catches drift if a
    future change tries to bypass ifcopenshell.api."""
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[1] / "ifc_metadata_core" / "writer.py"
    text = src.read_text()
    # Allow comments mentioning the pattern. Reject actual statements like
    # `entity.Name =` or `wall.Tag =`.
    forbidden = [
        "entity.Name =",
        "entity.Description =",
        "entity.Tag =",
        "entity.ObjectType =",
    ]
    for pattern in forbidden:
        assert pattern not in text, (
            f"writer.py contains direct mutation pattern {pattern!r}; "
            "use ifcopenshell.api instead"
        )
