"""Mapping validation (M5 section 6.5). Blockers refuse approval; warnings are recorded on the version
and shown again as findings by stage ``m5.mapping_review``. Each item lists the affected entries."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.mapping import facts
from app.models.mapping import MappingEntry, MappingVersion
from app.models.onboarding import EngagementMember
from app.models.tenancy import Client, Engagement

ZERO = Decimal("0")
# Heads whose maturity must be stated for M8's current / non-current split (M5 section 6.6)
BASIS_HEADS = {"BS.NCL.BORROWINGS", "BS.CL.BORROWINGS", "BS.NCA.LOANS_ADVANCES", "BS.CA.LOANS_ADVANCES", "BS.NCA.INVESTMENTS", "BS.CA.INVESTMENTS"}
BASIS_SUBHEADS = {"BS.CA.CASH_BANK.FD"}
PARTNER_ROLES = {"partner", "designated_partner"}
BS_NATURES = {"asset", "liability"}
PL_NATURES = {"income", "expense"}


@dataclass
class Item:
    code: str
    message: str
    entry_ids: list[uuid.UUID] = field(default_factory=list)
    ledger_keys: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "entry_ids": [str(i) for i in self.entry_ids], "ledger_keys": self.ledger_keys}


@dataclass
class Validation:
    blockers: list[Item] = field(default_factory=list)
    warnings: list[Item] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"blockers": [b.as_dict() for b in self.blockers], "warnings": [w.as_dict() for w in self.warnings]}


def _tag_class(head_nature: str) -> str:
    return "liability" if head_nature == "equity" else head_nature  # equity sits on the liability side for tag purposes


def _add(items: list[Item], code: str, message: str, entries: list[MappingEntry]) -> None:
    if entries:
        items.append(Item(code, message, [e.id for e in entries], [e.ledger_key for e in entries]))


async def validate_version(db: AsyncSession, version: MappingVersion) -> Validation:
    reference = await facts.reference_of(db, version)
    entries = list((await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version.id).order_by(MappingEntry.ledger_key))).scalars())
    by_key = {e.ledger_key: e for e in entries}
    scope = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id)}
    out = Validation()

    # ---- blockers
    unmapped_entries = [e for k, e in by_key.items() if k in scope and e.head_code is None]
    missing_keys = sorted(k for k in scope if k not in by_key)
    if unmapped_entries or missing_keys:
        out.blockers.append(Item("MAP_UNMAPPED_IN_SCOPE",
                                 f"{len(unmapped_entries) + len(missing_keys)} ledger(s) in scope have no head; map them or run auto-map for new ledgers.",
                                 [e.id for e in unmapped_entries], [e.ledger_key for e in unmapped_entries] + missing_keys))

    nature_conflicts, exclusive, tag_nature, unknown, portion = [], [], [], [], []
    for e in entries:
        head = reference.heads.get(e.head_code) if e.head_code else None
        sub = reference.heads.get(e.subhead_code) if e.subhead_code else None
        bad_codes = (e.head_code and (head is None or head.parent_code is not None)) or (e.subhead_code and (sub is None or sub.parent_code != e.head_code))
        bad_codes = bad_codes or any(t not in reference.tags for t in (e.tags or []))
        if bad_codes:
            unknown.append(e)
        if head is not None and e.ledger_key in scope and not (e.override_note or "").strip():
            nature = scope[e.ledger_key].facts.nature
            if (nature in BS_NATURES and head.statement != "BS") or (nature in PL_NATURES and head.statement != "PL"):
                nature_conflicts.append(e)
        groups: dict[str, str] = {}
        clash = False
        for t in e.tags or []:
            spec = reference.tags.get(t)
            if spec is None:
                continue
            if spec.exclusive_group:
                clash = clash or spec.exclusive_group in groups
                groups[spec.exclusive_group] = t
            if head is not None and spec.applies_to not in ("any", _tag_class(head.nature)):
                if e not in tag_nature:
                    tag_nature.append(e)
        if clash:
            exclusive.append(e)
        if e.current_portion_amount is not None and e.ledger_key in scope and e.current_portion_amount > abs(scope[e.ledger_key].closing_net):
            portion.append(e)
    _add(out.blockers, "MAP_NATURE_CONFLICT", "The head's statement does not fit the ledger's Tally group (balance sheet group mapped to a P&L head or the reverse). Add an override note if this is intended.", nature_conflicts)
    _add(out.blockers, "MAP_EXCLUSIVE_TAGS", "Two tags of one exclusive group (for example two TDS sections) are set.", exclusive)
    _add(out.blockers, "MAP_TAG_NATURE", "A tag does not apply to the nature of the chosen head.", tag_nature)
    _add(out.blockers, "MAP_UNKNOWN_CODE", "A head, sub-head or tag is not in the taxonomy / tag vocabulary this version is pinned to.", unknown)
    _add(out.blockers, "MAP_PORTION_INVALID", "The current portion is larger than the ledger's closing balance.", portion)

    engagement = await db.get(Engagement, version.engagement_id)
    client = await db.get(Client, engagement.client_id)
    if client.constitution in ("partnership_firm", "llp"):
        linked = {e.member_id for e in entries if e.member_id}
        members = (await db.execute(select(EngagementMember).where(EngagementMember.engagement_id == version.engagement_id))).scalars()
        lacking = [m for m in members if m.role in PARTNER_ROLES and m.id not in linked]
        if lacking:
            out.blockers.append(Item("MAP_MEMBER_LEDGER_MISSING",
                                     "These partners have no capital ledger linked in the mapping: " + ", ".join(sorted(m.name for m in lacking)) + ".", [], []))

    # ---- warnings
    in_scope_entries = [e for e in entries if e.ledger_key in scope]
    _add(out.warnings, "MAP_UNREVIEWED_NEEDS_REVIEW", "Entries flagged for review that nobody has confirmed yet.",
         [e for e in in_scope_entries if e.needs_review and not e.reviewed])
    _add(out.warnings, "MAP_MSME_UNKNOWN",
         "Parties with a credit balance whose MSME status is unknown (43B(h) cannot be assessed).",
         [e for e in in_scope_entries if e.party and e.party.get("msme_status") == "unknown" and scope[e.ledger_key].closing_net < 0])
    _add(out.warnings, "MAP_BASIS_MISSING", "Borrowings, loans, investments or fixed deposits without a classification basis (current / non-current).",
         [e for e in in_scope_entries if (e.head_code in BASIS_HEADS or e.subhead_code in BASIS_SUBHEADS) and not e.classification_basis])
    _add(out.warnings, "MAP_SUSPENSE_MAPPED", "Ledgers mapped to suspense.", [e for e in in_scope_entries if e.head_code == "SYS.SUSPENSE"])
    _add(out.warnings, "MAP_TDS_REVIEW", "Ledgers still tagged tds:review (the TDS section is undecided).", [e for e in in_scope_entries if "tds:review" in (e.tags or [])])
    return out
