"""Stage heads and staleness (M3 §9.4).

The HEAD of a stage = the latest COMPLETED ``audit_run_stage`` of the engagement (never "latest run
by timestamp" - a failed or partial later run must not hide a good earlier head).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit import registry
from app.audit.enums import ACTIVE_RUN_STATUSES, SEVERITIES
from app.models.audit_framework import AuditRun, AuditRunStage, Finding, RulePack
from app.models.tenancy import Engagement
from app.services import snapshot_service

SNAPSHOT_CHANGED = "SNAPSHOT_CHANGED"
MAPPING_CHANGED = "MAPPING_CHANGED"
INPUTS_CHANGED = "INPUTS_CHANGED"
DEPENDENCY_RERUN = "DEPENDENCY_RERUN"


@dataclass
class StageHead:
    audit_run_id: uuid.UUID
    stage_key: str
    finished_at: datetime | None
    snapshot_id: uuid.UUID
    mapping_version_id: uuid.UUID | None
    rule_pack_id: uuid.UUID
    inputs_frozen: dict[str, Any]
    finding_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class StageStatus:
    stage_key: str
    module: str
    title: str
    depends_on: list[str]
    head: StageHead | None
    stale: bool
    stale_reasons: list[str]
    running: bool
    newer_rule_pack_available: bool


async def current_mapping_version_id(db: AsyncSession, engagement: Engagement) -> uuid.UUID | None:
    """The engagement's current APPROVED mapping version (M5); None while nothing is approved."""
    from app.models.mapping import MappingVersion

    return (await db.execute(
        select(MappingVersion.id).where(MappingVersion.engagement_id == engagement.id, MappingVersion.status == "approved")
        .order_by(MappingVersion.version_no.desc()).limit(1))).scalar_one_or_none()


async def stage_heads(db: AsyncSession, engagement_id: uuid.UUID) -> dict[str, StageHead]:
    rows = (
        await db.execute(
            select(AuditRunStage, AuditRun)
            .join(AuditRun, AuditRun.id == AuditRunStage.audit_run_id)
            .where(AuditRun.engagement_id == engagement_id, AuditRunStage.status == "completed")
            .order_by(AuditRunStage.finished_at.desc().nulls_last(), AuditRun.queued_at.desc())
        )
    ).all()
    heads: dict[str, StageHead] = {}
    for stage, run in rows:
        if stage.stage_key in heads:
            continue
        heads[stage.stage_key] = StageHead(
            audit_run_id=run.id, stage_key=stage.stage_key, finished_at=stage.finished_at,
            snapshot_id=run.snapshot_id, mapping_version_id=run.mapping_version_id,
            rule_pack_id=run.rule_pack_id, inputs_frozen=run.inputs_frozen,
        )
    if heads:
        counts = (
            await db.execute(
                select(Finding.audit_run_id, Finding.stage_key, Finding.severity, func.count())
                .where(Finding.engagement_id == engagement_id)
                .group_by(Finding.audit_run_id, Finding.stage_key, Finding.severity)
            )
        ).all()
        by = {(r, s): {} for r, s in ((h.audit_run_id, h.stage_key) for h in heads.values())}
        for run_id, stage_key, severity, n in counts:
            if (run_id, stage_key) in by:
                by[(run_id, stage_key)][severity] = n
        for h in heads.values():
            h.finding_counts = {s: by[(h.audit_run_id, h.stage_key)].get(s, 0) for s in SEVERITIES}
    return heads


async def _running_stages(db: AsyncSession, engagement_id: uuid.UUID) -> set[str]:
    rows = (
        await db.execute(
            select(AuditRunStage.stage_key)
            .join(AuditRun, AuditRun.id == AuditRunStage.audit_run_id)
            .where(AuditRun.engagement_id == engagement_id, AuditRun.status.in_(ACTIVE_RUN_STATUSES),
                   AuditRunStage.status.in_(("pending", "running")))
        )
    ).scalars().all()
    return set(rows)


async def stage_statuses(db: AsyncSession, engagement: Engagement) -> list[StageStatus]:
    snapshot = await snapshot_service.get_active_snapshot(db, engagement.id)
    heads = await stage_heads(db, engagement.id)
    running = await _running_stages(db, engagement.id)
    mapping_now = await current_mapping_version_id(db, engagement)

    pack_cache: dict[uuid.UUID, RulePack] = {}
    current_inputs_cache: dict[uuid.UUID, dict[str, Any]] = {}

    async def current_inputs(pack_id: uuid.UUID) -> dict[str, Any]:
        if pack_id not in current_inputs_cache:
            current_inputs_cache[pack_id] = await inputs_mod.freeze_inputs(db, engagement, [pack_id], include_facts=False)
        return current_inputs_cache[pack_id]

    async def pack(pack_id: uuid.UUID) -> RulePack:
        if pack_id not in pack_cache:
            pack_cache[pack_id] = await db.get(RulePack, pack_id)
        return pack_cache[pack_id]

    result: list[StageStatus] = []
    for s in registry.all_stages():
        head = heads.get(s.key)
        reasons: list[str] = []
        newer_pack = False
        if head is not None:
            if snapshot is None or head.snapshot_id != snapshot.id:
                reasons.append(SNAPSHOT_CHANGED)
            if head.mapping_version_id != mapping_now and "mapping_version" in (s.requires or {}):
                reasons.append(MAPPING_CHANGED)  # only stages that read mapping go stale when a new one is approved
            keys = registry.stage_input_keys(s.key)
            if keys or inputs_mod.providers_for_stage(s.key):
                now = await current_inputs(head.rule_pack_id)
                if inputs_mod.restricted_digest(head.inputs_frozen, keys, s.key) != inputs_mod.restricted_digest(now, keys, s.key):
                    reasons.append(INPUTS_CHANGED)
            for dep in s.depends_on:
                dep_head = heads.get(dep)
                if dep_head and head.finished_at and dep_head.finished_at and dep_head.finished_at > head.finished_at:
                    reasons.append(DEPENDENCY_RERUN)
                    break
            used = await pack(head.rule_pack_id)
            newer_pack = bool((await db.execute(
                select(func.count()).select_from(RulePack).where(
                    RulePack.pack_id == used.pack_id, RulePack.loaded_at > used.loaded_at)
            )).scalar_one())
        result.append(StageStatus(
            stage_key=s.key, module=s.module, title=s.title, depends_on=list(s.depends_on), head=head,
            stale=bool(reasons), stale_reasons=reasons, running=s.key in running,
            newer_rule_pack_available=newer_pack,
        ))
    return result


async def stage_needs_run(db: AsyncSession, engagement: Engagement) -> dict[str, bool]:
    """stage_key -> True when it has no head or its head is stale (used to plan dependencies)."""
    return {st.stage_key: (st.head is None or st.stale) for st in await stage_statuses(db, engagement)}
