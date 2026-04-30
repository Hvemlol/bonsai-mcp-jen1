"""Test fixtures.

We build the sample IFC file programmatically rather than checking in a
binary, so tests stay readable and the fixture never drifts away from what
it's meant to demonstrate. The file has:
  - one IfcProject
  - three walls (W1, W2, W3); W1 has Pset_WallCommon.FireRating = "EI60"
  - one column (C1)
  - one classification (system 'TestSystem') with W2 already classified

That's enough to exercise the v1 read/write paths.
"""

from __future__ import annotations

import warnings

import ifcopenshell
import ifcopenshell.api
import pytest

# ifcopenshell.api.run is deprecated in 0.8.5 but still functional. Keep using
# it so the code matches the brief; silence the noise in tests.
warnings.filterwarnings("ignore", category=DeprecationWarning)


def _new_model(schema: str = "IFC4"):
    model = ifcopenshell.api.run("project.create_file", version=schema)
    project = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcProject", name="TestProject"
    )

    wall1 = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcWall", name="W1"
    )
    wall2 = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcWall", name="W2"
    )
    wall3 = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcWall", name="W3"
    )
    column = ifcopenshell.api.run(
        "root.create_entity", model, ifc_class="IfcColumn", name="C1"
    )

    pset = ifcopenshell.api.run(
        "pset.add_pset", model, product=wall1, name="Pset_WallCommon"
    )
    ifcopenshell.api.run(
        "pset.edit_pset", model, pset=pset, properties={"FireRating": "EI60"}
    )

    classification = ifcopenshell.api.run(
        "classification.add_classification", model, classification="TestSystem"
    )
    ifcopenshell.api.run(
        "classification.add_reference",
        model,
        products=[wall2],
        classification=classification,
        identification="TS-001",
        name="Original",
    )

    return model, {
        "project": project.GlobalId,
        "wall1": wall1.GlobalId,
        "wall2": wall2.GlobalId,
        "wall3": wall3.GlobalId,
        "column": column.GlobalId,
    }


@pytest.fixture
def model_and_guids():
    """Fresh model per test, so writes don't leak between tests."""
    return _new_model()


@pytest.fixture
def model(model_and_guids):
    return model_and_guids[0]


@pytest.fixture
def guids(model_and_guids):
    return model_and_guids[1]
