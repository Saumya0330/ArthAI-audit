"""Suggestion inbox (M3 §9.7). Rows are created ONLY by M13 code (or tests) through ``create``;
a human accepts or rejects; the owning module's applier turns an accepted suggestion into data."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import appliers, enums
from app.models.audit_framework import Suggestion
from app.models.tenancy import Engagement
from app.services import lifecycle, scope
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, GateFailedError, NotFoundError, ValidationFailedError


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def create(
    db: AsyncSession, *, firm_id: uuid.UUID, engagement_id: uuid.UUID, kind: str, payload: dict[str, Any],
    audit_run_id: uuid.UUID | None = None, target_type: str | None = None, target_ref: str | None = None,
    rationale: str | None = None, cited_evidence: list | None = None, confidence: Decimal | None = None,
    provider: str | None = None, model_id: str | None = None, task_alias: str | None = None,
    prompt_version: str | None = None, inputs_digest: str | None = None,
    verifier_status: str = "not_required", verifier_report: dict | None = None,
) -> Suggestion:
    if kind not in enums.SUGGESTION_KINDS:
        raise ValidationFailedError("Invalid suggestion", [{"code": "FIELD_INVALID", "field": "kind", "message": f"kind must be one of {enums.SUGGESTION_KINDS}."}])
    s = Suggestion(
        firm_id=firm_id, engagement_id=engagement_id, audit_run_id=audit_run_id, kind=kind, payload=payload,
        target_type=target_type, target_ref=target_ref, rationale=rationale, cited_evidence=cited_evidence,
        confidence=confidence, provider=provider, model_id=model_id, task_alias=task_alias,
        prompt_version=prompt_version, inputs_digest=inputs_digest, verifier_status=verifier_status,
        verifier_report=verifier_report,
    )
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return s


async def list_suggestions(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, *, kind: str | None, status: str | None,
    limit: int, offset: int,
) -> tuple[list[Suggestion], int]:
    await scope.get_engagement(db, engagement_id, firm_id)
    cond = [Suggestion.engagement_id == engagement_id]
    if kind:
        cond.append(Suggestion.kind == kind)
    if status:
        cond.append(Suggestion.status == status)
    total = (await db.execute(select(func.count()).select_from(Suggestion).where(*cond))).scalar_one()
    rows = (await db.execute(select(Suggestion).where(*cond).order_by(Suggestion.created_at.desc(), Suggestion.id)
                             .limit(limit).offset(offset))).scalars().all()
    return list(rows), total


async def _pending(db: AsyncSession, firm_id: uuid.UUID, suggestion_id: uuid.UUID) -> tuple[Suggestion, Engagement]:
    s = await db.get(Suggestion, suggestion_id)
    if s is None or s.firm_id != firm_id:
        raise NotFoundError("Suggestion not found")
    engagement = await db.get(Engagement, s.engagement_id)
    lifecycle.assert_engagement_editable(engagement)
    if s.status != "pending":
        raise ConflictError(f"Suggestion is already {s.status}")
    return s, engagement


async def accept(
    db: AsyncSession, firm_id: uuid.UUID, suggestion_id: uuid.UUID, *, edits: dict[str, Any] | None = None,
    note: str | None = None, actor_id: uuid.UUID | None = None,
) -> Suggestion:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()  # modules register their appliers at import time
    s, _ = await _pending(db, firm_id, suggestion_id)
    if s.verifier_status == "failed":
        raise GateFailedError("Suggestion cannot be accepted", [
            {"code": "SUGGESTION_VERIFIER_FAILED", "message": "The verifier rejected this draft; it cannot be accepted."}])
    applier = appliers.get_applier(s.kind)
    if applier is None:
        raise ValidationFailedError("Suggestion cannot be applied", [
            {"code": "NO_APPLIER", "field": "kind", "message": f"No module is registered to apply '{s.kind}' suggestions."}])

    payload = {**s.payload, **(edits or {})}  # the human may modify the proposal before accepting
    problems = applier.validate(payload)
    if problems:
        raise ValidationFailedError("Suggestion payload is invalid", problems)
    try:
        applied_ref = await applier.apply(db, s, payload)
    except LookupError as exc:
        await db.rollback()
        raise ConflictError(str(exc)) from exc
    except Exception:
        await db.rollback()
        raise
    s.payload = payload
    s.status, s.applied_ref = "accepted", applied_ref
    s.decided_by, s.decided_at, s.decision_note = actor_id, _now(), note
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="suggestion.accepted", object_type="suggestion",
                 object_id=s.id, detail={"kind": s.kind, "applied_ref": applied_ref, "edited": bool(edits)})
    await db.commit()  # applier writes + decision in ONE transaction
    await db.refresh(s)
    return s


async def reject(
    db: AsyncSession, firm_id: uuid.UUID, suggestion_id: uuid.UUID, *, note: str, actor_id: uuid.UUID | None = None
) -> Suggestion:
    s, _ = await _pending(db, firm_id, suggestion_id)
    if not (note or "").strip():
        raise ValidationFailedError("A note is required", [{"code": "NOTE_REQUIRED", "field": "note", "message": "Say why the suggestion is rejected."}])
    s.status, s.decided_by, s.decided_at, s.decision_note = "rejected", actor_id, _now(), note.strip()
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="suggestion.rejected", object_type="suggestion",
                 object_id=s.id, detail={"kind": s.kind})
    await db.commit()
    await db.refresh(s)
    return s


async def supersede(db: AsyncSession, suggestion_ids: list[uuid.UUID]) -> int:
    """For owning modules: mark pending suggestions older than their target's current version."""
    rows = (await db.execute(select(Suggestion).where(Suggestion.id.in_(suggestion_ids), Suggestion.status == "pending"))).scalars().all()
    for s in rows:
        s.status = "superseded"
    await db.commit()
    return len(rows)
