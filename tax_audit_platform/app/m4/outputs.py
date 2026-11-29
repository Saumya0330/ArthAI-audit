"""Deterministic serialisation of M4 output tables for checksums (M3 section 7.4).

Rows are sorted by natural keys and every UUID-valued column (row id, run id, ledger/group/item ids)
is dropped, so two runs over the same books in a different insertion order - or in a different
snapshot with different UUIDs - produce the same bytes.
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession


def _sort_key(row: dict[str, Any], cols: list[str]) -> tuple:
    return tuple((row.get(c) is None, str(row.get(c)) if row.get(c) is not None else "") for c in cols)


async def serialize_tables(
    db: AsyncSession, run_id: uuid.UUID, specs: list[tuple[type, list[str]]]
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for model, order_cols in specs:
        cols = [c.key for c in inspect(model).mapper.column_attrs]
        rows = []
        for obj in (await db.execute(select(model).where(model.audit_run_id == run_id))).scalars():
            row = {c: getattr(obj, c) for c in cols}
            rows.append({k: v for k, v in row.items() if not isinstance(v, uuid.UUID)})
        rows.sort(key=lambda r: _sort_key(r, order_cols))
        out[model.__tablename__] = rows
    return out
