"""Findings workbench endpoints (M3 §10). HTTP only."""
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.audit import (
    AssignRequest, BulkTransitionRequest, BulkTransitionResponse, CommentRequest, EvidenceOut, FindingDetailOut,
    FindingEventOut, FindingOut, LawReferenceOut, TransitionRequest,
)
from app.schemas.common import Page
from app.services import finding_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]

engagement_router = APIRouter()  # mounted at /engagements
router = APIRouter()  # mounted at /findings


@engagement_router.get("/{engagement_id}/findings", response_model=Page[FindingOut])
async def list_findings(
    engagement_id: uuid.UUID, db: Db, firm_id: Firm,
    scope: Literal["current", "all"] = "current", audit_run_id: uuid.UUID | None = None,
    stage: str | None = None, module: str | None = None, rule_id: str | None = None,
    severity: Literal["high", "medium", "low", "info"] | None = None,
    status: Literal["open", "investigating", "escalated", "closed"] | None = None,
    conclusion: Literal["no_exception", "exception_reportable", "exception_not_reportable"] | None = None,
    needs_reconfirmation: bool | None = None, search: str | None = None, sort: str = "severity",
    limit: Limit = 50, offset: Offset = 0,
):
    flt = finding_service.FindingFilters(
        scope=scope, audit_run_id=audit_run_id, stage=stage, module=module, rule_id=rule_id, severity=severity,
        status=status, conclusion=conclusion, needs_reconfirmation=needs_reconfirmation, search=search, sort=sort)
    rows, total = await finding_service.list_findings(db, firm_id, engagement_id, flt, limit, offset)
    return Page[FindingOut](items=[FindingOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.post("/bulk-transition", response_model=BulkTransitionResponse)
async def bulk_transition(body: BulkTransitionRequest, db: Db, firm_id: Firm, actor: Actor):
    results = await finding_service.bulk_transition(
        db, firm_id, body.finding_ids, body.to_status, body.conclusion, body.note, actor)
    return BulkTransitionResponse(results=results)


@router.get("/{finding_id}", response_model=FindingDetailOut)
async def get_finding(
    finding_id: uuid.UUID, db: Db, firm_id: Firm,
    evidence_offset: Offset = 0, evidence_limit: Annotated[int, Query(ge=1, le=1000)] = 100,
):
    d = await finding_service.get_finding_detail(db, firm_id, finding_id, evidence_offset, evidence_limit)
    return FindingDetailOut(
        finding=FindingOut.model_validate(d["finding"]),
        evidence=[EvidenceOut.model_validate(e) for e in d["evidence"]],
        events=[FindingEventOut.model_validate(e) for e in d["events"]],
        citations=[LawReferenceOut.model_validate(c) for c in d["citations"]],
    )


@router.post("/{finding_id}/transition", response_model=FindingOut)
async def transition(finding_id: uuid.UUID, body: TransitionRequest, db: Db, firm_id: Firm, actor: Actor):
    return await finding_service.transition(db, firm_id, finding_id, body.to_status, body.conclusion, body.note, actor)


@router.post("/{finding_id}/comments", response_model=FindingEventOut, status_code=201)
async def comment(finding_id: uuid.UUID, body: CommentRequest, db: Db, firm_id: Firm, actor: Actor):
    return await finding_service.add_comment(db, firm_id, finding_id, body.note, actor)


@router.post("/{finding_id}/assign", response_model=FindingOut)
async def assign(finding_id: uuid.UUID, body: AssignRequest, db: Db, firm_id: Firm, actor: Actor):
    return await finding_service.assign(db, firm_id, finding_id, body.user_id, actor)
