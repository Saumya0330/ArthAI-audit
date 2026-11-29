"""Finding listing, detail and auditor actions (M3 §7). All writes pass the engagement edit guard
and leave a ``finding_event`` (who/when/what, SA 230) plus an ``audit_event``."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums, staleness
from app.audit import findings as findings_logic
from app.models.audit_framework import Finding, FindingEvent, FindingEvidence, LawReference
from app.models.tenancy import AppUser, Engagement
from app.services import lifecycle, scope
from app.services.audit_service import record_audit
from app.services.errors import NotFoundError, ValidationFailedError


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class FindingFilters:
    scope: str = "current"  # current | all
    audit_run_id: uuid.UUID | None = None
    stage: str | None = None
    module: str | None = None
    rule_id: str | None = None
    severity: str | None = None
    status: str | None = None
    conclusion: str | None = None
    needs_reconfirmation: bool | None = None
    search: str | None = None
    sort: str = "severity"  # severity | amount | newest | rule


_SEVERITY_RANK = case(*[(Finding.severity == s, i) for i, s in enumerate(enums.SEVERITIES)], else_=99)


async def list_findings(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, flt: FindingFilters, limit: int, offset: int
) -> tuple[list[Finding], int]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    cond = [Finding.engagement_id == engagement.id]
    if flt.audit_run_id is not None:
        cond.append(Finding.audit_run_id == flt.audit_run_id)
    elif flt.scope == "current":
        heads = await staleness.stage_heads(db, engagement.id)
        pairs = [(h.audit_run_id, h.stage_key) for h in heads.values()]
        # manual leads (accepted finding_lead suggestions) are not tied to a stage head: always current
        cond.append(or_(Finding.module == "MANUAL", tuple_(Finding.audit_run_id, Finding.stage_key).in_(pairs))
                    if pairs else Finding.module == "MANUAL")
    for column, value in (
        (Finding.stage_key, flt.stage), (Finding.module, flt.module), (Finding.rule_id, flt.rule_id),
        (Finding.severity, flt.severity), (Finding.status, flt.status), (Finding.conclusion, flt.conclusion),
        (Finding.needs_reconfirmation, flt.needs_reconfirmation),
    ):
        if value is not None:
            cond.append(column == value)
    if flt.search and flt.search.strip():
        term = "%" + flt.search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cond.append(or_(Finding.title.ilike(term), Finding.detail.ilike(term), Finding.rule_id.ilike(term)))

    total = (await db.execute(select(func.count()).select_from(Finding).where(*cond))).scalar_one()
    order = {
        "severity": [_SEVERITY_RANK, Finding.amount.desc().nulls_last(), Finding.rule_id, Finding.fingerprint],
        "amount": [Finding.amount.desc().nulls_last(), _SEVERITY_RANK, Finding.rule_id, Finding.fingerprint],
        "newest": [Finding.created_at.desc(), Finding.rule_id, Finding.fingerprint],
        "rule": [Finding.rule_id, Finding.fingerprint],
    }.get(flt.sort)
    if order is None:
        raise ValidationFailedError("Invalid sort", [{"code": "FIELD_INVALID", "field": "sort",
                                                      "message": "sort must be severity, amount, newest or rule."}])
    rows = (await db.execute(select(Finding).where(*cond).order_by(*order).limit(limit).offset(offset))).scalars().all()
    return list(rows), total


async def _get(db: AsyncSession, firm_id: uuid.UUID, finding_id: uuid.UUID) -> Finding:
    finding = await db.get(Finding, finding_id)
    if finding is None or finding.firm_id != firm_id:
        raise NotFoundError("Finding not found")
    return finding


async def get_finding_detail(
    db: AsyncSession, firm_id: uuid.UUID, finding_id: uuid.UUID, evidence_offset: int = 0, evidence_limit: int = 100
) -> dict[str, Any]:
    finding = await _get(db, firm_id, finding_id)
    evidence = (await db.execute(
        select(FindingEvidence).where(FindingEvidence.finding_id == finding_id)
        .order_by(FindingEvidence.seq).limit(evidence_limit).offset(evidence_offset))).scalars().all()
    events = (await db.execute(
        select(FindingEvent).where(FindingEvent.finding_id == finding_id).order_by(FindingEvent.at, FindingEvent.id))).scalars().all()
    laws = []
    if finding.citations:
        laws = (await db.execute(
            select(LawReference).where(LawReference.ref_id.in_(finding.citations))
            .order_by(LawReference.ref_id, LawReference.version))).scalars().all()
    return {"finding": finding, "evidence": list(evidence), "events": list(events), "citations": list(laws)}


# ------------------------------------------------------------------------------ actions
async def _editable_engagement(db: AsyncSession, finding: Finding) -> Engagement:
    engagement = await db.get(Engagement, finding.engagement_id)
    lifecycle.assert_engagement_editable(engagement)
    return engagement


def _event(finding: Finding, event_type: str, actor_id: uuid.UUID | None, **kw: Any) -> FindingEvent:
    # `at` comes from the application clock (like the orchestrator's 'created' events), not the
    # transaction-start now() of the DB, so the timeline order is always the order things happened.
    return FindingEvent(firm_id=finding.firm_id, finding_id=finding.id, event_type=event_type, actor_id=actor_id,
                        at=_now(), **kw)


async def transition(
    db: AsyncSession, firm_id: uuid.UUID, finding_id: uuid.UUID, to_status: str, conclusion: str | None,
    note: str | None, actor_id: uuid.UUID | None = None, *, commit: bool = True,
) -> Finding:
    finding = await _get(db, firm_id, finding_id)
    await _editable_engagement(db, finding)
    problems = findings_logic.validate_transition(finding.status, to_status, conclusion, note)
    if problems:
        status_code_first = problems[0]["code"]
        raise ValidationFailedError(
            "Invalid status change" if status_code_first == "INVALID_TRANSITION" else "Status change incomplete",
            [{**p, "field": "to_status" if p["code"] == "INVALID_TRANSITION" else ("conclusion" if p["code"] == "CONCLUSION_REQUIRED" else "note")} for p in problems],
        )
    previous = finding.status
    db.add(_event(finding, "status_changed", actor_id, from_status=previous, to_status=to_status,
                  conclusion=conclusion, note=(note or "").strip() or None))
    finding.status = to_status
    finding.conclusion = conclusion if to_status == "closed" else None
    if to_status == "closed":
        finding.needs_reconfirmation = False
    finding.last_event_at = _now()
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="finding.status_changed", object_type="finding",
                 object_id=finding.id, detail={"from": previous, "to": to_status, "conclusion": conclusion})
    if commit:
        await db.commit()
        await db.refresh(finding)
    return finding


async def bulk_transition(
    db: AsyncSession, firm_id: uuid.UUID, finding_ids: list[uuid.UUID], to_status: str, conclusion: str | None,
    note: str | None, actor_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """Per-id results; one bad finding never blocks the others (each id is its own transaction)."""
    results: list[dict[str, Any]] = []
    for fid in finding_ids:
        try:
            f = await transition(db, firm_id, fid, to_status, conclusion, note, actor_id)
            results.append({"finding_id": str(fid), "ok": True, "status": f.status})
        except (NotFoundError, ValidationFailedError) as exc:
            await db.rollback()
            results.append({"finding_id": str(fid), "ok": False, "detail": exc.message,
                            "errors": getattr(exc, "errors", [])})
        except Exception as exc:  # engagement locked (ConflictError) etc.
            await db.rollback()
            results.append({"finding_id": str(fid), "ok": False, "detail": getattr(exc, "message", type(exc).__name__), "errors": []})
    return results


async def add_comment(
    db: AsyncSession, firm_id: uuid.UUID, finding_id: uuid.UUID, note: str, actor_id: uuid.UUID | None = None
) -> FindingEvent:
    finding = await _get(db, firm_id, finding_id)
    await _editable_engagement(db, finding)
    if not note.strip():
        raise ValidationFailedError("Comment is empty", [{"code": "NOTE_REQUIRED", "field": "note", "message": "A note is required."}])
    event = _event(finding, "comment", actor_id, note=note.strip())
    db.add(event)
    finding.last_event_at = _now()
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="finding.commented", object_type="finding", object_id=finding.id)
    await db.commit()
    await db.refresh(event)
    return event


async def assign(
    db: AsyncSession, firm_id: uuid.UUID, finding_id: uuid.UUID, user_id: uuid.UUID | None, actor_id: uuid.UUID | None = None
) -> Finding:
    finding = await _get(db, firm_id, finding_id)
    await _editable_engagement(db, finding)
    if user_id is not None:
        user = await db.get(AppUser, user_id)
        if user is None or user.firm_id != firm_id:
            raise NotFoundError("User not found")
    finding.assigned_to = user_id
    db.add(_event(finding, "assigned", actor_id, note=str(user_id) if user_id else "unassigned"))
    finding.last_event_at = _now()
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="finding.assigned", object_type="finding", object_id=finding.id,
                 detail={"assigned_to": str(user_id) if user_id else None})
    await db.commit()
    await db.refresh(finding)
    return finding


__all__ = [
    "FindingFilters", "list_findings", "get_finding_detail", "transition", "bulk_transition", "add_comment", "assign",
]
