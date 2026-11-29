"""Stage ``m5.mapping_review`` (M5 section 6.9): findings about the PINNED mapping version.

Depends on ``m4.trial_balance`` and requires an approved mapping. Balances come from M4's public
``ledger_tb`` helper through ``facts.snapshot_ledgers`` (the same numbers as ``m4_tb_line``), keyed by
ledger name key. Findings point at things to look at; they never conclude.
"""
from __future__ import annotations

from decimal import Decimal

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import define_stage, register_rule
from app.m4.common import money, severity_by_materiality
from app.m4.keys import TRIAL_BALANCE
from app.mapping import facts
from app.mapping.view import MappedLedger
from app.services.mapping_validation import BASIS_HEADS, BASIS_SUBHEADS

STAGE = "m5.mapping_review"
ZERO = Decimal("0")
REVIEW = "Requires auditor review."
MAT = ("materiality.performance",)

define_stage(
    key=STAGE, module="M5", title="Mapping review", depends_on=[TRIAL_BALANCE], requires={"mapping_version": True},
    description="Looks at the approved ledger mapping the run is pinned to: entries nobody confirmed, nature overrides, "
                "parties without MSME status or PAN, missing maturity basis, undecided TDS sections and suspense balances.",
)


async def _rows(ctx: RuleContext) -> list[tuple[MappedLedger, facts.ScopeLedger]]:
    scope = {s.facts.key: s for s in await facts.snapshot_ledgers(ctx.db, ctx.snapshot_id)}
    return [(e, scope[e.ledger_key]) for e in sorted(await ctx.mapping.entries(), key=lambda m: m.ledger_key) if e.ledger_key in scope]


def _pop(ctx: RuleContext, count: int, what: str) -> PopulationInfo:
    return PopulationInfo(description=f"{what} in the approved mapping (version {ctx.mapping.mapping_version_id})", count=count)


def _ev(ctx: RuleContext, e: MappedLedger, s: facts.ScopeLedger):
    return ctx.evidence.ledger(id=e.ledger_id, name_key=e.ledger_key, name=s.facts.name, amount=abs(s.closing_net), head=e.head_code)


def _total(rows) -> Decimal:
    return sum((abs(s.closing_net) for _e, s in rows), ZERO)


async def _flags(ctx: RuleContext) -> dict[str, dict]:
    """Per-entry review state of the pinned version (needs_review / reviewed / override_note are not on the view)."""
    from sqlalchemy import select

    from app.models.mapping import MappingEntry

    rows = (await ctx.db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == ctx.mapping.mapping_version_id))).scalars()
    return {e.ledger_key: {"needs_review": e.needs_review, "reviewed": e.reviewed, "override_note": e.override_note, "confidence": e.confidence} for e in rows}


@register_rule(rule_id="M5.MAP.UNREVIEWED_LOW_CONFIDENCE", version="1.0.0", stage=STAGE, citations=("ICAI:GN_FS_NON_CORPORATE",), inputs=MAT,
               title="Mapping entries approved without review", default_severity="medium",
               description="Entries the engine flagged for review (low confidence or an open question) that nobody confirmed before approval.")
async def unreviewed_low_confidence(ctx: RuleContext) -> list[FindingDraft]:
    flags = await _flags(ctx)
    rows = [(e, s) for e, s in await _rows(ctx) if flags[e.ledger_key]["needs_review"] and not flags[e.ledger_key]["reviewed"] and s.closing_net != 0]
    if not rows:
        return []
    total = _total(rows)
    return [FindingDraft(
        title="Mapping entries were approved without review", severity=severity_by_materiality(ctx, total, "medium"),
        detail=(f"{len(rows)} ledger(s) with a balance (together {money(total)}) are mapped by an automatic rule that asked for review, and nobody "
                f"confirmed them before the mapping was approved. {REVIEW}"),
        natural_keys=["m5:unreviewed"], amount=total, category="unreviewed_mapping", evidence=[_ev(ctx, e, s) for e, s in rows],
        population=_pop(ctx, len(rows), "entries needing review"))]


@register_rule(rule_id="M5.MAP.NATURE_OVERRIDE", version="1.0.0", stage=STAGE, citations=("ICAI:GN_FS_NON_CORPORATE",),
               title="Head chosen against the ledger's Tally group", default_severity="info",
               description="Entries approved with an override note because the head does not fit the ledger's group.")
async def nature_override(ctx: RuleContext) -> list[FindingDraft]:
    flags = await _flags(ctx)
    rows = [(e, s) for e, s in await _rows(ctx) if (flags[e.ledger_key]["override_note"] or "").strip()]
    if not rows:
        return []
    notes = "; ".join(f"{s.facts.name}: {flags[e.ledger_key]['override_note']}" for e, s in rows[:10])
    return [FindingDraft(
        title="Some ledgers are mapped against their Tally group",
        detail=f"{len(rows)} ledger(s) are mapped to a head that does not fit their Tally group; the auditor's notes: {notes}. {REVIEW}",
        natural_keys=["m5:nature_override"], amount=_total(rows), category="nature_override", evidence=[_ev(ctx, e, s) for e, s in rows],
        extra={"ledgers": [{"ledger_key": e.ledger_key, "note": flags[e.ledger_key]["override_note"]} for e, s in rows]},
        population=_pop(ctx, len(rows), "entries with a nature override"))]


@register_rule(rule_id="M5.MAP.MSME_UNKNOWN_PAYABLES", version="1.0.0", stage=STAGE, citations=("MSMED2006:S15",),
               title="Creditors whose MSME status is unknown", default_severity="medium",
               description="Creditors with a credit balance and MSME status unknown: 43B(h) cannot be assessed.")
async def msme_unknown_payables(ctx: RuleContext) -> list[FindingDraft]:
    rows = [(e, s) for e, s in await _rows(ctx)
            if e.party and e.party.get("msme_status") == "unknown" and e.head_code == "BS.CL.TRADE_PAYABLES" and s.closing_net < 0]
    if not rows:
        return []
    return [FindingDraft(
        title="MSME status is unknown for creditors with a balance",
        detail=(f"{len(rows)} creditor(s) with a credit balance of {money(_total(rows))} in total have no MSME status, so the payment-period "
                f"rule (43B(h)) cannot be assessed for them. {REVIEW}"),
        natural_keys=["m5:msme_unknown"], amount=_total(rows), category="msme_unknown", evidence=[_ev(ctx, e, s) for e, s in rows],
        population=_pop(ctx, len(rows), "creditor ledgers"))]


@register_rule(rule_id="M5.MAP.PARTY_PAN_MISSING", version="1.0.0", stage=STAGE, citations=("ITA1961:S194J",),
               title="Parties with transactions and no PAN", default_severity="low",
               description="A PAN is needed for TDS and Form 3CD reporting.")
async def party_pan_missing(ctx: RuleContext) -> list[FindingDraft]:
    rows = [(e, s) for e, s in await _rows(ctx) if e.party is not None and not e.party.get("pan") and s.tb.voucher_count > 0]
    if not rows:
        return []
    return [FindingDraft(
        title="Some parties with transactions have no PAN",
        detail=f"{len(rows)} party ledger(s) with transactions in the year have no valid PAN on record; it is needed for TDS and Form 3CD reporting. {REVIEW}",
        natural_keys=["m5:pan_missing"], amount=_total(rows), category="pan_missing", evidence=[_ev(ctx, e, s) for e, s in rows],
        population=_pop(ctx, len(rows), "party ledgers"))]


@register_rule(rule_id="M5.MAP.CLASSIFICATION_BASIS_MISSING", version="1.0.0", stage=STAGE, citations=("ICAI:GN_FS_NON_CORPORATE",),
               title="Maturity basis missing", default_severity="medium",
               description="Borrowings, loans, investments and deposits need a current / non-current basis for the balance sheet.")
async def classification_basis_missing(ctx: RuleContext) -> list[FindingDraft]:
    rows = [(e, s) for e, s in await _rows(ctx) if (e.head_code in BASIS_HEADS or e.subhead_code in BASIS_SUBHEADS) and not e.classification_basis and s.closing_net != 0]
    if not rows:
        return []
    return [FindingDraft(
        title="Current / non-current basis is missing",
        detail=f"{len(rows)} ledger(s) (together {money(_total(rows))}) are borrowings, loans, investments or deposits without a current / non-current basis. {REVIEW}",
        natural_keys=["m5:basis_missing"], amount=_total(rows), category="basis_missing", evidence=[_ev(ctx, e, s) for e, s in rows],
        population=_pop(ctx, len(rows), "ledgers needing a maturity basis"))]


@register_rule(rule_id="M5.MAP.TDS_REVIEW_TAGS", version="1.0.0", stage=STAGE, citations=("ITA1961:S194I",), mapping_refs=("tag:tds:review",),
               title="TDS section undecided", default_severity="medium",
               description="One finding per ledger still tagged tds:review (for example rent: 194I(a) or (b)).")
async def tds_review_tags(ctx: RuleContext) -> list[FindingDraft]:
    rows = [(e, s) for e, s in await _rows(ctx) if "tds:review" in e.tags]
    return [FindingDraft(
        title="The TDS section of this ledger is undecided",
        detail=f"Ledger '{s.facts.name}' is tagged tds:review: the section that applies depends on facts the mapping cannot decide. {REVIEW}",
        natural_keys=[f"ledger:{e.ledger_key}"], amount=abs(s.closing_net), category="tds_review", evidence=[_ev(ctx, e, s)],
        population=_pop(ctx, len(rows), "ledgers tagged tds:review")) for e, s in rows]


@register_rule(rule_id="M5.MAP.SUSPENSE_MAPPED", version="1.0.0", stage=STAGE, citations=("ICAI:GN_FS_NON_CORPORATE",), inputs=MAT,
               mapping_refs=("head:SYS.SUSPENSE",), title="Suspense balance in the mapping", default_severity="medium",
               description="Ledgers mapped to suspense that still carry a balance.")
async def suspense_mapped(ctx: RuleContext) -> list[FindingDraft]:
    rows = [(e, s) for e, s in await _rows(ctx) if e.head_code == "SYS.SUSPENSE" and s.closing_net != 0]
    return [FindingDraft(
        title="A suspense ledger carries a balance", severity=severity_by_materiality(ctx, s.closing_net, "medium"),
        detail=f"Ledger '{s.facts.name}' is mapped to suspense and closes with {money(abs(s.closing_net))} {'Dr' if s.closing_net > 0 else 'Cr'}. {REVIEW}",
        natural_keys=[f"ledger:{e.ledger_key}"], amount=abs(s.closing_net), category="suspense_mapped", evidence=[_ev(ctx, e, s)],
        population=_pop(ctx, len(rows), "suspense ledgers")) for e, s in rows]
