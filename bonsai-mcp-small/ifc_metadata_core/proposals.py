"""Proposal/commit pattern.

A `propose_*` tool produces a Proposal: a validated description of writes
that *would* run if committed, plus a preview summary. No model state changes
until `commit()` is called.

Storage is in-memory for v1. The `audit_log` retains the outcome of every
proposal (committed, discarded, or expired) so we can show recent activity.
A persistent audit log is a future extension.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

import ifcopenshell

from ifc_metadata_core.exceptions import (
    ProposalExpiredError,
    ProposalNotFoundError,
)


# Proposals expire after this many seconds. The brief specifies one hour.
PROPOSAL_TTL_SECONDS = 3600


@dataclass
class Proposal:
    """A pending change. Never run until `commit()` is invoked."""

    proposal_id: str
    tool_name: str
    inputs: dict
    affected_guids: list[str]
    summary: str
    # Closure that performs the actual writes when committed. It receives the
    # current ifcopenshell.file (which may differ from the one at propose time
    # if the caller swaps models — see `bind_model_id`).
    apply: Callable[[ifcopenshell.file], list[dict]]
    created_at: float = field(default_factory=time.time)
    # Tied to the model identity at propose time. Proposals do not survive a
    # model reload; on reload, the dispatcher invalidates everything bound to
    # the old id.
    model_id: int = 0
    status: str = "pending"  # pending | committed | discarded | expired
    result: list[dict] | None = None

    def is_expired(self, now: float | None = None) -> bool:
        now = now if now is not None else time.time()
        return (now - self.created_at) > PROPOSAL_TTL_SECONDS

    def to_summary_dict(self) -> dict:
        return {
            "proposal_id": self.proposal_id,
            "tool_name": self.tool_name,
            "summary": self.summary,
            "affected_guids": self.affected_guids,
            "affected_count": len(self.affected_guids),
            "status": self.status,
            "created_at": self.created_at,
        }


class ProposalStore:
    """In-memory proposal registry with audit log."""

    def __init__(self) -> None:
        self._proposals: dict[str, Proposal] = {}
        self._audit: list[dict] = []
        self._bound_model_id: int | None = None

    # --- model lifecycle -------------------------------------------------

    def bind_model(self, model: ifcopenshell.file) -> None:
        """Call when a (new) model is loaded. Invalidates pending proposals
        bound to the previous model."""
        new_id = id(model)
        if self._bound_model_id is not None and new_id != self._bound_model_id:
            self._invalidate_all("model_reloaded")
        self._bound_model_id = new_id

    def _invalidate_all(self, reason: str) -> None:
        for p in list(self._proposals.values()):
            if p.status == "pending":
                p.status = "expired"
                self._audit.append({
                    "proposal_id": p.proposal_id,
                    "tool_name": p.tool_name,
                    "outcome": "expired",
                    "reason": reason,
                    "at": time.time(),
                })
        self._proposals.clear()

    # --- core operations -------------------------------------------------

    def add(
        self,
        tool_name: str,
        inputs: dict,
        affected_guids: list[str],
        summary: str,
        apply: Callable[[ifcopenshell.file], list[dict]],
    ) -> Proposal:
        proposal_id = uuid.uuid4().hex[:12]
        proposal = Proposal(
            proposal_id=proposal_id,
            tool_name=tool_name,
            inputs=inputs,
            affected_guids=list(affected_guids),
            summary=summary,
            apply=apply,
            model_id=self._bound_model_id or 0,
        )
        self._proposals[proposal_id] = proposal
        return proposal

    def get(self, proposal_id: str) -> Proposal:
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ProposalNotFoundError(proposal_id)
        if proposal.status != "pending":
            raise ProposalNotFoundError(proposal_id)
        if proposal.is_expired():
            self.discard(proposal_id, reason="expired")
            raise ProposalExpiredError(proposal_id)
        return proposal

    def commit(self, proposal_id: str, model: ifcopenshell.file) -> dict:
        proposal = self.get(proposal_id)
        if id(model) != proposal.model_id:
            # Bound model changed under us; refuse rather than write to the
            # wrong file.
            self.discard(proposal_id, reason="model_reloaded_before_commit")
            raise ProposalExpiredError(proposal_id)
        try:
            result = proposal.apply(model)
        except Exception as exc:
            # Even on partial failure, treat the proposal as discarded so the
            # user can re-propose. The brief mandates all-or-nothing semantics;
            # individual writers must roll back any partial work themselves.
            proposal.status = "discarded"
            self._audit.append({
                "proposal_id": proposal_id,
                "tool_name": proposal.tool_name,
                "outcome": "failed",
                "error": str(exc),
                "at": time.time(),
            })
            self._proposals.pop(proposal_id, None)
            raise
        proposal.status = "committed"
        proposal.result = result
        self._audit.append({
            "proposal_id": proposal_id,
            "tool_name": proposal.tool_name,
            "outcome": "committed",
            "affected_count": len(proposal.affected_guids),
            "at": time.time(),
        })
        self._proposals.pop(proposal_id, None)
        return {
            "proposal_id": proposal_id,
            "tool_name": proposal.tool_name,
            "result": result,
            "summary": proposal.summary,
        }

    def discard(self, proposal_id: str, reason: str = "user_discarded") -> dict:
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ProposalNotFoundError(proposal_id)
        proposal.status = "discarded"
        self._audit.append({
            "proposal_id": proposal_id,
            "tool_name": proposal.tool_name,
            "outcome": "discarded",
            "reason": reason,
            "at": time.time(),
        })
        self._proposals.pop(proposal_id, None)
        return {"proposal_id": proposal_id, "outcome": "discarded", "reason": reason}

    # --- listing ---------------------------------------------------------

    def list_pending(self) -> list[dict]:
        out: list[dict] = []
        now = time.time()
        for proposal in list(self._proposals.values()):
            if proposal.is_expired(now):
                self.discard(proposal.proposal_id, reason="expired")
                continue
            out.append(proposal.to_summary_dict())
        return out

    def audit_log(self) -> list[dict]:
        return list(self._audit)


# --- builders for the propose_* tools --------------------------------------
#
# These take the current model and return (affected_guids, summary, apply).
# The dispatcher wraps them in a Proposal via `ProposalStore.add`.


def build_set_attribute_proposal(
    model: ifcopenshell.file,
    guids: list[str],
    attribute_name: str,
    value: Any,
) -> tuple[list[str], str, Callable[[ifcopenshell.file], list[dict]]]:
    """Validate inputs and prepare a set_attribute apply closure."""
    from ifc_metadata_core.reader import get_element_by_guid
    from ifc_metadata_core.schema_helpers import attribute_is_allowed_on
    from ifc_metadata_core.exceptions import SchemaValidationError
    from ifc_metadata_core.writer import set_attribute

    # Validate every GUID exists and accepts this attribute up-front. We
    # never apply partially: if any element is invalid, the whole proposal
    # is rejected before it's stored.
    already_matching = 0
    will_change = 0
    for guid in guids:
        entity = get_element_by_guid(model, guid)
        if not attribute_is_allowed_on(entity, attribute_name):
            raise SchemaValidationError(
                f"{entity.is_a()} ({guid}) does not accept attribute {attribute_name!r}"
            )
        if getattr(entity, attribute_name, None) == value:
            already_matching += 1
        else:
            will_change += 1

    summary = (
        f"{len(guids)} elements will get {attribute_name} set to {value!r}. "
        f"{already_matching} already have this value. {will_change} will change."
    )

    def apply(m: ifcopenshell.file) -> list[dict]:
        return [set_attribute(m, g, attribute_name, value) for g in guids]

    return list(guids), summary, apply


def build_set_property_proposal(
    model: ifcopenshell.file,
    guids: list[str],
    pset_name: str,
    prop_name: str,
    value: Any,
    value_type: str,
) -> tuple[list[str], str, Callable[[ifcopenshell.file], list[dict]]]:
    from ifc_metadata_core.reader import get_element_by_guid
    from ifc_metadata_core.schema_helpers import coerce_value
    from ifc_metadata_core.writer import set_property
    import ifcopenshell.util.element

    coerced = coerce_value(value_type, value)
    already_matching = 0
    currently_unset = 0
    for guid in guids:
        get_element_by_guid(model, guid)  # raises if missing
        psets = ifcopenshell.util.element.get_psets(model.by_guid(guid))
        current = psets.get(pset_name, {}).get(prop_name)
        if current == coerced:
            already_matching += 1
        elif current is None:
            currently_unset += 1

    others = len(guids) - already_matching - currently_unset
    summary = (
        f"{len(guids)} elements will get {pset_name}.{prop_name} set to "
        f"{coerced!r} ({value_type}). {already_matching} already have this value. "
        f"{currently_unset} are currently unset. {others} will be overwritten."
    )

    def apply(m: ifcopenshell.file) -> list[dict]:
        return [
            set_property(m, g, pset_name, prop_name, value, value_type) for g in guids
        ]

    return list(guids), summary, apply


def build_assign_material_proposal(
    model: ifcopenshell.file,
    guids: list[str],
    material_name: str,
) -> tuple[list[str], str, Callable[[ifcopenshell.file], list[dict]]]:
    """Validate and prepare assignment of a single IfcMaterial to many elements."""
    from ifc_metadata_core.reader import get_element_by_guid
    from ifc_metadata_core.writer import assign_material
    from ifc_metadata_core.exceptions import InvalidValueTypeError

    if not isinstance(material_name, str) or not material_name.strip():
        raise InvalidValueTypeError(
            "IfcLabel", material_name, reason="material_name must be a non-empty string"
        )

    has_existing = 0
    for guid in guids:
        entity = get_element_by_guid(model, guid)
        if any(
            rel.is_a("IfcRelAssociatesMaterial")
            for rel in getattr(entity, "HasAssociations", None) or []
        ):
            has_existing += 1

    summary = (
        f"{len(guids)} elements will be assigned material {material_name!r}. "
        f"{has_existing} currently have a material association that will be replaced."
    )

    def apply(m: ifcopenshell.file) -> list[dict]:
        return [assign_material(m, g, material_name) for g in guids]

    return list(guids), summary, apply


def build_set_material_layers_proposal(
    model: ifcopenshell.file,
    guids: list[str],
    layers: list[dict],
    layer_set_name: str | None = None,
) -> tuple[list[str], str, Callable[[ifcopenshell.file], list[dict]]]:
    """Validate and prepare a layered material set assigned to all `guids`.

    The proposal applies as a single writer call so the layer set is shared
    across the elements (one IfcMaterialLayerSet, many IfcMaterialLayerSetUsage)."""
    from ifc_metadata_core.reader import get_element_by_guid
    from ifc_metadata_core.writer import _validate_layers, assign_material_layer_set

    # Surface validation errors at propose time, not at commit time.
    validated = _validate_layers(layers)
    for guid in guids:
        get_element_by_guid(model, guid)  # raises if missing

    layer_summary = ", ".join(
        f"{layer['material']} ({layer['thickness']})"
        for layer in validated
    )
    total = sum(layer["thickness"] for layer in validated)
    summary = (
        f"{len(guids)} elements will be assigned a {len(validated)}-layer set "
        f"(total {total:g}): {layer_summary}. "
        f"Existing material associations will be replaced."
    )

    def apply(m: ifcopenshell.file) -> list[dict]:
        # Single multi-element writer call so all `guids` share one layer set.
        return [assign_material_layer_set(m, guids, layers, layer_set_name)]

    return list(guids), summary, apply


def build_set_classification_proposal(
    model: ifcopenshell.file,
    guids: list[str],
    system: str,
    code: str,
    description: str | None = None,
) -> tuple[list[str], str, Callable[[ifcopenshell.file], list[dict]]]:
    from ifc_metadata_core.reader import get_element_by_guid
    from ifc_metadata_core.writer import set_classification

    for guid in guids:
        get_element_by_guid(model, guid)  # raises if missing

    summary = (
        f"{len(guids)} elements will be classified under {system} as "
        f"{code!r}"
        + (f" ({description})" if description else "")
        + ". Existing references in the same system will be replaced."
    )

    def apply(m: ifcopenshell.file) -> list[dict]:
        return [set_classification(m, g, system, code, description) for g in guids]

    return list(guids), summary, apply
