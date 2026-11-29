"""Engagement inputs: definitions, values, history, file inputs (M3 §9.6).

Values are append-only and versioned; exactly one row per (engagement, key) is current. Every write
passes the engagement edit guard and leaves an audit event (no values in the event - ids only).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit import values
from app.models.audit_framework import EngagementInputValue, InputDefinition
from app.models.source import SourceFile
from app.models.tenancy import Client, Engagement
from app.services import audit_run_service, lifecycle, scope
from app.services.audit_service import record_audit
from app.services.errors import NotFoundError, ValidationFailedError


async def _definitions(db: AsyncSession, engagement: Engagement) -> dict[str, InputDefinition]:
    pack = await audit_run_service.pick_pack(db, engagement.rule_pack, None)
    if pack is None:
        return {}
    client = await db.get(Client, engagement.client_id)
    defs = await inputs_mod.definitions_for(db, [pack.id])
    return {
        k: d for k, d in defs.items()
        if not d.applies_to_constitutions or (client and client.constitution in d.applies_to_constitutions)
    }


async def list_definitions(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> list[InputDefinition]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    return sorted((await _definitions(db, engagement)).values(), key=lambda d: d.key)


async def list_inputs(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    """Current values for every applicable definition + which required inputs are still missing, per stage."""
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()  # modules register their derived defaults at import time
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    defs = await _definitions(db, engagement)
    current = await inputs_mod.current_values(db, engagement_id)
    items: list[dict[str, Any]] = []
    missing_by_stage: dict[str, list[str]] = {}
    for key in sorted(defs):
        d, cur = defs[key], current.get(key)
        if cur is not None:
            source, value, file_id = "entered", cur.value, cur.file_id
        elif d.default == inputs_mod.DERIVED:
            derived = await inputs_mod.derived_default(db, engagement, key)  # owning module computes it (e.g. M4)
            source, value, file_id = ("derived", derived, None) if derived is not None else ("missing", None, None)
        elif d.default is not None:
            source, value, file_id = "default", d.default, None
        else:
            source, value, file_id = "missing", None, None
        items.append({
            "key": key, "label": d.label, "type": d.type, "value": value, "file_id": file_id, "source": source,
            "version": cur.version if cur else None, "note": cur.note if cur else None,
            "entered_by": cur.entered_by if cur else None, "entered_at": cur.entered_at if cur else None,
        })
        if source == "missing":
            for stage in d.required_for_stages:
                missing_by_stage.setdefault(stage, []).append(key)
    return {"items": items, "missing_required": dict(sorted(missing_by_stage.items()))}


async def put_input(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, key: str, *, value: Any = None,
    file_id: uuid.UUID | None = None, note: str | None = None, actor_id: uuid.UUID | None = None,
    commit: bool = True,
) -> EngagementInputValue:
    """``commit=False`` lets a suggestion applier write the input inside its own transaction."""
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    d = (await _definitions(db, engagement)).get(key)
    if d is None:
        raise NotFoundError("Input definition not found")

    stored: Any = None
    if d.type == "file":
        if file_id is None:
            raise ValidationFailedError("Input validation failed", [{"code": "FIELD_REQUIRED", "field": "file_id", "message": "file_id is required for a file input."}])
        sf = await db.get(SourceFile, file_id)
        if sf is None or sf.firm_id != firm_id or sf.engagement_id != engagement_id or sf.kind != "input_document":
            raise ValidationFailedError("Input validation failed", [{"code": "FIELD_INVALID", "field": "file_id", "message": "Upload the file with POST /engagements/{id}/input-files first."}])
    else:
        if file_id is not None:
            raise ValidationFailedError("Input validation failed", [{"code": "FIELD_INVALID", "field": "file_id", "message": f"'{key}' is not a file input."}])
        try:
            stored = values.canonical(d.type, value, options=d.options, columns=d.table_columns)
        except values.ValueInvalid as exc:
            raise ValidationFailedError("Input validation failed", [{"code": "FIELD_INVALID", "field": "value", "message": str(exc)}]) from exc

    previous = (await db.execute(
        select(EngagementInputValue).where(EngagementInputValue.engagement_id == engagement_id,
                                           EngagementInputValue.key == key)
        .order_by(EngagementInputValue.version.desc()).limit(1))).scalar_one_or_none()
    await db.execute(
        update(EngagementInputValue).where(EngagementInputValue.engagement_id == engagement_id,
                                           EngagementInputValue.key == key).values(is_current=False))
    row = EngagementInputValue(
        firm_id=firm_id, engagement_id=engagement_id, key=key, value=stored, file_id=file_id,
        version=(previous.version + 1) if previous else 1, is_current=True, note=note, entered_by=actor_id,
        entered_at=datetime.now(timezone.utc),
    )
    db.add(row)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="engagement_input.set", object_type="engagement",
                 object_id=engagement_id, detail={"key": key, "version": row.version})
    if commit:
        await db.commit()
        await db.refresh(row)
    else:
        await db.flush()
    return row


async def history(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, key: str) -> list[EngagementInputValue]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    if key not in await _definitions(db, engagement):
        raise NotFoundError("Input definition not found")
    return list((await db.execute(
        select(EngagementInputValue).where(EngagementInputValue.engagement_id == engagement_id,
                                           EngagementInputValue.key == key)
        .order_by(EngagementInputValue.version.desc()))).scalars())
