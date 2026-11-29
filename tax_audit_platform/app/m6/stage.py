"""Stage ``m6.scrutiny`` (M6 section 6): writes the cash summary, then runs the 24 rules of ``rules_*``."""
from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4.keys import TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m6 import helpers
from app.m6.keys import MODULE, STAGE
from app.models.m6 import CONTRA_HEAD, UNMAPPED_HEAD, M6CashSummary

ZERO = Decimal("0")


def cash_summary_rows(books: helpers.Books) -> list[dict]:
    """One row per (month, head): cash paid and received by the head of the counter ledger, plus cash <-> bank movements
    on the ``CONTRA`` row. Cash PAYMENTS and RECEIPTS here cover every cash voucher, whether or not a statutory rule flags it."""
    acc: dict[tuple[str, str], dict[str, Decimal]] = defaultdict(lambda: {"pay": ZERO, "rec": ZERO, "b2c": ZERO, "c2b": ZERO})
    vouchers: dict[tuple[str, str], set] = defaultdict(set)
    for v in books.vouchers:
        if not v.cash_lines:
            continue
        month = v.day.strftime("%Y-%m")
        if v.is_contra:
            cash_in = sum((l.debit for l in v.cash_lines), ZERO)
            cash_out = sum((l.credit for l in v.cash_lines), ZERO)
            if v.bank_lines and (cash_in or cash_out):
                acc[(month, CONTRA_HEAD)]["b2c"] += cash_in
                acc[(month, CONTRA_HEAD)]["c2b"] += cash_out
                vouchers[(month, CONTRA_HEAD)].add(v.id)
            continue
        for p in helpers.cash_payment_parts(v, books.ledgers):
            key = (month, p.line.ledger.head or UNMAPPED_HEAD)
            acc[key]["pay"] += p.amount
            vouchers[key].add(v.id)
        for p in helpers.cash_receipt_parts(v, books.ledgers):
            key = (month, p.line.ledger.head or UNMAPPED_HEAD)
            acc[key]["rec"] += p.amount
            vouchers[key].add(v.id)
    return [{"month": m, "head_code": h, "cash_payments": a["pay"], "cash_receipts": a["rec"], "bank_to_cash": a["b2c"], "cash_to_bank": a["c2b"],
             "voucher_count": len(vouchers[(m, h)])} for (m, h), a in sorted(acc.items())]


async def scrutiny_runner(ctx: StageContext) -> None:
    books = await helpers.load_books(ctx.db, ctx.snapshot_id, await ctx.mapping.entries(), ctx.engagement.fy_start)
    ctx.population._m6_books = books  # type: ignore[attr-defined]  # the rules reuse the loaded population
    await bulk_insert(ctx.write_db, M6CashSummary, [
        {"id": uuid.uuid4(), "firm_id": ctx.engagement.firm_id, "audit_run_id": ctx.audit_run_id, **r} for r in cash_summary_rows(books)])
    await ctx.write_db.commit()  # the rules read through the read-only session
    await run_stage_rules(ctx)


async def serialize_scrutiny(db, run_id):
    return await serialize_tables(db, run_id, [(M6CashSummary, ["month", "head_code"])])


define_stage(
    key=STAGE, module=MODULE, title="Transaction scrutiny", depends_on=[TRIAL_BALANCE], requires={"mapping_version": True}, runner=scrutiny_runner,
    serialize_outputs=serialize_scrutiny, output_tables=("m6_cash_summary",),
    description="Tests every voucher of the audit population: statutory cash and mode-of-payment limits (Sec 40A(3), 43(1), 269SS, 269T, 269ST), "
                "duplicates, round sums, weekend and holiday postings, back-dated or later-edited entries, narrations and expense-substance leads.",
)
