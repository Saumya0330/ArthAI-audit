"""Snapshot activation and diff (firm-scoped since M2 T12)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.snapshot import SnapshotDiffResponse, SnapshotResponse
from app.services import snapshot_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

router = APIRouter()


@router.post("/{snapshot_id}/activate", response_model=SnapshotResponse)
async def activate(snapshot_id: uuid.UUID, db: Db, firm_id: Firm, actor_id: Actor):
    return await snapshot_service.activate_snapshot(db, firm_id, snapshot_id, actor_id)


@router.get("/{a}/diff/{b}", response_model=SnapshotDiffResponse)
async def diff(a: uuid.UUID, b: uuid.UUID, db: Db, firm_id: Firm):
    return await snapshot_service.diff_snapshots(db, firm_id, a, b)
