"""Stage ``m4.inventory`` (M4 section 8.3): quantity roll-forward per stock item and stock totals.

M4 never values stock. ``[VERIFY]`` Tally side convention: ``attrs.side = debit`` = inward,
``credit`` = outward; export closing fields are read from the stock item's ``CLOSINGBALANCE`` /
``CLOSINGVALUE`` (stored by M1 in ``stock_item.attrs``); closing value is read as a magnitude."""
from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select, text

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.ingestion.normalizers import normalize_name_key, parse_quantity
from app.m4 import queries
from app.m4.keys import INVENTORY, MODULE, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.models.canonical import StockItem
from app.models.m4 import M4StockSummary, M4StockTotals

ZERO = Decimal("0")


def _export_value(raw) -> Decimal | None:
    qty = parse_quantity(raw)
    return abs(qty) if qty is not None else None


async def inventory_runner(ctx: StageContext) -> None:
    run_id, firm_id = ctx.audit_run_id, ctx.engagement.firm_id
    items = list((await ctx.db.execute(select(StockItem).where(StockItem.snapshot_id == ctx.snapshot_id).order_by(StockItem.name))).scalars())
    stock_groups = await queries.group_subtree(ctx.db, ctx.snapshot_id, queries.STOCK_GROUPS)
    ledgers = await queries.ledger_tb(ctx.db, ctx.snapshot_id, group_ids=stock_groups) if stock_groups else []
    if not items and not ledgers:
        ctx.log.info("m4.inventory: no stock items and no stock-in-hand ledgers; stage skipped (info)")
        return

    moves = {r.stock_item_id: r for r in (await ctx.db.execute(text(f"""
        SELECT vil.stock_item_id,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'debit' THEN ABS(vil.qty) END), 0) AS in_qty,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'debit' THEN ABS(vil.amount) END), 0) AS in_val,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'credit' THEN ABS(vil.qty) END), 0) AS out_qty,
               COALESCE(SUM(CASE WHEN vil.attrs ->> 'side' = 'credit' THEN ABS(vil.amount) END), 0) AS out_val
        FROM voucher_inventory_line vil JOIN voucher v ON v.id = vil.voucher_id
        WHERE {queries.population_sql('v')} AND vil.stock_item_id IS NOT NULL GROUP BY vil.stock_item_id"""),
        {"snapshot_id": ctx.snapshot_id})).all()}

    rows, export_values = [], []
    for it in items:
        m = moves.get(it.id)
        in_q, in_v, out_q, out_v = (m.in_qty, m.in_val, m.out_qty, m.out_val) if m else (ZERO,) * 4
        attrs = it.attrs or {}
        export_qty = parse_quantity(attrs.get("CLOSINGBALANCE")) if attrs.get("CLOSINGBALANCE") not in (None, "") else None
        export_val = _export_value(attrs.get("CLOSINGVALUE")) if attrs.get("CLOSINGVALUE") not in (None, "") else None
        if export_val is not None:
            export_values.append(export_val)
        opening_qty = it.opening_qty or ZERO
        rows.append({
            "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "stock_item_id": it.id,
            "item_key": normalize_name_key(it.name), "item_name": it.name, "unit": it.unit,
            "opening_qty": opening_qty, "opening_value": it.opening_value or ZERO,
            "inward_qty": in_q, "inward_value": in_v, "outward_qty": out_q, "outward_value": out_v,
            "computed_closing_qty": opening_qty + in_q - out_q,
            "export_closing_qty": export_qty, "export_closing_value": export_val})
    await bulk_insert(ctx.write_db, M4StockSummary, rows)

    opening_items = sum((r["opening_value"] for r in rows), ZERO)
    opening_ledgers = sum((abs(l.opening_net) for l in ledgers), ZERO)
    closing_input = ctx.inputs.get("inventory.closing_stock_value")
    closing_export = sum(export_values, ZERO) if export_values else None
    both = closing_input is not None and closing_export is not None
    await bulk_insert(ctx.write_db, M4StockTotals, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id,
        "opening_per_items": opening_items, "opening_per_ledgers": opening_ledgers,
        "opening_difference": opening_items - opening_ledgers,
        "closing_per_input": closing_input, "closing_per_export": closing_export,
        "closing_difference": (closing_input - closing_export) if both else None}])
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_inv(db, run_id):
    return await serialize_tables(db, run_id, [(M4StockSummary, ["item_key"]), (M4StockTotals, [])])


define_stage(
    key=INVENTORY, module=MODULE, title="Inventory roll-forward",
    description="Rolls each stock item's quantity forward (opening + inward - outward), compares it with the export's "
                "closing figures and the stock-in-hand ledgers. Stock is never valued here.",
    depends_on=[TRIAL_BALANCE], runner=inventory_runner, serialize_outputs=serialize_inv,
    output_tables=("m4_stock_summary", "m4_stock_totals"),
)
