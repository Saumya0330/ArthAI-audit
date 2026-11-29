"""Finding logic shared by the orchestrator and the finding service (M3 §7).

* ``fingerprint`` - snapshot-independent identity of a finding (rule id + natural keys; NOT rule
  version, NOT canonical UUIDs) so an auditor's earlier conclusion survives re-ingestion.
* ``carry_forward`` - copies the auditor's own earlier status/conclusion; never auto-concludes.
* ``validate_transition`` - the status machine of §7.1 (pure).
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums
from app.db.bulk import bulk_insert
from app.models.audit_framework import AuditRun, Finding, FindingEvent


def fingerprint(rule_id: str, natural_keys: list[str]) -> str:
    blob = rule_id + "\x1f" + "\x1f".join(sorted(natural_keys))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------------------ status machine
def validate_transition(
    current: str, to_status: str, conclusion: str | None, note: str | None
) -> list[dict[str, str]]:
    """Return a list of ``{code, message}`` problems (empty = valid)."""
    if to_status not in enums.FINDING_STATUSES:
        return [{"code": "INVALID_TRANSITION", "message": f"'{to_status}' is not a finding status."}]
    if to_status not in enums.FINDING_TRANSITIONS.get(current, ()):
        allowed = ", ".join(enums.FINDING_TRANSITIONS.get(current, ())) or "none"
        return [{"code": "INVALID_TRANSITION", "message": f"Cannot move a finding from '{current}' to '{to_status}' (allowed: {allowed})."}]
    problems: list[dict[str, str]] = []
    reopening = current == "closed" and to_status == "open"
    if (to_status in enums.NOTE_REQUIRED_TARGETS or reopening) and not (note or "").strip():
        problems.append({"code": "NOTE_REQUIRED", "message": "A note is required for this change."})
    if to_status == "closed":
        if conclusion is None or conclusion not in enums.CONCLUSIONS:
            problems.append({"code": "CONCLUSION_REQUIRED",
                             "message": f"Closing needs a conclusion: {', '.join(enums.CONCLUSIONS)}."})
    elif conclusion is not None:
        problems.append({"code": "INVALID_TRANSITION", "message": "A conclusion can only be set when closing."})
    return problems


# ------------------------------------------------------------------------------ carry-forward
async def carry_forward(
    db: AsyncSession, run: AuditRun, new_findings: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Mutate the new finding rows (dicts about to be inserted) and return the extra event rows.

    Only the auditor's own earlier decision is copied. When the amount changed since that decision,
    the finding goes back to ``investigating`` with ``needs_reconfirmation`` - never auto-closed.
    """
    if not new_findings:
        return []
    fingerprints = sorted({f["fingerprint"] for f in new_findings})
    rows = (
        await db.execute(
            select(Finding)
            .join(AuditRun, AuditRun.id == Finding.audit_run_id)
            .where(
                Finding.engagement_id == run.engagement_id, Finding.fingerprint.in_(fingerprints),
                Finding.audit_run_id != run.id, AuditRun.status.in_(("completed", "partial")),
            )
            .order_by(AuditRun.queued_at.desc(), Finding.created_at.desc())
        )
    ).scalars().all()
    latest: dict[str, Finding] = {}
    for prev in rows:
        latest.setdefault(prev.fingerprint, prev)

    events: list[dict[str, Any]] = []
    for f in new_findings:
        prev = latest.get(f["fingerprint"])
        if prev is None or prev.status == "open":
            continue  # nothing decided yet -> nothing to carry
        # strictly after the 'created' event (same timestamp ties would make the timeline order random)
        t_carried = f["created_at"] + timedelta(microseconds=1)
        t_reconfirm = f["created_at"] + timedelta(microseconds=2)
        f["carried_from_finding_id"] = prev.id
        f["status"] = prev.status
        f["conclusion"] = prev.conclusion
        events.append(_event(f, "carried_forward", from_status="open", to_status=prev.status,
                             conclusion=prev.conclusion, note="Carried from an earlier run.", at=t_carried))
        if prev.amount != f["amount"]:
            f["status"] = "investigating"
            f["needs_reconfirmation"] = True
            events.append(_event(f, "reconfirmation_required", from_status=prev.status, to_status="investigating",
                                 conclusion=prev.conclusion,
                                 note=f"Amount changed from {prev.amount} to {f['amount']}; please reconfirm.", at=t_reconfirm))
        f["last_event_at"] = t_reconfirm if f["needs_reconfirmation"] else t_carried
    return events


def _event(f: dict[str, Any], event_type: str, *, from_status: str | None = None, to_status: str | None = None,
           conclusion: str | None = None, note: str | None = None, at: datetime | None = None,
           actor_id: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        "id": uuid.uuid4(), "firm_id": f["firm_id"], "finding_id": f["id"], "event_type": event_type,
        "from_status": from_status, "to_status": to_status, "conclusion": conclusion, "note": note,
        "actor_id": actor_id, "at": at or datetime.now(timezone.utc),
    }


async def insert_events(db: AsyncSession, rows: list[dict[str, Any]]) -> None:
    await bulk_insert(db, FindingEvent, rows)
