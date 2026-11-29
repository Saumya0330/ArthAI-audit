"""Listing and dispositioning ingestion issues."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.staging import IngestionIssue
from app.schemas.issue import Disposition, DispositionRequest
from app.services.audit_service import record_audit
from app.services import scope
from app.services.errors import InvalidRequestError, ValidationFailedError

_SEVERITY_ORDER = {"blocking": 0, "warning": 1, "info": 2}


async def list_issues(
    db: AsyncSession,
    firm_id: uuid.UUID,
    job_id: uuid.UUID,
    *,
    severity: str | None = None,
    code: str | None = None,
    limit: int = 1000,
    offset: int = 0,
) -> list[IngestionIssue]:
    await scope.get_job(db, job_id, firm_id)
    stmt = select(IngestionIssue).where(IngestionIssue.job_id == job_id)
    if severity:
        stmt = stmt.where(IngestionIssue.severity == severity)
    if code:
        stmt = stmt.where(IngestionIssue.code == code.upper())
    rows = (await db.execute(stmt.order_by(IngestionIssue.code, IngestionIssue.id).limit(limit).offset(offset))).scalars().all()
    return sorted(rows, key=lambda i: (_SEVERITY_ORDER.get(i.severity, 9), i.code))


def _apply_disposition(issue: IngestionIssue, body: DispositionRequest, actor_id: uuid.UUID | None) -> None:
    """The one place the disposition rules live (single and bulk share it). Does not commit."""
    if issue.severity == "blocking" and body.disposition is Disposition.WAIVED:
        raise InvalidRequestError("Blocking issues cannot be waived; fix the source data and re-ingest.")
    issue.disposition = body.disposition.value
    issue.disposition_note = body.note
    issue.disposition_by = actor_id
    issue.disposition_at = datetime.now(timezone.utc)


async def set_disposition(
    db: AsyncSession,
    firm_id: uuid.UUID,
    issue_id: uuid.UUID,
    body: DispositionRequest,
    actor_id: uuid.UUID | None = None,
) -> IngestionIssue:
    issue = await scope.get_issue(db, issue_id, firm_id)
    _apply_disposition(issue, body, actor_id)
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="issue.dispositioned",
        object_type="ingestion_issue", object_id=issue.id,
        detail={"disposition": body.disposition.value, "code": issue.code},
    )
    await db.commit()
    await db.refresh(issue)
    return issue


async def bulk_disposition(
    db: AsyncSession,
    firm_id: uuid.UUID,
    job_id: uuid.UUID,
    body: DispositionRequest,
    *,
    issue_ids: list[uuid.UUID] | None = None,
    severity: str | None = None,
    code: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> dict:
    """M3 §9.8 (closes frontend gap G4). Per-issue results; ONE audit event for the whole call."""
    await scope.get_job(db, job_id, firm_id)
    if not issue_ids and not severity and not code:
        raise ValidationFailedError("Nothing selected", [{
            "code": "FIELD_REQUIRED", "field": "issue_ids",
            "message": "Send issue_ids or a filter (severity and/or code)."}])
    stmt = select(IngestionIssue).where(IngestionIssue.job_id == job_id)
    if issue_ids:
        stmt = stmt.where(IngestionIssue.id.in_(issue_ids))
    if severity:
        stmt = stmt.where(IngestionIssue.severity == severity)
    if code:
        stmt = stmt.where(IngestionIssue.code == code.upper())
    found = {i.id: i for i in (await db.execute(stmt)).scalars()}

    results: list[dict] = []
    for iid in (issue_ids or sorted(found, key=str)):
        issue = found.get(iid)
        if issue is None:  # not in this job (or not matching the filter): report, never reveal other jobs
            results.append({"issue_id": str(iid), "ok": False, "detail": "Issue not found in this job"})
            continue
        try:
            _apply_disposition(issue, body, actor_id)
            results.append({"issue_id": str(iid), "ok": True, "detail": None})
        except InvalidRequestError as exc:
            results.append({"issue_id": str(iid), "ok": False, "detail": exc.message})
    updated = sum(1 for r in results if r["ok"])
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="issue.bulk_dispositioned", object_type="ingestion_job",
        object_id=job_id, detail={"disposition": body.disposition.value, "updated": updated, "failed": len(results) - updated},
    )
    await db.commit()
    return {"results": results, "updated": updated, "failed": len(results) - updated}
