"""Rules of stage ``m10.tds`` (M10 section 5.4). They state facts and leads from the computation and never conclude: every interest and disallowance
figure is an ESTIMATE or a LEAD ("Requires auditor review"). They read the stage result from ``ctx.population._m10``."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4.common import severity_by_materiality
from app.m6.common import fmt, voucher_ev
from app.m10.engine import SHORT_TOLERANCE, GroupOut, implied_undeducted_base
from app.m10.keys import STAGE
from app.m10.stage import M10Result, NATURE

ZERO = Decimal("0")
REVIEW = "Requires auditor review."
INPUTS = ("materiality.performance", "tds.preceding_year_turnover", "tds.tan", "tds.statements", "tds.transporter_declarations", "tds.subsequent_payments", "tds.return_due_date")
REFS = ("tag:tds:*", "tag:tds_payable", "head:PL.EXP.*")
SEC = ("ITA1961:S201_1A", "ITR1962:R30")


def m10(ctx: RuleContext) -> M10Result:
    return ctx.population._m10  # type: ignore[attr-defined]  # set by the stage runner


def pop(what: str, count: int, amount: Decimal | None = None) -> PopulationInfo:
    return PopulationInfo(description=what, count=count, amount=amount)


def _rule(rule_id: str, title: str, description: str, severity: str, citations=("ITA1961:S201_1A",)):
    return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=citations, inputs=INPUTS, mapping_refs=REFS, default_severity=severity, title=title, description=description)


def _label(g: GroupOut) -> str:
    return f"{g.payee.name} - section {g.section.replace('_', '(')}{')' if '_' in g.section else ''} ({NATURE.get(g.section, g.section)})"


def _evidence(ctx: RuleContext, g: GroupOut, only=None) -> list:
    by_key = {v.key: v for v in m10(ctx).books.vouchers}
    out = []
    for o in g.events:
        if only is not None and not only(o):
            continue
        v = by_key.get(o.event.voucher_key)
        if v is not None and len(out) < 5:
            out.append(voucher_ev(ctx, v, amount=o.event.base))
    return out


def _sev(ctx: RuleContext, amount: Decimal, default: str, minimum: str | None = None) -> str:
    return severity_by_materiality(ctx, amount, default, minimum=minimum)


def _group_draft(ctx: RuleContext, g: GroupOut, title: str, why: str, severity: str, category: str, amount: Decimal, *, extra: dict[str, Any] | None = None, only=None,
                 clause: str | None = None) -> FindingDraft:
    f = m10(ctx).figures[(g.payee.key, g.section)]
    return FindingDraft(
        title=title, severity=severity, detail=f"{_label(g)}: payments {fmt(g.base_total)}, tax expected {fmt(g.expected)}, deducted {fmt(g.deducted)} - {why} {REVIEW}",
        natural_keys=[f"payee:{g.payee.key}|{g.section}"], amount=amount, category=category, evidence=_evidence(ctx, g, only),
        extra={"payee_key": g.payee.key, "section": g.section, "pan_valid": g.payee.pan_valid, "applicability": g.applicability, **({"clause_candidate": clause} if clause else {}),
               "expected": str(g.expected), "deducted": str(g.deducted), "interest_label": "estimate" if f["interest"] else None, **(extra or {})},
        population=pop("payee and section combinations", len(m10(ctx).groups), sum((x.base_total for x in m10(ctx).groups), ZERO)))


def _applicable(ctx: RuleContext):
    return [g for g in m10(ctx).groups if g.applicability == "applicable"]


@_rule("M10.TDS.NOT_DEDUCTED", "Tax not deducted", "Payments on which tax was required to be deducted and none was deducted (a non-resident payment with no deduction is listed for review).", "high", ("ITA1961:S40a_ia",))
async def not_deducted(ctx: RuleContext) -> list[FindingDraft]:
    run, out = m10(ctx), []
    for g in run.groups:
        f = run.figures[(g.payee.key, g.section)]
        if g.applicability == "applicable" and f["not_deducted"] > 0:
            out.append(_group_draft(ctx, g, "Tax required to be deducted was not deducted", f"no tax was deducted on {fmt(sum((o.deductible_base for o in g.events if o.deducted == 0 and o.expected > 0), ZERO))}.",
                                    _sev(ctx, f["not_deducted"], "high", "medium"), "tds_not_deducted", f["not_deducted"], only=lambda o: o.deducted == 0 and o.expected > 0))
        elif g.applicability == "overseas_review" and g.deducted == 0 and g.base_total > 0:
            out.append(_group_draft(ctx, g, "Payment to a non-resident with no tax deducted", "the rate under the Act or the treaty is not computed here; check Sec 195 and the treaty.", "medium", "tds_overseas_no_tds", g.base_total))
    return out


@_rule("M10.TDS.SHORT_DEDUCTED", "Short deduction review", "Tax deducted is less than the tax at the pack rate by more than one rupee. A short deduction carries interest under Sec 201(1A) and is reviewed separately: it is NOT counted in the 40(a)(ia) lead (that lead is for non-deduction and non-deposit).", "medium", ("ITA1961:S201_1A",))
async def short_deducted(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    return [_group_draft(ctx, g, "Short deduction review: tax deducted is less than expected", f"short by {fmt(run.figures[(g.payee.key, g.section)]['short'])}, which implies {fmt(implied_undeducted_base(g))} of the "
                         f"{fmt(g.base_total)} paid had no tax deducted (full base {fmt(g.base_total)}; shortfall divided by the rate)"
                         + (" (no valid PAN: the Sec 206AA rate was used)" if g.flags.get("pan_missing") else "") + (" (a lower-deduction certificate is recorded for the payee; its rate is not applied here)" if g.flags.get("lower_certificate") else "") + ".",
                         _sev(ctx, run.figures[(g.payee.key, g.section)]["short"], "medium"), "tds_short_deducted", run.figures[(g.payee.key, g.section)]["short"], only=lambda o: 0 < o.deducted < o.expected - SHORT_TOLERANCE,
                         extra={"full_base": str(g.base_total), "implied_undeducted_base": str(implied_undeducted_base(g)), "review": "short_deduction"})
            for g in run.groups if run.figures[(g.payee.key, g.section)]["short"] > 0]


@_rule("M10.TDS.LATE_DEDUCTION", "Tax deducted after the payment was credited", "Tax was booked in a later month than the credit or payment.", "medium")
async def late_deduction(ctx: RuleContext) -> list[FindingDraft]:
    out = []
    for g in m10(ctx).groups:
        late = [o for o in g.events if any((p["date"].year, p["date"].month) > (o.event.day.year, o.event.day.month) for p in o.parts)]
        if late:
            out.append(_group_draft(ctx, g, "Tax deducted in a later month than the credit or payment", f"{len(late)} event(s) had tax booked in a later month (the first on {min(p['date'] for o in late for p in o.parts).isoformat()}).",
                                    "medium", "tds_late_deduction", sum((p["amount"] for o in late for p in o.parts), ZERO), only=lambda o: o in late))
    return out


@_rule("M10.TDS.LATE_DEPOSIT", "Tax deposited after the due date", "Tax deducted was deposited after the due date of Rule 30 (deposits are matched oldest first).", "medium", SEC)
async def late_deposit(ctx: RuleContext) -> list[FindingDraft]:
    out = []
    for g in m10(ctx).groups:
        late = [p for o in g.events for p in o.parts if p["delay_days"]]
        if late:
            worst = max(late, key=lambda p: p["delay_days"])
            out.append(_group_draft(ctx, g, "Tax deposited after the due date", f"{len(late)} deduction(s) were deposited late; the longest delay is {worst['delay_days']} days (deducted {worst['date'].isoformat()}, due {worst['due'].isoformat()}, "
                                    f"paid {worst['paid_on'].isoformat()}).", "medium", "tds_late_deposit", sum((p["amount"] for p in late), ZERO), extra={"max_delay_days": worst["delay_days"]}))
    return out


@_rule("M10.TDS.NOT_DEPOSITED", "Tax deducted but not deposited", "Tax deducted that no deposit in the books or in the input tds.subsequent_payments covers.", "high", SEC + ("ITA1961:S40a_ia",))
async def not_deposited(ctx: RuleContext) -> list[FindingDraft]:
    out = []
    for g in m10(ctx).groups:
        gap = sum((p["amount"] - p["covered"] for o in g.events for p in o.parts), ZERO)
        if gap > SHORT_TOLERANCE:
            out.append(_group_draft(ctx, g, "Tax deducted has not been deposited", f"{fmt(gap)} of the tax deducted is not covered by a deposit made through the books or entered as a later payment.",
                                    _sev(ctx, gap, "high", "medium"), "tds_not_deposited", gap, extra={"uncovered": str(gap)}))
    return out


@_rule("M10.TDS.40A_IA_LEAD", "Possible disallowance under Sec 40(a)(i) / (ia)", "Payments on which tax was not deducted, or deducted and not deposited by the due date of the return, with the disallowance percentage of the pack (a lead, never a conclusion).",
       "high", ("ITA1961:S40a_ia",))
async def lead_40a(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    return [_group_draft(ctx, g, "Possible disallowance under Sec 40(a)", f"payments of {fmt(run.figures[(g.payee.key, g.section)]['lead_base'])} are exposed; at the pack percentage the LEAD is "
                         f"{fmt(run.figures[(g.payee.key, g.section)]['lead_amount'])} (return due date used: {run.return_due.isoformat()}). This is a lead, not a conclusion.",
                         _sev(ctx, run.figures[(g.payee.key, g.section)]["lead_amount"], "high", "medium"), "tds_40a_lead", run.figures[(g.payee.key, g.section)]["lead_amount"],
                         extra={"lead_base": str(run.figures[(g.payee.key, g.section)]["lead_base"]), "return_due_date": run.return_due.isoformat()}, clause="21(b)")
            for g in run.groups if run.figures[(g.payee.key, g.section)]["lead_amount"] > 0]


@_rule("M10.TDS.NO_PAN_206AA", "Payee without a valid PAN", "A payee on whom tax is deducted has no valid PAN in the mapping; the Sec 206AA rate applies.", "medium", ("ITA1961:S206AA",))
async def no_pan(ctx: RuleContext) -> list[FindingDraft]:
    return [_group_draft(ctx, g, "Payee has no valid PAN", f"the higher Sec 206AA rate applies ({g.events[0].rate_pct}%).", "medium", "tds_no_pan", g.expected)
            for g in _applicable(ctx) if g.flags.get("pan_missing") and g.expected > 0 and g.payee.known]


@_rule("M10.TDS.UNTAGGED_EXPENSE_WITH_PARTY_PAYMENTS", "Expense with payments to parties but no TDS section", "An expense ledger that is untagged (or tagged for review) with payments to parties above the lowest threshold.", "low")
async def untagged(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    return [FindingDraft(title="Expense ledger with payments to parties has no TDS section", severity="low",
                         detail=(f"{u['ledger']} ({'tagged for review' if u['tag'] == 'tds:review' else 'untagged'}): {fmt(u['total'])} paid or credited to parties across {len(set(u['vouchers']))} voucher(s), above "
                                 f"the lowest threshold {fmt(run.min_threshold)}. Decide whether a TDS section applies and tag the ledger. {REVIEW}"), natural_keys=[f"ledger:{k}"], amount=u["total"],
                         category="tds_untagged", extra={"ledger_key": k, "tag": u["tag"]}, population=pop("expense ledgers with party payments", len(run.untagged)))
            for k, u in sorted(run.untagged.items()) if u["total"] > run.min_threshold]


@_rule("M10.TDS.194Q_CHECK", "Purchases from a seller above the 194Q limit with no deduction", "Purchases of goods per seller above the limit of the pack when the buyer test passes and the purchase ledger carries no 194Q tag.", "medium",
       ("ITA1961:S194Q",))
async def check_194q(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    if not run.gate["buyer_test_passed"]:
        return []
    limit = next((r["amount"] for r in run.params.thresholds if r["section"] == "194Q" and r["basis"] == "per_seller_fy"), None)
    if limit is None:
        return []
    return [FindingDraft(title="Purchases above the 194Q limit with no deduction", severity=_sev(ctx, b["total"] - limit, "medium"),
                         detail=(f"{b['seller']}: purchases {fmt(b['total'])} exceed {fmt(limit)}, and the purchase ledger carries no 194Q tag; the buyer's turnover {fmt(Decimal(run.gate['turnover']))} exceeds "
                                 f"{fmt(Decimal(run.gate['buyer_limit']))}. Tax would be on {fmt(b['total'] - limit)}. {REVIEW}"), natural_keys=[f"seller:{k}|194Q"], amount=b["total"] - limit,
                         category="tds_194q", population=pop("sellers", len(run.purchases)))
            for k, b in sorted(run.purchases.items()) if b["total"] > limit]


@_rule("M10.TDS.STATEMENTS_LATE_OR_MISSING", "TDS statements missing, late or different from the books", "Quarterly statements entered by the auditor against their due dates and the tax the books show deducted.", "medium", ("ITA1961:S200_3",))
async def statements(ctx: RuleContext) -> list[FindingDraft]:
    out = []
    for r in m10(ctx).statements:
        problems = []
        if not r["entered"]:
            if Decimal(r["tds_per_books"]) > 0:
                problems.append("no statement is entered for this quarter although the books show tax deducted")
        else:
            if r["late_days"]:
                problems.append(f"filed {r['late_days']} day(s) after the due date {r['due_date']}")
            if r["difference"] is not None and abs(Decimal(r["difference"])) > SHORT_TOLERANCE:
                problems.append(f"tax reported {r['tds_reported']} differs from the books {r['tds_per_books']} by {r['difference']}")
            if r["includes_all_transactions"] in ("no", "partial"):
                problems.append(f"the statement is marked as not covering all transactions ({r['includes_all_transactions']})")
        if problems:
            out.append(FindingDraft(title=f"TDS statement {r['form']} {r['quarter']}: " + ("missing" if not r["entered"] else "needs review"), severity="medium",
                                    detail=f"{r['form']} {r['quarter']}: " + "; ".join(problems) + f". {REVIEW}", natural_keys=[f"statement:{r['form']}-{r['quarter']}"], amount=None,
                                    category="tds_statement", extra={**r, "clause_candidate": "34(b)"}, population=pop("quarterly statements", len(m10(ctx).statements))))
    return out


@_rule("M10.TDS.INTEREST_201_1A", "Estimated interest under Sec 201(1A)", "Estimated interest for tax not deducted (1 per cent a month or part) and deducted but not deposited (1.5 per cent), from the pack rates.", "low", ("ITA1961:S201_1A",))
async def interest(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    return [_group_draft(ctx, g, "Estimated interest under Sec 201(1A)", f"ESTIMATED interest {fmt(run.figures[(g.payee.key, g.section)]['interest'])} (not deducted {fmt(run.figures[(g.payee.key, g.section)]['interest_not_deducted'])}, "
                         f"not deposited in time {fmt(run.figures[(g.payee.key, g.section)]['interest_not_paid'])}); a part of a month counts as a month and the period runs to the year end where the default continues.",
                         "low", "tds_interest", run.figures[(g.payee.key, g.section)]["interest"], clause="34(c)")
            for g in run.groups if run.figures[(g.payee.key, g.section)]["interest"] > 0]


@_rule("M10.TDS.ALLOCATION_ESTIMATED", "Tax allocated across several lines of a voucher", "A voucher with several TDS lines carries one tax credit that was split in proportion to the amounts.", "info")
async def allocation_estimated(ctx: RuleContext) -> list[FindingDraft]:
    seen: dict[str, GroupOut] = {}
    for g in m10(ctx).groups:
        for o in g.events:
            if o.event.allocation_estimated:
                seen.setdefault(o.event.voucher_key, g)
    by_key = {v.key: v for v in m10(ctx).books.vouchers}
    return [FindingDraft(title="TDS allocated in proportion across the lines of a voucher", severity="info",
                         detail=f"Voucher {by_key[k].number} dated {by_key[k].day.isoformat()}: the tax credited was split in proportion to the payment lines because the ledgers do not say which section it belongs to. {REVIEW}",
                         natural_keys=[f"voucher:{k}"], amount=None, category="tds_allocation", evidence=[voucher_ev(ctx, by_key[k])], population=pop("vouchers with several TDS lines", len(seen)))
            for k in sorted(seen) if k in by_key]


@_rule("M10.TDS.NOT_APPLICABLE_NOTE", "Applicability of TDS to the client", "An individual or HUF client at or below the turnover limit of the preceding year need not deduct under 194A, 194C, 194H, 194I, 194J.", "info")
async def not_applicable_note(ctx: RuleContext) -> list[FindingDraft]:
    g = m10(ctx).gate
    if not g["blocked"]:
        return []
    return [FindingDraft(title="TDS under 194A, 194C, 194H, 194I and 194J does not apply to this client", severity="info",
                         detail=(f"The client is an {g['constitution']} with preceding-year {g['basis']} {fmt(Decimal(g['turnover']))}, which does not exceed {fmt(Decimal(g['limit']))}; the payee tables show these sections "
                                 f"as not applicable. Sections 194Q and 195 are still tested. {REVIEW}"), natural_keys=["m10:applicability_gate"], amount=None, category="tds_gate", extra=g, population=pop("client", 1))]


@_rule("M10.TDS.194A_THRESHOLD_REVIEW", "Interest payee category not recorded", "Interest above the Rs 10,000 default threshold but within the higher threshold of a bank or a senior citizen, for a payee whose category is not recorded.", "low",
       ("ITA1961:S194A",))
async def threshold_194a(ctx: RuleContext) -> list[FindingDraft]:
    run = m10(ctx)
    highest = max(run.params.threshold_194a.values(), default=ZERO)
    return [_group_draft(ctx, g, "Interest: payee category not recorded", f"the aggregate {fmt(g.base_total)} is above the default threshold but not above {fmt(highest)}, the highest threshold for a bank, post office or senior citizen; "
                         f"record the payee category in the mapping (payee_category) to apply the right threshold. The default Rs 10,000 is used until then.", "low", "tds_194a_category", g.base_total)
            for g in run.groups if g.section == "194A" and g.payee.payee_category == "unknown" and g.base_total > ZERO and g.deductible_total > ZERO and g.base_total <= highest]
