"""M8 endpoints (M8 section 8): statements, notes, tie-outs, line drill-down and the audit-adjustment register."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.services import fs_adjustment_service, statements_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

run_router = APIRouter()  # mounted under /audit-runs
engagement_router = APIRouter()  # mounted under /engagements
adjustment_router = APIRouter()  # mounted under /fs-adjustments


@run_router.get("/{run_id}/m8/statements")
async def statements(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await statements_service.statements(db, firm_id, run_id)


@run_router.get("/{run_id}/m8/notes")
async def notes(run_id: uuid.UUID, db: Db, firm_id: Firm, include_suppressed: Annotated[bool, Query()] = False) -> list[dict[str, Any]]:
    return await statements_service.notes(db, firm_id, run_id, include_suppressed)


@run_router.get("/{run_id}/m8/notes/{code}")
async def note(run_id: uuid.UUID, code: str, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await statements_service.note(db, firm_id, run_id, code)


@run_router.get("/{run_id}/m8/tie-outs")
async def tie_outs(run_id: uuid.UUID, db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    return await statements_service.tie_outs(db, firm_id, run_id)


@run_router.get("/{run_id}/m8/lines/{line_code}/drill")
async def drill(run_id: uuid.UUID, line_code: str, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await statements_service.drill(db, firm_id, run_id, line_code)


@engagement_router.get("/{engagement_id}/fs-adjustments")
async def list_adjustments(engagement_id: uuid.UUID, db: Db, firm_id: Firm, status: str | None = None, history: bool = False) -> list[dict[str, Any]]:
    return await fs_adjustment_service.list_adjustments(db, firm_id, engagement_id, status, history)


@engagement_router.post("/{engagement_id}/fs-adjustments", status_code=201)
async def create_adjustment(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await fs_adjustment_service.create(db, firm_id, engagement_id, user_id, body)


@adjustment_router.patch("/{adjustment_id}")
async def update_adjustment(adjustment_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await fs_adjustment_service.update(db, firm_id, adjustment_id, user_id, body)


@adjustment_router.post("/{adjustment_id}/decide")
async def decide_adjustment(adjustment_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await fs_adjustment_service.decide(db, firm_id, adjustment_id, user_id, body)
