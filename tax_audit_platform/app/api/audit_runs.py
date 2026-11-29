"""Stage status and audit runs (M3 §10). HTTP only."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import staleness
from app.audit.registry_loader import ensure_loaded
from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.audit import (
    AuditRunOut, AuditRunStart, AuditRunStarted, HeadOut, RulePackRef, RunStageOut, StageStatusOut,
    StageStatusResponse,
)
from app.schemas.common import Page
from app.services import audit_run_service, scope

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]

engagement_router = APIRouter()  # mounted at /engagements
router = APIRouter()  # mounted at /audit-runs


def _run_out(run, stages, pack) -> AuditRunOut:
    return AuditRunOut(
        id=run.id, engagement_id=run.engagement_id, status=run.status, cancel_requested=run.cancel_requested,
        snapshot_id=run.snapshot_id, mapping_version_id=run.mapping_version_id,
        rule_pack=RulePackRef(pack_id=pack.pack_id, version=pack.version), params_digest=run.params_digest,
        inputs_digest=run.inputs_digest, code_version=run.code_version, stages_requested=run.stages_requested,
        stages_planned=run.stages_planned, checksum=run.checksum, reproduces_run_id=run.reproduces_run_id,
        reproducible=run.reproducible, queued_at=run.queued_at, started_at=run.started_at,
        finished_at=run.finished_at, error_summary=run.error_summary,
        stages=[RunStageOut.model_validate(s) for s in stages],
    )


@engagement_router.get("/{engagement_id}/stage-status", response_model=StageStatusResponse)
async def stage_status(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    ensure_loaded()
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    items = []
    for st in await staleness.stage_statuses(db, engagement):
        head = None
        if st.head:
            head = HeadOut(audit_run_id=st.head.audit_run_id, finished_at=st.head.finished_at,
                           finding_counts=st.head.finding_counts)
        items.append(StageStatusOut(
            stage_key=st.stage_key, module=st.module, title=st.title, depends_on=st.depends_on, head=head,
            stale=st.stale, stale_reasons=st.stale_reasons, running=st.running,
            newer_rule_pack_available=st.newer_rule_pack_available))
    return StageStatusResponse(stages=items)


@engagement_router.post("/{engagement_id}/audit-runs", response_model=AuditRunStarted, status_code=202)
async def start_run(engagement_id: uuid.UUID, body: AuditRunStart, db: Db, firm_id: Firm, actor: Actor):
    run = await audit_run_service.start_run(
        db, firm_id, engagement_id,
        audit_run_service.StartRequest(stages=body.stages, include_dependencies=body.include_dependencies,
                                       rule_pack_version=body.rule_pack_version),
        actor)
    return AuditRunStarted(audit_run_id=run.id, stages_planned=run.stages_planned)


@engagement_router.get("/{engagement_id}/audit-runs", response_model=Page[AuditRunOut])
async def list_runs(engagement_id: uuid.UUID, db: Db, firm_id: Firm, limit: Limit = 50, offset: Offset = 0):
    runs, total = await audit_run_service.list_runs(db, firm_id, engagement_id, limit, offset)
    items = []
    for r in runs:
        run, stages, pack = await audit_run_service.get_run_detail(db, firm_id, r.id)
        items.append(_run_out(run, stages, pack))
    return Page[AuditRunOut](items=items, total=total, limit=limit, offset=offset)


@router.get("/{run_id}", response_model=AuditRunOut)
async def get_run(run_id: uuid.UUID, db: Db, firm_id: Firm):
    return _run_out(*await audit_run_service.get_run_detail(db, firm_id, run_id))


@router.post("/{run_id}/cancel", response_model=AuditRunOut, status_code=202)
async def cancel(run_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor):
    await audit_run_service.cancel_run(db, firm_id, run_id, actor)
    return _run_out(*await audit_run_service.get_run_detail(db, firm_id, run_id))


@router.post("/{run_id}/reproduce", response_model=AuditRunStarted, status_code=202)
async def reproduce(run_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor):
    run = await audit_run_service.reproduce_run(db, firm_id, run_id, actor)
    return AuditRunStarted(audit_run_id=run.id, stages_planned=run.stages_planned)
