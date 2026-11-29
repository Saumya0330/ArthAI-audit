"""Bulk insert helper that respects the PostgreSQL/asyncpg bind-parameter limit (32 767)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

_MAX_PARAMS = 30_000  # headroom under asyncpg's 32 767 limit


async def bulk_insert(
    db: AsyncSession,
    model: type,
    rows: Sequence[dict[str, Any]],
    *,
    on_conflict_do_nothing: Sequence[str] | None = None,
    on_conflict_update: tuple[Sequence[str], Sequence[str]] | None = None,
) -> None:
    """
    Insert ``rows`` (list of dicts with identical keys) using multi-row INSERTs.

    * ``on_conflict_do_nothing=[cols]`` → ``ON CONFLICT (cols) DO NOTHING``
    * ``on_conflict_update=(index_cols, update_cols)`` → ``ON CONFLICT (...) DO UPDATE``
    """
    if not rows:
        return
    per_stmt = max(1, _MAX_PARAMS // max(1, len(rows[0])))
    for start in range(0, len(rows), per_stmt):
        batch = list(rows[start : start + per_stmt])
        stmt = pg_insert(model).values(batch)
        if on_conflict_do_nothing is not None:
            stmt = stmt.on_conflict_do_nothing(index_elements=list(on_conflict_do_nothing))
        elif on_conflict_update is not None:
            index_cols, update_cols = on_conflict_update
            stmt = stmt.on_conflict_do_update(
                index_elements=list(index_cols),
                set_={c: stmt.excluded[c] for c in update_cols},
            )
        await db.execute(stmt)
