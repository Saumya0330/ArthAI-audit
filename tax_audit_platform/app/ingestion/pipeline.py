"""Top-level ingestion orchestrator (called by the Dramatiq worker or directly in tests).

Stages / job.status progression:
    queued → parsing → staging → resolving → loading → aggregating → checking → completed
                                                                     └→ failed (unrecoverable)

The *gate* (job.gate_result) is independent of job.status: a job can be ``completed`` with
``gate_result='fail'`` — it ran to the end and found blocking data-quality problems.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import ijson
from lxml import etree
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.ingestion.adapters import PARSER_VERSION, UnsupportedFormatError, detect_adapter
from app.ingestion.aggregate_builder import build_ledger_period_balances
from app.ingestion.canonical_loader import LoadContext, load_all
from app.ingestion.cleanup import reset_job_state
from app.ingestion.context import PipelineContext
from app.ingestion.control_totals import compute_control_totals
from app.ingestion.staging import write_staging_chunk
from app.models.source import DataSnapshot, IngestionJob, SourceFile
from app.models.tenancy import Engagement
from app.quality.codes import DQCode
from app.quality.engine import determine_gate, run_all_checks
from app.services.audit_service import record_audit
from app.storage.base import FileStore
from app.storage.local import LocalFileStore

log = logging.getLogger(__name__)

SNAPSHOT_STATUS_BY_GATE = {
    "pass": "ready",
    "pass_with_warnings": "ready_with_warnings",
    "fail": "failed",
}
_PARSE_ERRORS = (ijson.JSONError, etree.LxmlError, UnicodeDecodeError)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def read_file_head(path: Path, n: int = 8192) -> bytes:
    with open(path, "rb") as f:
        return f.read(n)


async def _set_status(job: IngestionJob, status: str, db: AsyncSession) -> None:
    job.status = status
    await db.commit()
    log.info("ingestion job %s -> %s", job.id, status)


async def _fail_job(
    job: IngestionJob, source_file: SourceFile, ctx: PipelineContext, db: AsyncSession,
    code: DQCode, message: str, *, context: dict | None = None,
) -> None:
    """Terminate a job that cannot produce a snapshot (unreadable / unsupported file)."""
    ctx.collector.add(code, message, context=context)
    issues = ctx.collector.pop(code)
    for issue in issues:
        db.add(issue)
    job.status = "failed"
    job.gate_result = "fail"
    job.counts = dict(ctx.record_counts)
    job.finished_at = _now()
    source_file.status = "failed"
    await db.commit()


async def run_ingestion_pipeline(
    job_id, db: AsyncSession, file_store: FileStore | None = None
) -> None:
    """Run all stages for one ingestion job. Safe to call again after a crash (idempotent)."""
    file_store = file_store or LocalFileStore(settings.file_storage_base)

    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id))
    ).scalar_one()
    if job.status == "completed":
        return
    source_file = await db.get(SourceFile, job.source_file_id)
    engagement = await db.get(Engagement, source_file.engagement_id)
    fy_start, fy_end = engagement.fy_start, engagement.fy_end
    engagement_id, firm_id = engagement.id, engagement.firm_id

    await reset_job_state(db, job_id)
    ctx = PipelineContext(job_id=job_id)
    job.started_at = _now()
    job.finished_at = None
    job.gate_result = None
    job.parser_version = PARSER_VERSION
    source_file.status = "ingesting"
    await _set_status(job, "parsing", db)

    snapshot: DataSnapshot | None = None
    snapshot_id = None  # plain local: ORM attributes are expired by rollback()
    try:
        # --- STAGE 1: validate & detect format ---------------------------------------------
        file_path = file_store.resolve(source_file.storage_uri)
        try:
            adapter = detect_adapter(read_file_head(file_path))
        except UnsupportedFormatError as exc:
            await _fail_job(job, source_file, ctx, db, DQCode.DQ001, str(exc))
            return
        job.adapter_profile = adapter.profile

        # --- STAGE 2: stream-parse → staging ------------------------------------------------
        await _set_status(job, "staging", db)
        buffer: list = []
        chunk_seq = 0
        record_counts: dict[str, int] = defaultdict(int)
        duplicates: dict[str, list[str]] = defaultdict(list)
        seen: set[str] = set()

        try:
            with open(file_path, "rb") as stream:
                for record in adapter.iter_records(stream):
                    rtype = record.record_type.value
                    record_counts[rtype] += 1
                    dedupe_key = f"{rtype}\x00{record.source_key}"
                    if dedupe_key in seen:
                        duplicates[rtype].append(record.source_key)
                        continue
                    seen.add(dedupe_key)
                    buffer.append(record)
                    if len(buffer) >= settings.ingestion_chunk_size:
                        await write_staging_chunk(job_id, chunk_seq, buffer, db)
                        buffer.clear()
                        chunk_seq += 1
                if buffer:
                    await write_staging_chunk(job_id, chunk_seq, buffer, db)
                    buffer.clear()
        except _PARSE_ERRORS as exc:
            ctx.record_counts = dict(record_counts)
            await _fail_job(
                job, source_file, ctx, db, DQCode.DQ001,
                f"The file could not be parsed completely ({type(exc).__name__}).",
                context={"error": str(exc)[:300]},
            )
            return
        del seen

        ctx.record_counts = dict(record_counts)
        ctx.duplicate_keys = dict(duplicates)
        if not record_counts:
            await _fail_job(job, source_file, ctx, db, DQCode.DQ001,
                            "The file contains no recognisable Tally records.")
            return

        # --- STAGE 3: create snapshot -------------------------------------------------------
        next_no = (
            await db.execute(
                select(func.coalesce(func.max(DataSnapshot.snapshot_no), 0))
                .where(DataSnapshot.engagement_id == engagement_id)
            )
        ).scalar_one() + 1
        snapshot = DataSnapshot(
            engagement_id=engagement_id, job_id=job_id, snapshot_no=next_no, status="building"
        )
        db.add(snapshot)
        await db.commit()
        snapshot_id = snapshot.id
        ctx.snapshot_id = snapshot_id

        # --- STAGE 4: resolve, normalise, load canonical ------------------------------------
        await _set_status(job, "resolving", db)
        load_ctx = LoadContext(
            job_id=job_id, snapshot_id=snapshot_id, db=db, collector=ctx.collector,
            fy_start=fy_start, fy_end=fy_end,
        )
        await _set_status(job, "loading", db)
        await load_all(load_ctx)
        await db.commit()

        # --- STAGE 5: aggregates ------------------------------------------------------------
        await _set_status(job, "aggregating", db)
        await build_ledger_period_balances(snapshot_id, db)
        await db.commit()

        # --- STAGE 6: data-quality checks ---------------------------------------------------
        await _set_status(job, "checking", db)
        issues = await run_all_checks(job_id, snapshot_id, db, ctx)
        gate = determine_gate(issues)
        await db.commit()

        # --- STAGE 7: control totals --------------------------------------------------------
        totals = await compute_control_totals(
            snapshot_id, db, job_id=job_id, parsed_counts=ctx.record_counts
        )

        # --- STAGE 8: finalise --------------------------------------------------------------
        snapshot.status = SNAPSHOT_STATUS_BY_GATE[gate]
        job.status = "completed"
        job.gate_result = gate
        job.counts = dict(ctx.record_counts)
        job.control_totals = totals.to_dict()
        job.finished_at = _now()
        source_file.status = "ingested" if gate != "fail" else "failed"
        record_audit(
            db, firm_id=firm_id, action="ingestion.completed", object_type="ingestion_job",
            object_id=job_id,
            detail={"gate_result": gate, "snapshot_id": str(snapshot_id),
                    "issue_count": len(issues)},
        )
        await db.commit()
        log.info("ingestion job %s finished: gate=%s", job_id, gate)

    except Exception as exc:
        # Unexpected failure. Never log row data — only the exception type.
        log.exception("ingestion job %s crashed (%s)", job_id, type(exc).__name__)
        await db.rollback()
        job = await db.get(IngestionJob, job_id)
        source_file = await db.get(SourceFile, job.source_file_id)
        job.status = "failed"
        job.gate_result = "fail"
        job.finished_at = _now()
        source_file.status = "failed"
        if snapshot_id is not None:
            snap = await db.get(DataSnapshot, snapshot_id)
            if snap is not None:
                snap.status = "failed"
        ctx.collector.add(
            DQCode.SYS001, f"Unexpected pipeline failure: {type(exc).__name__}",
            context={"error": str(exc)[:300] if settings.log_client_data else type(exc).__name__},
        )
        for issue in ctx.collector.pop(DQCode.SYS001):
            db.add(issue)
        await db.commit()
        raise
