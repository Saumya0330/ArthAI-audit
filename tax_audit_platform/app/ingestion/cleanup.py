"""Remove derived data so an ingestion job can be re-run from scratch (retry / resume)."""
from __future__ import annotations

import uuid

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import DataSnapshot, IngestionChunk
from app.models.staging import IngestionIssue

# Child → parent order; every statement is scoped to one snapshot.
_PURGE_SQL = [
    "DELETE FROM ledger_period_balance WHERE snapshot_id = :sid",
    "DELETE FROM bill_allocation WHERE voucher_line_id IN "
    "(SELECT vl.id FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id WHERE v.snapshot_id = :sid)",
    "DELETE FROM voucher_inventory_line WHERE voucher_id IN (SELECT id FROM voucher WHERE snapshot_id = :sid)",
    "DELETE FROM voucher_line WHERE voucher_id IN (SELECT id FROM voucher WHERE snapshot_id = :sid)",
    "DELETE FROM voucher WHERE snapshot_id = :sid",
    "DELETE FROM stock_item WHERE snapshot_id = :sid",
    "DELETE FROM ledger WHERE snapshot_id = :sid",
    "DELETE FROM cost_centre WHERE snapshot_id = :sid",
    "DELETE FROM voucher_type WHERE snapshot_id = :sid",
    "DELETE FROM ledger_group WHERE snapshot_id = :sid",
]


async def purge_snapshot(db: AsyncSession, snapshot_id: uuid.UUID, *, drop_row: bool = True) -> None:
    for stmt in _PURGE_SQL:
        await db.execute(text(stmt), {"sid": snapshot_id})
    if drop_row:
        await db.execute(delete(DataSnapshot).where(DataSnapshot.id == snapshot_id))


async def reset_job_state(db: AsyncSession, job_id: uuid.UUID) -> None:
    """Drop issues, chunk bookkeeping and non-active snapshots of a previous attempt.
    Staged ``source_record`` rows are kept: re-staging is idempotent."""
    snapshot_ids = (
        await db.execute(
            select(DataSnapshot.id).where(DataSnapshot.job_id == job_id, DataSnapshot.is_active.is_(False))
        )
    ).scalars().all()
    for sid in snapshot_ids:
        await purge_snapshot(db, sid)
    await db.execute(delete(IngestionIssue).where(IngestionIssue.job_id == job_id))
    await db.execute(delete(IngestionChunk).where(IngestionChunk.job_id == job_id))
    await db.commit()
