"""Prior-year balance sources (M4 section 7): find the previous engagement, derive the default source,
and tell M3 when prior-year data changed (digest provider => staleness INPUTS_CHANGED)."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.inputs import register_digest_provider, register_input_default
from app.m4.keys import OPENING_BALANCES
from app.models.source import DataSnapshot
from app.models.tenancy import Engagement
from app.services import snapshot_service


def _prior_label(fy_label: str | None) -> str | None:
    if not fy_label or len(fy_label) != 7 or fy_label[4] != "-":
        return None
    try:
        start = int(fy_label[:4]) - 1
    except ValueError:
        return None
    return f"{start}-{(start + 1) % 100:02d}"


async def find_prior_engagement(db: AsyncSession, engagement: Engagement) -> tuple[Engagement, DataSnapshot] | None:
    """Previous-FY engagement of the SAME client (never another client): ``fy_end = fy_start - 1 day``,
    falling back to the FY label immediately before; non-archived; with an ACTIVE snapshot.
    (When M12 sign-off exists the snapshot pinned by that sign-off will be preferred.)"""
    candidates = (await db.execute(
        select(Engagement).where(
            Engagement.client_id == engagement.client_id, Engagement.id != engagement.id,
            Engagement.status != "archived", Engagement.fy_end == engagement.fy_start - timedelta(days=1))
        .order_by(Engagement.created_at.desc()))).scalars().all()
    if not candidates:
        label = _prior_label(engagement.fy_label)
        if label:
            candidates = (await db.execute(
                select(Engagement).where(
                    Engagement.client_id == engagement.client_id, Engagement.id != engagement.id,
                    Engagement.status != "archived", Engagement.fy_label == label)
                .order_by(Engagement.created_at.desc()))).scalars().all()
    for cand in candidates:
        snap = await snapshot_service.get_active_snapshot(db, cand.id)
        if snap is not None:
            return cand, snap
    return None


@register_input_default("prior_year.source")
async def derive_prior_year_source(db: AsyncSession, engagement: Engagement) -> str:
    return "prior_engagement" if await find_prior_engagement(db, engagement) else "none"


@register_digest_provider("m4_prior_year", stages=[OPENING_BALANCES])
async def prior_year_digest(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    """Frozen with the run: which prior-year snapshot the comparison used. If the prior engagement is
    re-ingested and re-activated, ``m4.opening_balances`` becomes stale."""
    found = await find_prior_engagement(db, engagement)
    return {"prior_snapshot_id": str(found[1].id) if found else None}


def link_rows(value: Any) -> list[dict[str, str]]:
    """Rows of the ``prior_year.ledger_links`` input from either shape the input service returns:
    a bare list (definition default) or the stored table ``{"columns": ..., "rows": [...]}``."""
    rows = value.get("rows", []) if isinstance(value, dict) else (value or [])
    return [dict(r) for r in rows]
