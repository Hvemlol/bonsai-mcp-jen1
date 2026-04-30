"""Proposal/commit pattern tests."""

from __future__ import annotations

import time

import pytest

from ifc_metadata_core import reader
from ifc_metadata_core.exceptions import (
    ProposalExpiredError,
    ProposalNotFoundError,
    SchemaValidationError,
)
from ifc_metadata_core.proposals import (
    PROPOSAL_TTL_SECONDS,
    ProposalStore,
    build_set_attribute_proposal,
    build_set_classification_proposal,
    build_set_property_proposal,
)


@pytest.fixture
def store(model):
    s = ProposalStore()
    s.bind_model(model)
    return s


def test_proposal_does_not_mutate_until_commit(store, model, guids):
    guids_list, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "ChangedName"
    )
    proposal = store.add(
        tool_name="propose_set_attribute",
        inputs={"attribute_name": "Name", "value": "ChangedName"},
        affected_guids=guids_list,
        summary=summary,
        apply=apply,
    )

    # Before commit: the model is untouched.
    assert reader.get_element(model, guids["wall1"])["attributes"]["Name"] == "W1"

    store.commit(proposal.proposal_id, model)

    # After commit: the change is applied.
    assert reader.get_element(model, guids["wall1"])["attributes"]["Name"] == "ChangedName"


def test_proposal_summary_describes_change_breakdown(store, model, guids):
    """The summary must distinguish 'already match' from 'will change'."""
    _, summary, _ = build_set_attribute_proposal(
        model, [guids["wall1"], guids["wall2"]], "Name", "W1"
    )
    # wall1 is already named W1; wall2 isn't.
    assert "1 already" in summary
    assert "1 will change" in summary


def test_propose_set_attribute_rejects_bad_attribute_up_front(store, model, guids):
    """All-or-nothing semantics: if any element rejects the attribute, the
    whole proposal is refused at build time, before any storage."""
    with pytest.raises(SchemaValidationError):
        build_set_attribute_proposal(
            model, [guids["wall1"]], "GlobalId", "x"
        )


def test_propose_set_property_summary_counts_categories(store, model, guids):
    _, summary, _ = build_set_property_proposal(
        model,
        [guids["wall1"], guids["wall3"]],
        "Pset_WallCommon",
        "FireRating",
        "EI60",
        "IfcLabel",
    )
    # wall1 already matches, wall3 is currently unset.
    assert "1 already" in summary
    assert "1 are currently unset" in summary


def test_discard_does_not_apply(store, model, guids):
    guids_list, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "Discarded"
    )
    proposal = store.add(
        tool_name="propose_set_attribute",
        inputs={},
        affected_guids=guids_list,
        summary=summary,
        apply=apply,
    )
    store.discard(proposal.proposal_id)

    # Original name stands.
    assert reader.get_element(model, guids["wall1"])["attributes"]["Name"] == "W1"
    # And committing later raises.
    with pytest.raises(ProposalNotFoundError):
        store.commit(proposal.proposal_id, model)


def test_commit_unknown_proposal_raises(store, model):
    with pytest.raises(ProposalNotFoundError):
        store.commit("doesnotexist", model)


def test_proposal_expires_after_ttl(store, model, guids):
    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "Late"
    )
    proposal = store.add(
        tool_name="propose_set_attribute",
        inputs={},
        affected_guids=[guids["wall1"]],
        summary=summary,
        apply=apply,
    )
    # Backdate creation past the TTL.
    proposal.created_at = time.time() - (PROPOSAL_TTL_SECONDS + 1)

    with pytest.raises(ProposalExpiredError):
        store.commit(proposal.proposal_id, model)
    # And the model is still untouched.
    assert reader.get_element(model, guids["wall1"])["attributes"]["Name"] == "W1"


def test_model_reload_invalidates_pending_proposals(store, model, guids):
    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "Stale"
    )
    proposal = store.add(
        tool_name="propose_set_attribute",
        inputs={},
        affected_guids=[guids["wall1"]],
        summary=summary,
        apply=apply,
    )
    # Simulate the user opening a different model.
    import ifcopenshell.api
    other = ifcopenshell.api.run("project.create_file", version="IFC4")
    store.bind_model(other)

    with pytest.raises(ProposalNotFoundError):
        store.commit(proposal.proposal_id, other)


def test_audit_log_records_outcomes(store, model, guids):
    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "Audited"
    )
    p1 = store.add(
        tool_name="propose_set_attribute",
        inputs={}, affected_guids=[guids["wall1"]],
        summary=summary, apply=apply,
    )
    store.commit(p1.proposal_id, model)

    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall2"]], "Name", "Discarded"
    )
    p2 = store.add(
        tool_name="propose_set_attribute",
        inputs={}, affected_guids=[guids["wall2"]],
        summary=summary, apply=apply,
    )
    store.discard(p2.proposal_id)

    log = store.audit_log()
    outcomes = [e["outcome"] for e in log]
    assert "committed" in outcomes
    assert "discarded" in outcomes


def test_list_pending_excludes_committed(store, model, guids):
    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall1"]], "Name", "X"
    )
    p1 = store.add(
        tool_name="propose_set_attribute",
        inputs={}, affected_guids=[guids["wall1"]],
        summary=summary, apply=apply,
    )
    _, summary, apply = build_set_attribute_proposal(
        model, [guids["wall2"]], "Name", "Y"
    )
    p2 = store.add(
        tool_name="propose_set_attribute",
        inputs={}, affected_guids=[guids["wall2"]],
        summary=summary, apply=apply,
    )

    store.commit(p1.proposal_id, model)
    pending = store.list_pending()
    assert [p["proposal_id"] for p in pending] == [p2.proposal_id]


def test_classification_proposal_round_trip(store, model, guids):
    guids_list, summary, apply = build_set_classification_proposal(
        model, [guids["wall3"]], "Uniclass", "Pr_30", description="Walls"
    )
    proposal = store.add(
        tool_name="propose_set_classification",
        inputs={}, affected_guids=guids_list,
        summary=summary, apply=apply,
    )
    store.commit(proposal.proposal_id, model)

    info = reader.get_element(model, guids["wall3"])
    assert any(c["system"] == "Uniclass" and c["code"] == "Pr_30"
               for c in info["classifications"])
