"""Engagement endpoints (M1, firm-scoped since M2 T12). HTTP only."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.audit import ArchiveRequest
from app.schemas.common import Page
from app.schemas.engagement import EngagementCreate, EngagementResponse
from app.schemas.ingestion import IngestionJobStatus
from app.schemas.snapshot import SnapshotResponse
from app.schemas.upload import UploadListItem
from app.services import engagement_service, ingestion_service, snapshot_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]

router = APIRouter()


@router.post("", response_model=EngagementResponse, status_code=201)
async def create_engagement(body: EngagementCreate, db: Db, firm_id: Firm, actor: Actor):
    return await engagement_service.create_engagement(db, firm_id, body, actor)


@router.get("/{engagement_id}", response_model=EngagementResponse)
async def get_engagement(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await engagement_service.get_engagement(db, firm_id, engagement_id)


@router.get("/{engagement_id}/snapshots", response_model=list[SnapshotResponse])
async def list_snapshots(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await snapshot_service.list_snapshots(db, firm_id, engagement_id)


@router.get("/{engagement_id}/uploads", response_model=Page[UploadListItem])
async def list_uploads(engagement_id: uuid.UUID, db: Db, firm_id: Firm, limit: Limit = 50, offset: Offset = 0):
    return await ingestion_service.list_uploads(db, firm_id, engagement_id, limit, offset)


@router.get("/{engagement_id}/ingestion-jobs", response_model=Page[IngestionJobStatus])
async def list_ingestion_jobs(engagement_id: uuid.UUID, db: Db, firm_id: Firm, limit: Limit = 50, offset: Offset = 0):
    return await ingestion_service.list_jobs(db, firm_id, engagement_id, limit, offset)


@router.post("/{engagement_id}/archive", response_model=EngagementResponse)
async def archive_engagement(
    engagement_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor, body: ArchiveRequest | None = None
):
    """Lifecycle -> archived; a note is required when the engagement is in_audit / under_review."""
    return await engagement_service.archive_engagement(db, firm_id, engagement_id, body.note if body else None, actor)
