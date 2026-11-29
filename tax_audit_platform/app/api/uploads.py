"""Upload + ingest-trigger endpoints (M1, firm-scoped since M2 T12).

The plan's table puts the upload at ``POST /engagements/{id}/uploads`` and the trigger at
``POST /uploads/{file_id}/ingest``; hence two routers, mounted under different prefixes.
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id, get_file_store
from app.schemas.upload import IngestRequest, IngestResponse, UploadResponse
from app.services import ingestion_service, upload_service
from app.storage.base import FileStore

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

# mounted at /api/v1/engagements
engagement_uploads_router = APIRouter()
# mounted at /api/v1/uploads
router = APIRouter()


@engagement_uploads_router.post("/{engagement_id}/uploads", response_model=UploadResponse, status_code=201)
async def upload_file(
    engagement_id: uuid.UUID,
    file: UploadFile,
    db: Db,
    firm_id: Firm,
    actor_id: Actor,
    file_store: FileStore = Depends(get_file_store),
):
    """Receive a Tally export file (SHA256-addressed; identical re-uploads -> 409)."""
    sf = await upload_service.receive_upload(db, file_store, firm_id, engagement_id, file, actor_id)
    return UploadResponse(file_id=sf.id, sha256=sf.sha256, size_bytes=sf.size_bytes)


@router.post("/{file_id}/ingest", response_model=IngestResponse, status_code=202)
async def ingest(file_id: uuid.UUID, db: Db, firm_id: Firm, actor_id: Actor, body: IngestRequest | None = None):
    """Queue the ingestion pipeline for an uploaded file."""
    job = await ingestion_service.start_ingestion(
        db, firm_id, file_id, force=bool(body and body.force), actor_id=actor_id
    )
    return IngestResponse(job_id=job.id)
