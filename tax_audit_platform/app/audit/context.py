"""What a rule may use (M3 §6.3) and what it returns (§6.4).

Rules receive read-only DTOs and a read-only DB session; they return ``FindingDraft`` objects and
never write. The framework persists everything.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums, values
from app.audit.resolver import ParamResolver, UndeclaredParam

NARRATION_MAX = 200


# ---------------------------------------------------------------------------------- drafts
@dataclass(frozen=True)
class EvidenceRef:
    evidence_type: str
    ref_id: Any = None  # UUID in the pinned snapshot / table (may be None for natural-key-only evidence)
    natural_key: str | None = None
    role: str = "primary"
    amount: Decimal | None = None
    display: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.evidence_type not in enums.EVIDENCE_TYPES:
            raise ValueError(f"unknown evidence_type '{self.evidence_type}'")
        if self.role not in enums.EVIDENCE_ROLES:
            raise ValueError(f"unknown evidence role '{self.role}'")
        if self.amount is not None and not isinstance(self.amount, Decimal):
            raise TypeError("evidence amount must be Decimal")


@dataclass(frozen=True)
class PopulationInfo:
    description: str
    count: int
    amount: Decimal | None = None
    filters: dict[str, Any] = field(default_factory=dict)


@dataclass
class FindingDraft:
    """What a rule returns. ``detail`` must be deterministic (fixed template + values, no timestamps)."""

    title: str
    detail: str
    natural_keys: list[str]  # snapshot-independent identifiers -> fingerprint (M3 §7.2)
    severity: str | None = None  # None -> the rule's default_severity
    amount: Decimal | None = None
    population: PopulationInfo | None = None
    evidence: list[EvidenceRef] = field(default_factory=list)
    category: str | None = None
    extra: dict[str, Any] | None = None
    rule_id: str | None = None  # filled by the framework

    def validate(self) -> None:
        if self.severity is not None and self.severity not in enums.SEVERITIES:
            raise ValueError(f"bad severity '{self.severity}'")
        if self.amount is not None and not isinstance(self.amount, Decimal):
            raise TypeError("finding amount must be Decimal")
        if not self.natural_keys:
            raise ValueError("a finding needs at least one natural key (fingerprint input)")
        if not self.title or not self.detail:
            raise ValueError("a finding needs a title and a detail")


# ---------------------------------------------------------------------------------- facts
@dataclass(frozen=True)
class EngagementFacts:
    engagement_id: Any
    firm_id: Any
    client_id: Any
    constitution: str | None
    fy_start: date
    fy_end: date
    fy_label: str | None
    assessment_year: str
    rule_pack: str
    profile: dict[str, Any]
    members: list[dict[str, Any]]


class FrozenInputs:
    """Frozen copy of the engagement inputs (typed access, optionally limited to declared keys)."""

    def __init__(self, frozen: dict[str, Any], allowed: set[str] | None = None):
        self._values: dict[str, dict[str, Any]] = frozen.get("values", {})
        self._providers: dict[str, Any] = frozen.get("providers", {})
        self._allowed = allowed
        self.served: set[str] = set()

    def restricted(self, allowed) -> "FrozenInputs":
        return FrozenInputs({"values": self._values, "providers": self._providers}, set(allowed))

    def provider(self, name: str, default: Any = None) -> Any:
        """The frozen copy of a digest provider (engagement-level data that is not an input, e.g. accepted audit adjustments)."""
        return self._providers.get(name, default)

    def get(self, key: str, default: Any = None) -> Any:
        if self._allowed is not None and key not in self._allowed:
            raise UndeclaredParam(f"input '{key}' was not declared by this rule")
        item = self._values.get(key)
        if item is None:
            return default
        self.served.add(key)
        if item["type"] == "file":
            return item.get("file_id")
        return values.typed(item["type"], item["value"])

    def has(self, key: str) -> bool:
        return key in self._values


# ---------------------------------------------------------------------------------- helpers
def voucher_natural_key(tally_guid: str | None, voucher_type: str | None, number: str | None, on: date | None) -> str:
    """Snapshot-independent voucher identifier: GUID, else type|number|date (M3 §7.2)."""
    if tally_guid:
        return f"voucher:{tally_guid}"
    return f"voucher:{voucher_type or ''}|{number or ''}|{on.isoformat() if on else ''}"


class PopulationHelper:
    """The default audit population (master C2): in period, not cancelled, not optional."""

    def __init__(self, snapshot_id: Any):
        self.snapshot_id = snapshot_id

    def voucher_filter_sql(self, alias: str = "v") -> str:
        """SQL fragment; bind ``:snapshot_id`` (see ``params``). Rules state if they deviate."""
        return (
            f"{alias}.snapshot_id = :snapshot_id AND {alias}.in_period = true "
            f"AND {alias}.is_cancelled = false AND {alias}.is_optional = false"
        )

    @property
    def params(self) -> dict[str, Any]:
        return {"snapshot_id": self.snapshot_id}

    @property
    def description(self) -> str:
        return "vouchers in period, excluding cancelled and optional"

    # kept as the plan's name: returns the fragment (alias ``v``)
    def standard_vouchers(self, alias: str = "v") -> str:
        return self.voucher_filter_sql(alias)


class EvidenceBuilder:
    """Creates evidence refs with the display fields the UI needs without another call."""

    @staticmethod
    def make(evidence_type: str, ref_id: Any = None, *, natural_key: str | None = None, role: str = "primary",
             amount: Decimal | None = None, **display: Any) -> EvidenceRef:
        clean: dict[str, Any] = {}
        for k, v in display.items():
            if isinstance(v, Decimal):
                v = format(v, "f")
            elif isinstance(v, date):
                v = v.isoformat()
            elif k == "narration" and isinstance(v, str):
                v = v[:NARRATION_MAX]
            elif hasattr(v, "hex") and not isinstance(v, str):  # UUID
                v = str(v)
            clean[k] = v
        return EvidenceRef(evidence_type, ref_id, natural_key, role, amount, clean)

    def voucher(self, *, id: Any, tally_guid: str | None, voucher_type: str | None, number: str | None,
                on: date | None, party: str | None = None, debit: Decimal | None = None,
                credit: Decimal | None = None, narration: str | None = None, role: str = "primary",
                amount: Decimal | None = None) -> EvidenceRef:
        return self.make(
            "voucher", id, natural_key=voucher_natural_key(tally_guid, voucher_type, number, on), role=role,
            amount=amount, date=on, voucher_type=voucher_type, number=number, party=party, debit=debit,
            credit=credit, narration=narration,
        )

    def ledger(self, *, id: Any, name_key: str, name: str, role: str = "primary",
               amount: Decimal | None = None, **display: Any) -> EvidenceRef:
        return self.make("ledger", id, natural_key=f"ledger:{name_key}", role=role, amount=amount,
                         name=name, **display)


# ---------------------------------------------------------------------------------- contexts
@dataclass
class RuleContext:
    engagement: EngagementFacts
    snapshot_id: Any
    mapping_version_id: Any
    params: ParamResolver
    inputs: FrozenInputs
    db: AsyncSession  # READ ONLY session (SET TRANSACTION READ ONLY)
    population: PopulationHelper
    evidence: EvidenceBuilder
    log: logging.Logger
    check_cancelled: Callable[[], Awaitable[None]]
    audit_run_id: Any = None  # lets a rule read its stage's output tables (keyed on audit_run_id)
    mapping: Any = None  # app.mapping.view.MappingView of the pinned mapping version (None if the run has none)


@dataclass
class StageContext:
    """Handed to custom stage runners. Default runners never see it."""

    audit_run_id: Any
    stage_key: str
    engagement: EngagementFacts
    snapshot_id: Any
    mapping_version_id: Any
    params: ParamResolver
    inputs: FrozenInputs
    db: AsyncSession  # read-only
    write_db: AsyncSession  # the stage's own result writes (module output tables)
    population: PopulationHelper
    evidence: EvidenceBuilder
    log: logging.Logger
    check_cancelled: Callable[[], Awaitable[None]]
    mapping: Any = None  # app.mapping.view.MappingView of the pinned mapping version (None if the run has none)
    produced: list[tuple[str, FindingDraft, dict[str, Any]]] = field(default_factory=list)  # (rule_id, draft, params served)
    rules_executed: list[dict[str, Any]] = field(default_factory=list)

    @property
    def drafts(self) -> list[FindingDraft]:
        return [d for _rule, d, _served in self.produced]

    def add_findings(self, rule_id: str, drafts: list[FindingDraft], served: dict[str, Any] | None = None) -> None:
        for d in drafts:
            d.rule_id = rule_id
            d.validate()
            self.produced.append((rule_id, d, dict(served or {})))
