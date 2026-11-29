"""Partial-output cleanup for a FAILED or CANCELLED stage (M3 §8 purge). Never touches completed
stages. Deliberately not wired into M1's ``_PURGE_SQL`` (audit evidence must never vanish with a
snapshot; ``audit_run.snapshot_id`` is ON DELETE RESTRICT)."""
from __future__ import annotations

import re
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


async def purge_stage_outputs(db: AsyncSession, run_id: uuid.UUID, stage_key: str, output_tables: tuple[str, ...]) -> None:
    params = {"rid": run_id, "stage": stage_key}
    scope = "finding_id IN (SELECT id FROM finding WHERE audit_run_id = :rid AND stage_key = :stage)"
    await db.execute(text(f"DELETE FROM finding_event WHERE {scope}"), params)
    await db.execute(text(f"DELETE FROM finding_evidence WHERE {scope}"), params)
    await db.execute(text("DELETE FROM finding WHERE audit_run_id = :rid AND stage_key = :stage"), params)
    for table in output_tables:
        if not _IDENT.match(table):
            raise ValueError(f"unsafe output table name '{table}'")
        await db.execute(text(f"DELETE FROM {table} WHERE audit_run_id = :rid"), {"rid": run_id})
