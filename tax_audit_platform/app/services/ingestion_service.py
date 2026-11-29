"""Orchestrates *starting* an ingestion and reading its status/report.
(The pipeline itself lives in ``app.ingestion.pipeline`` and runs in the worker.)"""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.adapters import PARSER_VERSION
from app.models.source import IngestionJob, SourceFile
from app.models.staging import IngestionIssue
from app.schemas.common import Page
from app.schemas.ingestion import IngestionJobStatus, IngestionReportResponse
from app.schemas.upload import LatestJob, UploadListItem
from app.services.audit_service import record_audit
from app.services import scope
from app.services.errors import ConflictError, ServiceUnavailableError

log = logging.getLogger(__name__)

_IN_FLIGHT = ("queued", "parsing", "staging", "resolving", "loading", "aggregating", "checking")


def enqueue_ingestion(job_id: uuid.UUID) -> None:
    """Hand the job to the background worker. Isolated so tests can replace it."""
    from app.worker.tasks import ingest_file  # lazy: importing configures the broker

    ingest_file.send(str(job_id))


async def start_ingestion(
    db: AsyncSession,
    firm_id: uuid.UUID,
    source_file_id: uuid.UUID,
    *,
    force: bool = False,
    actor_id: uuid.UUID | None = None,
) -> IngestionJob:
    source_file = await scope.get_source_file(db, source_file_id, firm_id)
    if source_file.kind != "tally_export":
        raise ConflictError("Only Tally exports can be ingested; this file is an input document")

    statuses = (
        await db.execute(select(IngestionJob.status).where(IngestionJob.source_file_id == source_file_id))
    ).scalars().all()
    if any(s in _IN_FLIGHT for s in statuses):
        raise ConflictError("An ingestion for this file is already in progress")
    if "completed" in statuses and not force:
        raise ConflictError("This file has already been ingested; pass force=true to ingest it again")

    job = IngestionJob(
        source_file_id=source_file_id,
        adapter_profile="pending",  # set by the pipeline once the format is detected
        parser_version=PARSER_VERSION,
        status="queued",
    )
    db.add(job)
    await db.flush()
    record_audit(
        db, firm_id=source_file.firm_id, actor_id=actor_id, action="ingestion.queued",
        object_type="ingestion_job", object_id=job.id, detail={"force": force},
    )
    await db.commit()
    await db.refresh(job)

    try:
        enqueue_ingestion(job.id)
    except Exception as exc:  # broker down: don't leave a job that will never run
        log.error("could not enqueue ingestion job %s (%s)", job.id, type(exc).__name__)
        job.status = "failed"
        await db.commit()
        raise ServiceUnavailableError("Background queue unavailable; please retry shortly") from exc
    return job


async def get_job(db: AsyncSession, firm_id: uuid.UUID, job_id: uuid.UUID) -> IngestionJob:
    return await scope.get_job(db, job_id, firm_id)


async def get_report(db: AsyncSession, firm_id: uuid.UUID, job_id: uuid.UUID) -> IngestionReportResponse:
    job = await get_job(db, firm_id, job_id)
    if job.gate_result is None:
        raise ConflictError("Ingestion job has not finished yet")

    rows = (
        await db.execute(
            select(IngestionIssue.severity, func.count())
            .where(IngestionIssue.job_id == job_id)
            .group_by(IngestionIssue.severity)
        )
    ).all()
    summary = {"blocking": 0, "warning": 0, "info": 0}
    summary.update({sev: n for sev, n in rows})

    duration = (
        (job.finished_at - job.started_at).total_seconds() if job.started_at and job.finished_at else None
    )
    return IngestionReportResponse(
        job_id=job.id,
        status=job.status,
        gate_result=job.gate_result,
        counts=job.counts or {},
        control_totals=job.control_totals or {},
        issue_summary=summary,
        duration_seconds=duration,
    )


async def list_uploads(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, limit: int, offset: int
) -> Page[UploadListItem]:
    """Source files of an engagement, newest first, each with its latest job (closes gap G2)."""
    await scope.get_engagement(db, engagement_id, firm_id)
    total = (
        await db.execute(select(func.count()).select_from(SourceFile).where(
            SourceFile.engagement_id == engagement_id, SourceFile.kind == "tally_export"))
    ).scalar_one()
    files = (
        await db.execute(
            select(SourceFile).where(SourceFile.engagement_id == engagement_id, SourceFile.kind == "tally_export")
            .order_by(SourceFile.uploaded_at.desc(), SourceFile.id).limit(limit).offset(offset)
        )
    ).scalars().all()

    latest: dict[uuid.UUID, IngestionJob] = {}
    if files:
        jobs = (
            await db.execute(
                select(IngestionJob).where(IngestionJob.source_file_id.in_([f.id for f in files]))
                .order_by(IngestionJob.started_at.asc().nulls_last(), IngestionJob.id)
            )
        ).scalars().all()
        for j in jobs:  # ascending, so later (more recent / queued) jobs overwrite earlier ones
            latest[j.source_file_id] = j
    items = [
        UploadListItem(
            file_id=f.id, filename=f.filename, size_bytes=f.size_bytes, sha256=f.sha256,
            uploaded_at=f.uploaded_at, status=f.status,
            latest_job=(
                LatestJob(id=latest[f.id].id, status=latest[f.id].status, gate_result=latest[f.id].gate_result)
                if f.id in latest else None
            ),
        )
        for f in files
    ]
    return Page[UploadListItem](items=items, total=total, limit=limit, offset=offset)


async def list_jobs(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, limit: int, offset: int
) -> Page[IngestionJobStatus]:
    """All ingestion jobs of an engagement, newest first (closes gap G2)."""
    await scope.get_engagement(db, engagement_id, firm_id)
    cond = (SourceFile.engagement_id == engagement_id,)
    total = (
        await db.execute(
            select(func.count()).select_from(IngestionJob)
            .join(SourceFile, SourceFile.id == IngestionJob.source_file_id).where(*cond)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            select(IngestionJob).join(SourceFile, SourceFile.id == IngestionJob.source_file_id).where(*cond)
            .order_by(IngestionJob.started_at.desc().nulls_first(), IngestionJob.id).limit(limit).offset(offset)
        )
    ).scalars().all()
    return Page[IngestionJobStatus](
        items=[IngestionJobStatus.model_validate(j) for j in rows], total=total, limit=limit, offset=offset
    )
