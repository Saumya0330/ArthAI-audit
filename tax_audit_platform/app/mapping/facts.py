"""Database readers that feed the pure engine (M5 section 6.1 and 6.2). Read-only."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.normalizers import normalize_name_key
from app.m4 import prior_year, queries
from app.mapping.engine import CarryRecord, LedgerFacts, MemberFacts, RuleSpec, TagSpec
from app.models.canonical import Ledger
from app.models.mapping import FsHead, FsTaxonomy, MappingEntry, MappingRule, MappingRuleset, MappingVersion, TaxTag
from app.models.onboarding import EngagementMember
from app.models.tenancy import Engagement
from app.services import input_service

ZERO = Decimal("0")


# ----------------------------------------------------------------------------------- reference data
@dataclass
class Reference:
    """The taxonomy, tag vocabulary and rules a mapping version is pinned to."""

    taxonomy: FsTaxonomy
    ruleset: MappingRuleset
    heads: dict[str, FsHead]
    tags: dict[str, TaxTag]
    rules: list[RuleSpec]

    @property
    def tag_specs(self) -> dict[str, TagSpec]:
        return {c: TagSpec(c, t.exclusive_group) for c, t in self.tags.items()}

    def top_heads(self) -> list[FsHead]:
        return sorted((h for h in self.heads.values() if h.parent_code is None), key=lambda h: (h.sort, h.code))


async def latest_ruleset(db: AsyncSession) -> MappingRuleset | None:
    return (await db.execute(select(MappingRuleset).order_by(MappingRuleset.loaded_at.desc(), MappingRuleset.version.desc()).limit(1))).scalar_one_or_none()


async def load_reference(db: AsyncSession, taxonomy_id: uuid.UUID, rule_pack_id: uuid.UUID, ruleset_id: uuid.UUID) -> Reference:
    taxonomy = await db.get(FsTaxonomy, taxonomy_id)
    ruleset = await db.get(MappingRuleset, ruleset_id)
    heads = {h.code: h for h in (await db.execute(select(FsHead).where(FsHead.taxonomy_id == taxonomy_id))).scalars()}
    tags = {t.code: t for t in (await db.execute(select(TaxTag).where(TaxTag.rule_pack_id == rule_pack_id))).scalars()}
    rules = [RuleSpec(r.rule_id, r.priority, r.match, r.set_head, r.set_subhead, tuple(r.add_tags or ()), r.party_rule, r.unmapped,
                      r.confidence, r.needs_review)
             for r in (await db.execute(select(MappingRule).where(MappingRule.ruleset_id == ruleset_id))).scalars()]
    return Reference(taxonomy, ruleset, heads, tags, rules)


async def reference_of(db: AsyncSession, version: MappingVersion) -> Reference:
    return await load_reference(db, version.taxonomy_id, version.rule_pack_id, version.ruleset_id)


# ----------------------------------------------------------------------------------- ledgers
@dataclass
class ScopeLedger:
    facts: LedgerFacts
    tb: queries.TbRow
    ledger_id: uuid.UUID
    group_id: uuid.UUID

    @property
    def closing_net(self) -> Decimal:
        return self.tb.closing_net


def in_scope(tb: queries.TbRow) -> bool:
    """M5 section 6.1: non-zero opening, any movement in the audit population, or non-zero closing."""
    return tb.opening_net != 0 or tb.voucher_count > 0 or tb.period_debit != 0 or tb.period_credit != 0 or tb.closing_net != 0


async def snapshot_ledgers(db: AsyncSession, snapshot_id: uuid.UUID, *, only_in_scope: bool = True) -> list[ScopeLedger]:
    groups = await queries.group_infos(db, snapshot_id)
    rows = await queries.ledger_tb(db, snapshot_id)
    masters = {l.id: l for l in (await db.execute(select(Ledger).where(Ledger.snapshot_id == snapshot_id))).scalars()}

    def chain(gid: uuid.UUID | None) -> tuple[str, ...]:
        out: list[str] = []
        while gid is not None and gid in groups and len(out) < 50:
            out.append(groups[gid].key)
            gid = groups[gid].parent_id
        return tuple(out)

    result = []
    for tb in rows:
        if only_in_scope and not in_scope(tb):
            continue
        m = masters[tb.ledger_id]
        g = groups.get(tb.group_id)
        result.append(ScopeLedger(
            LedgerFacts(tb.key, tb.name, chain(tb.group_id), g.path if g else tb.group_name, tb.nature, m.pan, m.gstin, dict(m.attrs or {})),
            tb, tb.ledger_id, tb.group_id))
    return sorted(result, key=lambda s: s.facts.key)


# ----------------------------------------------------------------------------------- members
async def members_of(db: AsyncSession, engagement_id: uuid.UUID) -> list[MemberFacts]:
    rows = (await db.execute(select(EngagementMember).where(EngagementMember.engagement_id == engagement_id).order_by(EngagementMember.id))).scalars()
    return [MemberFacts(m.id, m.name, m.pan, normalize_name_key(m.capital_ledger_name) if m.capital_ledger_name else None) for m in rows]


# ----------------------------------------------------------------------------------- carry-forward
async def latest_approved(db: AsyncSession, engagement_id: uuid.UUID) -> MappingVersion | None:
    return (await db.execute(
        select(MappingVersion).where(MappingVersion.engagement_id == engagement_id, MappingVersion.status == "approved")
        .order_by(MappingVersion.version_no.desc()).limit(1))).scalar_one_or_none()


async def carry_forward(db: AsyncSession, engagement: Engagement, ledgers: list[LedgerFacts], reference: Reference) -> dict[str, CarryRecord]:
    """Last year's approved mapping for these ledgers: by name key, then via ``prior_year.ledger_links``."""
    found = await prior_year.find_prior_engagement(db, engagement)
    if found is None:
        return {}
    prior = await latest_approved(db, found[0].id)
    if prior is None:
        return {}
    entries = {e.ledger_key: e for e in (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == prior.id))).scalars()}

    listing = await input_service.list_inputs(db, engagement.firm_id, engagement.id)
    raw = next((i["value"] for i in listing["items"] if i["key"] == "prior_year.ledger_links"), None)
    py_for_cy = {normalize_name_key(r["cy_ledger_name"]): normalize_name_key(r["py_ledger_name"]) for r in prior_year.link_rows(raw)}

    py_groups = await queries.group_infos(db, prior.snapshot_id)
    py_path = {l.name_key: py_groups[l.group_id].path for l in (await db.execute(select(Ledger).where(Ledger.snapshot_id == prior.snapshot_id))).scalars()
               if l.group_id in py_groups}

    out: dict[str, CarryRecord] = {}
    for lg in ledgers:
        py_key = lg.key if lg.key in entries else py_for_cy.get(lg.key)
        e = entries.get(py_key) if py_key else None
        if e is None or e.head_code is None or e.head_code not in reference.heads:
            continue
        out[lg.key] = CarryRecord(e.head_code, e.subhead_code if e.subhead_code in reference.heads else None,
                                  tuple(t for t in (e.tags or []) if t in reference.tags), e.party, e.classification_basis, py_path.get(py_key))
    return out


def party_dict(entry: Any) -> dict[str, Any] | None:
    return dict(entry.party) if entry.party else None
