"""M10 endpoints (M10 section 8), deductor side: payee x section table, events behind a row, deposits against due dates, clause 34 tables.
The 26AS / AIS upload and reconciliation endpoints follow once the file layouts are known."""
import uuid
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id, get_file_store
from app.models.m10 import M10Clause34, M10CreditRecon, M10DeductionEvent, M10Deposit, M10PayeeSection
from app.services import audit_run_service, tds_file_service
from app.services.errors import InvalidRequestError, NotFoundError
from app.storage.base import FileStore

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
run_router = APIRouter()  # mounted under /audit-runs
engagement_router = APIRouter()  # mounted under /engagements
file_router = APIRouter()  # mounted under /tds-files
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

STATUS_FILTERS = ("applicable", "below_threshold", "not_applicable_entity", "nil_declared", "overseas_review", "not_deducted", "short", "excess", "not_deposited", "late_deposit", "has_lead")


def _s(x) -> str | None:
    return None if x is None else str(x)


def row_view(r: M10PayeeSection) -> dict[str, Any]:
    issues = [name for name, on in (("not_deducted", r.not_deducted_tds > 0), ("short_deducted", r.short_tds > 0), ("excess", r.excess_tds > 0),
                                    ("not_deposited", r.deducted_tds - r.deposited_tds > Decimal("1.00")), ("late_deposit", r.max_deposit_delay_days > 0), ("no_pan", bool(r.flags.get("pan_missing")) and r.expected_tds > 0),
                                    ("lead_40a", r.lead_amount_40a > 0)) if on]
    return {"id": str(r.id), "payee_key": r.payee_key, "payee_name": r.payee_name, "pan": r.pan, "deductee_type": r.deductee_type, "section": r.section, "applicability": r.applicability,
            "base_total": _s(r.base_total), "deductible_base": _s(r.deductible_base), "threshold_basis": r.threshold_basis, "expected_tds": _s(r.expected_tds), "deducted_tds": _s(r.deducted_tds),
            "short_tds": _s(r.short_tds), "not_deducted_tds": _s(r.not_deducted_tds), "excess_tds": _s(r.excess_tds), "deposited_tds": _s(r.deposited_tds),
            "max_deposit_delay_days": r.max_deposit_delay_days, "interest_estimate": _s(r.interest_estimate), "lead_base_40a": _s(r.lead_base_40a), "lead_amount_40a": _s(r.lead_amount_40a),
            "flags": r.flags, "issues": issues}


@run_router.get("/{run_id}/m10/payee-sections")
async def payee_sections(run_id: uuid.UUID, db: Db, firm_id: Firm, section: str | None = None, status: str | None = None, search: str | None = None,
                         limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    if status is not None and status not in STATUS_FILTERS:
        raise InvalidRequestError(f"status must be one of {', '.join(STATUS_FILTERS)}")
    q = select(M10PayeeSection).where(M10PayeeSection.audit_run_id == run.id)
    if section:
        q = q.where(M10PayeeSection.section == section)
    if search:
        q = q.where(M10PayeeSection.payee_name.ilike(f"%{search.strip()}%") | M10PayeeSection.pan.ilike(f"%{search.strip()}%"))
    cond = {"not_deducted": M10PayeeSection.not_deducted_tds > 0, "short": M10PayeeSection.short_tds > 0, "excess": M10PayeeSection.excess_tds > 0,
            "not_deposited": M10PayeeSection.deducted_tds - M10PayeeSection.deposited_tds > Decimal("1.00"), "late_deposit": M10PayeeSection.max_deposit_delay_days > 0,
            "has_lead": M10PayeeSection.lead_amount_40a > 0}
    if status in cond:
        q = q.where(cond[status])
    elif status:
        q = q.where(M10PayeeSection.applicability == status)
    rows = (await db.execute(q.order_by(M10PayeeSection.section, M10PayeeSection.payee_name, M10PayeeSection.id))).scalars().all()
    if not rows and not (await db.execute(select(func.count()).select_from(M10PayeeSection).where(M10PayeeSection.audit_run_id == run.id))).scalar_one():
        raise NotFoundError("This run has no TDS output; run stage m10.tds")
    totals = {k: str(sum((getattr(r, k) for r in rows), Decimal(0))) for k in ("base_total", "expected_tds", "deducted_tds", "short_tds", "not_deducted_tds", "interest_estimate", "lead_amount_40a")}
    return {"items": [row_view(r) for r in rows[offset: offset + limit]], "total": len(rows), "totals": totals, "limit": limit, "offset": offset,
            "labels": {"interest_estimate": "ESTIMATE", "lead_amount_40a": "LEAD (not a conclusion)"}}


@run_router.get("/{run_id}/m10/events")
async def events(run_id: uuid.UUID, db: Db, firm_id: Firm, payee_key: str | None = None, section: str | None = None) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    q = select(M10DeductionEvent).where(M10DeductionEvent.audit_run_id == run.id)
    if payee_key:
        q = q.where(M10DeductionEvent.payee_key == payee_key)
    if section:
        q = q.where(M10DeductionEvent.section == section)
    rows = (await db.execute(q.order_by(M10DeductionEvent.payee_name, M10DeductionEvent.section, M10DeductionEvent.event_date, M10DeductionEvent.voucher_key))).scalars().all()
    return {"items": [{"id": str(e.id), "payee_key": e.payee_key, "payee_name": e.payee_name, "section": e.section, "event_type": e.event_type, "voucher_id": str(e.voucher_id), "voucher_key": e.voucher_key,
                       "event_date": e.event_date.isoformat(), "base_amount": _s(e.base_amount), "deductible_base": _s(e.deductible_base), "rate_pct": _s(e.rate_pct), "expected_tds": _s(e.expected_tds),
                       "tds_deducted": _s(e.tds_deducted), "deducted_on": e.deducted_on.isoformat() if e.deducted_on else None, "allocation_estimated": e.allocation_estimated,
                       "notes": e.detail.get("notes", []), "expense_ledger": e.detail.get("expense_ledger"), "narration": e.detail.get("narration"), "parts": e.detail.get("parts", [])} for e in rows],
            "total": len(rows)}


@run_router.get("/{run_id}/m10/deposits")
async def deposits(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    """The deposits made (books and input) and the calendar: for each month of deduction, the tax deducted, the due date, the date it was fully covered and the delay."""
    run = await audit_run_service.get_run(db, firm_id, run_id)
    deps = (await db.execute(select(M10Deposit).where(M10Deposit.audit_run_id == run.id).order_by(M10Deposit.paid_on, M10Deposit.amount))).scalars().all()
    evs = (await db.execute(select(M10DeductionEvent).where(M10DeductionEvent.audit_run_id == run.id))).scalars().all()
    cal: dict[str, dict[str, Any]] = {}
    for e in evs:
        for p in e.detail.get("parts", []):
            month = p["date"][:7]
            c = cal.setdefault(month, {"month": month, "deducted": Decimal(0), "covered": Decimal(0), "due_date": p["due"], "paid_on": None, "delay_days": 0, "all_covered": True})
            c["deducted"] += Decimal(p["amount"])
            c["covered"] += Decimal(p["covered"])
            if p["paid_on"] is None:
                c["all_covered"] = False
            elif c["paid_on"] is None or p["paid_on"] > c["paid_on"]:
                c["paid_on"] = p["paid_on"]
            c["delay_days"] = max(c["delay_days"], p["delay_days"] or 0)
    return {"items": [{"id": str(d.id), "month": d.month, "section": d.section, "amount": _s(d.amount), "paid_on": d.paid_on.isoformat(), "source": d.source, "challan_no": d.challan_no, "detail": d.detail} for d in deps],
            "calendar": [{**c, "deducted": str(c["deducted"]), "covered": str(c["covered"]), "uncovered": str(c["deducted"] - c["covered"]),
                          "status": "not_deposited" if not c["all_covered"] else "late" if c["delay_days"] else "in_time"} for _m, c in sorted(cal.items())]}


@run_router.get("/{run_id}/m10/clause34")
async def clause34(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    rows = (await db.execute(select(M10Clause34).where(M10Clause34.audit_run_id == run.id).order_by(M10Clause34.row_type, M10Clause34.key))).scalars().all()
    if not rows:
        raise NotFoundError("This run has no clause 34 output; run stage m10.tds")
    return {t: [r.data for r in rows if r.row_type == t] for t in ("34a", "34b", "34c")} | {"note": "Columns follow the plan and are [VERIFY] against the current Form 3CD; interest is an ESTIMATE."}


@engagement_router.post("/{engagement_id}/tds-files", status_code=201)
async def upload_tds_file(engagement_id: uuid.UUID, file: UploadFile, db: Db, firm_id: Firm, user_id: User, kind: Annotated[str, Form()], file_store: FileStore = Depends(get_file_store)) -> dict[str, Any]:
    return await tds_file_service.upload(db, file_store, firm_id, engagement_id, file, user_id, kind=kind)


@engagement_router.get("/{engagement_id}/tds-files")
async def list_tds_files(engagement_id: uuid.UUID, db: Db, firm_id: Firm, kind: str | None = None) -> dict[str, Any]:
    return await tds_file_service.list_files(db, firm_id, engagement_id, kind)


@file_router.get("/{file_id}/entries")
async def tds_file_entries(file_id: uuid.UUID, db: Db, firm_id: Firm, limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    return await tds_file_service.entries(db, firm_id, file_id, limit, offset)


@run_router.get("/{run_id}/m10/credits")
async def credits(run_id: uuid.UUID, db: Db, firm_id: Firm, bucket: str | None = None) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    if bucket is not None and bucket not in ("matched", "variance", "books_only", "26as_only"):
        raise InvalidRequestError("bucket must be matched, variance, books_only or 26as_only")
    q = select(M10CreditRecon).where(M10CreditRecon.audit_run_id == run.id)
    counts = dict((await db.execute(select(M10CreditRecon.bucket, func.count()).where(M10CreditRecon.audit_run_id == run.id).group_by(M10CreditRecon.bucket))).all())
    if bucket:
        q = q.where(M10CreditRecon.bucket == bucket)
    rows = (await db.execute(q.order_by(M10CreditRecon.bucket, M10CreditRecon.deductor_name, M10CreditRecon.id))).scalars().all()
    return {"items": [{"id": str(r.id), "deductor_key": r.deductor_key, "deductor_name": r.deductor_name, "bucket": r.bucket, "books": r.books, "portal": r.portal, "differences": r.differences} for r in rows],
            "bucket_counts": counts, "total": len(rows)}
