"""Rules of stage ``m4.opening_balances`` (M4 section 8.2)."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4 import queries
from app.m4.common import money, severity_by_materiality
from app.m4.keys import OPENING_BALANCES as STAGE
from app.models.m4 import M4OpeningComparison, M4PyBalance

ZERO = Decimal("0")
REVIEW = "Requires auditor review."
INPUTS = ("prior_year.source", "materiality.performance", "m4.opening_tolerance")


def _side(net: Decimal) -> str:
    return "Dr" if net > 0 else "Cr"


async def _comparison(ctx: RuleContext, status: str) -> list[M4OpeningComparison]:
    return list((await ctx.db.execute(
        select(M4OpeningComparison).where(M4OpeningComparison.audit_run_id == ctx.audit_run_id, M4OpeningComparison.status == status)
        .order_by(M4OpeningComparison.cy_ledger_key, M4OpeningComparison.py_ledger_key))).scalars())


async def _py(ctx: RuleContext) -> list[M4PyBalance]:
    return list((await ctx.db.execute(
        select(M4PyBalance).where(M4PyBalance.audit_run_id == ctx.audit_run_id).order_by(M4PyBalance.py_ledger_key))).scalars())


def _population(ctx: RuleContext, count: int) -> PopulationInfo:
    return PopulationInfo(
        description="balance-sheet ledgers: current-year opening balance vs prior-year closing balance", count=count)


def _cy_ev(ctx: RuleContext, r: M4OpeningComparison, amount: Decimal):
    return ctx.evidence.ledger(id=r.cy_ledger_id, name_key=r.cy_ledger_key, name=r.cy_ledger_key, amount=abs(amount))


@register_rule(rule_id="M4.OB.NO_PRIOR_YEAR_SOURCE", version="1.0.0", stage=STAGE, citations=("SA510",),
               inputs=("prior_year.source",), title="Opening balances not verified against prior-year closing",
               default_severity="medium", description="No prior-year source is available, so SA 510 procedures are needed.")
async def no_prior_year_source(ctx: RuleContext) -> list[FindingDraft]:
    effective_none = ctx.inputs.get("prior_year.source") == "none" or (
        ctx.inputs.get("prior_year.source") == "prior_engagement" and not await _py(ctx))
    if not effective_none:
        return []
    return [FindingDraft(
        title="Opening balances were not verified against prior-year closing balances",
        detail=("No prior-year closing balances are available (no previous engagement with an active snapshot, and no "
                "uploaded trial balance), so the opening balances were not agreed to last year's closing. "
                f"SA 510 procedures (for example for an initial engagement) are needed. {REVIEW}"),
        natural_keys=["m4:no_py_source"], category="no_prior_year", population=_population(ctx, 0))]


@register_rule(rule_id="M4.OB.DIFFERS", version="1.0.0", stage=STAGE, citations=("SA510",), inputs=INPUTS,
               title="Opening balance differs from prior-year closing", default_severity="medium",
               description="Linked ledger whose difference exceeds m4.opening_tolerance.")
async def differs(ctx: RuleContext) -> list[FindingDraft]:
    rows = await _comparison(ctx, "differs")
    total = len(rows) + len(await _comparison(ctx, "matched"))
    return [FindingDraft(
        title="Opening balance differs from the prior-year closing balance",
        severity=severity_by_materiality(ctx, r.difference_net, "medium"),
        detail=(f"Ledger '{r.cy_ledger_key}' opens at {money(abs(r.cy_opening_net))} {_side(r.cy_opening_net)} but the prior-year "
                f"closing of '{r.py_ledger_key}' (linked by {r.link_method} match) is {money(abs(r.py_closing_net))} {_side(r.py_closing_net)}; "
                f"difference {money(r.difference_net)} (Dr positive). {REVIEW}"),
        natural_keys=[f"ledger:{r.cy_ledger_key}"], amount=abs(r.difference_net), category="opening_differs",
        evidence=[_cy_ev(ctx, r, r.difference_net)], population=_population(ctx, total)) for r in rows]


@register_rule(rule_id="M4.OB.PY_ONLY", version="1.0.0", stage=STAGE, citations=("SA510",), inputs=INPUTS,
               title="Prior-year balance with no current-year ledger", default_severity="medium",
               description="Balance not brought forward, or the ledger was renamed/merged without a link.")
async def py_only(ctx: RuleContext) -> list[FindingDraft]:
    rows = await _comparison(ctx, "py_only")
    return [FindingDraft(
        title="Prior-year closing balance has no matching current-year ledger",
        severity=severity_by_materiality(ctx, r.py_closing_net, "medium"),
        detail=(f"Prior-year ledger '{r.py_ledger_key}' closed at {money(abs(r.py_closing_net))} {_side(r.py_closing_net)} but no "
                f"current-year ledger is linked to it. It may have been renamed, merged or not brought forward; link it under "
                f"'prior_year.ledger_links' if it was renamed. {REVIEW}"),
        natural_keys=[f"py:{r.py_ledger_key}"], amount=abs(r.py_closing_net), category="py_only",
        population=_population(ctx, len(rows))) for r in rows]


@register_rule(rule_id="M4.OB.CY_ONLY", version="1.0.0", stage=STAGE, citations=("SA510",), inputs=INPUTS,
               title="Opening balance with no prior-year ledger", default_severity="medium",
               description="Current-year balance-sheet ledger opens with a balance but has no prior-year counterpart.")
async def cy_only(ctx: RuleContext) -> list[FindingDraft]:
    rows = await _comparison(ctx, "cy_only")
    return [FindingDraft(
        title="Opening balance has no prior-year counterpart",
        severity=severity_by_materiality(ctx, r.cy_opening_net, "medium"),
        detail=(f"Ledger '{r.cy_ledger_key}' opens at {money(abs(r.cy_opening_net))} {_side(r.cy_opening_net)} but no prior-year "
                f"ledger is linked to it. {REVIEW}"),
        natural_keys=[f"ledger:{r.cy_ledger_key}"], amount=abs(r.cy_opening_net), category="cy_only",
        evidence=[_cy_ev(ctx, r, r.cy_opening_net)], population=_population(ctx, len(rows))) for r in rows]


@register_rule(rule_id="M4.OB.TOTAL_CAPITAL_RECON", version="1.0.0", stage=STAGE, citations=("SA510",), inputs=("prior_year.source",),
               title="Capital account: opening vs prior-year closing (two views)", default_severity="info",
               description="Reports capital against prior-year closing, with and without the prior-year profit/loss, without concluding.")
async def total_capital_recon(ctx: RuleContext) -> list[FindingDraft]:
    py = await _py(ctx)
    if not py:
        return []
    cap_groups = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.CAPITAL_GROUPS)
    cy_cap = sum((r.opening_net for r in await queries.ledger_tb(ctx.db, ctx.snapshot_id, group_ids=cap_groups)), ZERO) if cap_groups else ZERO
    py_cap = sum((p.closing_debit - p.closing_credit for p in py if "capital account" in (p.py_group_path or "").casefold()), ZERO)
    py_pl = sum((p.closing_debit - p.closing_credit for p in py if p.py_nature in ("income", "expense")), ZERO)
    if cy_cap == 0 and py_cap == 0:
        return []
    view_a, view_b = cy_cap - py_cap, cy_cap - (py_cap + py_pl)
    return [FindingDraft(
        title="Capital account against prior-year closing",
        detail=(f"Opening capital this year is {money(cy_cap)} (Dr positive). Prior-year closing capital was {money(py_cap)}; the prior-year "
                f"profit and loss ledgers netted {money(py_pl)} (negative = profit). View 1 - prior-year closing capital only: difference "
                f"{money(view_a)}. View 2 - closing capital plus prior-year result (if the result was not yet transferred): difference "
                f"{money(view_b)}. Both views are shown without concluding. {REVIEW}"),
        natural_keys=["m4:capital_recon"], amount=abs(view_a), category="capital_recon",
        extra={"cy_opening_capital_net": money(cy_cap), "py_closing_capital_net": money(py_cap), "py_pl_net": money(py_pl),
               "difference_closing_only": money(view_a), "difference_with_py_result": money(view_b)},
        population=_population(ctx, len(py)))]


@register_rule(rule_id="M4.OB.PY_TB_UNBALANCED", version="1.0.0", stage=STAGE, citations=("SA510",),
               title="Prior-year trial balance does not balance", default_severity="high",
               description="Prior-year closing debits differ from credits.")
async def py_tb_unbalanced(ctx: RuleContext) -> list[FindingDraft]:
    py = await _py(ctx)
    dr, cr = sum((p.closing_debit for p in py), ZERO), sum((p.closing_credit for p in py), ZERO)
    if not py or dr == cr:
        return []
    return [FindingDraft(
        title="Prior-year trial balance does not balance",
        detail=f"Prior-year closing debits total {money(dr)} and credits total {money(cr)}; difference {money(dr - cr)} (Dr positive). {REVIEW}",
        natural_keys=["m4:py_tb_unbalanced"], amount=abs(dr - cr), category="py_unbalanced", population=_population(ctx, len(py)))]


@register_rule(rule_id="M4.OB.PY_UNAUDITED", version="1.0.0", stage=STAGE, citations=("SA510",),
               inputs=("prior_year.source", "prior_year.audited"), title="Prior-year figures not confirmed as audited",
               default_severity="info", description="Reminder when the prior-year figures were not (or not known to be) audited.")
async def py_unaudited(ctx: RuleContext) -> list[FindingDraft]:
    audited = ctx.inputs.get("prior_year.audited", "unknown")
    if audited == "yes" or not await _py(ctx):
        return []
    return [FindingDraft(
        title="Prior-year figures are not confirmed as audited",
        detail=(f"The prior-year closing balances are used as the comparison, but 'prior_year.audited' is '{audited}'. "
                f"If they were not audited, additional SA 510 evidence on opening balances is needed. {REVIEW}"),
        natural_keys=["m4:py_unaudited"], category="py_unaudited", population=_population(ctx, 0))]
