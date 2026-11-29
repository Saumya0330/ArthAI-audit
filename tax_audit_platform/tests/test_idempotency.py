"""Idempotency / resume tests (needs PostgreSQL)."""
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.ingestion.adapters.base import RawRecord, RecordType
from app.ingestion.pipeline import run_ingestion_pipeline
from app.ingestion.staging import write_staging_chunk
from app.models.canonical import Ledger, Voucher
from app.models.source import DataSnapshot, IngestionChunk
from app.models.staging import SourceRecord
from tests import factories as f

GOLDEN = Path(__file__).parent / "golden_files"
pytestmark = pytest.mark.db


async def test_staging_chunk_twice_creates_no_duplicates(db_session, file_store):
    eng = await f.make_engagement(db_session)
    _sf, job = await f.make_source_file_and_job(db_session, file_store, eng, b"x")
    records = [
        RawRecord(RecordType.LEDGER, f"k{i}", i, {"NAME": f"L{i}"}, i * 10) for i in range(5)
    ]
    await write_staging_chunk(job.id, 0, records, db_session)
    await write_staging_chunk(job.id, 0, records, db_session)  # a retried chunk

    n = (await db_session.execute(select(func.count()).select_from(SourceRecord).where(SourceRecord.job_id == job.id))).scalar_one()
    chunks = (await db_session.execute(select(IngestionChunk).where(IngestionChunk.job_id == job.id))).scalars().all()
    assert n == 5
    assert len(chunks) == 2 and all(c.status == "done" and c.record_count == 5 for c in chunks)
    assert (chunks[0].first_offset, chunks[0].last_offset, chunks[0].record_type) == (0, 40, "ledger")


async def test_ingesting_same_file_twice_gives_same_hash_and_new_snapshot(db_session, file_store):
    eng = await f.make_engagement(db_session)
    content = (GOLDEN / "minimal_valid.xml").read_bytes()
    sf, job1 = await f.make_source_file_and_job(db_session, file_store, eng, content)
    await run_ingestion_pipeline(job1.id, db_session, file_store)
    job2 = await f.make_job(db_session, sf)
    await run_ingestion_pipeline(job2.id, db_session, file_store)
    await db_session.refresh(job1)
    await db_session.refresh(job2)

    assert job1.control_totals["canonical_content_hash"] == job2.control_totals["canonical_content_hash"]
    snaps = (await db_session.execute(select(DataSnapshot).order_by(DataSnapshot.snapshot_no))).scalars().all()
    assert [s.snapshot_no for s in snaps] == [1, 2]
    # snapshots are isolated: each owns its own 8 vouchers
    for s in snaps:
        assert (await db_session.execute(select(func.count()).select_from(Voucher).where(Voucher.snapshot_id == s.id))).scalar_one() == 8


async def test_rerunning_a_completed_job_is_a_noop(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    await run_ingestion_pipeline(job.id, db_session, file_store)
    assert (await db_session.execute(select(func.count()).select_from(DataSnapshot))).scalar_one() == 1


async def test_crash_then_resume_converges_to_clean_state(db_session, file_store, monkeypatch):
    import app.ingestion.pipeline as pipeline

    eng = await f.make_engagement(db_session)
    content = (GOLDEN / "minimal_valid.xml").read_bytes()
    _sf, job = await f.make_source_file_and_job(db_session, file_store, eng, content)

    real_load_all = pipeline.load_all

    async def boom(ctx):
        await real_load_all(ctx)  # half the work is already in the DB…
        raise RuntimeError("simulated worker crash")

    monkeypatch.setattr(pipeline, "load_all", boom)
    with pytest.raises(RuntimeError):
        await run_ingestion_pipeline(job.id, db_session, file_store)
    await db_session.refresh(job)
    assert job.status == "failed" and job.gate_result == "fail"
    snap = (await db_session.execute(select(DataSnapshot))).scalar_one()
    assert snap.status == "failed"
    assert [i.code for i in await f.issues_of(db_session, job.id)] == ["SYS001"]

    # …resume (Dramatiq retry): same job id, real loader
    monkeypatch.setattr(pipeline, "load_all", real_load_all)
    await run_ingestion_pipeline(job.id, db_session, file_store)
    await db_session.refresh(job)

    assert job.status == "completed" and job.gate_result == "pass"
    snaps = (await db_session.execute(select(DataSnapshot))).scalars().all()
    assert len(snaps) == 1 and snaps[0].status == "ready"  # the failed attempt was purged
    assert (await db_session.execute(select(func.count()).select_from(Ledger))).scalar_one() == 5
    assert (await db_session.execute(select(func.count()).select_from(SourceRecord).where(SourceRecord.job_id == job.id))).scalar_one() == 17
    assert await f.issues_of(db_session, job.id) == []
