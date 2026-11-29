"""Rules of stage ``m4.trial_balance`` (M4 section 8.1). Rules READ the stage's output tables of the
current run (``ctx.audit_run_id``) and the audit population; they never write. All start at 1.0.0 /
draft until CA review. Findings are leads: wording says "requires auditor review", never concludes."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select, text

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m4 import queries
from app.m4.common import money, severity_by_materiality, tb_population, voucher_evidence, voucher_key
from app.m4.keys import TRIAL_BALANCE as STAGE
from app.models.m4 import M4CashDayBalance, M4TbLine, M4TbSummary

ZERO = Decimal("0")
CENT = Decimal("0.01")
REVIEW = "Requires auditor review."
MAT = ("materiality.performance",)


def inventory_line_mismatch(qty: Decimal, rate: Decimal, amount: Decimal, tolerance: Decimal) -> bool:
    """True when ``round(qty x rate, 2)`` differs from the stated amount by MORE than the tolerance."""
    expected = (qty * rate).quantize(CENT, rounding=ROUND_HALF_UP)
    return abs(expected - amount) > tolerance


async def _lines(ctx: RuleContext) -> list[M4TbLine]:
    return list((await ctx.db.execute(
        select(M4TbLine).where(M4TbLine.audit_run_id == ctx.audit_run_id).order_by(M4TbLine.ledger_key))).scalars())


async def _summary(ctx: RuleContext) -> M4TbSummary:
    return (await ctx.db.execute(select(M4TbSummary).where(M4TbSummary.audit_run_id == ctx.audit_run_id))).scalar_one()


def _net_closing(line: M4TbLine) -> Decimal:
    return line.closing_debit - line.closing_credit


def _ledger_ev(ctx: RuleContext, line: M4TbLine, *, role: str = "primary", amount: Decimal | None = None):
    return ctx.evidence.ledger(id=line.ledger_id, name_key=line.ledger_key, name=line.ledger_name, role=role,
                               amount=amount if amount is not None else abs(_net_closing(line)), group=line.group_path)


# ------------------------------------------------------------------------------------------------
@register_rule(rule_id="M4.TB.REPERFORMANCE_MISMATCH", version="1.0.0", stage=STAGE, citations=("SA500", "SA520"),
               title="Re-performed balance differs from the M1 aggregate beyond optional vouchers",
               description="M1's FY aggregate minus the effect of optional vouchers should equal the balance re-computed from voucher lines.",
               default_severity="high")
async def reperformance_mismatch(ctx: RuleContext) -> list[FindingDraft]:
    lines = await _lines(ctx)
    drafts = []
    for l in lines:
        diff = l.lpb_closing_net - l.optional_effect_net - _net_closing(l)
        if diff != 0:
            drafts.append(FindingDraft(
                title="Re-performed closing balance differs from the stored aggregate",
                detail=(f"Ledger '{l.ledger_name}': closing re-computed from voucher lines is {money(_net_closing(l))} (Dr positive); "
                        f"the stored aggregate less optional vouchers is {money(l.lpb_closing_net - l.optional_effect_net)}; "
                        f"difference {money(diff)}. {REVIEW}"),
                natural_keys=[f"ledger:{l.ledger_key}"], amount=abs(diff), category="reperformance",
                evidence=[_ledger_ev(ctx, l, amount=abs(diff))], population=tb_population(ctx, len(lines))))
    return drafts


@register_rule(rule_id="M4.TB.OPTIONAL_VOUCHERS_EFFECT", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Optional vouchers exist (excluded from audit figures)",
               description="Optional vouchers are excluded from the audit population but included in Tally views and M1 aggregates.",
               default_severity="info")
async def optional_vouchers_effect(ctx: RuleContext) -> list[FindingDraft]:
    s = await _summary(ctx)
    if s.optional_voucher_count == 0:
        return []
    lines = [l for l in await _lines(ctx) if l.optional_effect_net != 0]
    return [FindingDraft(
        title="Optional vouchers are excluded from the audit figures",
        detail=(f"{s.optional_voucher_count} optional voucher(s) with a gross value of {money(s.optional_effect_total)} are excluded "
                f"from the audit population but included in Tally's own views and in stored aggregates. "
                f"{len(lines)} ledger(s) are affected. {REVIEW}"),
        natural_keys=["m4:optional_vouchers"], amount=s.optional_effect_total, category="optional_vouchers",
        evidence=[_ledger_ev(ctx, l, role="related", amount=abs(l.optional_effect_net)) for l in lines],
        population=tb_population(ctx, s.optional_voucher_count, s.optional_effect_total, what="optional vouchers in the period"))]


@register_rule(rule_id="M4.TB.OPENING_DIFFERENCE", version="1.0.0", stage=STAGE, citations=("SA510",),
               title="Opening balances do not balance", default_severity="high",
               description="Sum of opening debits differs from the sum of opening credits (Tally's 'difference in opening balances').")
async def opening_difference(ctx: RuleContext) -> list[FindingDraft]:
    s = await _summary(ctx)
    if s.opening_difference_net == 0:
        return []
    return [FindingDraft(
        title="Opening balances do not balance",
        detail=(f"Opening debits total {money(s.opening_debit_total)} and opening credits total {money(s.opening_credit_total)}; "
                f"the difference is {money(s.opening_difference_net)} (Dr positive). {REVIEW}"),
        natural_keys=["m4:opening_difference"], amount=abs(s.opening_difference_net), category="opening",
        population=tb_population(ctx, s.ledger_count, s.opening_debit_total))]


@register_rule(rule_id="M4.TB.CLOSING_NOT_ZERO", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Closing trial balance does not net to zero", default_severity="high",
               description="Defensive: closing debits differ from closing credits.")
async def closing_not_zero(ctx: RuleContext) -> list[FindingDraft]:
    s = await _summary(ctx)
    if s.closing_net == 0:
        return []
    return [FindingDraft(
        title="Closing trial balance does not net to zero",
        detail=(f"Closing debits total {money(s.closing_debit_total)} and closing credits total {money(s.closing_credit_total)}; "
                f"net {money(s.closing_net)} (Dr positive). {REVIEW}"),
        natural_keys=["m4:closing_not_zero"], amount=abs(s.closing_net), category="closing",
        population=tb_population(ctx, s.ledger_count, s.closing_debit_total))]


@register_rule(rule_id="M4.TB.SUSPENSE_BALANCE", version="1.0.0", stage=STAGE, citations=("SA500",), inputs=MAT,
               title="Suspense balance at year end", default_severity="medium",
               description="Ledger in the Suspense A/c subtree with a non-zero closing balance.")
async def suspense_balance(ctx: RuleContext) -> list[FindingDraft]:
    groups = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.SUSPENSE_GROUPS)
    lines = await _lines(ctx)
    drafts = []
    for l in lines:
        net = _net_closing(l)
        if l.group_id in groups and net != 0:
            drafts.append(FindingDraft(
                title="Balance in a suspense ledger", severity=severity_by_materiality(ctx, net, "medium", minimum="medium"),
                detail=(f"Suspense ledger '{l.ledger_name}' closes with {money(abs(net))} {'Dr' if net > 0 else 'Cr'}. "
                        f"Amounts parked in suspense should be cleared to their proper heads. {REVIEW}"),
                natural_keys=[f"ledger:{l.ledger_key}"], amount=abs(net), category="suspense",
                evidence=[_ledger_ev(ctx, l)], population=tb_population(ctx, len(lines))))
    return drafts


@register_rule(rule_id="M4.TB.PL_LEDGER_OPENING", version="1.0.0", stage=STAGE, citations=("SA510",),
               title="Profit and loss ledger with an opening balance", default_severity="medium",
               description="Income/expense-nature ledgers should start the year at zero.")
async def pl_ledger_opening(ctx: RuleContext) -> list[FindingDraft]:
    lines = await _lines(ctx)
    drafts = []
    for l in lines:
        net = l.opening_debit - l.opening_credit
        if l.nature in ("income", "expense") and net != 0:
            drafts.append(FindingDraft(
                title="Income/expense ledger carries an opening balance",
                detail=(f"{l.nature.capitalize()} ledger '{l.ledger_name}' opens with {money(abs(net))} {'Dr' if net > 0 else 'Cr'}; "
                        f"profit and loss ledgers normally open at zero because last year's result moves to capital. {REVIEW}"),
                natural_keys=[f"ledger:{l.ledger_key}"], amount=abs(net), category="pl_opening",
                evidence=[_ledger_ev(ctx, l, amount=abs(net))], population=tb_population(ctx, len(lines))))
    return drafts


@register_rule(rule_id="M4.TB.UNKNOWN_NATURE", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Ledger whose group has no nature", default_severity="low",
               description="The ledger's group tree does not reach a reserved Tally group, so it cannot be treated as balance sheet or P&L.")
async def unknown_nature(ctx: RuleContext) -> list[FindingDraft]:
    lines = await _lines(ctx)
    return [FindingDraft(
        title="Ledger group has no nature",
        detail=(f"Ledger '{l.ledger_name}' sits under '{l.group_path}', which does not reach a reserved Tally group, "
                f"so its nature (asset/liability/income/expense) is unknown. {REVIEW}"),
        natural_keys=[f"ledger:{l.ledger_key}"], amount=abs(_net_closing(l)), category="unknown_nature",
        evidence=[_ledger_ev(ctx, l)], population=tb_population(ctx, len(lines))) for l in lines if l.nature is None]


@register_rule(rule_id="M4.TB.CONTRA_BALANCE_PARTY", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Debtors with credit balances / creditors with debit balances", default_severity="info",
               description="Relevant to regrouping in the financial statements (M8). One finding per side.")
async def contra_balance_party(ctx: RuleContext) -> list[FindingDraft]:
    lines = await _lines(ctx)
    debtors = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.DEBTOR_GROUPS)
    creditors = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.CREDITOR_GROUPS)
    drafts = []
    for key, groups, bad, label, what in (
        ("debtors_credit", debtors, lambda n: n < 0, "Sundry debtors with credit balances", "credit"),
        ("creditors_debit", creditors, lambda n: n > 0, "Sundry creditors with debit balances", "debit"),
    ):
        hits = [l for l in lines if l.group_id in groups and bad(_net_closing(l))]
        if hits:
            total = sum((abs(_net_closing(l)) for l in hits), ZERO)
            drafts.append(FindingDraft(
                title=label,
                detail=f"{len(hits)} ledger(s) carry a {what} balance totalling {money(total)}; these may need regrouping when the financial statements are prepared. {REVIEW}",
                natural_keys=[f"m4:contra:{key}"], amount=total, category="contra_balance",
                evidence=[_ledger_ev(ctx, l) for l in hits], population=tb_population(ctx, len(lines))))
    return drafts


@register_rule(rule_id="M4.TB.BANK_CREDIT_BALANCE", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Bank ledger with a credit balance", default_severity="low",
               description="Overdrawn bank balance that may belong under Bank OD.")
async def bank_credit_balance(ctx: RuleContext) -> list[FindingDraft]:
    groups = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.BANK_GROUPS)
    lines = await _lines(ctx)
    return [FindingDraft(
        title="Bank ledger has a credit balance",
        detail=(f"Bank ledger '{l.ledger_name}' closes with {money(l.closing_credit)} Cr (overdrawn). "
                f"Check whether it should be shown under Bank OD / borrowings. {REVIEW}"),
        natural_keys=[f"ledger:{l.ledger_key}"], amount=l.closing_credit, category="bank_credit",
        evidence=[_ledger_ev(ctx, l, amount=l.closing_credit)], population=tb_population(ctx, len(lines)))
        for l in lines if l.group_id in groups and l.closing_credit > 0]


@register_rule(rule_id="M4.TB.CASH_NEGATIVE_DAY", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Cash balance below zero on a day", default_severity="high",
               description="A cash-in-hand ledger cannot physically be negative; suggests unrecorded receipts or wrong dates.")
async def cash_negative_day(ctx: RuleContext) -> list[FindingDraft]:
    rows = list((await ctx.db.execute(
        select(M4CashDayBalance).where(M4CashDayBalance.audit_run_id == ctx.audit_run_id, M4CashDayBalance.closing_net < 0)
        .order_by(M4CashDayBalance.ledger_key, M4CashDayBalance.day))).scalars())
    by_ledger: dict = {}
    for r in rows:
        by_ledger.setdefault(r.ledger_id, []).append(r)
    names = {l.ledger_id: l for l in await _lines(ctx)}
    drafts = []
    for ledger_id, days in by_ledger.items():
        line = names[ledger_id]
        worst = min(d.closing_net for d in days)
        vouchers = (await ctx.db.execute(
            text(f"""SELECT v.id, v.tally_guid, vt.name AS vtype, v.voucher_number AS number, v.voucher_date AS on_date,
                            v.narration, SUM(vl.debit) AS debit, SUM(vl.credit) AS credit
                     FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id
                     JOIN voucher_line vl ON vl.voucher_id = v.id
                     WHERE {ctx.population.voucher_filter_sql('v')} AND vl.ledger_id = :lid AND v.voucher_date = ANY(:days)
                     GROUP BY v.id, vt.name ORDER BY v.voucher_date, v.voucher_number, v.tally_guid"""),
            {**ctx.population.params, "lid": ledger_id, "days": [d.day for d in days]})).all()
        drafts.append(FindingDraft(
            title="Cash ledger goes negative",
            detail=(f"Cash ledger '{line.ledger_name}' has a negative balance on {len(days)} day(s); the lowest is "
                    f"{money(abs(worst))} Cr on {min(days, key=lambda d: d.closing_net).day.isoformat()}. {REVIEW}"),
            natural_keys=[f"ledger:{line.ledger_key}"], amount=abs(worst), category="cash_negative",
            evidence=[voucher_evidence(ctx, v) for v in vouchers] or [_ledger_ev(ctx, line)],
            extra={"negative_days": [d.day.isoformat() for d in days]},
            population=tb_population(ctx, len(by_ledger), what="cash-in-hand ledgers with movement")))
    return drafts


@register_rule(rule_id="M4.TB.BILL_ALLOCATION_SUM", version="1.0.0", stage=STAGE, citations=("SA500",),
               inputs=("m4.arithmetic_tolerance",), title="Bill allocations do not add up to the line amount",
               default_severity="low",
               description="[VERIFY] A line carrying bills of mixed direction would also trip this check (M1 stores bill amounts as magnitudes).")
async def bill_allocation_sum(ctx: RuleContext) -> list[FindingDraft]:
    tol = ctx.inputs.get("m4.arithmetic_tolerance", Decimal("1.00"))
    rows = (await ctx.db.execute(
        text(f"""SELECT vl.id AS line_id, vl.line_no, GREATEST(vl.debit, vl.credit) AS line_amount, SUM(ba.amount) AS alloc,
                        v.id, v.tally_guid, vt.name AS vtype, v.voucher_number AS number, v.voucher_date AS on_date, v.narration,
                        vl.debit, vl.credit
                 FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id
                 JOIN voucher_type vt ON vt.id = v.voucher_type_id
                 JOIN bill_allocation ba ON ba.voucher_line_id = vl.id
                 WHERE {ctx.population.voucher_filter_sql('v')}
                 GROUP BY vl.id, v.id, vt.name
                 HAVING ABS(SUM(ba.amount) - GREATEST(vl.debit, vl.credit)) > :tol
                 ORDER BY v.voucher_date, v.voucher_number, vl.line_no"""),
        {**ctx.population.params, "tol": tol})).all()
    return [FindingDraft(
        title="Bill allocations do not match the line amount",
        detail=(f"{r.vtype} voucher {r.number} dated {r.on_date.isoformat()}, line {r.line_no}: line amount {money(r.line_amount)} but "
                f"bill allocations add up to {money(r.alloc)} (tolerance {money(tol)}). {REVIEW}"),
        natural_keys=[f"{voucher_key(r)}#line{r.line_no}"], amount=abs(r.line_amount - r.alloc), category="bill_allocation",
        evidence=[voucher_evidence(ctx, r, amount=abs(r.line_amount - r.alloc))],
        population=tb_population(ctx, len(rows), what="voucher lines with bill allocations (those off by more than the tolerance)")) for r in rows]


@register_rule(rule_id="M4.TB.INVENTORY_LINE_ARITHMETIC", version="1.0.0", stage=STAGE, citations=("SA500",),
               inputs=("m4.arithmetic_tolerance",), title="Quantity x rate differs from the stated amount",
               default_severity="low",
               description="[VERIFY] M1 does not retain Tally's discount tag, so no line can be excluded on that ground; discounted lines may be reported.")
async def inventory_line_arithmetic(ctx: RuleContext) -> list[FindingDraft]:
    tol = ctx.inputs.get("m4.arithmetic_tolerance", Decimal("1.00"))
    rows = (await ctx.db.execute(
        text(f"""SELECT vil.line_no, vil.qty, vil.rate, vil.amount, si.name AS item, v.id, v.tally_guid, vt.name AS vtype,
                        v.voucher_number AS number, v.voucher_date AS on_date, v.narration
                 FROM voucher_inventory_line vil JOIN voucher v ON v.id = vil.voucher_id
                 JOIN voucher_type vt ON vt.id = v.voucher_type_id LEFT JOIN stock_item si ON si.id = vil.stock_item_id
                 WHERE {ctx.population.voucher_filter_sql('v')} AND vil.qty IS NOT NULL AND vil.rate IS NOT NULL AND vil.amount IS NOT NULL
                 ORDER BY v.voucher_date, v.voucher_number, vil.line_no"""), ctx.population.params)).all()
    drafts = []
    for r in rows:
        if not inventory_line_mismatch(r.qty, r.rate, r.amount, tol):
            continue
        expected = (r.qty * r.rate).quantize(CENT, rounding=ROUND_HALF_UP)

        class _V:  # evidence display needs debit/credit
            id, tally_guid, vtype, number, on_date, narration = r.id, r.tally_guid, r.vtype, r.number, r.on_date, r.narration
            debit, credit = r.amount, ZERO

        drafts.append(FindingDraft(
            title="Quantity x rate does not equal the amount",
            detail=(f"{r.vtype} voucher {r.number} dated {r.on_date.isoformat()}, item '{r.item}': {r.qty} x {r.rate} = {money(expected)} "
                    f"but the stated amount is {money(r.amount)} (tolerance {money(tol)}). {REVIEW}"),
            natural_keys=[f"{voucher_key(_V)}#inv{r.line_no}"], amount=abs(expected - r.amount), category="inventory_arithmetic",
            evidence=[voucher_evidence(ctx, _V, amount=abs(expected - r.amount))],
            population=tb_population(ctx, len(rows), what="inventory lines with quantity, rate and amount")))
    return drafts


@register_rule(rule_id="M4.TB.ZERO_ACTIVITY_WITH_BALANCE", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Ledgers with a balance but no movement during the year", default_severity="info",
               description="Stale balances: review recoverability or the continuing obligation. One finding per nature.")
async def zero_activity_with_balance(ctx: RuleContext) -> list[FindingDraft]:
    lines = await _lines(ctx)
    groups: dict[str, list[M4TbLine]] = {}
    for l in lines:
        if l.voucher_count == 0 and _net_closing(l) != 0:
            groups.setdefault(l.nature or "unknown", []).append(l)
    drafts = []
    for nature in sorted(groups):
        hits = groups[nature]
        total = sum((abs(_net_closing(l)) for l in hits), ZERO)
        drafts.append(FindingDraft(
            title=f"Balances without movement ({nature})",
            detail=(f"{len(hits)} {nature}-nature ledger(s) carry a balance totalling {money(total)} with no voucher in the year. "
                    f"Review whether the balance is still recoverable or payable. {REVIEW}"),
            natural_keys=[f"m4:zero_activity:{nature}"], amount=total, category="zero_activity",
            evidence=[_ledger_ev(ctx, l) for l in hits], population=tb_population(ctx, len(lines))))
    return drafts
