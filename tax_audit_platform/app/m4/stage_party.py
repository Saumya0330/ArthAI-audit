"""Stage ``m4.party_balances`` (M4 section 8.4): open bills and ageing for debtors and creditors."""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select, text

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4 import bills as B
from app.m4 import queries
from app.m4.keys import MODULE, PARTY_BALANCES, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.models.canonical import Ledger
from app.models.m4 import M4OpenBill, M4PartyBalance

ZERO = Decimal("0")


def _opening_bills(attrs: dict | None, opening_net: Decimal) -> list[B.OpeningBill]:
    """Opening bill detail from the ledger master (``BILLALLOCATIONS.LIST``, ``[VERIFY]``); signed like the ledger."""
    raw = (attrs or {}).get("BILLALLOCATIONS.LIST")
    if not raw or opening_net == 0:
        return []
    out = []
    sign = 1 if opening_net > 0 else -1
    for b in raw if isinstance(raw, list) else [raw]:
        try:
            amount = abs(Decimal(str(b.get("OPENINGBALANCE") or b.get("AMOUNT") or "0")))
        except Exception:  # noqa: BLE001 - malformed amount: fall back to the single opening bill
            return []
        day = None
        if b.get("BILLDATE"):
            from app.ingestion.normalizers import parse_tally_date

            day = parse_tally_date(b["BILLDATE"])
        days = int(b["BILLCREDITPERIOD"]) if str(b.get("BILLCREDITPERIOD") or "").isdigit() else None
        out.append(B.OpeningBill(str(b.get("NAME") or "Opening bill"), sign * amount, day, days))
    return out


async def party_balances_runner(ctx: StageContext) -> None:
    run_id, firm_id = ctx.audit_run_id, ctx.engagement.firm_id
    fy_end, opening_date = ctx.engagement.fy_end, ctx.engagement.fy_start - timedelta(days=1)
    buckets = ctx.inputs.get("m4.ageing_buckets")
    debtors = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.DEBTOR_GROUPS)
    creditors = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.CREDITOR_GROUPS)
    tb = [r for r in await queries.ledger_tb(ctx.db, ctx.snapshot_id) if r.group_id in debtors or r.group_id in creditors]
    attrs = {l.id: l.attrs for l in (await ctx.db.execute(select(Ledger).where(Ledger.snapshot_id == ctx.snapshot_id))).scalars()}

    allocations: dict = {}
    for r in (await ctx.db.execute(text(f"""
        SELECT vl.ledger_id, ba.bill_name, ba.bill_type, ba.amount, ba.credit_period_days,
               (vl.debit > 0) AS is_debit, v.voucher_date
        FROM bill_allocation ba JOIN voucher_line vl ON vl.id = ba.voucher_line_id JOIN voucher v ON v.id = vl.voucher_id
        WHERE {queries.population_sql('v')}
        ORDER BY v.voucher_date, v.voucher_number, v.tally_guid, vl.line_no, ba.bill_name"""), {"snapshot_id": ctx.snapshot_id})).all():
        net = r.amount if r.is_debit else -r.amount
        allocations.setdefault(r.ledger_id, []).append(B.BillLine(r.bill_name, r.bill_type, net, r.voucher_date, r.credit_period_days))

    movements: dict = {}
    for r in (await ctx.db.execute(text(f"""
        SELECT vl.ledger_id, vl.debit, vl.credit, v.voucher_date, v.voucher_number, vt.name AS vtype
        FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id JOIN voucher_type vt ON vt.id = v.voucher_type_id
        WHERE {queries.population_sql('v')}
        ORDER BY v.voucher_date, v.voucher_number, v.tally_guid, vl.line_no"""), {"snapshot_id": ctx.snapshot_id})).all():
        movements.setdefault(r.ledger_id, []).append(r)

    party_rows, bill_rows = [], []
    for led in tb:
        side = "receivable" if led.group_id in debtors else "payable"
        closing = led.closing_net
        if led.is_bill_wise:
            res = B.billwise_bills(_opening_bills(attrs.get(led.ledger_id), led.opening_net),
                                   allocations.get(led.ledger_id, []), led.opening_net, opening_date)
            open_bills, advance, on_account = res.bills, res.advance_net, res.on_account_net
            outstanding = res.outstanding_net
        else:
            moves = [B.Movement(m.voucher_date, i, m.debit or m.credit, "dr" if m.debit > 0 else "cr", f"{m.vtype} {m.voucher_number}")
                     for i, m in enumerate(movements.get(led.ledger_id, [])) if (m.debit or m.credit) > 0]
            open_bills = B.fifo_open_bills(closing, moves, opening_date)
            advance = on_account = ZERO
            outstanding = closing
        party_rows.append({
            "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "ledger_id": led.ledger_id,
            "ledger_key": led.key, "ledger_name": led.name, "party_side": side, "is_bill_wise": bool(led.is_bill_wise),
            "closing_net": closing, "billwise_outstanding_net": outstanding, "advance_net": advance, "on_account_net": on_account,
            "unallocated_net": closing - outstanding - advance - on_account})
        for b in open_bills:
            age = B.age_days(b, fy_end)
            bill_rows.append({
                "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "ledger_id": led.ledger_id, "bill_name": b.name,
                "bill_date": b.bill_date, "due_date": B.due_date(b.bill_date, b.credit_days, led.credit_period_days) if b.age_known else None,
                "credit_period_days": b.credit_days if b.credit_days is not None else led.credit_period_days,
                "original_amount": b.original, "settled_amount": b.settled, "outstanding_amount": b.outstanding,
                "side": b.side, "age_days": age, "age_bucket": B.bucket_label(age, buckets), "origin": b.origin})
    await bulk_insert(ctx.write_db, M4PartyBalance, party_rows)
    await bulk_insert(ctx.write_db, M4OpenBill, bill_rows)
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_party(db, run_id):
    return await serialize_tables(db, run_id, [(M4PartyBalance, ["ledger_key"]), (M4OpenBill, ["bill_name", "bill_date", "side", "outstanding_amount"])])


define_stage(
    key=PARTY_BALANCES, module=MODULE, title="Party balances & ageing",
    description="Builds open bills for sundry debtors and creditors (bill-wise where the ledger is bill-wise, otherwise "
                "FIFO against the closing balance) and ages them at the financial year end.",
    depends_on=[TRIAL_BALANCE], runner=party_balances_runner, serialize_outputs=serialize_party,
    output_tables=("m4_party_balance", "m4_open_bill"),
)

_ = date  # (kept for type clarity of bill dates)
