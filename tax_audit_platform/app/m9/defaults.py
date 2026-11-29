"""M9 extension points of M3: the digest providers (portal files, match decisions) and the derived input defaults."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.inputs import register_digest_provider, register_input_default
from app.m9.keys import DECISION_PROVIDER, PORTAL_PROVIDER, STAGE
from app.models.m9 import M9MatchDecision, PortalFile
from app.models.onboarding import ClientGstRegistration
from app.models.tenancy import Engagement

CUTOFF_MONTH, CUTOFF_DAY = 11, 30  # the derived default only; the rule reads the pack parameter gst.itc_time_limit_month_day


def cutoff_date(fy_end: date, month: int = CUTOFF_MONTH, day: int = CUTOFF_DAY) -> date:
    """The Sec 16(4) date after the year end (30 November of the year in which the financial year ends, or the next one for a year ending after November)."""
    return date(fy_end.year if (fy_end.month, fy_end.day) < (month, day) else fy_end.year + 1, month, day)


@register_digest_provider(PORTAL_PROVIDER, [STAGE])
async def portal_files_provider(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    """The CURRENT parsed portal files; a newer upload for the same return supersedes the older one and so changes this digest."""
    rows = (await db.execute(select(PortalFile).where(PortalFile.engagement_id == engagement.id, PortalFile.is_current.is_(True), PortalFile.status == "parsed")
                             .order_by(PortalFile.kind, PortalFile.gstin, PortalFile.period, PortalFile.id))).scalars().all()
    return {"files": [{"id": str(r.id), "kind": r.kind, "gstin": r.gstin, "period": r.period, "source_file_id": str(r.source_file_id)} for r in rows]}


@register_digest_provider(DECISION_PROVIDER, [STAGE])
async def decisions_provider(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    rows = (await db.execute(select(M9MatchDecision).where(M9MatchDecision.engagement_id == engagement.id, M9MatchDecision.is_current.is_(True))
                             .order_by(M9MatchDecision.kind, M9MatchDecision.books_key, M9MatchDecision.portal_key))).scalars().all()
    return {"decisions": [{"kind": r.kind, "books_key": r.books_key, "portal_key": r.portal_key, "decision": r.decision} for r in rows]}


@register_input_default("m9.company_gstin")
async def company_gstin_default(db: AsyncSession, engagement: Engagement) -> Any:
    """The single active registration of the client; with none or several the auditor must say which one the books belong to."""
    rows = (await db.execute(select(ClientGstRegistration.gstin).where(ClientGstRegistration.client_id == engagement.client_id, ClientGstRegistration.status == "active"))).scalars().all()
    return rows[0] if len(rows) == 1 else None


@register_input_default("m9.include_2b_periods_after_fy")
async def after_fy_months_default(db: AsyncSession, engagement: Engagement) -> Any:
    """Months after the year end up to and including the month of the Sec 16(4) cut-off."""
    cut = cutoff_date(engagement.fy_end)
    return (cut.year - engagement.fy_end.year) * 12 + cut.month - engagement.fy_end.month
