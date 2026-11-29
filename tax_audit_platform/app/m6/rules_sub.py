"""Substance leads of stage ``m6.scrutiny`` (M6 section 6.5): what an auditor would look at when reading expense ledgers."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m6 import helpers
from app.m6.common import MATERIALITY, REVIEW, books, fmt, lead_severity, population, voucher_ev
from app.m6.helpers import LedgerInfo, Voucher
from app.m6.keys import STAGE

ZERO = Decimal("0")
CASH_SHARE = Decimal("0.50")  # framework constant of M6.SUB.CASH_EXPENSE_CONCENTRATION


def _keywords(ctx: RuleContext, key: str, column: str) -> list[str]:
    return [r[column] for r in ctx.inputs.get(key, [])]


@register_rule(rule_id="M6.SUB.PERSONAL_EXPENSE", version="1.0.0", stage=STAGE, citations=("ITA1961:S37", "SA240"), inputs=("m6.personal_keywords", *MATERIALITY),
               mapping_refs=("head:PL.EXP.*",), default_severity="medium", title="Possible personal expenses",
               description="Lines on expense ledgers whose narration or ledger name contains a personal-expense keyword (whole-word match); one finding per ledger.")
async def personal_expense(ctx: RuleContext) -> list[FindingDraft]:
    words = _keywords(ctx, "m6.personal_keywords", "keyword")
    per: dict[str, tuple[LedgerInfo, list[tuple[Voucher, Decimal]], set[str]]] = {}
    for v in (await books(ctx)).vouchers:
        for l in v.lines:
            led = l.ledger
            if not led.is_expense or l.debit <= 0:
                continue
            hits = {w for w in words if helpers.has_phrase(v.narration, w) or helpers.has_phrase(led.name, w)}
            if hits:
                entry = per.setdefault(led.key, (led, [], set()))
                entry[1].append((v, l.debit))
                entry[2].update(hits)
    drafts = []
    for key, (led, items, hits) in sorted(per.items()):
        total = sum((a for _v, a in items), ZERO)
        drafts.append(FindingDraft(
            title="Possible personal expenses on an expense ledger", severity=lead_severity(ctx, total, "medium"),
            detail=f"Ledger '{led.name}' has {len(items)} debit(s) totalling {fmt(total)} whose narration or name mentions: {', '.join(sorted(hits))}. {REVIEW}",
            natural_keys=[f"ledger:{key}"], amount=total, category="personal_expense", evidence=[voucher_ev(ctx, v, amount=a) for v, a in items],
            extra={"keywords": sorted(hits), "count": len(items)}, population=population(ctx, "debits to expense ledgers", len(items), total)))
    return drafts


@register_rule(rule_id="M6.SUB.CAPITAL_IN_REVENUE", version="1.0.0", stage=STAGE, citations=("ITA1961:S37", "SA240"),
               inputs=("m6.capital_keywords", "m6.round_amount_min", *MATERIALITY), mapping_refs=("head:PL.EXP.OTHER",), default_severity="medium",
               title="Possible capital expenditure charged to revenue",
               description="Debits of at least the minimum to other-expense ledgers (repairs included) whose narration contains a capital keyword; one finding per ledger.")
async def capital_in_revenue(ctx: RuleContext) -> list[FindingDraft]:
    words = _keywords(ctx, "m6.capital_keywords", "keyword")
    minimum = ctx.inputs.get("m6.round_amount_min", Decimal("50000.00"))
    per: dict[str, tuple[LedgerInfo, list[tuple[Voucher, Decimal]], set[str]]] = {}
    for v in (await books(ctx)).vouchers:
        for l in v.lines:
            led = l.ledger
            if led.head != "PL.EXP.OTHER" or l.debit < minimum:
                continue
            hits = {w for w in words if helpers.has_phrase(v.narration, w)}
            if hits:
                entry = per.setdefault(led.key, (led, [], set()))
                entry[1].append((v, l.debit))
                entry[2].update(hits)
    drafts = []
    for key, (led, items, hits) in sorted(per.items()):
        total = sum((a for _v, a in items), ZERO)
        drafts.append(FindingDraft(
            title="Possible capital expenditure booked as a revenue expense", severity=lead_severity(ctx, total, "medium"),
            detail=f"Ledger '{led.name}' has {len(items)} debit(s) of {fmt(minimum)} or more totalling {fmt(total)} whose narration mentions: {', '.join(sorted(hits))}. {REVIEW}",
            natural_keys=[f"ledger:{key}"], amount=total, category="capital_in_revenue", evidence=[voucher_ev(ctx, v, amount=a) for v, a in items],
            extra={"keywords": sorted(hits), "count": len(items)}, population=population(ctx, "debits to other-expense ledgers", len(items), total)))
    return drafts


@register_rule(rule_id="M6.SUB.CASH_EXPENSE_CONCENTRATION", version="1.0.0", stage=STAGE, citations=("SA520",), inputs=("m6.round_amount_min",),
               mapping_refs=("head:PL.EXP.*", "tag:cash"), default_severity="info", title="Expense heads paid mostly in cash",
               description="Per expense head: cash payments are at least half of all debits and the total is at least the minimum. An analytic lead.")
async def cash_expense_concentration(ctx: RuleContext) -> list[FindingDraft]:
    minimum = ctx.inputs.get("m6.round_amount_min", Decimal("50000.00"))
    b = await books(ctx)
    total: dict[str, Decimal] = defaultdict(lambda: ZERO)
    cash: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for v in b.vouchers:
        for l in v.lines:
            if l.ledger.is_expense and l.debit > 0:
                total[l.ledger.head] += l.debit
        for p in helpers.cash_payment_parts(v, b.ledgers):
            if p.line.ledger.is_expense:
                cash[p.line.ledger.head] += p.amount
    drafts = []
    for head in sorted(total):
        if total[head] >= minimum and cash[head] >= total[head] * CASH_SHARE:
            share = (cash[head] * 100 / total[head]).quantize(Decimal("0.1"))
            drafts.append(FindingDraft(
                title="An expense head is paid mostly in cash",
                detail=f"Head {head}: cash payments {fmt(cash[head])} are {share}% of total debits {fmt(total[head])}. {REVIEW}",
                natural_keys=[f"head:{head}"], amount=cash[head], category="cash_concentration", severity="info",
                extra={"head_code": head, "cash": str(cash[head]), "total": str(total[head]), "share_percent": str(share)},
                population=population(ctx, f"debits to {head} ledgers", 0, total[head])))
    return drafts
