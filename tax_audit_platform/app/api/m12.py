"""M12 endpoints (M12 section 8): review dashboard, stage sign-offs, transitions, review notes, export jobs and downloads."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id, get_file_store
from app.services import export_service, review_service
from app.services.errors import InvalidRequestError
from app.storage.base import FileStore

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]
Store = Annotated[FileStore, Depends(get_file_store)]

engagement_router = APIRouter()  # /engagements
note_router = APIRouter()  # /review-notes
job_router = APIRouter()  # /export-jobs
artifact_router = APIRouter()  # /export-artifacts


@engagement_router.get("/{engagement_id}/review")
async def review(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await review_service.dashboard(db, firm_id, engagement_id)


@engagement_router.post("/{engagement_id}/review/stages/{stage_key}/prepare")
async def prepare(engagement_id: uuid.UUID, stage_key: str, db: Db, firm_id: Firm, user_id: User, body: dict[str, Any] | None = None) -> dict[str, Any]:
    return await review_service.prepare_stage(db, firm_id, engagement_id, stage_key, user_id, (body or {}).get("note"))


@engagement_router.post("/{engagement_id}/review/stages/{stage_key}/review")
async def review_stage(engagement_id: uuid.UUID, stage_key: str, db: Db, firm_id: Firm, user_id: User, body: dict[str, Any] | None = None) -> dict[str, Any]:
    return await review_service.review_stage(db, firm_id, engagement_id, stage_key, user_id, body or {})


@engagement_router.post("/{engagement_id}/transitions")
async def transition(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    to = body.get("to")
    if to not in ("under_review", "signed_off", "in_audit"):
        raise InvalidRequestError("to must be under_review, signed_off or in_audit")
    return await review_service.transition(db, firm_id, engagement_id, user_id, to, body.get("note"))


@engagement_router.get("/{engagement_id}/review-notes")
async def list_notes(engagement_id: uuid.UUID, db: Db, firm_id: Firm, status: str | None = None, object_type: str | None = None) -> list[dict[str, Any]]:
    return await review_service.list_notes(db, firm_id, engagement_id, status, object_type)


@engagement_router.post("/{engagement_id}/review-notes", status_code=201)
async def create_note(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await review_service.create_note(db, firm_id, engagement_id, user_id, body)


@note_router.patch("/{note_id}")
async def patch_note(note_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await review_service.patch_note(db, firm_id, note_id, user_id, body)


@engagement_router.post("/{engagement_id}/exports", status_code=202)
async def start_export(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    job = await export_service.start_export(db, firm_id, engagement_id, user_id, body.get("type"), body.get("options"))
    return {"export_job_id": str(job.id), "status": job.status, "draft": job.is_draft}


@engagement_router.get("/{engagement_id}/exports")
async def list_exports(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    return await export_service.list_jobs(db, firm_id, engagement_id)


@job_router.get("/{job_id}")
async def get_job(job_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await export_service.get_job(db, firm_id, job_id)


@artifact_router.get("/{artifact_id}/download")
async def download(artifact_id: uuid.UUID, db: Db, firm_id: Firm, store: Store) -> FileResponse:
    path, art = await export_service.artifact_file(db, firm_id, artifact_id, store)
    return FileResponse(path, media_type=art.media_type, filename=art.filename)
