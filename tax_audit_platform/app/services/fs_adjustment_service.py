"""Audit-adjustment register (M8 section 5). Engagement-level, append-only versions: every change writes a new row and flips ``is_current``.
Adjustments only change the PRESENTATION of the statements (they never post to the books) and take effect once ACCEPTED. The accepted set
is frozen into each run by the ``fs_adjustments`` digest provider, so a change makes ``m8.statements`` stale."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.m8 import ADJUSTMENT_TYPES, FsAdjustment
from app.services import scope
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

ZERO = Decimal("0")


def normalise_lines(lines: Any) -> list[dict[str, str]]:
    """Each line names ONE target (ledger_key or head_code) and one non-negative amount on one side; debits must equal credits."""
    if not isinstance(lines, list) or len(lines) < 2:
        raise InvalidRequestError("An adjustment needs at least two lines")
    out, debit, credit = [], ZERO, ZERO
    for i, ln in enumerate(lines, start=1):
        key, head = (ln.get("ledger_key") or "").strip(), (ln.get("head_code") or "").strip()
        if bool(key) == bool(head):
            raise InvalidRequestError(f"Line {i}: give either ledger_key or head_code")
        try:
            d, c = Decimal(str(ln.get("debit") or 0)), Decimal(str(ln.get("credit") or 0))
        except InvalidOperation as exc:
            raise InvalidRequestError(f"Line {i}: amounts must be numbers") from exc
        if d < 0 or c < 0 or (d > 0) == (c > 0):
            raise InvalidRequestError(f"Line {i}: enter one positive amount, either debit or credit")
        debit, credit = debit + d, credit + c
        out.append({("ledger_key" if key else "head_code"): key or head, "debit": str(d), "credit": str(c)})
    if debit != credit:
        raise InvalidRequestError(f"Debits ({debit}) must equal credits ({credit})")
    return out


def view(r: FsAdjustment) -> dict[str, Any]:
    return {"id": str(r.id), "adj_no": r.adj_no, "version": r.version, "type": r.type, "description": r.description, "lines": r.lines, "reason": r.reason,
            "source_finding_id": str(r.source_finding_id) if r.source_finding_id else None, "status": r.status, "client_acknowledged": r.client_acknowledged,
            "decision_note": r.decision_note, "decided_by": str(r.decided_by) if r.decided_by else None,
            "decided_at": r.decided_at.isoformat() if r.decided_at else None, "created_at": r.created_at.isoformat()}


async def list_adjustments(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, status: str | None = None, history: bool = False) -> list[dict[str, Any]]:
    await scope.get_engagement(db, engagement_id, firm_id)
    q = select(FsAdjustment).where(FsAdjustment.engagement_id == engagement_id)
    if not history:
        q = q.where(FsAdjustment.is_current.is_(True))
    if status:
        q = q.where(FsAdjustment.status == status)
    return [view(r) for r in (await db.execute(q.order_by(FsAdjustment.adj_no, FsAdjustment.version))).scalars()]


async def create(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any], commit: bool = True) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    if body.get("type") not in ADJUSTMENT_TYPES:
        raise InvalidRequestError(f"type must be one of {', '.join(ADJUSTMENT_TYPES)}")
    if not (body.get("description") or "").strip():
        raise InvalidRequestError("description is required")
    next_no = (await db.execute(select(func.coalesce(func.max(FsAdjustment.adj_no), 0)).where(FsAdjustment.engagement_id == engagement_id))).scalar_one() + 1
    row = FsAdjustment(firm_id=firm_id, engagement_id=engagement_id, adj_no=next_no, type=body["type"], description=body["description"].strip(),
                       lines=normalise_lines(body.get("lines")), reason=body.get("reason"), source_finding_id=body.get("source_finding_id"), created_by=actor_id)
    db.add(row)
    await db.flush()
    record_audit(db, firm_id=firm_id, action="fs_adjustment.create", object_type="fs_adjustment", object_id=row.id, actor_id=actor_id, detail={"adj_no": next_no})
    if commit:
        await db.commit()
    return view(row)


async def _current(db: AsyncSession, firm_id: uuid.UUID, adjustment_id: uuid.UUID) -> FsAdjustment:
    row = await db.get(FsAdjustment, adjustment_id)
    if row is None or row.firm_id != firm_id:
        raise NotFoundError("Adjustment not found")
    if not row.is_current:
        raise ConflictError("This is an earlier version of the adjustment; use the current one")
    return row


async def _new_version(db: AsyncSession, old: FsAdjustment, **changes: Any) -> FsAdjustment:
    cols = ("firm_id", "engagement_id", "adj_no", "type", "description", "lines", "reason", "source_finding_id", "status", "client_acknowledged", "decision_note",
            "created_by", "decided_by", "decided_at")
    data = {c: getattr(old, c) for c in cols} | changes
    old.is_current = False
    await db.flush()  # the partial unique index allows one current row per adjustment
    row = FsAdjustment(**data, version=old.version + 1)
    db.add(row)
    await db.flush()
    return row


async def update(db: AsyncSession, firm_id: uuid.UUID, adjustment_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    old = await _current(db, firm_id, adjustment_id)
    if old.status != "proposed":
        raise ConflictError("Only a proposed adjustment can be edited; a decided one is final")
    changes: dict[str, Any] = {}
    if "type" in body:
        if body["type"] not in ADJUSTMENT_TYPES:
            raise InvalidRequestError(f"type must be one of {', '.join(ADJUSTMENT_TYPES)}")
        changes["type"] = body["type"]
    if "description" in body:
        if not (body["description"] or "").strip():
            raise InvalidRequestError("description cannot be empty")
        changes["description"] = body["description"].strip()
    if "lines" in body:
        changes["lines"] = normalise_lines(body["lines"])
    if "reason" in body:
        changes["reason"] = body["reason"]
    row = await _new_version(db, old, **changes)
    record_audit(db, firm_id=firm_id, action="fs_adjustment.update", object_type="fs_adjustment", object_id=row.id, actor_id=actor_id, detail={"adj_no": row.adj_no, "version": row.version})
    await db.commit()
    return view(row)


async def decide(db: AsyncSession, firm_id: uuid.UUID, adjustment_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    old = await _current(db, firm_id, adjustment_id)
    if old.status != "proposed":
        raise ConflictError("This adjustment is already decided")
    decision = body.get("decision")
    if decision not in ("accepted", "rejected"):
        raise InvalidRequestError("decision must be 'accepted' or 'rejected'")
    if decision == "rejected" and not (body.get("note") or "").strip():
        raise InvalidRequestError("A rejection needs a note")
    row = await _new_version(db, old, status=decision, decision_note=body.get("note"), client_acknowledged=bool(body.get("client_acknowledged", False)),
                             decided_by=actor_id, decided_at=datetime.now(timezone.utc))
    record_audit(db, firm_id=firm_id, action=f"fs_adjustment.{decision}", object_type="fs_adjustment", object_id=row.id, actor_id=actor_id, detail={"adj_no": row.adj_no})
    await db.commit()
    return view(row)
