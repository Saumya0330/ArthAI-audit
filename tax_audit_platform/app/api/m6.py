"""M6 endpoints (M6 section 9): cash summary of a run and the holiday calendar. Findings use the M3 endpoints."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.m4.explorer import s as money
from app.m6 import defaults
from app.models.m6 import M6CashSummary
from app.services import audit_run_service
from app.services.errors import NotFoundError

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]

run_router = APIRouter()  # mounted under /audit-runs
calendar_router = APIRouter()  # mounted under /calendars


@run_router.get("/{run_id}/m6/cash-summary")
async def cash_summary(run_id: uuid.UUID, db: Db, firm_id: Firm, head: str | None = None, month: str | None = None) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)  # 404 for another firm's run
    q = select(M6CashSummary).where(M6CashSummary.audit_run_id == run.id)
    if head:
        q = q.where(M6CashSummary.head_code == head)
    if month:
        q = q.where(M6CashSummary.month == month)
    rows = (await db.execute(q.order_by(M6CashSummary.month, M6CashSummary.head_code))).scalars()
    return {"items": [{"month": r.month, "head_code": r.head_code, "cash_payments": money(r.cash_payments), "cash_receipts": money(r.cash_receipts),
                       "bank_to_cash": money(r.bank_to_cash), "cash_to_bank": money(r.cash_to_bank), "voucher_count": r.voucher_count} for r in rows]}


@calendar_router.get("/india/{year}")
async def india_calendar(year: int, firm_id: Firm) -> dict[str, Any]:
    cal = defaults.calendar_for(year)
    if cal is None:
        raise NotFoundError(f"No holiday calendar is loaded for {year}")
    return cal
