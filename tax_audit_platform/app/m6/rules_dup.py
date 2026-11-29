"""Duplicate rules of stage ``m6.scrutiny`` (M6 section 6.2): leads only, one finding per group of vouchers."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m6 import helpers
from app.m6.common import MATERIALITY, REVIEW, books, fmt, lead_severity, population, voucher_ev
from app.m6.helpers import Voucher
from app.m6.keys import STAGE

ZERO = Decimal("0")


def _group_draft(ctx: RuleContext, title: str, detail: str, vouchers: list[Voucher], keys: list[str], category: str, floor: str, what: str,
                 extra: dict | None = None) -> FindingDraft:
    vouchers = sorted(vouchers, key=lambda v: (v.day, v.seq))
    amount = vouchers[0].amount
    return FindingDraft(
        title=title, detail=f"{detail} {REVIEW}", natural_keys=sorted(keys), amount=amount, category=category, severity=lead_severity(ctx, amount, floor),
        evidence=[voucher_ev(ctx, v) for v in vouchers], extra={"voucher_count": len(vouchers), **(extra or {})},
        population=population(ctx, what, len(vouchers), sum((v.amount for v in vouchers), ZERO)))


@register_rule(rule_id="M6.DUP.EXACT", version="1.0.0", stage=STAGE, citations=("SA240", "SA500"), inputs=MATERIALITY, default_severity="medium",
               title="Exact duplicate vouchers", description="Vouchers with the same base type, date and the same set of (ledger, debit, credit) lines.")
async def dup_exact(ctx: RuleContext) -> list[FindingDraft]:
    groups: dict[tuple, list[Voucher]] = defaultdict(list)
    for v in (await books(ctx)).vouchers:
        groups[(v.base_type, v.day, tuple(sorted((l.ledger.key, l.debit, l.credit) for l in v.lines)))].append(v)
    return [_group_draft(ctx, "Vouchers that look exactly alike",
                         f"{len(g)} {g[0].base_type} vouchers dated {g[0].day.isoformat()} post identical lines (voucher amount {fmt(g[0].amount)}).",
                         g, [v.key for v in g], "dup_exact", "medium", "vouchers compared on base type, date and all lines")
            for _sig, g in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[1][0].seq)) if len(g) >= 2]


@register_rule(rule_id="M6.DUP.SAME_PARTY_AMOUNT", version="1.0.0", stage=STAGE, citations=("SA240", "SA500"), inputs=("m6.duplicate_window_days", *MATERIALITY),
               default_severity="low", title="Same party, same amount, close dates",
               description="Payment, Purchase or Journal vouchers for the same party and amount, with different voucher numbers, within the duplicate window.")
async def dup_same_party(ctx: RuleContext) -> list[FindingDraft]:
    window = int(ctx.inputs.get("m6.duplicate_window_days", 7))
    b = await books(ctx)
    names = {l.key: l.name for l in b.ledgers.values()}
    groups: dict[tuple, list[Voucher]] = defaultdict(list)
    for v in b.vouchers:
        if v.base_type not in ("Payment", "Purchase", "Journal"):
            continue
        person = helpers.counterparty(v, b.ledgers)
        if person is not None and v.amount > 0:
            groups[(person.key, v.base_type, v.amount)].append(v)
    drafts: list[FindingDraft] = []
    for (person_key, base, amount), vs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        cluster: list[Voucher] = []
        for v in sorted(vs, key=lambda x: (x.day, x.seq)) + [None]:  # type: ignore[list-item]
            if v is not None and cluster and (v.day - cluster[-1].day).days <= window:
                cluster.append(v)
                continue
            if len(cluster) >= 2 and len({c.number for c in cluster}) >= 2:
                drafts.append(_group_draft(
                    ctx, "The same amount was booked for one party more than once",
                    f"{len(cluster)} {base} vouchers for '{names[person_key]}' of {fmt(amount)} "
                    f"between {cluster[0].day.isoformat()} and {cluster[-1].day.isoformat()} (window {window} days).",
                    cluster, [f"party:{person_key}", f"amount:{amount}", f"first:{cluster[0].key}"], "dup_same_party", "low",
                    "payment, purchase and journal vouchers with an identifiable party", {"window_days": window}))
            cluster = [v] if v is not None else []
    return drafts


@register_rule(rule_id="M6.DUP.SUPPLIER_INVOICE_REF", version="1.0.0", stage=STAGE, citations=("SA240", "SA500"), inputs=MATERIALITY, default_severity="medium",
               title="One supplier invoice booked twice", description="Vouchers crediting the same supplier with the same invoice reference, or the same new bill name.")
async def dup_invoice_ref(ctx: RuleContext) -> list[FindingDraft]:
    b = await books(ctx)
    by_ref: dict[tuple[str, str], list[Voucher]] = defaultdict(list)
    by_bill: dict[tuple[str, str], list[Voucher]] = defaultdict(list)
    for v in b.vouchers:
        suppliers = {l.ledger.key: l for l in v.lines if l.credit > 0 and l.ledger.is_person and (l.ledger.is_creditor or l.ledger.party_type == "supplier")}
        ref = helpers.invoice_ref_key(v.reference)
        for key, line in suppliers.items():
            if ref:
                by_ref[(key, ref)].append(v)
            for bill in line.bills:
                if bill.bill_type == "new_ref":
                    by_bill[(key, bill.name)].append(v)
    drafts: list[FindingDraft] = []
    for basis, groups in (("invoice reference", by_ref), ("bill name", by_bill)):
        for (key, ident), vs in sorted(groups.items()):
            unique = {v.id: v for v in vs}
            if len(unique) >= 2:
                name = next(l.ledger.name for l in vs[0].lines if l.ledger.key == key)
                drafts.append(_group_draft(
                    ctx, "The same supplier invoice appears more than once",
                    f"{len(unique)} vouchers credit '{name}' with the same {basis} '{ident}'.", list(unique.values()),
                    [f"supplier:{key}", f"{'ref' if basis == 'invoice reference' else 'bill'}:{ident}"], "dup_invoice", "medium",
                    "vouchers crediting a supplier ledger", {"basis": basis}))
    return drafts
