"""Run-pinned M4 read endpoints (section 10): rows of the output tables of one audit run, plus the
prior-year candidate helper. Money leaves as plain decimal strings."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.m4 import prior_year, queries
from app.m4.explorer import s
from app.m4.linking import link_ledgers
from app.m4.py_import import TEMPLATE_CSV
from app.models.m4 import (
    M4CashDayBalance, M4OpenBill, M4OpeningComparison, M4PartyBalance, M4StockSummary, M4StockTotals, M4TbLine, M4TbSummary,
)
from app.models.tenancy import Engagement
from app.services import input_service, scope

__all__ = ["TEMPLATE_CSV"]


def _row(obj: Any, money: tuple[str, ...] = (), skip: tuple[str, ...] = ("firm_id", "audit_run_id")) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in obj.__table__.columns:
        k = col.key
        if k in skip:
            continue
        v = getattr(obj, k)
        if k in money or hasattr(v, "quantize"):
            v = s(v)
        elif isinstance(v, uuid.UUID):
            v = str(v)
        elif hasattr(v, "isoformat"):
            v = v.isoformat()
        out[k] = v
    return out


async def trial_balance(db: AsyncSession, run_id: uuid.UUID, *, group_id: uuid.UUID | None, nature: str | None, search: str | None,
                        limit: int, offset: int) -> dict[str, Any]:
    cond = [M4TbLine.audit_run_id == run_id]
    if group_id:
        cond.append(M4TbLine.group_id == group_id)
    if nature:
        cond.append(M4TbLine.nature == nature)
    if search and search.strip():
        cond.append(M4TbLine.ledger_name.ilike(f"%{search.strip()}%"))
    total = (await db.execute(select(func.count()).select_from(M4TbLine).where(*cond))).scalar_one()
    rows = (await db.execute(select(M4TbLine).where(*cond).order_by(M4TbLine.ledger_key).limit(limit).offset(offset))).scalars().all()
    summary = (await db.execute(select(M4TbSummary).where(M4TbSummary.audit_run_id == run_id))).scalar_one_or_none()
    return {"items": [_row(r) for r in rows], "total": total, "limit": limit, "offset": offset,
            "summary": _row(summary) if summary else None}


async def opening_comparison(db: AsyncSession, run_id: uuid.UUID, status: str | None) -> dict[str, Any]:
    cond = [M4OpeningComparison.audit_run_id == run_id] + ([M4OpeningComparison.status == status] if status else [])
    rows = (await db.execute(select(M4OpeningComparison).where(*cond).order_by(
        M4OpeningComparison.status, M4OpeningComparison.cy_ledger_key, M4OpeningComparison.py_ledger_key))).scalars().all()
    return {"items": [_row(r) for r in rows]}


async def stock_summary(db: AsyncSession, run_id: uuid.UUID) -> dict[str, Any]:
    rows = (await db.execute(select(M4StockSummary).where(M4StockSummary.audit_run_id == run_id).order_by(M4StockSummary.item_key))).scalars().all()
    totals = (await db.execute(select(M4StockTotals).where(M4StockTotals.audit_run_id == run_id))).scalar_one_or_none()
    return {"items": [_row(r) for r in rows], "totals": _row(totals) if totals else None}


async def party_balances(db: AsyncSession, run_id: uuid.UUID, side: str | None, search: str | None) -> dict[str, Any]:
    cond = [M4PartyBalance.audit_run_id == run_id]
    if side:
        cond.append(M4PartyBalance.party_side == side)
    if search and search.strip():
        cond.append(M4PartyBalance.ledger_name.ilike(f"%{search.strip()}%"))
    rows = (await db.execute(select(M4PartyBalance).where(*cond).order_by(M4PartyBalance.party_side, M4PartyBalance.ledger_key))).scalars().all()
    return {"items": [_row(r) for r in rows]}


async def open_bills(db: AsyncSession, run_id: uuid.UUID, ledger_id: uuid.UUID | None, bucket: str | None) -> dict[str, Any]:
    cond = [M4OpenBill.audit_run_id == run_id]
    if ledger_id:
        cond.append(M4OpenBill.ledger_id == ledger_id)
    if bucket:
        cond.append(M4OpenBill.age_bucket == bucket)
    rows = (await db.execute(select(M4OpenBill).where(*cond).order_by(M4OpenBill.ledger_id, M4OpenBill.bill_date, M4OpenBill.bill_name))).scalars().all()
    return {"items": [_row(r) for r in rows]}


async def cash_days(db: AsyncSession, run_id: uuid.UUID, ledger_id: uuid.UUID | None, negative_only: bool) -> dict[str, Any]:
    cond = [M4CashDayBalance.audit_run_id == run_id]
    if ledger_id:
        cond.append(M4CashDayBalance.ledger_id == ledger_id)
    if negative_only:
        cond.append(M4CashDayBalance.closing_net < 0)
    rows = (await db.execute(select(M4CashDayBalance).where(*cond).order_by(M4CashDayBalance.ledger_key, M4CashDayBalance.day))).scalars().all()
    return {"items": [_row(r) for r in rows]}


# ------------------------------------------------------------------------------ prior-year candidates
async def prior_year_candidates(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    """Earlier engagements of the same client, the one M4 would use, and the ledgers still unlinked
    (help for filling ``prior_year.ledger_links``). Computed live from the active snapshots."""
    from app.services import snapshot_service

    eng = await scope.get_engagement(db, engagement_id, firm_id)
    earlier = (await db.execute(select(Engagement).where(
        Engagement.client_id == eng.client_id, Engagement.id != eng.id, Engagement.fy_end < eng.fy_start,
        Engagement.status != "archived").order_by(Engagement.fy_end.desc()))).scalars().all()
    candidates = [{"engagement_id": str(c.id), "fy_label": c.fy_label, "fy_start": c.fy_start.isoformat(), "fy_end": c.fy_end.isoformat(),
                   "has_active_snapshot": await snapshot_service.get_active_snapshot(db, c.id) is not None} for c in earlier]
    found = await prior_year.find_prior_engagement(db, eng)
    result: dict[str, Any] = {"candidates": candidates, "selected_engagement_id": str(found[0].id) if found else None,
                              "unlinked_prior_year": [], "unlinked_current_year": []}
    cy_snap = await snapshot_service.get_active_snapshot(db, eng.id)
    if found is None or cy_snap is None:
        return result
    listing = await input_service.list_inputs(db, firm_id, eng.id)
    manual_rows = prior_year.link_rows(next((i["value"] for i in listing["items"] if i["key"] == "prior_year.ledger_links"), None))
    manual = [(r["py_ledger_name"], r["cy_ledger_name"]) for r in manual_rows]
    py = [r for r in await queries.ledger_tb(db, found[1].id) if r.nature not in ("income", "expense") and r.closing_net != 0]
    cy = [r for r in await queries.ledger_tb(db, cy_snap.id) if r.nature not in ("income", "expense") and r.opening_net != 0]
    links = link_ledgers([r.key for r in py], [r.key for r in cy], manual)
    used = {v[0] for v in links.values() if v[0]}
    result["unlinked_prior_year"] = [{"ledger_name": r.name, "closing_net": s(r.closing_net)} for r in py if links[r.key][0] is None]
    result["unlinked_current_year"] = [{"ledger_name": r.name, "opening_net": s(r.opening_net)} for r in cy if r.key not in used]
    return result
