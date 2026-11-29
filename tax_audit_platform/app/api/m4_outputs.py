"""M4 stage-output endpoints (run-pinned) and the prior-year helpers."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.m4 import run_outputs as ro
from app.services import audit_run_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]

run_router = APIRouter()  # mounted under /audit-runs
engagement_router = APIRouter()  # mounted under /engagements
template_router = APIRouter()  # mounted under /m4


async def _run(db, firm_id, run_id) -> uuid.UUID:
    return (await audit_run_service.get_run(db, firm_id, run_id)).id  # 404 for another firm's run


@run_router.get("/{run_id}/m4/trial-balance")
async def trial_balance(run_id: uuid.UUID, db: Db, firm_id: Firm, group_id: uuid.UUID | None = None, nature: str | None = None,
                        search: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 100,
                        offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    return await ro.trial_balance(db, await _run(db, firm_id, run_id), group_id=group_id, nature=nature, search=search, limit=limit, offset=offset)


@run_router.get("/{run_id}/m4/opening-comparison")
async def opening_comparison(run_id: uuid.UUID, db: Db, firm_id: Firm, status: str | None = None) -> dict[str, Any]:
    return await ro.opening_comparison(db, await _run(db, firm_id, run_id), status)


@run_router.get("/{run_id}/m4/stock-summary")
async def stock_summary(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await ro.stock_summary(db, await _run(db, firm_id, run_id))


@run_router.get("/{run_id}/m4/party-balances")
async def party_balances(run_id: uuid.UUID, db: Db, firm_id: Firm, side: str | None = None, search: str | None = None) -> dict[str, Any]:
    return await ro.party_balances(db, await _run(db, firm_id, run_id), side, search)


@run_router.get("/{run_id}/m4/open-bills")
async def open_bills(run_id: uuid.UUID, db: Db, firm_id: Firm, ledger_id: uuid.UUID | None = None, bucket: str | None = None) -> dict[str, Any]:
    return await ro.open_bills(db, await _run(db, firm_id, run_id), ledger_id, bucket)


@run_router.get("/{run_id}/m4/cash-day-balances")
async def cash_day_balances(run_id: uuid.UUID, db: Db, firm_id: Firm, ledger_id: uuid.UUID | None = None,
                            negative_only: bool = False) -> dict[str, Any]:
    return await ro.cash_days(db, await _run(db, firm_id, run_id), ledger_id, negative_only)


@engagement_router.get("/{engagement_id}/prior-year/candidates")
async def prior_year_candidates(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await ro.prior_year_candidates(db, firm_id, engagement_id)


@template_router.get("/templates/prior-year-tb.csv")
async def prior_year_template() -> Response:
    return Response(ro.TEMPLATE_CSV, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="prior-year-tb.csv"'})
