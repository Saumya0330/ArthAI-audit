"""M7 endpoints (M7 section 8): JET profile, scored entries, the unusual-combination catalogue. Findings use the M3 endpoints."""
import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.m4.explorer import s as money
from app.m7.defaults import load_combinations
from app.models.m7 import M7EntryScore, M7Profile
from app.services import audit_run_service
from app.services.errors import InvalidRequestError, NotFoundError

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]

run_router = APIRouter()  # mounted under /audit-runs
jet_router = APIRouter()  # mounted under /jet


@run_router.get("/{run_id}/m7/profile")
async def profile(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    p = (await db.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one_or_none()
    if p is None:
        raise NotFoundError("This run has no journal entry testing profile")
    return {"reconciled": p.reconciled, "reconciliation": p.reconciliation, "population": p.population, "attribute_counts": p.attribute_counts,
            "notes": p.notes, "benford": p.benford}


@run_router.get("/{run_id}/m7/entries")
async def entries(
    run_id: uuid.UUID, db: Db, firm_id: Firm, min_score: Annotated[int, Query(ge=0)] = 0, attribute: str | None = None, user: str | None = None,
    date_from: Annotated[date | None, Query(alias="from")] = None, date_to: Annotated[date | None, Query(alias="to")] = None,
    sort: str = "score", limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    q = select(M7EntryScore).where(M7EntryScore.audit_run_id == run.id, M7EntryScore.score >= min_score)
    if attribute:
        q = q.where(M7EntryScore.attributes.any(attribute))
    if user:
        q = q.where(M7EntryScore.entered_by == user)
    if date_from:
        q = q.where(M7EntryScore.day >= date_from)
    if date_to:
        q = q.where(M7EntryScore.day <= date_to)
    order = {"score": [M7EntryScore.score.desc(), M7EntryScore.amount.desc(), M7EntryScore.voucher_key],
             "amount": [M7EntryScore.amount.desc(), M7EntryScore.score.desc(), M7EntryScore.voucher_key]}.get(sort)
    if order is None:
        raise InvalidRequestError("sort must be 'score' or 'amount'")
    rows = (await db.execute(q.order_by(*order))).scalars().all()
    return {"items": [{"voucher_id": str(r.voucher_id), "voucher_key": r.voucher_key, "date": r.day.isoformat(), "voucher_type": r.voucher_type,
                       "amount": money(r.amount), "attributes": list(r.attributes), "score": r.score, "user": r.entered_by} for r in rows[offset: offset + limit]],
            "total": len(rows), "limit": limit, "offset": offset}


@jet_router.get("/combinations")
async def combinations(firm_id: Firm) -> list[dict[str, Any]]:
    return [{"code": c.code, "description": c.description, "debit": {"heads": list(c.debit.heads), "tags": list(c.debit.tags)},
             "credit": {"heads": list(c.credit.heads), "tags": list(c.credit.tags)}} for c in load_combinations()]
