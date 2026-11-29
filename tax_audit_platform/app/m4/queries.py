"""Shared SQL helpers (M4 sections 5 and 11). PUBLIC API for M5-M11 and the explorer: stage code and
explorer endpoints use the SAME functions so the numbers always agree. Changing a helper's behaviour
means bumping the version of every rule that uses it.

Conventions: money is ``Decimal``; "net" = debit - credit (debit positive); every query takes a
``snapshot_id`` and nothing else decides which data is read.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.aggregate_builder import ANNUAL_PERIOD_KEY, split_net

ZERO = Decimal("0")

# Reserved Tally groups used by name_key (M4 section 5).
CASH_GROUPS = ("cash-in-hand",)
BANK_GROUPS = ("bank accounts",)
DEBTOR_GROUPS = ("sundry debtors",)
CREDITOR_GROUPS = ("sundry creditors",)
STOCK_GROUPS = ("stock-in-hand",)
SUSPENSE_GROUPS = ("suspense a/c",)
CAPITAL_GROUPS = ("capital account",)


# ------------------------------------------------------------------------------ population
def population_sql(alias: str = "v", *, include_optional: bool = False, include_cancelled: bool = False) -> str:
    """The audit population (master C2) as a WHERE fragment; bind ``:snapshot_id``.

    Default = ``in_period AND NOT is_cancelled AND NOT is_optional``. The explorer's toggles relax
    the cancelled/optional parts only (never ``in_period``).
    """
    parts = [f"{alias}.snapshot_id = :snapshot_id", f"{alias}.in_period = true"]
    if not include_cancelled:
        parts.append(f"{alias}.is_cancelled = false")
    if not include_optional:
        parts.append(f"{alias}.is_optional = false")
    return " AND ".join(parts)


def audit_population_cte(name: str = "pop", *, include_optional: bool = False, include_cancelled: bool = False) -> str:
    """``pop AS (SELECT ...)`` CTE of population vouchers; bind ``:snapshot_id``."""
    return f"{name} AS (SELECT v.* FROM voucher v WHERE {population_sql('v', include_optional=include_optional, include_cancelled=include_cancelled)})"


# ------------------------------------------------------------------------------ group tree
@dataclass(frozen=True)
class GroupInfo:
    id: uuid.UUID
    name: str
    key: str
    parent_id: uuid.UUID | None
    nature: str | None
    path: str  # "Primary > Current Assets > Sundry Debtors"


async def group_infos(db: AsyncSession, snapshot_id: uuid.UUID) -> dict[uuid.UUID, GroupInfo]:
    rows = (await db.execute(
        text("SELECT id, name, name_key, parent_id, nature FROM ledger_group WHERE snapshot_id = :sid"),
        {"sid": snapshot_id})).all()
    by_id = {r.id: r for r in rows}
    cache: dict[uuid.UUID, str] = {}

    def path_of(gid: uuid.UUID) -> str:
        if gid in cache:
            return cache[gid]
        names, seen, cur = [], set(), gid
        while cur is not None and cur in by_id and cur not in seen:
            seen.add(cur)
            names.append(by_id[cur].name)
            cur = by_id[cur].parent_id
        cache[gid] = " > ".join(["Primary", *reversed(names)])
        return cache[gid]

    return {r.id: GroupInfo(r.id, r.name, r.name_key, r.parent_id, r.nature, path_of(r.id)) for r in rows}


async def group_subtree(db: AsyncSession, snapshot_id: uuid.UUID, name_keys: tuple[str, ...] | list[str]) -> set[uuid.UUID]:
    """Ids of the given reserved groups AND all their descendants (recursive CTE)."""
    rows = (await db.execute(
        text("""WITH RECURSIVE sub AS (
                    SELECT id FROM ledger_group WHERE snapshot_id = :sid AND name_key IN :keys
                  UNION
                    SELECT g.id FROM ledger_group g JOIN sub ON g.parent_id = sub.id WHERE g.snapshot_id = :sid)
                SELECT id FROM sub""").bindparams(bindparam("keys", expanding=True)),
        {"sid": snapshot_id, "keys": list(name_keys)})).all()
    return {r.id for r in rows}


# ------------------------------------------------------------------------------ trial balance
@dataclass
class TbRow:
    ledger_id: uuid.UUID
    name: str
    key: str
    group_id: uuid.UUID
    group_name: str
    nature: str | None
    is_bill_wise: bool
    credit_period_days: int | None
    opening_debit: Decimal
    opening_credit: Decimal
    period_debit: Decimal
    period_credit: Decimal
    voucher_count: int
    last_voucher_date: date | None
    lpb_closing_net: Decimal
    optional_effect_net: Decimal

    @property
    def opening_net(self) -> Decimal:
        return self.opening_debit - self.opening_credit

    @property
    def closing_net(self) -> Decimal:
        return self.opening_net + self.period_debit - self.period_credit

    @property
    def closing_debit(self) -> Decimal:
        return split_net(self.closing_net)[0]

    @property
    def closing_credit(self) -> Decimal:
        return split_net(self.closing_net)[1]


async def ledger_tb(
    db: AsyncSession, snapshot_id: uuid.UUID, *, include_optional: bool = False, include_cancelled: bool = False,
    group_ids: set[uuid.UUID] | None = None, ledger_ids: set[uuid.UUID] | None = None,
    search: str | None = None, nature: str | None = None,
) -> list[TbRow]:
    """Per-ledger opening / period movement / closing recomputed from voucher lines (never from M1's
    ``ledger_period_balance``, which is used ONLY for the reconciliation column ``lpb_closing_net``)."""
    pop = population_sql("v", include_optional=include_optional, include_cancelled=include_cancelled)
    where, params = ["l.snapshot_id = :snapshot_id"], {"snapshot_id": snapshot_id, "fy": ANNUAL_PERIOD_KEY}
    stmt_extra = []
    if group_ids is not None:
        where.append("l.group_id IN :group_ids")
        params["group_ids"] = list(group_ids) or [uuid.UUID(int=0)]
        stmt_extra.append(bindparam("group_ids", expanding=True))
    if ledger_ids is not None:
        where.append("l.id IN :ledger_ids")
        params["ledger_ids"] = list(ledger_ids) or [uuid.UUID(int=0)]
        stmt_extra.append(bindparam("ledger_ids", expanding=True))
    if search and search.strip():
        where.append("l.name ILIKE :search ESCAPE '\\'")
        params["search"] = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    if nature:
        where.append("g.nature = :nature")
        params["nature"] = nature
    sql = f"""
        WITH mov AS (
            SELECT vl.ledger_id, SUM(vl.debit) AS d, SUM(vl.credit) AS c,
                   COUNT(DISTINCT vl.voucher_id) AS n, MAX(v.voucher_date) AS last_date
            FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id
            WHERE {pop} GROUP BY vl.ledger_id),
        opt AS (
            SELECT vl.ledger_id, SUM(vl.debit) - SUM(vl.credit) AS net
            FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id
            WHERE v.snapshot_id = :snapshot_id AND v.in_period = true AND v.is_cancelled = false AND v.is_optional = true
            GROUP BY vl.ledger_id)
        SELECT l.id, l.name, l.name_key, l.group_id, g.name AS group_name, g.nature,
               COALESCE(l.is_bill_wise, false) AS is_bill_wise, l.credit_period_days,
               l.opening_debit, l.opening_credit,
               COALESCE(mov.d, 0) AS d, COALESCE(mov.c, 0) AS c, COALESCE(mov.n, 0) AS n, mov.last_date,
               COALESCE(lpb.closing_debit - lpb.closing_credit, 0) AS lpb_net, COALESCE(opt.net, 0) AS opt_net
        FROM ledger l
        JOIN ledger_group g ON g.id = l.group_id
        LEFT JOIN mov ON mov.ledger_id = l.id
        LEFT JOIN opt ON opt.ledger_id = l.id
        LEFT JOIN ledger_period_balance lpb
               ON lpb.ledger_id = l.id AND lpb.snapshot_id = l.snapshot_id AND lpb.period_key = :fy
        WHERE {' AND '.join(where)}
        ORDER BY l.name_key, l.id"""
    stmt = text(sql)
    for bp in stmt_extra:
        stmt = stmt.bindparams(bp)
    rows = (await db.execute(stmt, params)).all()
    return [
        TbRow(r.id, r.name, r.name_key, r.group_id, r.group_name, r.nature, r.is_bill_wise, r.credit_period_days,
              r.opening_debit, r.opening_credit, r.d, r.c, r.n, r.last_date, r.lpb_net, r.opt_net)
        for r in rows
    ]


# ------------------------------------------------------------------------------ cash day balances
@dataclass(frozen=True)
class CashDay:
    ledger_id: uuid.UUID
    ledger_key: str
    day: date
    opening_net: Decimal
    debit: Decimal
    credit: Decimal
    closing_net: Decimal


async def cash_day_balances(db: AsyncSession, snapshot_id: uuid.UUID, ledger_ids: set[uuid.UUID]) -> list[CashDay]:
    """Running balance per day for the given (cash) ledgers - ONLY days with movement."""
    if not ledger_ids:
        return []
    stmt = text(f"""
        WITH daily AS (
            SELECT vl.ledger_id, v.voucher_date AS day, SUM(vl.debit) AS d, SUM(vl.credit) AS c
            FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id
            WHERE {population_sql('v')} AND vl.ledger_id IN :ids
            GROUP BY vl.ledger_id, v.voucher_date)
        SELECT l.id AS ledger_id, l.name_key AS ledger_key, daily.day, daily.d, daily.c,
               (l.opening_debit - l.opening_credit)
                 + SUM(daily.d - daily.c) OVER (PARTITION BY daily.ledger_id ORDER BY daily.day) AS closing_net
        FROM daily JOIN ledger l ON l.id = daily.ledger_id
        ORDER BY l.name_key, daily.day""").bindparams(bindparam("ids", expanding=True))
    rows = (await db.execute(stmt, {"snapshot_id": snapshot_id, "ids": list(ledger_ids)})).all()
    return [CashDay(r.ledger_id, r.ledger_key, r.day, r.closing_net - (r.d - r.c), r.d, r.c, r.closing_net) for r in rows]


# ------------------------------------------------------------------------------ misc
async def optional_voucher_stats(db: AsyncSession, snapshot_id: uuid.UUID) -> dict[str, Any]:
    """Count and gross (debit) value of in-period, non-cancelled OPTIONAL vouchers."""
    row = (await db.execute(
        text("""SELECT COUNT(DISTINCT v.id) AS n, COALESCE(SUM(vl.debit), 0) AS total
                FROM voucher v LEFT JOIN voucher_line vl ON vl.voucher_id = v.id
                WHERE v.snapshot_id = :sid AND v.in_period = true AND v.is_cancelled = false AND v.is_optional = true"""),
        {"sid": snapshot_id})).one()
    return {"count": row.n, "total": row.total}
