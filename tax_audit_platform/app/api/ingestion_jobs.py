"""Ingestion job status / report / issues (firm-scoped since M2 T12)."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.dependencies import get_current_user_id
from app.schemas.audit import BulkDispositionRequest, BulkDispositionResponse
from app.schemas.issue import DispositionRequest
from app.schemas.ingestion import IngestionJobStatus, IngestionReportResponse
from app.schemas.issue import IssueResponse
from app.services import ingestion_service, issue_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]

router = APIRouter()


@router.get("/{job_id}", response_model=IngestionJobStatus)
async def get_job(job_id: uuid.UUID, db: Db, firm_id: Firm):
    return await ingestion_service.get_job(db, firm_id, job_id)


@router.get("/{job_id}/report", response_model=IngestionReportResponse)
async def get_report(job_id: uuid.UUID, db: Db, firm_id: Firm):
    return await ingestion_service.get_report(db, firm_id, job_id)


@router.get("/{job_id}/issues", response_model=list[IssueResponse])
async def list_issues(
    job_id: uuid.UUID,
    db: Db,
    firm_id: Firm,
    severity: str | None = Query(None, pattern="^(blocking|warning|info)$"),
    code: str | None = None,
    limit: int = Query(1000, ge=1, le=5000),
    offset: int = Query(0, ge=0),
):
    return await issue_service.list_issues(
        db, firm_id, job_id, severity=severity, code=code, limit=limit, offset=offset
    )


@router.post("/{job_id}/issues/bulk-disposition", response_model=BulkDispositionResponse)
async def bulk_disposition(
    job_id: uuid.UUID, body: BulkDispositionRequest, db: Db, firm_id: Firm,
    actor_id: Annotated[uuid.UUID | None, Depends(get_current_user_id)],
):
    """Closes frontend gap G4: per-issue results; blocking issues still cannot be waived."""
    result = await issue_service.bulk_disposition(
        db, firm_id, job_id, DispositionRequest(disposition=body.disposition, note=body.note),
        issue_ids=body.issue_ids, severity=body.filter.severity if body.filter else None,
        code=body.filter.code if body.filter else None, actor_id=actor_id)
    return BulkDispositionResponse(**result)
