"""M9 endpoints (M9 section 9): portal-file upload and listing, parsed documents, reconciliation rows, summary, clause 44, match decisions."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id, get_file_store
from app.models.m9 import M9Clause44, M9Match, M9Summary
from app.services import audit_run_service, portal_service
from app.services.errors import InvalidRequestError, NotFoundError
from app.storage.base import FileStore

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

engagement_router = APIRouter()  # mounted under /engagements
portal_router = APIRouter()  # mounted under /portal-files
run_router = APIRouter()  # mounted under /audit-runs


@engagement_router.post("/{engagement_id}/portal-files", status_code=201)
async def upload_portal_file(engagement_id: uuid.UUID, file: UploadFile, db: Db, firm_id: Firm, user_id: User, kind: Annotated[str, Form()],
                             gstin: Annotated[str | None, Form()] = None, period: Annotated[str | None, Form()] = None,
                             file_store: FileStore = Depends(get_file_store)) -> dict[str, Any]:
    return await portal_service.upload(db, file_store, firm_id, engagement_id, file, user_id, kind=kind, gstin=gstin, period=period)


@engagement_router.get("/{engagement_id}/portal-files")
async def list_portal_files(engagement_id: uuid.UUID, db: Db, firm_id: Firm, kind: str | None = None) -> dict[str, Any]:
    return await portal_service.list_files(db, firm_id, engagement_id, kind)


@engagement_router.post("/{engagement_id}/gst-match-decisions", status_code=201)
async def decide(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await portal_service.decide(db, firm_id, engagement_id, user_id, body)


@portal_router.get("/{portal_file_id}/documents")
async def documents(portal_file_id: uuid.UUID, db: Db, firm_id: Firm, section: str | None = None, limit: Annotated[int, Query(ge=1, le=500)] = 100,
                    offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    return await portal_service.documents(db, firm_id, portal_file_id, section, limit, offset)


@run_router.get("/{run_id}/m9/matches")
async def matches(run_id: uuid.UUID, db: Db, firm_id: Firm, kind: str = "itc", bucket: str | None = None, supplier: str | None = None,
                  limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    if kind not in ("itc", "outward"):
        raise InvalidRequestError("kind must be 'itc' or 'outward'")
    q = select(M9Match).where(M9Match.audit_run_id == run.id, M9Match.kind == kind)
    if bucket:
        q = q.where(M9Match.bucket == bucket)
    if supplier:
        q = q.where(M9Match.summary["party"].astext.ilike(f"%{supplier}%") | M9Match.summary["gstin"].astext.ilike(f"%{supplier}%"))
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    counts = dict((await db.execute(select(M9Match.bucket, func.count()).where(M9Match.audit_run_id == run.id, M9Match.kind == kind).group_by(M9Match.bucket))).all())
    rows = (await db.execute(q.order_by(M9Match.bucket, M9Match.books_key, M9Match.portal_key, M9Match.id).limit(limit).offset(offset))).scalars().all()
    return {"items": [{"id": str(m.id), "kind": m.kind, "tier": m.tier, "bucket": m.bucket, "books_key": m.books_key, "portal_key": m.portal_key, "differences": m.differences,
                       "decision_applied": m.decision_applied, **m.summary} for m in rows], "total": total, "bucket_counts": counts, "limit": limit, "offset": offset}


@run_router.get("/{run_id}/m9/summary")
async def summary(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    rows = (await db.execute(select(M9Summary).where(M9Summary.audit_run_id == run.id).order_by(M9Summary.scope, M9Summary.period))).scalars().all()
    if not rows:
        raise NotFoundError("This run has no GST summary; run stage m9.gst")
    return {"gstin": rows[0].gstin, "monthly": [{"period": r.period, "rows": r.rows, "sources": r.sources} for r in rows if r.scope == "monthly"],
            "annual": next(({"period": r.period, "rows": r.rows, "sources": r.sources} for r in rows if r.scope == "annual"), None)}


@run_router.get("/{run_id}/m9/clause44")
async def clause44(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    rows = (await db.execute(select(M9Clause44).where(M9Clause44.audit_run_id == run.id).order_by(M9Clause44.row_type, M9Clause44.key))).scalars().all()
    if not rows:
        raise NotFoundError("This run has no clause 44 output; run stage m9.gst")
    return {"table": next(r.data for r in rows if r.row_type == "table"), "parties": [r.data for r in rows if r.row_type == "party"],
            "excluded": [r.data for r in rows if r.row_type == "excluded"]}
