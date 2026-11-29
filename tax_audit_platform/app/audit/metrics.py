"""Rule precision metrics (M6 section 8): how often a rule's findings turn out to be real, across ONE firm's engagements.

Generic (any rule); M6 is the first consumer. ``precision = exception_* / closed`` and
``false_positive_rate = no_exception / closed``; both are ``None`` while nothing is closed. No client data is returned:
counts, ratios and a median time only.
"""
from __future__ import annotations

import statistics
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums
from app.models.audit_framework import Finding, FindingEvent

EXCEPTION_CONCLUSIONS = ("exception_reportable", "exception_not_reportable")


def _ratio(n: int, d: int) -> str | None:
    return None if d == 0 else format((Decimal(n) / Decimal(d)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), "f")


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


async def rule_metrics(db: AsyncSession, firm_id: uuid.UUID, rule_id: str, date_from: date | None, date_to: date | None) -> dict[str, Any]:
    """Findings CREATED in ``[date_from, date_to]`` (inclusive) for the rule, over all of the firm's engagements."""
    q = select(Finding.id, Finding.status, Finding.conclusion, Finding.created_at).where(Finding.firm_id == firm_id, Finding.rule_id == rule_id)
    if date_from:
        q = q.where(Finding.created_at >= _day_start(date_from))
    if date_to:
        q = q.where(Finding.created_at < _day_start(date_to) + timedelta(days=1))
    rows = (await db.execute(q)).all()
    by_status = {s: 0 for s in enums.FINDING_STATUSES}
    by_conclusion = {c: 0 for c in enums.CONCLUSIONS}
    for r in rows:
        by_status[r.status] += 1
        if r.status == "closed" and r.conclusion:
            by_conclusion[r.conclusion] += 1
    closed = by_status["closed"]
    exceptions = sum(by_conclusion[c] for c in EXCEPTION_CONCLUSIONS)

    closed_ids = [r.id for r in rows if r.status == "closed"]
    durations: list[float] = []
    if closed_ids:
        closed_at = dict((await db.execute(
            select(FindingEvent.finding_id, func.max(FindingEvent.at)).where(FindingEvent.finding_id.in_(closed_ids), FindingEvent.to_status == "closed")
            .group_by(FindingEvent.finding_id))).all())
        created = {r.id: r.created_at for r in rows}
        durations = [(closed_at[i] - created[i]).total_seconds() for i in closed_ids if i in closed_at]
    return {
        "rule_id": rule_id, "from": date_from.isoformat() if date_from else None, "to": date_to.isoformat() if date_to else None,
        "findings": len(rows), "by_status": by_status, "closed_by_conclusion": by_conclusion,
        "precision": _ratio(exceptions, closed), "false_positive_rate": _ratio(by_conclusion["no_exception"], closed),
        "median_seconds_to_close": round(statistics.median(durations), 3) if durations else None,
    }
