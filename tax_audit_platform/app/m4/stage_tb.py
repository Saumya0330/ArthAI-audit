"""Stage ``m4.trial_balance`` (M4 section 8.1): re-perform the TB from voucher lines, write its output
tables, then run the stage's rules (``rules_tb``)."""
from __future__ import annotations

import uuid
from decimal import Decimal

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4 import queries
from app.m4.keys import MODULE, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.models.m4 import M4CashDayBalance, M4TbLine, M4TbSummary

ZERO = Decimal("0")


async def trial_balance_runner(ctx: StageContext) -> None:
    run_id, firm_id = ctx.audit_run_id, ctx.engagement.firm_id
    rows = await queries.ledger_tb(ctx.db, ctx.snapshot_id)
    groups = await queries.group_infos(ctx.db, ctx.snapshot_id)

    lines = [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "ledger_id": r.ledger_id,
        "ledger_name": r.name, "ledger_key": r.key, "group_id": r.group_id,
        "group_path": groups[r.group_id].path if r.group_id in groups else r.group_name, "nature": r.nature,
        "opening_debit": r.opening_debit, "opening_credit": r.opening_credit,
        "period_debit": r.period_debit, "period_credit": r.period_credit,
        "closing_debit": r.closing_debit, "closing_credit": r.closing_credit,
        "lpb_closing_net": r.lpb_closing_net, "optional_effect_net": r.optional_effect_net,
        "voucher_count": r.voucher_count, "last_voucher_date": r.last_voucher_date,
    } for r in rows]
    await bulk_insert(ctx.write_db, M4TbLine, lines)

    optional = await queries.optional_voucher_stats(ctx.db, ctx.snapshot_id)
    total = lambda col: sum((l[col] for l in lines), ZERO)  # noqa: E731
    opening_dr, opening_cr = total("opening_debit"), total("opening_credit")
    closing_dr, closing_cr = total("closing_debit"), total("closing_credit")
    await bulk_insert(ctx.write_db, M4TbSummary, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id,
        "opening_debit_total": opening_dr, "opening_credit_total": opening_cr,
        "period_debit_total": total("period_debit"), "period_credit_total": total("period_credit"),
        "closing_debit_total": closing_dr, "closing_credit_total": closing_cr,
        "opening_difference_net": opening_dr - opening_cr, "closing_net": closing_dr - closing_cr,
        "ledger_count": len(lines), "zero_activity_ledger_count": sum(1 for l in lines if l["voucher_count"] == 0),
        "optional_voucher_count": optional["count"], "optional_effect_total": optional["total"],
    }])

    cash_groups = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.CASH_GROUPS)
    cash_ledgers = {r.ledger_id for r in rows if r.group_id in cash_groups}
    days = await queries.cash_day_balances(ctx.db, ctx.snapshot_id, cash_ledgers)
    await bulk_insert(ctx.write_db, M4CashDayBalance, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "ledger_id": d.ledger_id,
        "ledger_key": d.ledger_key, "day": d.day, "opening_net": d.opening_net, "debit": d.debit, "credit": d.credit,
        "closing_net": d.closing_net} for d in days])

    await ctx.write_db.commit()  # rules read these tables through the read-only session
    await run_stage_rules(ctx)


async def serialize_tb(db, run_id):
    return await serialize_tables(db, run_id, [
        (M4TbLine, ["ledger_key"]), (M4TbSummary, []), (M4CashDayBalance, ["ledger_key", "day"])])


define_stage(
    key=TRIAL_BALANCE, module=MODULE, title="Trial balance & tie-outs",
    description="Re-performs the trial balance from voucher lines (audit population), reconciles it to the stored "
                "aggregates, and checks arithmetic: opening balances, suspense, cash, bank, bill and inventory lines.",
    depends_on=[], runner=trial_balance_runner, serialize_outputs=serialize_tb,
    output_tables=("m4_tb_line", "m4_tb_summary", "m4_cash_day_balance"),
)
