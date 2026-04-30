"""Material assignment and layer-set tests.

These cover the v1.1 additions: single-material assignment and layered
material sets shared across elements (e.g. typical wall layups).
"""

from __future__ import annotations

import ifcopenshell.util.element
import pytest

from ifc_metadata_core import reader, writer
from ifc_metadata_core.exceptions import (
    InvalidValueTypeError,
    SchemaValidationError,
)
from ifc_metadata_core.proposals import (
    ProposalStore,
    build_assign_material_proposal,
    build_set_material_layers_proposal,
)


# --- single-material assignment ------------------------------------------


def test_assign_material_creates_material_if_missing(model, guids):
    result = writer.assign_material(model, guids["wall3"], "Concrete")
    assert result["material_name"] == "Concrete"
    assert result["replaced_prior"] is False

    info = ifcopenshell.util.element.get_material(model.by_guid(guids["wall3"]))
    assert info is not None
    assert info.is_a("IfcMaterial")
    assert info.Name == "Concrete"

    # Subsequent assignment reuses the same IfcMaterial entity rather than
    # creating a duplicate.
    writer.assign_material(model, guids["wall1"], "Concrete")
    materials = [m for m in model.by_type("IfcMaterial") if m.Name == "Concrete"]
    assert len(materials) == 1


def test_assign_material_replaces_prior_association(model, guids):
    writer.assign_material(model, guids["wall3"], "Concrete")
    result = writer.assign_material(model, guids["wall3"], "Steel")
    assert result["replaced_prior"] is True

    associations = [
        rel for rel in model.by_guid(guids["wall3"]).HasAssociations or []
        if rel.is_a("IfcRelAssociatesMaterial")
    ]
    # Exactly one association — no stacking from repeated assignment.
    assert len(associations) == 1
    info = ifcopenshell.util.element.get_material(model.by_guid(guids["wall3"]))
    assert info.Name == "Steel"


def test_assign_material_rejects_empty_name(model, guids):
    with pytest.raises(InvalidValueTypeError):
        writer.assign_material(model, guids["wall1"], "")


# --- layered material sets ------------------------------------------------


_LAYERS = [
    {"material": "Concrete", "thickness": 0.2, "name": "Bearing"},
    {"material": "Insulation", "thickness": 0.1, "name": "Insulation"},
    {"material": "Plaster", "thickness": 0.02},  # name omitted
]


def test_assign_layer_set_writes_all_layers(model, guids):
    result = writer.assign_material_layer_set(
        model, [guids["wall1"], guids["wall2"]], _LAYERS, layer_set_name="WT-200"
    )
    assert len(result["layers"]) == 3

    for guid in (guids["wall1"], guids["wall2"]):
        material = ifcopenshell.util.element.get_material(model.by_guid(guid))
        # The api wraps the layer set in a usage when assigning to instances.
        assert material is not None
        layer_set = material.ForLayerSet if material.is_a("IfcMaterialLayerSetUsage") else material
        assert layer_set.is_a("IfcMaterialLayerSet")
        names = [l.Material.Name for l in layer_set.MaterialLayers]
        thicknesses = [l.LayerThickness for l in layer_set.MaterialLayers]
        assert names == ["Concrete", "Insulation", "Plaster"]
        assert thicknesses == [0.2, 0.1, 0.02]


def test_assign_layer_set_shares_one_set_across_elements(model, guids):
    """The wall-type concept: many wall instances, one shared layer set."""
    writer.assign_material_layer_set(
        model, [guids["wall1"], guids["wall2"], guids["wall3"]], _LAYERS,
    )
    # Each instance gets its own Usage (it carries direction/offset), but the
    # underlying IfcMaterialLayerSet should be the same entity for all three.
    layer_sets = set()
    for guid in (guids["wall1"], guids["wall2"], guids["wall3"]):
        material = ifcopenshell.util.element.get_material(model.by_guid(guid))
        layer_set = material.ForLayerSet if material.is_a("IfcMaterialLayerSetUsage") else material
        layer_sets.add(layer_set.id())
    assert len(layer_sets) == 1


def test_assign_layer_set_round_trip_through_save(tmp_path, model, guids):
    """The whole point: layered metadata must persist across save/reload."""
    writer.assign_material_layer_set(
        model, [guids["wall1"]], _LAYERS, layer_set_name="WT-200"
    )
    out = tmp_path / "out.ifc"
    writer.save_model(model, str(out))

    import ifcopenshell
    reloaded = ifcopenshell.open(str(out))
    info = reader.get_element(reloaded, guids["wall1"])
    layer_names = [m["name"] for m in info["materials"] if m["kind"] == "layer"]
    assert layer_names == ["Concrete", "Insulation", "Plaster"]


def test_layers_must_be_non_empty(model, guids):
    with pytest.raises(SchemaValidationError):
        writer.assign_material_layer_set(model, [guids["wall1"]], [])


def test_layer_thickness_must_be_positive(model, guids):
    bad = [{"material": "Concrete", "thickness": 0}]
    with pytest.raises(InvalidValueTypeError):
        writer.assign_material_layer_set(model, [guids["wall1"]], bad)
    bad = [{"material": "Concrete", "thickness": -0.1}]
    with pytest.raises(InvalidValueTypeError):
        writer.assign_material_layer_set(model, [guids["wall1"]], bad)


def test_layer_thickness_rejects_bool(model, guids):
    """Same gotcha as IfcReal: bool is a subclass of int, must not silently
    coerce True to 1.0 metres."""
    bad = [{"material": "Concrete", "thickness": True}]
    with pytest.raises(InvalidValueTypeError):
        writer.assign_material_layer_set(model, [guids["wall1"]], bad)


def test_layer_material_name_must_be_non_empty(model, guids):
    bad = [{"material": "", "thickness": 0.1}]
    with pytest.raises(InvalidValueTypeError):
        writer.assign_material_layer_set(model, [guids["wall1"]], bad)


# --- proposal layer -------------------------------------------------------


def test_assign_material_proposal_does_not_mutate_until_commit(model, guids):
    store = ProposalStore()
    store.bind_model(model)
    guids_list, summary, apply = build_assign_material_proposal(
        model, [guids["wall3"]], "Concrete"
    )
    proposal = store.add(
        tool_name="propose_assign_material",
        inputs={}, affected_guids=guids_list, summary=summary, apply=apply,
    )

    # No material on wall3 yet.
    assert ifcopenshell.util.element.get_material(model.by_guid(guids["wall3"])) is None

    store.commit(proposal.proposal_id, model)
    assert ifcopenshell.util.element.get_material(model.by_guid(guids["wall3"])).Name == "Concrete"


def test_layer_set_proposal_summary_describes_layup(model, guids):
    _, summary, _ = build_set_material_layers_proposal(
        model, [guids["wall1"]], _LAYERS, layer_set_name="WT-200"
    )
    assert "Concrete" in summary
    assert "Insulation" in summary
    assert "3-layer" in summary


def test_layer_set_proposal_validates_at_propose_time(model, guids):
    """Validation errors must surface when the proposal is built, not at
    commit. Otherwise the user discovers a bad layer spec after they've
    already confirmed the change."""
    bad = [{"material": "Concrete", "thickness": -1}]
    with pytest.raises(InvalidValueTypeError):
        build_set_material_layers_proposal(model, [guids["wall1"]], bad)


def test_layer_set_proposal_validates_guids_at_propose_time(model):
    with pytest.raises(Exception):
        build_set_material_layers_proposal(
            model, ["00000000000000000000XX"], _LAYERS
        )


def test_assign_material_proposal_summary_counts_replacements(model, guids):
    # Pre-assign one wall so the summary's "currently have" count is non-zero.
    writer.assign_material(model, guids["wall1"], "Old")
    _, summary, _ = build_assign_material_proposal(
        model, [guids["wall1"], guids["wall2"], guids["wall3"]], "Concrete"
    )
    assert "3 elements" in summary
    assert "1 currently have" in summary
