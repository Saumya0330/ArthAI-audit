"""Rules of stage ``m7.jet`` (M7 section 6.4). Findings are about the ENTRY, never about fraud: "entry with N risk characteristics
(SA 240) - examine support and authorisation". Every finding's population note repeats the reconciliation result."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m6.common import REVIEW, fmt, lead_severity, voucher_ev
from app.m6.helpers import Voucher
from app.m7.keys import STAGE
from app.m7.stage import JetRun

ZERO = Decimal("0")
ALL_INPUTS = ("m7.period_end_days", "m7.books_close_date", "m7.high_value_threshold", "m7.score_threshold", "m7.seldom_used_max_entries",
              "m7.rare_user_max_share_pct", "m7.reversal_window_days", "m7.benford_min_population", "m7.cluster_min_lines", "m7.authorised_journal_users",
              "m6.round_amount_multiple", "m6.round_amount_min", "m6.generic_narrations", "m6.weekly_offs", "m6.additional_holidays", "materiality.performance")
REFS = ("head:PL.*", "head:BS.*", "tag:cash", "tag:partner_capital", "tag:partner_current", "tag:loan_taken_*", "tag:fixed_asset", "tag:suspense")
SA = ("SA240", "SA330", "SA500", "SA230")


def jet(ctx: RuleContext) -> JetRun:
    return ctx.population._m7  # type: ignore[attr-defined]  # set by the stage runner


def population(ctx: RuleContext, what: str, count: int, amount: Decimal | None = None):
    from app.audit.context import PopulationInfo

    run = jet(ctx)
    return PopulationInfo(description=f"{what}; all voucher types of the audit population; {run.population_note}", count=count, amount=amount,
                          filters={"in_period": True, "is_cancelled": False, "is_optional": False, "population_reconciled": run.reconciliation["reconciled"]})


def largest(v: Voucher) -> Decimal:
    return max((l.amount for l in v.lines), default=ZERO)


def codes(ctx: RuleContext, v: Voucher) -> list[str]:
    return jet(ctx).analysis.attributes[v.id]


def _entry_draft(ctx: RuleContext, v: Voucher, title: str, severity: str | None, why: str, category: str, extra: dict[str, Any] | None = None) -> FindingDraft:
    attrs = codes(ctx, v)
    return FindingDraft(
        title=title, severity=severity,
        detail=(f"{v.type_name} voucher {v.number} dated {v.day.isoformat()} ({fmt(largest(v))} largest line) - {why} "
                f"Risk characteristics (SA 240): {', '.join(attrs) or 'none'}. Examine support and authorisation. {REVIEW}"),
        natural_keys=[f"voucher:{v.key}"], amount=largest(v), category=category, evidence=[voucher_ev(ctx, v, amount=largest(v))],
        extra={"attributes": attrs, "score": len(attrs), "population_reconciled": jet(ctx).reconciliation["reconciled"], **(extra or {})},
        population=population(ctx, "vouchers", 1, largest(v)))


@register_rule(rule_id="M7.JET.POPULATION_COMPLETENESS", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="high",
               title="Journal population does not reconcile to the trial balance",
               description="The sum of debits and credits (and the number) of the vouchers tested must equal the trial balance's period movement. Other M7 rules still run.")
async def population_completeness(ctx: RuleContext) -> list[FindingDraft]:
    r = jet(ctx).reconciliation
    if r["reconciled"]:
        return []
    return [FindingDraft(
        title="The vouchers tested do not reconcile to the trial balance",
        detail=(f"Vouchers tested: debits {r['population_debit']}, credits {r['population_credit']}, {r['voucher_count']} voucher(s) (direct count {r['counted_vouchers']}). "
                f"Trial balance period movement: debits {r['tb_debit']}, credits {r['tb_credit']}. Differences: {r['difference_debit']} debit, {r['difference_credit']} credit. "
                f"Every other result of this stage is flagged 'population not reconciled'. {REVIEW}"),
        natural_keys=["m7:population_completeness"], amount=max(abs(Decimal(r["difference_debit"])), abs(Decimal(r["difference_credit"]))), category="completeness",
        extra=r, population=population(ctx, "completeness test of the journal population", r["voucher_count"]))]


@register_rule(rule_id="M7.JET.HIGH_RISK_ENTRY", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="medium",
               title="Entries with several risk characteristics",
               description="Vouchers with at least the score threshold's number of SA 240 risk attributes; one finding per voucher. High when the score is two or more above the threshold.")
async def high_risk_entry(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    threshold = int(ctx.inputs.get("m7.score_threshold", 3))
    drafts = []
    for v in run.books.vouchers:
        score = len(run.analysis.attributes[v.id])
        if score >= threshold:
            drafts.append(_entry_draft(ctx, v, f"Entry with {score} risk characteristics", "high" if score >= threshold + 2 else "medium",
                                       f"it has {score} of the characteristics SA 240 lists for inappropriate entries (threshold {threshold}).", "high_risk_entry"))
    return drafts


@register_rule(rule_id="M7.JET.POST_CLOSING_ENTRIES", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="high",
               title="Entries recorded after the books were closed", description="Every voucher with the POST_CLOSING attribute, whatever its score; one finding per voucher.")
async def post_closing_entries(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    return [_entry_draft(ctx, v, "Entry recorded after the books close", None,
                         f"it was recorded after the books close date ({run.analysis.post_closing_method.replace('_', ' ')}).", "post_closing",
                         {"method": run.analysis.post_closing_method})
            for v in run.books.vouchers if "POST_CLOSING" in run.analysis.attributes[v.id]]


@register_rule(rule_id="M7.JET.PERIOD_END_MANUAL_HIGH_VALUE", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="high",
               title="Manual high-value journals at the period end", description="Journal vouchers that are dated in the period-end window and carry a high-value line.")
async def period_end_manual_high_value(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    need = {"MANUAL", "PERIOD_END", "HIGH_VALUE"}
    return [_entry_draft(ctx, v, "Manual high-value journal at the period end", None, "it is a journal, dated in the last days of the year, with a high-value line.", "period_end_manual")
            for v in run.books.vouchers if need <= set(run.analysis.attributes[v.id])]


@register_rule(rule_id="M7.JET.UNUSUAL_COMBINATIONS", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="medium",
               title="Unusual account combinations", description="Vouchers that debit and credit a pair of heads or tags from the unusual-combination catalogue; one finding per combination.")
async def unusual_combinations(ctx: RuleContext) -> list[FindingDraft]:
    from app.m7.defaults import load_combinations

    run = jet(ctx)
    desc = {c.code: c.description for c in load_combinations()}
    drafts = []
    for code, vs in sorted(run.analysis.combinations.items()):
        if not vs:
            continue
        total = sum((largest(v) for v in vs), ZERO)
        drafts.append(FindingDraft(
            title="Vouchers with an unusual account combination", severity=lead_severity(ctx, total, "medium"),
            detail=f"{len(vs)} voucher(s) post the combination '{desc.get(code, code)}' ({code}), together {fmt(total)}. Examine support and authorisation. {REVIEW}",
            natural_keys=[f"combination:{code}"], amount=total, category="unusual_combination", evidence=[voucher_ev(ctx, v, amount=largest(v)) for v in vs],
            extra={"combination": code, "description": desc.get(code), "voucher_count": len(vs)}, population=population(ctx, "vouchers", len(vs), total)))
    return drafts


@register_rule(rule_id="M7.JET.YEAR_END_REVERSALS", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="medium",
               title="Period-end entries reversed shortly after", description="Entries in the period-end window that an equal-and-opposite voucher reverses within the reversal window.")
async def year_end_reversals(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    drafts = []
    for v in run.books.vouchers:
        a = run.analysis.attributes[v.id]
        if "REVERSED" in a and "PERIOD_END" in a:
            rev = run.analysis.reversals[v.id]
            d = _entry_draft(ctx, v, "Period-end entry reversed shortly after", None,
                             f"an equal-and-opposite voucher ({rev.type_name} {rev.number}, dated {rev.day.isoformat()}) reverses it.", "year_end_reversal",
                             {"reversed_by": rev.key, "reversal_date": rev.day.isoformat()})
            d.evidence.append(voucher_ev(ctx, rev, role="related", amount=largest(rev)))
            drafts.append(d)
    return drafts


@register_rule(rule_id="M7.JET.SELDOM_USED_ACCOUNTS", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="low",
               title="Seldom-used accounts with high-value entries", description="Ledgers used in only a few entries of the year, one of which is at or above the high-value threshold; one finding per ledger.")
async def seldom_used_accounts(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    high = ctx.inputs.get("m7.high_value_threshold", Decimal("500000.00"))
    drafts = []
    for key, (led, n, vs) in sorted(run.analysis.seldom.items()):
        big = [v for v in vs if max((l.amount for l in v.lines if l.ledger.id == led.id), default=ZERO) >= high]
        if not big:
            continue
        top = max(max((l.amount for l in v.lines if l.ledger.id == led.id), default=ZERO) for v in big)
        drafts.append(FindingDraft(
            title="A seldom-used account carries a high-value entry",
            detail=f"Ledger '{led.name}' is touched by only {n} voucher(s) in the year; {len(big)} of them have a line of {fmt(high)} or more (largest {fmt(top)}). {REVIEW}",
            natural_keys=[f"ledger:{key}"], amount=top, category="seldom_used", evidence=[voucher_ev(ctx, v, amount=largest(v)) for v in vs],
            extra={"entries": n, "touch_count": n, "ledger": led.name, "involves_cash_or_bank": led.is_cash or led.is_bank, "first_entry": min(v.day for v in vs).isoformat(),
                   "last_entry": max(v.day for v in vs).isoformat(), "head_code": led.head},
            population=population(ctx, "vouchers touching seldom-used ledgers", n, top)))
    return drafts


@register_rule(rule_id="M7.JET.RARE_USER_ENTRIES", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="medium",
               title="Entries by users who rarely post", description="Entries made by a user with a very small share of the year's entries, or journals by a user outside the authorised list; one finding per user.")
async def rare_user_entries(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    by_user: dict[str, list[Voucher]] = defaultdict(list)
    for v in run.books.vouchers:
        if v.entered_by and ("RARE_USER" in run.analysis.attributes[v.id]):
            by_user[v.entered_by].append(v)
    drafts = []
    for user, vs in sorted(by_user.items()):
        share = run.analysis.rare_users.get(user)
        unauth = len(run.analysis.unauthorised_journal_users.get(user, []))
        reason = []
        if share is not None:
            reason.append(f"the user made {share}% of the year's entries")
        if unauth:
            reason.append(f"{unauth} journal(s) were posted by a user who is not on the authorised list")
        total = sum((largest(v) for v in vs), ZERO)
        drafts.append(FindingDraft(
            title="Entries by a user who rarely posts", detail=f"User '{user}': {len(vs)} entr{'y' if len(vs) == 1 else 'ies'}; {'; '.join(reason)}. {REVIEW}",
            natural_keys=[f"user:{user.casefold()}"], amount=total, category="rare_user", evidence=[voucher_ev(ctx, v, amount=largest(v)) for v in vs],
            extra={"user": user, "share_percent": str(share) if share is not None else None, "unauthorised_journals": unauth},
            population=population(ctx, "vouchers by user", len(vs), total)))
    return drafts


@register_rule(rule_id="M7.JET.BENFORD_FIRST_DIGIT", version="1.0.0", stage=STAGE, citations=("SA240", "SA520", "NIGRINI:BENFORD"), inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="info",
               title="First-digit distribution differs from Benford's law", description="Per head with enough lines: first-digit shares against Benford's, with the mean absolute deviation (MAD); a lead when MAD is above 0.015 (literature constant).")
async def benford_first_digit(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    by_key = {v.key: v for v in run.books.vouchers}
    drafts = []
    for head, t in sorted(run.analysis.benford.items()):
        if t.get("skipped") or t["conforms"]:
            continue
        digit = t["most_over_represented_digit"]
        row = t["digits"][digit - 1]
        vs = [by_key[k] for k in t["voucher_keys"]]
        drafts.append(FindingDraft(
            title="First-digit distribution differs from Benford's law", severity="info",
            detail=(f"Head {head}: {t['lines']} lines; MAD {t['mad']} is above the usual 0.015 limit. Digit {digit} appears in {float(row['observed']) * 100:.1f}% of lines "
                    f"against {float(row['expected']) * 100:.1f}% expected. This is an analytic lead only. {REVIEW}"),
            natural_keys=[f"head:{head}"], amount=None, category="benford", evidence=[voucher_ev(ctx, v) for v in vs],
            extra={"head_code": head, "mad": t["mad"], "lines": t["lines"], "digit": digit, "digits": t["digits"]},
            population=population(ctx, f"lines of ledgers mapped to {head}", t["lines"])))
    return drafts


@register_rule(rule_id="M7.JET.ENDING_DIGITS_CLUSTER", version="1.0.0", stage=STAGE, citations=SA, inputs=ALL_INPUTS, mapping_refs=REFS, default_severity="low",
               title="Round or patterned amounts cluster on a user or head", description="A user or head whose share of round / patterned lines is more than three times the population's share.")
async def ending_digits_cluster(ctx: RuleContext) -> list[FindingDraft]:
    run = jet(ctx)
    by_key = {v.key: v for v in run.books.vouchers}
    drafts = []
    for c in run.analysis.ending_clusters:
        vs = [by_key[k] for k in c["voucher_keys"]]
        drafts.append(FindingDraft(
            title=f"Round or patterned amounts cluster on one {c['kind']}",
            detail=(f"{c['kind'].capitalize()} '{c['key']}': {c['flagged']} of {c['lines']} lines ({float(c['share']) * 100:.1f}%) are round or end in a repeated / 999 pattern, "
                    f"against {float(c['population_share']) * 100:.1f}% across all lines. {REVIEW}"),
            natural_keys=[f"{c['kind']}:{str(c['key']).casefold()}"], amount=c["amount"], category="ending_digits", evidence=[voucher_ev(ctx, v) for v in vs],
            extra={k: c[k] for k in ("kind", "key", "lines", "flagged", "share", "population_share")}, population=population(ctx, f"lines by {c['kind']}", c["lines"], c["amount"])))
    return drafts
