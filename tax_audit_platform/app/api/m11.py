"""M11 endpoints (M11 section 10): catalogue, final Form 3CD view, one clause, edits, firm profile and members, report particulars."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.services import form3cd_service as svc

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

catalog_router = APIRouter()  # /form3cd
engagement_router = APIRouter()  # /engagements
firm_router = APIRouter()  # /


@catalog_router.get("/catalog")
async def catalog(firm_id: Firm, version: str | None = None) -> dict[str, Any]:
    return svc.catalogue_view(version)


@engagement_router.get("/{engagement_id}/form3cd")
async def final_view(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await svc.final_view(db, firm_id, engagement_id)


@engagement_router.get("/{engagement_id}/form3cd/clauses/{clause}")
async def clause(engagement_id: uuid.UUID, clause: str, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await svc.clause_detail(db, firm_id, engagement_id, clause)


@engagement_router.put("/{engagement_id}/form3cd/clauses/{clause}")
async def put_clause(engagement_id: uuid.UUID, clause: str, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await svc.put_edit(db, firm_id, engagement_id, clause, user_id, body)


@engagement_router.get("/{engagement_id}/report-particulars")
async def get_particulars(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await svc.get_particulars(db, firm_id, engagement_id)


@engagement_router.put("/{engagement_id}/report-particulars")
async def put_particulars(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    return await svc.put_particulars(db, firm_id, engagement_id, user_id, body)


@firm_router.get("/firm-profile")
async def get_profile(db: Db, firm_id: Firm) -> dict[str, Any]:
    return await svc.get_firm_profile(db, firm_id)


@firm_router.put("/firm-profile")
async def put_profile(body: dict[str, Any], db: Db, firm_id: Firm) -> dict[str, Any]:
    return await svc.put_firm_profile(db, firm_id, body)


@firm_router.get("/firm-members")
async def members(db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    return await svc.list_members(db, firm_id)


@firm_router.put("/firm-members")
async def put_members(body: list[dict[str, Any]], db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    return await svc.put_members(db, firm_id, body)


run_router = APIRouter()  # /audit-runs
WORK = {"depreciation": "M11DepreciationBlock", "partners-40b": "M11Partner40b", "sec43b": "M1143bItem", "msme": "M1143bhItem", "employee-funds": "M11361VaItem", "related-parties": "M11RelatedPartyTxn",
        "loans": "M11LoanListing", "ratios": "M11Ratio"}


@run_router.get("/{run_id}/m11/{work_table}")
async def work_table(run_id: uuid.UUID, work_table: str, db: Db, firm_id: Firm) -> dict[str, Any]:
    from sqlalchemy import select  # noqa: PLC0415

    from app.models import m11 as models  # noqa: PLC0415
    from app.services import audit_run_service  # noqa: PLC0415
    from app.services.errors import NotFoundError  # noqa: PLC0415

    name = WORK.get(work_table)
    if name is None:
        raise NotFoundError(f"unknown work table; use one of {', '.join(sorted(WORK))}")
    run = await audit_run_service.get_run(db, firm_id, run_id)
    model = getattr(models, name)
    rows = (await db.execute(select(model).where(model.audit_run_id == run.id).order_by(model.key))).scalars().all()
    return {"table": work_table, "audit_run_id": str(run.id), "items": [r.data for r in rows], "total": len(rows)}
