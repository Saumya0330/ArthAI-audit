"""Pattern rules of stage ``m6.scrutiny`` (M6 section 6.3): aggregated per ledger / day to keep noise down."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m4.common import severity_by_materiality
from app.m6 import defaults
from app.m6.common import MATERIALITY, REVIEW, books, fmt, lead_severity, population, voucher_ev
from app.m6.helpers import LedgerInfo, Voucher
from app.m6.keys import STAGE

ZERO = Decimal("0")
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")  # date.weekday() order
ROUND_SKIP_TAGS = ("fixed_deposit", "advance_tax", "drawings")  # plus any loan_* / partner_* tag


def _round_skipped(l: LedgerInfo) -> bool:
    return bool(set(ROUND_SKIP_TAGS) & l.tags) or any(t.startswith(("loan_", "partner_")) for t in l.tags)


@register_rule(rule_id="M6.PAT.ROUND_AMOUNTS", version="1.0.0", stage=STAGE, citations=("SA520", "SA240"),
               inputs=("m6.round_amount_min", "m6.round_amount_multiple"), default_severity="info",
               mapping_refs=("head:PL.*", "tag:loan_*", "tag:partner_*", "tag:drawings", "tag:fixed_deposit", "tag:advance_tax"),
               title="Round-sum postings", description="Lines on expense, income or party ledgers of at least the minimum that are an exact multiple of the round amount.")
async def round_amounts(ctx: RuleContext) -> list[FindingDraft]:
    minimum, multiple = ctx.inputs.get("m6.round_amount_min", Decimal("50000.00")), ctx.inputs.get("m6.round_amount_multiple", Decimal("1000.00"))
    per: dict[str, tuple[LedgerInfo, list[tuple[Voucher, Decimal]]]] = {}
    for v in (await books(ctx)).vouchers:
        for l in v.lines:
            led = l.ledger
            if not ((led.head and led.head.startswith("PL.")) or led.is_person) or _round_skipped(led) or l.amount < minimum or multiple <= 0:
                continue
            if l.amount % multiple == 0:
                per.setdefault(led.key, (led, []))[1].append((v, l.amount))
    drafts = []
    for key, (led, items) in sorted(per.items()):
        total = sum((a for _v, a in items), ZERO)
        drafts.append(FindingDraft(
            title="Round-sum postings on a ledger",
            detail=f"Ledger '{led.name}' has {len(items)} posting(s) of {fmt(minimum)} or more that are exact multiples of {fmt(multiple)}, totalling {fmt(total)}. {REVIEW}",
            natural_keys=[f"ledger:{key}"], amount=total, category="round_amounts", severity="info", evidence=[voucher_ev(ctx, v, amount=a) for v, a in items],
            extra={"count": len(items), "multiple": str(multiple), "minimum": str(minimum)},
            population=population(ctx, "lines on expense, income and party ledgers", len(items), total)))
    return drafts


@register_rule(rule_id="M6.PAT.WEEKEND_HOLIDAY", version="1.0.0", stage=STAGE, citations=("SA240",), inputs=("m6.weekly_offs", "m6.additional_holidays"),
               default_severity="info", title="Vouchers dated on weekly offs or holidays",
               description="All vouchers dated on a weekly off or a holiday (national calendar plus the additional holidays the auditor entered); one finding per day.")
async def weekend_holiday(ctx: RuleContext) -> list[FindingDraft]:
    offs = {row["weekday"] for row in ctx.inputs.get("m6.weekly_offs", [])}
    b = await books(ctx)
    holidays = defaults.holiday_map({v.day.year for v in b.vouchers}, ctx.inputs.get("m6.additional_holidays", []))
    per_day: dict[date, list[Voucher]] = defaultdict(list)
    for v in b.vouchers:
        if WEEKDAYS[v.day.weekday()] in offs or v.day in holidays:
            per_day[v.day].append(v)
    drafts = []
    for day, vs in sorted(per_day.items()):
        reason = f"holiday: {holidays[day]}" if day in holidays else f"weekly off ({WEEKDAYS[day.weekday()]})"
        total = sum((v.amount for v in vs), ZERO)
        drafts.append(FindingDraft(
            title="Vouchers dated on a weekly off or holiday",
            detail=f"{len(vs)} voucher(s) totalling {fmt(total)} are dated {day.isoformat()}, a {reason}. {REVIEW}",
            natural_keys=[f"day:{day.isoformat()}"], amount=total, category="weekend_holiday", severity="info", evidence=[voucher_ev(ctx, v) for v in vs],
            extra={"reason": reason, "voucher_count": len(vs)}, population=population(ctx, "all vouchers", len(vs), total, day=day.isoformat())))
    return drafts


@register_rule(rule_id="M6.PAT.LARGE_TRANSACTIONS", version="1.0.0", stage=STAGE, citations=("SA320", "SA240"), inputs=("m6.large_txn_threshold", *MATERIALITY),
               default_severity="medium", title="Large transactions", description="Vouchers whose largest line is at or above the large-transaction threshold; one finding per voucher.")
async def large_transactions(ctx: RuleContext) -> list[FindingDraft]:
    threshold = ctx.inputs.get("m6.large_txn_threshold", Decimal("500000.00"))
    drafts = []
    for v in (await books(ctx)).vouchers:
        biggest = max((l.amount for l in v.lines), default=ZERO)
        if biggest < threshold:
            continue
        top = sorted(v.lines, key=lambda l: (-l.amount, l.line_no))[:5]
        drafts.append(FindingDraft(
            title="A voucher with a large line", severity=severity_by_materiality(ctx, biggest, "medium"),
            detail=f"{v.type_name} voucher {v.number} dated {v.day.isoformat()} has a line of {fmt(biggest)}, at or above the threshold of {fmt(threshold)}. {REVIEW}",
            natural_keys=[f"voucher:{v.key}"], amount=biggest, category="large_transaction", evidence=[voucher_ev(ctx, v, amount=biggest)],
            extra={"threshold": str(threshold), "top_items": [{"ledger": l.ledger.name, "amount": str(l.amount), "side": "Dr" if l.debit else "Cr"} for l in top]},
            population=population(ctx, "all vouchers", 1, biggest)))
    return drafts


@register_rule(rule_id="M6.PAT.REVENUE_LEDGER_REVERSALS", version="1.0.0", stage=STAGE, citations=("SA240", "SA500"), inputs=MATERIALITY, default_severity="low",
               mapping_refs=("head:PL.REV.*", "head:PL.EXP.*", "tag:provision"), title="Postings against the natural direction of a revenue or expense ledger",
               description=("Debits to revenue ledgers outside a Credit Note, or credits to expense ledgers outside a Debit Note or a journal that reverses earlier debits "
                            "of the same ledger or a provision. Credit notes, debit notes and reversals that are allowed are NOT dropped silently: they are listed in a "
                            "separate info finding per ledger."))
async def revenue_reversals(ctx: RuleContext) -> list[FindingDraft]:
    wrong: dict[str, tuple[LedgerInfo, list[tuple[Voucher, Decimal, str]]]] = {}
    noted: dict[str, tuple[LedgerInfo, list[tuple[Voucher, Decimal, str]]]] = {}
    debits_so_far: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for v in (await books(ctx)).vouchers:
        touches_provision = any("provision" in l.ledger.tags for l in v.lines)
        for l in v.lines:
            led = l.ledger
            if led.is_revenue and l.debit > 0:
                bucket, why = (noted, "credit note") if v.base_type == "Credit Note" else (wrong, "debit to a revenue ledger")
                bucket.setdefault(led.key, (led, []))[1].append((v, l.debit, why))
            elif led.is_expense and l.credit > 0:
                if v.base_type == "Debit Note":
                    noted.setdefault(led.key, (led, []))[1].append((v, l.credit, "debit note"))
                elif v.base_type in ("Journal", "Reversing Journal") and debits_so_far[led.key] >= l.credit:
                    noted.setdefault(led.key, (led, []))[1].append((v, l.credit, "journal reversing earlier debits of the ledger"))
                elif v.base_type in ("Journal", "Reversing Journal") and touches_provision:
                    noted.setdefault(led.key, (led, []))[1].append((v, l.credit, "journal against a provision (possibly of an earlier year)"))
                else:
                    wrong.setdefault(led.key, (led, []))[1].append((v, l.credit, "credit to an expense ledger"))
            if led.is_expense:
                debits_so_far[led.key] += l.debit
    drafts = []
    for key, (led, items) in sorted(wrong.items()):
        total = sum((a for _v, a, _w in items), ZERO)
        drafts.append(FindingDraft(
            title="Postings against the natural direction of a ledger", severity=lead_severity(ctx, total, "low"),
            detail=f"Ledger '{led.name}' has {len(items)} {items[0][2]} posting(s) totalling {fmt(total)} outside the voucher types that normally carry them. {REVIEW}",
            natural_keys=[f"ledger:{key}"], amount=total, category="reversal_direction", evidence=[voucher_ev(ctx, v, amount=a) for v, a, _w in items],
            extra={"count": len(items)}, population=population(ctx, "lines on revenue and expense ledgers", len(items), total)))
    for key, (led, items) in sorted(noted.items()):
        total = sum((a for _v, a, _w in items), ZERO)
        kinds = sorted({w for _v, _a, w in items})
        drafts.append(FindingDraft(
            title="Credit notes, debit notes or reversals netted on a ledger", severity="info",
            detail=(f"Ledger '{led.name}' has {len(items)} posting(s) totalling {fmt(total)} against its normal direction that were accepted as: {', '.join(kinds)}. "
                    f"They are listed so that adjustments (rate, quantity, tax) are not netted out of sight. {REVIEW}"),
            natural_keys=[f"ledger:{key}", "noted"], amount=total, category="reversal_noted", evidence=[voucher_ev(ctx, v, amount=a) for v, a, _w in items],
            extra={"count": len(items), "kinds": kinds}, population=population(ctx, "allowed reversals and credit / debit notes", len(items), total)))
    return drafts
