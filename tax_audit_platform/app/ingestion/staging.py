"""Staging writer: RawRecords → ``source_record`` (idempotent) + ``ingestion_chunk`` bookkeeping."""
from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.bulk import bulk_insert
from app.ingestion.adapters.base import RawRecord
from app.ingestion.normalizers import sha256_dict
from app.models.source import IngestionChunk
from app.models.staging import SourceRecord


async def write_staging_chunk(
    job_id: uuid.UUID,
    chunk_seq: int,
    records: Sequence[RawRecord],
    db: AsyncSession,
) -> None:
    """
    Write a batch of RawRecords to ``source_record`` with idempotency.

    Uses INSERT ... ON CONFLICT (job_id, record_type, source_key) DO NOTHING, so a retried
    chunk can never create duplicates.
    """
    types = {r.record_type.value for r in records}
    chunk = IngestionChunk(
        job_id=job_id,
        seq=chunk_seq,
        record_type=next(iter(types)) if len(types) == 1 else "mixed",
        first_offset=records[0].byte_offset if records else 0,
        last_offset=records[-1].byte_offset if records else 0,
        record_count=len(records),
        status="processing",
        attempts=1,
    )
    db.add(chunk)

    rows = [
        {
            "id": uuid.uuid4(),
            "job_id": job_id,
            "record_type": r.record_type.value,
            "source_key": r.source_key,
            "source_seq": r.source_seq,
            "byte_offset": r.byte_offset,
            "payload": r.payload,
            "payload_sha256": sha256_dict(r.payload),
        }
        for r in records
    ]
    try:
        await bulk_insert(
            db, SourceRecord, rows,
            on_conflict_do_nothing=["job_id", "record_type", "source_key"],
        )
        chunk.status = "done"
    except Exception as exc:
        chunk.status = "failed"
        chunk.last_error = str(exc)[:500]
        await db.commit()
        raise
    await db.commit()


async def count_staged_by_type(job_id: uuid.UUID, db: AsyncSession) -> dict[str, int]:
    from sqlalchemy import func

    result = await db.execute(
        select(SourceRecord.record_type, func.count())
        .where(SourceRecord.job_id == job_id)
        .group_by(SourceRecord.record_type)
    )
    return {rtype: n for rtype, n in result.all()}
