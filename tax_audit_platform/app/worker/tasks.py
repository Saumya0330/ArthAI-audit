"""Background tasks.

Run a worker with::

    dramatiq app.worker.tasks --processes 1 --threads 1
"""
import asyncio
import logging
import uuid

import dramatiq
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.audit.orchestrator import execute_run
from app.ingestion.pipeline import run_ingestion_pipeline
from app.worker import broker as _broker  # noqa: F401  (configures the broker first)

log = logging.getLogger(__name__)

ONE_HOUR_MS = 60 * 60 * 1000


async def _run(job_id: uuid.UUID) -> None:
    # A fresh engine per task: asyncio.run() creates a new event loop each time and asyncpg
    # connections are bound to the loop that opened them, so no pooling across tasks.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        async with factory() as session:
            await run_ingestion_pipeline(job_id, session)
    finally:
        await engine.dispose()


@dramatiq.actor(queue_name="ingestion", max_retries=2, time_limit=4 * ONE_HOUR_MS)
def ingest_file(job_id: str) -> None:
    """Run the M1 ingestion pipeline for one ``ingestion_job``."""
    log.info("worker picked up ingestion job %s", job_id)
    asyncio.run(_run(uuid.UUID(job_id)))


async def _run_audit(run_id: uuid.UUID) -> None:
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        await execute_run(run_id, factory)
    finally:
        await engine.dispose()


@dramatiq.actor(queue_name="audit", max_retries=1, time_limit=4 * ONE_HOUR_MS)
def run_audit(audit_run_id: str) -> None:
    """Execute one ``audit_run`` (M3 §9.3). A retried message for a finished run is a no-op."""
    log.info("worker picked up audit run %s", audit_run_id)
    asyncio.run(_run_audit(uuid.UUID(audit_run_id)))


async def _run_export(job_id: uuid.UUID) -> None:
    from app.dependencies import get_file_store  # noqa: PLC0415
    from app.services.export_service import run_export_job  # noqa: PLC0415

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        await run_export_job(job_id, factory, get_file_store())
    finally:
        await engine.dispose()


@dramatiq.actor(queue_name="export", max_retries=1, time_limit=2 * ONE_HOUR_MS)
def run_export(export_job_id: str) -> None:
    """Build one export job (M12 section 6.1). A retried message for a finished job is a no-op."""
    log.info("worker picked up export job %s", export_job_id)
    asyncio.run(_run_export(uuid.UUID(export_job_id)))


async def _run_agent(run_id: uuid.UUID) -> None:
    from app.agents.service import run_job  # noqa: PLC0415

    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        await run_job(run_id, factory)
    finally:
        await engine.dispose()


@dramatiq.actor(queue_name="agents", max_retries=0, time_limit=ONE_HOUR_MS)
def run_agent(agent_run_id: str) -> None:
    """Run one agent (M13 section 5). A message for a run that is not queued is a no-op; a failed run is recorded, never retried automatically (a retry would spend money again)."""
    log.info("worker picked up agent run %s", agent_run_id)
    asyncio.run(_run_agent(uuid.UUID(agent_run_id)))
