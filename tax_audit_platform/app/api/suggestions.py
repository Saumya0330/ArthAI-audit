"""Suggestions inbox (M3 §9.7, §10). Suggestions are created only by M13 code, never over HTTP."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.audit import AcceptRequest, RejectRequest, SuggestionOut
from app.schemas.common import Page
from app.services import suggestion_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

engagement_router = APIRouter()  # mounted at /engagements
router = APIRouter()  # mounted at /suggestions


@engagement_router.get("/{engagement_id}/suggestions", response_model=Page[SuggestionOut])
async def list_suggestions(
    engagement_id: uuid.UUID, db: Db, firm_id: Firm,
    kind: Annotated[str | None, Query(pattern="^(ledger_mapping|tax_tag|party_attribute|py_ledger_link|fs_adjustment|finding_lead|query_plan|draft_text|triage_rank)$")] = None,
    status: Annotated[str | None, Query(pattern="^(pending|accepted|rejected|superseded|expired)$")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await suggestion_service.list_suggestions(
        db, firm_id, engagement_id, kind=kind, status=status, limit=limit, offset=offset)
    return Page[SuggestionOut](items=[SuggestionOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.post("/{suggestion_id}/accept", response_model=SuggestionOut)
async def accept(suggestion_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor, body: AcceptRequest | None = None):
    body = body or AcceptRequest()
    return await suggestion_service.accept(db, firm_id, suggestion_id, edits=body.edits, note=body.note, actor_id=actor)


@router.post("/{suggestion_id}/reject", response_model=SuggestionOut)
async def reject(suggestion_id: uuid.UUID, body: RejectRequest, db: Db, firm_id: Firm, actor: Actor):
    return await suggestion_service.reject(db, firm_id, suggestion_id, note=body.note, actor_id=actor)
