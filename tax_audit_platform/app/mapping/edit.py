"""Applying an auditor's changes to one mapping entry (M5 sections 6.4, 6.6). Pure: works on ``EntryState``.

One function serves single edits (PATCH), bulk edits, CSV import, suggestion appliers and the impact
preview, so every path validates the same way and writes the same change log. Problems are returned as
``[{code, field, message}]`` (never raised) so bulk and CSV callers can collect them per entry or row.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from app.mapping.party import PartyAttributes
from app.models.mapping import CLASSIFICATION_BASES

MANUAL_CONFIDENCE = Decimal("1.0000")
VALUE_FIELDS = ("head_code", "subhead_code", "tags", "party", "classification_basis", "current_portion_amount")


class EntryChanges(BaseModel):
    """What the client may change. Only fields actually sent are applied (``model_fields_set``)."""

    model_config = ConfigDict(extra="forbid")

    head_code: str | None = None
    subhead_code: str | None = None
    add_tags: list[str] = []
    remove_tags: list[str] = []
    set_tags: list[str] | None = None  # full replacement (CSV import)
    party: dict[str, Any] | None = None  # merged into the existing party attributes
    classification_basis: str | None = None
    current_portion_amount: str | None = None
    reviewed: bool | None = None
    override_note: str | None = None
    note: str | None = None


@dataclass
class EntryState:
    head_code: str | None
    subhead_code: str | None
    tags: list[str]
    party: dict[str, Any] | None
    classification_basis: str | None
    current_portion_amount: Decimal | None
    reviewed: bool
    override_note: str | None
    note: str | None
    provenance: str
    confidence: Decimal
    needs_review: bool
    rule_id: str | None = None


@dataclass
class Change:
    field: str
    old: Any
    new: Any


@dataclass
class EditResult:
    changes: list[Change] = field(default_factory=list)
    problems: list[dict[str, str]] = field(default_factory=list)


def _problem(code: str, field_: str, message: str) -> dict[str, str]:
    return {"code": code, "field": field_, "message": message}


def apply_changes(state: EntryState, changes: EntryChanges, reference: Any, source: str, closing_magnitude: Decimal | None) -> EditResult:
    """Validate ``changes`` against the pinned reference data and apply them to ``state`` (unchanged on any problem)."""
    sent = changes.model_fields_set
    work = copy.deepcopy(state)
    out = EditResult()
    heads, tags = reference.heads, reference.tags

    # ---- head / sub-head
    if "head_code" in sent or "subhead_code" in sent:
        head = changes.head_code if "head_code" in sent else work.head_code
        sub = changes.subhead_code if "subhead_code" in sent else work.subhead_code
        if "head_code" in sent and "subhead_code" not in sent:
            sub = None  # a new head drops the old sub-head unless one is sent with it
        if head is not None:
            h = heads.get(head)
            if h is None or h.parent_code is not None:
                out.problems.append(_problem("MAP_UNKNOWN_CODE", "head_code", f"'{head}' is not a head of the pinned taxonomy."))
            elif not h.mappable:
                out.problems.append(_problem("MAP_UNKNOWN_CODE", "head_code", f"'{head}' cannot be mapped to (it is computed by the statements)."))
        if sub is not None:
            s = heads.get(sub)
            if head is None or s is None or s.parent_code != head:
                out.problems.append(_problem("MAP_UNKNOWN_CODE", "subhead_code", f"'{sub}' is not a sub-head of '{head}'."))
        work.head_code, work.subhead_code = head, sub

    # ---- tags
    if changes.set_tags is not None or changes.add_tags or changes.remove_tags:
        new = list(changes.set_tags) if changes.set_tags is not None else list(work.tags)
        new = [t for t in new if t not in set(changes.remove_tags)]
        for t in changes.add_tags:
            if t not in new:
                new.append(t)
        groups: dict[str, str] = {}
        for t in new:
            spec = tags.get(t)
            if spec is None:
                out.problems.append(_problem("MAP_UNKNOWN_CODE", "tags", f"'{t}' is not in the tag vocabulary of the pinned rule pack."))
            elif spec.exclusive_group:
                if spec.exclusive_group in groups:
                    out.problems.append(_problem("MAP_EXCLUSIVE_TAGS", "tags", f"'{groups[spec.exclusive_group]}' and '{t}' are mutually exclusive ({spec.exclusive_group})."))
                groups[spec.exclusive_group] = t
        work.tags = new

    # ---- party (partial update, validated as a whole)
    if "party" in sent:
        merged = {**(work.party or {}), **(changes.party or {})} if changes.party is not None else None
        if merged is None:
            work.party = None
        else:
            try:
                work.party = PartyAttributes.model_validate(merged).model_dump(mode="json")
            except ValidationError as exc:
                for err in exc.errors():
                    loc = ".".join(str(x) for x in err["loc"])
                    out.problems.append(_problem("FIELD_INVALID", f"party.{loc}", err["msg"].removeprefix("Value error, ")))

    # ---- classification basis and current portion
    if "classification_basis" in sent:
        if changes.classification_basis is not None and changes.classification_basis not in CLASSIFICATION_BASES:
            out.problems.append(_problem("FIELD_INVALID", "classification_basis", f"must be one of {list(CLASSIFICATION_BASES)}."))
        work.classification_basis = changes.classification_basis
        if work.classification_basis != "split" and "current_portion_amount" not in sent:
            work.current_portion_amount = None
    if "current_portion_amount" in sent:
        raw = changes.current_portion_amount
        if raw in (None, ""):
            work.current_portion_amount = None
        else:
            try:
                value = Decimal(str(raw).strip())
                if not value.is_finite() or value < 0:
                    raise InvalidOperation
                if value != value.quantize(Decimal("0.01")):
                    raise InvalidOperation
            except InvalidOperation:
                out.problems.append(_problem("FIELD_INVALID", "current_portion_amount", "must be a non-negative amount with at most two decimals."))
            else:
                if closing_magnitude is not None and value > closing_magnitude:
                    out.problems.append(_problem("MAP_PORTION_INVALID", "current_portion_amount",
                                                 f"cannot exceed the ledger's closing balance ({closing_magnitude})."))
                work.current_portion_amount = value
    if work.current_portion_amount is not None and work.classification_basis != "split":
        out.problems.append(_problem("FIELD_INVALID", "current_portion_amount", "is only used when classification_basis is 'split'."))

    if "override_note" in sent:
        work.override_note = (changes.override_note or "").strip() or None
    if "note" in sent:
        work.note = (changes.note or "").strip() or None

    value_touched = any(getattr(work, f) != getattr(state, f) for f in VALUE_FIELDS)  # only a real change makes an entry 'manual'
    if value_touched and not out.problems:
        work.provenance = "csv" if source == "csv" else "suggestion" if source == "suggestion" else "manual"
        work.confidence, work.reviewed, work.needs_review, work.rule_id = MANUAL_CONFIDENCE, True, False, None
    if "reviewed" in sent and changes.reviewed is not None:
        work.reviewed = changes.reviewed  # needs_review stays as the engine set it; 'unreviewed' = needs_review and not reviewed

    if out.problems:
        return out
    for name in (*VALUE_FIELDS, "reviewed", "override_note", "note"):
        before, after = getattr(state, name), getattr(work, name)
        if before != after:
            out.changes.append(Change(name, _plain(before), _plain(after)))
    for name in ("head_code", "subhead_code", "tags", "party", "classification_basis", "current_portion_amount", "reviewed", "override_note",
                 "note", "provenance", "confidence", "needs_review", "rule_id"):
        setattr(state, name, getattr(work, name))
    return out


def _plain(value: Any) -> Any:
    return str(value) if isinstance(value, Decimal) else value
