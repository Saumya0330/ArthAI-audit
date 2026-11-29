"""Issue disposition (firm-scoped since M2 T12)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.issue import DispositionRequest, IssueResponse
from app.services import issue_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

router = APIRouter()


@router.post("/{issue_id}/disposition", response_model=IssueResponse)
async def set_disposition(issue_id: uuid.UUID, body: DispositionRequest, db: Db, firm_id: Firm, actor_id: Actor):
    return await issue_service.set_disposition(db, firm_id, issue_id, body, actor_id)
