"""Compute ``ledger_period_balance`` (monthly rows + one annual row) for a snapshot.

Balances are carried as a *net* figure (debit − credit) and split back into
closing_debit / closing_credit at the end, so exactly one side is ever non-zero.

Vouchers counted: ``in_period AND NOT is_cancelled`` (plan §6.6).
"""
from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.bulk import bulk_insert
from app.ingestion.normalizers import ZERO
from app.models.aggregates import LedgerPeriodBalance
from app.models.canonical import Ledger
from app.models.source import DataSnapshot
from app.models.tenancy import Engagement

ANNUAL_PERIOD_KEY = "FY"

_UPDATE_COLS = [
    "opening_debit", "opening_credit", "debit_total", "credit_total",
    "closing_debit", "closing_credit",
]

_MOVEMENT_SQL = text(
    """
    SELECT vl.ledger_id AS ledger_id,
           to_char(v.voucher_date, 'YYYY-MM') AS period_key,
           COALESCE(SUM(vl.debit), 0)  AS debit_total,
           COALESCE(SUM(vl.credit), 0) AS credit_total
    FROM voucher_line vl
    JOIN voucher v ON v.id = vl.voucher_id
    WHERE v.snapshot_id = :snapshot_id
      AND v.in_period = true AND v.is_cancelled = false
    GROUP BY vl.ledger_id, to_char(v.voucher_date, 'YYYY-MM')
    """
)


def month_keys(fy_start: date, fy_end: date) -> list[str]:
    """``['2024-04', '2024-05', …]`` from fy_start's month through fy_end's month."""
    keys: list[str] = []
    y, m = fy_start.year, fy_start.month
    while (y, m) <= (fy_end.year, fy_end.month):
        keys.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return keys


def split_net(net: Decimal) -> tuple[Decimal, Decimal]:
    """net (debit − credit) → (debit, credit) with at most one non-zero."""
    if net > 0:
        return net, ZERO
    if net < 0:
        return ZERO, -net
    return ZERO, ZERO


async def build_ledger_period_balances(snapshot_id: uuid.UUID, db: AsyncSession) -> None:
    """
    For every ledger in the snapshot write one row per month of the engagement FY plus one
    annual (``FY``) row. month₁ opening = ledger opening; monthₙ opening = monthₙ₋₁ closing.
    Re-running is safe (ON CONFLICT DO UPDATE).
    """
    fy = (
        await db.execute(
            select(Engagement.fy_start, Engagement.fy_end)
            .join(DataSnapshot, DataSnapshot.engagement_id == Engagement.id)
            .where(DataSnapshot.id == snapshot_id)
        )
    ).one()
    months = month_keys(fy.fy_start, fy.fy_end)

    movement: dict[tuple[uuid.UUID, str], tuple[Decimal, Decimal]] = {}
    for r in (await db.execute(_MOVEMENT_SQL, {"snapshot_id": snapshot_id})).all():
        movement[(r.ledger_id, r.period_key)] = (r.debit_total, r.credit_total)

    ledgers = (
        await db.execute(
            select(Ledger.id, Ledger.opening_debit, Ledger.opening_credit)
            .where(Ledger.snapshot_id == snapshot_id)
        )
    ).all()

    rows: list[dict] = []

    async def flush_rows() -> None:
        await bulk_insert(
            db, LedgerPeriodBalance, rows,
            on_conflict_update=(["snapshot_id", "ledger_id", "period_key"], _UPDATE_COLS),
        )
        rows.clear()

    for led in ledgers:
        opening_net = led.opening_debit - led.opening_credit
        running = opening_net
        total_d = total_c = ZERO

        for key in months:
            d, c = movement.get((led.id, key), (ZERO, ZERO))
            closing = running + d - c
            o_d, o_c = split_net(running)
            c_d, c_c = split_net(closing)
            rows.append({
                "id": uuid.uuid4(), "snapshot_id": snapshot_id, "ledger_id": led.id,
                "period_key": key,
                "opening_debit": o_d, "opening_credit": o_c,
                "debit_total": d, "credit_total": c,
                "closing_debit": c_d, "closing_credit": c_c,
            })
            total_d += d
            total_c += c
            running = closing

        o_d, o_c = split_net(opening_net)
        c_d, c_c = split_net(running)
        rows.append({
            "id": uuid.uuid4(), "snapshot_id": snapshot_id, "ledger_id": led.id,
            "period_key": ANNUAL_PERIOD_KEY,
            "opening_debit": o_d, "opening_credit": o_c,
            "debit_total": total_d, "credit_total": total_c,
            "closing_debit": c_d, "closing_credit": c_c,
        })
        if len(rows) >= 10_000:
            await flush_rows()

    await flush_rows()
    await db.flush()
