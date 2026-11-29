"""Append-only audit trail helper."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditEvent


def record_audit(
    db: AsyncSession,
    *,
    firm_id: uuid.UUID,
    action: str,
    object_type: str,
    object_id: uuid.UUID | None,
    actor_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the session (committed together with the caller's transaction).
    Never put client financial data in ``detail`` — ids, counts and statuses only."""
    db.add(
        AuditEvent(
            firm_id=firm_id, actor_id=actor_id, action=action,
            object_type=object_type, object_id=object_id, detail=detail,
        )
    )
