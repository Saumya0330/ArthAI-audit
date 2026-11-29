"""Starting, reproducing, cancelling and reading audit runs (M3 §9.2). Business logic only; the
worker executes runs in ``app.audit.orchestrator``."""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import app
from app.audit import enums, inputs as inputs_mod, registry, requirements, staleness
from app.audit.canon import digest, jsonable
from app.audit.resolver import freeze_params
from app.config import settings
from app.models.audit_framework import AuditRun, AuditRunStage, RulePack, RuleParam
from app.models.staging import IngestionIssue
from app.models.tenancy import Engagement
from app.services import lifecycle, onboarding_service, scope, snapshot_service
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, GateFailedError, NotFoundError, ServiceUnavailableError

log = logging.getLogger(__name__)

# Readiness items that the run gate reports itself (as SNAPSHOT_* codes) - not repeated as READINESS_*.
_COVERED_BY_SNAPSHOT_GATE = {"snapshot_active", "warnings_dispositioned"}


def enqueue_audit_run(run_id: uuid.UUID) -> None:
    """Hand the run to the worker. Isolated so tests can replace it."""
    from app.worker.tasks import run_audit  # lazy: importing configures the broker

    run_audit.send(str(run_id))


@dataclass
class StartRequest:
    stages: list[str]
    include_dependencies: bool = True
    rule_pack_version: str | None = None


@dataclass
class _Gate:
    errors: list[dict[str, str]] = field(default_factory=list)

    def fail(self, code: str, message: str) -> None:
        self.errors.append({"code": code, "message": message})


def _version_key(version: str) -> tuple:
    return tuple(int(p) if p.isdigit() else p for p in version.split("."))


async def pick_pack(db: AsyncSession, pack_id: str, version: str | None) -> RulePack | None:
    rows = (await db.execute(select(RulePack).where(RulePack.pack_id == pack_id))).scalars().all()
    if version:
        return next((r for r in rows if r.version == version), None)
    return max(rows, key=lambda r: _version_key(r.version), default=None)


def _fy_text(p: RulePack) -> str:
    a, b = p.supported_fy_from, p.supported_fy_to
    if (a.month, a.day) == (4, 1) and (b.month, b.day) == (3, 31):
        labels = [f"{y}-{(y + 1) % 100:02d}" for y in range(a.year, b.year)]
        return " and ".join(labels) if labels else str(a)
    return f"{a} to {b}"


async def _snapshot_gate(db: AsyncSession, engagement: Engagement, gate: _Gate):
    snap = await snapshot_service.get_active_snapshot(db, engagement.id)
    if snap is None:
        gate.fail("SNAPSHOT_MISSING", "The engagement has no active Tally data snapshot.")
        return None
    if snap.status == "ready_with_warnings":
        open_n = (await db.execute(
            select(func.count()).select_from(IngestionIssue).where(
                IngestionIssue.job_id == snap.job_id, IngestionIssue.severity == "warning",
                IngestionIssue.disposition.is_(None)))).scalar_one()
        if open_n:
            gate.fail("SNAPSHOT_WARNINGS_OPEN", f"{open_n} ingestion warning(s) still need a disposition.")
    elif snap.status != "ready":
        gate.fail("SNAPSHOT_MISSING", f"The active snapshot has status '{snap.status}'.")
    return snap


async def start_run(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, req: StartRequest,
    actor_id: uuid.UUID | None = None,
) -> AuditRun:
    registry_loader_ensure()
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    gate = _Gate()

    # 1. lifecycle
    if engagement.status in enums.LOCKED_ENGAGEMENT_STATUSES:
        gate.fail("ENGAGEMENT_LOCKED", f"The engagement is {engagement.status} and cannot be audited further.")

    # 2. M2 readiness (blocking items only; snapshot items are reported by gate 3)
    readiness = await onboarding_service.readiness(db, engagement_id, firm_id)
    for item in readiness.items:
        if item.blocking and item.status != "ok" and item.key not in _COVERED_BY_SNAPSHOT_GATE:
            gate.fail(f"READINESS_{item.key.upper()}", item.message)

    # 3. active snapshot
    snapshot = await _snapshot_gate(db, engagement, gate)

    # 4. rule pack
    pack = await pick_pack(db, engagement.rule_pack, req.rule_pack_version)
    if pack is None:
        what = f"{engagement.rule_pack} v{req.rule_pack_version}" if req.rule_pack_version else engagement.rule_pack
        gate.fail("RULE_PACK_NOT_LOADED", f"Rule pack {what} is not loaded.")
    elif not (pack.supported_fy_from <= engagement.fy_start and engagement.fy_end <= pack.supported_fy_to):
        gate.fail("RULE_PACK_FY_UNSUPPORTED",
                  f"Rule pack {pack.pack_id} v{pack.version} supports FY {_fy_text(pack)} only.")

    # 5. stage plan
    unknown = [k for k in req.stages if k not in {s.key for s in registry.all_stages()}]
    for k in unknown:
        gate.fail("STAGE_UNKNOWN", f"Unknown stage '{k}'.")
    planned: list[str] = []
    if not unknown:
        needs = await staleness.stage_needs_run(db, engagement)
        if req.include_dependencies:
            planned = [k for k in registry.with_dependencies(req.stages) if k in req.stages or needs.get(k, True)]
        else:
            planned = registry.topological_order(req.stages)
            for k in planned:
                for dep in registry.get_stage(k).depends_on:
                    if dep not in planned and needs.get(dep, True):
                        gate.fail("STAGE_REQUIREMENT_DEPENDENCY",
                                  f"Stage '{k}' needs a current result of '{dep}'; include dependencies or run it first.")

    # extra (overlay) packs of the planned stages
    extra_pack_rows: list[RulePack] = []
    for k in planned:
        for extra in registry.get_stage(k).extra_packs:
            ep = await pick_pack(db, extra, None)
            if ep is None:
                gate.fail("RULE_PACK_NOT_LOADED", f"Rule pack {extra} (needed by stage '{k}') is not loaded.")
            elif ep.id not in {e.id for e in extra_pack_rows}:
                extra_pack_rows.append(ep)

    # 6. stage requirements
    frozen_inputs: dict[str, Any] | None = None
    pack_rows = ([pack] if pack else []) + extra_pack_rows
    if pack is not None and planned:
        frozen_inputs = await inputs_mod.freeze_inputs(db, engagement, [p.id for p in pack_rows])
        keys = set((await db.execute(
            select(RuleParam.key).where(RuleParam.rule_pack_id.in_([p.id for p in pack_rows])).distinct())).scalars())
        env = requirements.RequirementEnv(db, engagement, keys, frozen_inputs)
        for k in planned:
            wanted = dict(registry.get_stage(k).requires)
            wanted.setdefault("params", [])
            wanted["params"] = sorted(set(wanted["params"]) | {x for r in registry.rules_for_stage(k) for x in r.params})
            for kind, value in wanted.items():
                if not value:
                    continue
                for reason in await requirements.check(env, kind, value):
                    suffix, text = reason if isinstance(reason, tuple) else (kind.upper(), reason)  # a checker may name its own code
                    gate.fail(f"STAGE_REQUIREMENT_{suffix}", f"{k}: {text}")

    # 7. concurrency
    active = (await db.execute(select(AuditRun.id).where(
        AuditRun.engagement_id == engagement_id, AuditRun.status.in_(enums.ACTIVE_RUN_STATUSES)))).first()
    if active:
        gate.fail("RUN_IN_PROGRESS", "Another audit run is queued or running for this engagement.")

    if gate.errors:
        raise GateFailedError("Audit run cannot start", gate.errors)
    assert pack is not None and snapshot is not None and frozen_inputs is not None

    # ---- freeze pins (C1)
    rows = (await db.execute(select(RuleParam).where(RuleParam.rule_pack_id.in_([p.id for p in pack_rows])))).scalars().all()
    params_resolved = jsonable(freeze_params(
        rows, [{"pack_id": p.pack_id, "version": p.version} for p in pack_rows], engagement.fy_start, engagement.fy_end))
    run = AuditRun(
        firm_id=firm_id, engagement_id=engagement_id, snapshot_id=snapshot.id,
        mapping_version_id=await staleness.current_mapping_version_id(db, engagement),
        rule_pack_id=pack.id, params_resolved=params_resolved, params_digest=digest(params_resolved),
        inputs_frozen=frozen_inputs, inputs_digest=inputs_mod.inputs_digest(frozen_inputs),
        code_version=code_version(), stages_requested=list(req.stages), stages_planned=planned,
        status="queued", triggered_by=actor_id,
    )
    return await _create_and_enqueue(db, engagement, run, planned, actor_id, action="audit_run.started")


def code_version() -> str:
    return f"{app.__version__}+{settings.build_sha}" if settings.build_sha else app.__version__


def registry_loader_ensure() -> None:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()


async def _create_and_enqueue(
    db: AsyncSession, engagement: Engagement, run: AuditRun, planned: list[str],
    actor_id: uuid.UUID | None, *, action: str,
) -> AuditRun:
    db.add(run)
    try:
        await db.flush()
    except IntegrityError:  # lost the race for the one-active-run unique index
        await db.rollback()
        raise GateFailedError("Audit run cannot start", [
            {"code": "RUN_IN_PROGRESS", "message": "Another audit run is queued or running for this engagement."}]) from None
    for seq, key in enumerate(planned, start=1):
        db.add(AuditRunStage(firm_id=run.firm_id, audit_run_id=run.id, stage_key=key, seq=seq))
    lifecycle.mark_in_audit_on_first_run(engagement)
    record_audit(
        db, firm_id=run.firm_id, actor_id=actor_id, action=action, object_type="audit_run", object_id=run.id,
        detail={"stages": planned, "snapshot_id": str(run.snapshot_id), "rule_pack_id": str(run.rule_pack_id)},
    )
    await db.commit()
    try:
        enqueue_audit_run(run.id)
    except Exception as exc:  # broker down: do not leave a run that will never start
        log.error("could not enqueue audit run %s (%s)", run.id, type(exc).__name__)
        run.status = "failed"
        run.error_summary = "queue unavailable"
        await db.commit()
        raise ServiceUnavailableError("Background queue unavailable; please retry shortly") from exc
    await db.refresh(run)
    return run


async def reproduce_run(
    db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID, actor_id: uuid.UUID | None = None
) -> AuditRun:
    """New run with IDENTICAL pins; the worker compares checksums and sets ``reproducible`` (§7.4)."""
    registry_loader_ensure()
    original = await get_run(db, firm_id, run_id)
    engagement = await scope.get_engagement(db, original.engagement_id, firm_id)
    errors: list[dict[str, str]] = []
    if engagement.status in enums.LOCKED_ENGAGEMENT_STATUSES:
        errors.append({"code": "ENGAGEMENT_LOCKED", "message": f"The engagement is {engagement.status}."})
    if original.status not in ("completed", "partial"):
        errors.append({"code": "INVALID_TRANSITION", "message": f"Only completed or partial runs can be reproduced (status is '{original.status}')."})
    if (await db.execute(select(AuditRun.id).where(
            AuditRun.engagement_id == engagement.id, AuditRun.status.in_(enums.ACTIVE_RUN_STATUSES)))).first():
        errors.append({"code": "RUN_IN_PROGRESS", "message": "Another audit run is queued or running for this engagement."})
    if errors:
        raise GateFailedError("Audit run cannot be reproduced", errors)

    run = AuditRun(
        firm_id=firm_id, engagement_id=engagement.id, snapshot_id=original.snapshot_id,
        mapping_version_id=original.mapping_version_id, rule_pack_id=original.rule_pack_id,
        params_resolved=original.params_resolved, params_digest=original.params_digest,
        inputs_frozen=original.inputs_frozen, inputs_digest=original.inputs_digest,
        code_version=original.code_version, stages_requested=list(original.stages_planned),
        stages_planned=list(original.stages_planned), status="queued", reproduces_run_id=original.id,
        triggered_by=actor_id,
    )
    return await _create_and_enqueue(db, engagement, run, list(original.stages_planned), actor_id, action="audit_run.reproduce_started")


async def cancel_run(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> AuditRun:
    run = await get_run(db, firm_id, run_id)
    if run.status not in enums.ACTIVE_RUN_STATUSES:
        raise ConflictError(f"Run is already {run.status}")
    run.cancel_requested = True
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="audit_run.cancel_requested",
                 object_type="audit_run", object_id=run.id)
    await db.commit()
    await db.refresh(run)
    return run


async def get_run(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> AuditRun:
    run = await db.get(AuditRun, run_id)
    if run is None or run.firm_id != firm_id:
        raise NotFoundError("Audit run not found")
    return run


async def get_run_detail(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> tuple[AuditRun, list[AuditRunStage], RulePack]:
    run = await get_run(db, firm_id, run_id)
    stages = (await db.execute(
        select(AuditRunStage).where(AuditRunStage.audit_run_id == run_id).order_by(AuditRunStage.seq))).scalars().all()
    pack = await db.get(RulePack, run.rule_pack_id)
    return run, list(stages), pack


async def list_runs(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, limit: int, offset: int) -> tuple[list[AuditRun], int]:
    await scope.get_engagement(db, engagement_id, firm_id)
    cond = (AuditRun.engagement_id == engagement_id,)
    total = (await db.execute(select(func.count()).select_from(AuditRun).where(*cond))).scalar_one()
    rows = (await db.execute(
        select(AuditRun).where(*cond).order_by(AuditRun.queued_at.desc(), AuditRun.id).limit(limit).offset(offset))).scalars().all()
    return list(rows), total


__all__ = [
    "StartRequest", "start_run", "reproduce_run", "cancel_run", "get_run", "get_run_detail", "list_runs",
    "code_version",
]
