"""Reader tests. No mutation; just shape checks."""

from __future__ import annotations

import pytest

from ifc_metadata_core import reader
from ifc_metadata_core.exceptions import ElementNotFoundError


def test_get_model_info_counts_classes(model):
    info = reader.get_model_info(model)
    assert info["schema"] == "IFC4"
    assert info["project_name"] == "TestProject"
    assert info["element_counts"]["IfcWall"] == 3
    assert info["element_counts"]["IfcColumn"] == 1
    # IfcProject is also rooted, so it's counted.
    assert info["element_counts"]["IfcProject"] == 1


def test_find_elements_by_class(model):
    walls = reader.find_elements(model, "IfcWall")
    names = sorted(w["name"] for w in walls)
    assert names == ["W1", "W2", "W3"]


def test_find_elements_with_name_filter(model):
    [w] = reader.find_elements(model, "IfcWall", filters={"name": "W2"})
    assert w["name"] == "W2"


def test_find_elements_with_name_contains_is_case_insensitive(model):
    walls = reader.find_elements(model, "IfcWall", filters={"name_contains": "w"})
    assert len(walls) == 3


def test_find_elements_with_pset_filter(model, guids):
    walls = reader.find_elements(
        model,
        "IfcWall",
        filters={"pset": {"set": "Pset_WallCommon", "property": "FireRating",
                          "value": "EI60"}},
    )
    assert [w["guid"] for w in walls] == [guids["wall1"]]


def test_find_elements_pset_filter_without_value_matches_present(model, guids):
    walls = reader.find_elements(
        model,
        "IfcWall",
        filters={"pset": {"set": "Pset_WallCommon", "property": "FireRating"}},
    )
    assert [w["guid"] for w in walls] == [guids["wall1"]]


def test_find_elements_unknown_filter_key_rejected(model):
    with pytest.raises(ValueError):
        reader.find_elements(model, "IfcWall", filters={"frobble": 1})


def test_find_elements_unknown_class_rejected(model):
    with pytest.raises(ValueError):
        reader.find_elements(model, "IfcNotARealClass")


def test_get_element_includes_psets_and_classifications(model, guids):
    info = reader.get_element(model, guids["wall1"])
    assert info["ifc_class"] == "IfcWall"
    assert info["property_sets"]["Pset_WallCommon"]["FireRating"] == "EI60"
    assert info["attributes"]["Name"] == "W1"


def test_get_element_returns_classification_for_classified_wall(model, guids):
    info = reader.get_element(model, guids["wall2"])
    classifications = info["classifications"]
    assert len(classifications) == 1
    assert classifications[0]["system"] == "TestSystem"
    assert classifications[0]["code"] == "TS-001"


def test_get_element_unknown_guid_raises(model):
    with pytest.raises(ElementNotFoundError):
        reader.get_element(model, "00000000000000000000XX")


def test_list_property_sets_in_model(model):
    inventory = reader.list_property_sets_in_model(model)
    assert "Pset_WallCommon" in inventory
    assert "IfcWall" in inventory["Pset_WallCommon"]


def test_get_property_sets_for_element_without_psets_returns_empty(model, guids):
    psets = reader.get_property_sets(model, guids["wall3"])
    assert psets == {}
