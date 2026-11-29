"""Run execution in the worker (M3 §9.3).

One stage at a time, in ``seq`` order. Rules read through a READ-ONLY session and return drafts;
this module persists findings/evidence/events, carries earlier decisions forward, computes
checksums, and keeps going when one stage fails (its dependents are skipped).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import findings as findings_logic
from app.audit import registry
from app.audit.canon import digest, jsonable
from app.audit.cleanup import purge_stage_outputs
from app.audit.context import (
    EngagementFacts, EvidenceBuilder, FindingDraft, FrozenInputs, PopulationHelper, StageContext,
)
from app.audit.resolver import ParamResolver
from app.audit.stage_helpers import run_stage_rules
from app.config import settings
from app.db.bulk import bulk_insert
from app.mapping.view import MappingView
from app.models.audit_framework import AuditRun, AuditRunStage, Finding, FindingEvidence, FindingEvent
from app.models.tenancy import Engagement
from app.services.audit_service import record_audit

log = logging.getLogger("app.audit.orchestrator")

SessionFactory = Callable[[], Any]  # async_sessionmaker


class RunCancelled(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _facts(engagement: Engagement, frozen_inputs: dict[str, Any], rule_pack: str) -> EngagementFacts:
    facts = frozen_inputs.get("facts", {})
    return EngagementFacts(
        engagement_id=engagement.id, firm_id=engagement.firm_id, client_id=engagement.client_id,
        constitution=facts.get("constitution"), fy_start=engagement.fy_start, fy_end=engagement.fy_end,
        fy_label=engagement.fy_label, assessment_year=engagement.assessment_year, rule_pack=rule_pack,
        profile=facts.get("profile", {}), members=facts.get("members", []),
    )


async def _read_only_session(factory: SessionFactory) -> AsyncSession:
    session: AsyncSession = factory()
    await session.execute(text("SET TRANSACTION READ ONLY"))
    return session


def _finding_checksum_view(f: dict[str, Any], evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Canonical content of a finding for checksums: no UUIDs, no timestamps, no auditor decisions."""
    return {
        "rule_id": f["rule_id"], "rule_version": f["rule_version"], "fingerprint": f["fingerprint"],
        "severity": f["severity"], "category": f["category"], "title": f["title"], "detail": f["detail"],
        "amount": f["amount"], "population": f["population"], "parameters": f["parameters"],
        "citations": f["citations"], "extra": f["extra"],
        "evidence": [{k: e[k] for k in ("evidence_type", "natural_key", "role", "amount", "display")} for e in evidence],
    }


async def execute_run(run_id: uuid.UUID, factory: SessionFactory) -> None:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    async with factory() as write_db:
        run = await write_db.get(AuditRun, run_id)
        if run is None or run.status in ("completed", "partial", "failed", "cancelled"):
            return  # idempotent: a retried message for a finished run does nothing
        engagement_id = run.engagement_id
        run.status = "running"
        run.started_at = run.started_at or _now()
        await write_db.commit()

        # Plain values only: ORM attributes are expired by rollback(), and async sessions cannot
        # lazy-load them, so objects are re-fetched with get() whenever they are needed.
        stage_plan = [
            (r.id, r.stage_key, r.status)
            for r in (await write_db.execute(
                select(AuditRunStage).where(AuditRunStage.audit_run_id == run_id).order_by(AuditRunStage.seq))).scalars()
        ]
        failed_or_skipped: set[str] = set()
        cancelled = False

        async def check_cancelled() -> None:
            flag = (await write_db.execute(select(AuditRun.cancel_requested).where(AuditRun.id == run_id))).scalar_one()
            if flag:
                raise RunCancelled()

        for stage_row_id, stage_key, prior_status in stage_plan:
            if prior_status == "completed":  # resume after a crash
                continue
            run = await write_db.get(AuditRun, run_id)
            engagement = await write_db.get(Engagement, engagement_id)
            row = await write_db.get(AuditRunStage, stage_row_id)
            facts = _facts(engagement, run.inputs_frozen, engagement.rule_pack)
            stage = registry.get_stage(stage_key)
            try:
                await check_cancelled()
            except RunCancelled:
                cancelled = True
            if cancelled:
                row.status, row.skipped_reason = "skipped", "run cancelled"
                failed_or_skipped.add(stage_key)
                await write_db.commit()
                continue
            blocked = [d for d in stage.depends_on if d in failed_or_skipped]
            if blocked:
                row.status, row.skipped_reason = "skipped", f"dependency did not complete: {', '.join(blocked)}"
                failed_or_skipped.add(stage_key)
                await write_db.commit()
                continue

            row.status, row.started_at, row.error = "running", _now(), None
            await write_db.commit()
            try:
                await _run_stage(write_db, factory, run, engagement, facts, stage, row, check_cancelled)
            except RunCancelled:
                await write_db.rollback()
                await purge_stage_outputs(write_db, run_id, stage_key, stage.output_tables)
                row = await write_db.get(AuditRunStage, stage_row_id)
                row.status, row.skipped_reason, row.finished_at = "skipped", "run cancelled", _now()
                failed_or_skipped.add(stage_key)
                cancelled = True
                await write_db.commit()
            except Exception as exc:  # error TYPE only: never client data in logs or rows
                log.error("stage %s of run %s failed (%s)", stage_key, run_id, type(exc).__name__)
                await write_db.rollback()
                await purge_stage_outputs(write_db, run_id, stage_key, stage.output_tables)
                row = await write_db.get(AuditRunStage, stage_row_id)
                row.status, row.error, row.finished_at = "failed", type(exc).__name__, _now()
                failed_or_skipped.add(stage_key)
                await write_db.commit()

        run = await write_db.get(AuditRun, run_id)
        await _finish_run(write_db, run, cancelled)


async def _run_stage(
    write_db: AsyncSession, factory: SessionFactory, run: AuditRun, engagement: Engagement,
    facts: EngagementFacts, stage: registry.StageDef, row: AuditRunStage, check_cancelled,
) -> None:
    resolver = ParamResolver(run.params_resolved, engagement.fy_end)
    inputs = FrozenInputs(run.inputs_frozen)
    population = PopulationHelper(run.snapshot_id)
    evidence_builder = EvidenceBuilder()
    read_db = await _read_only_session(factory)
    try:
        sctx = StageContext(
            audit_run_id=run.id, stage_key=stage.key, engagement=facts, snapshot_id=run.snapshot_id,
            mapping_version_id=run.mapping_version_id, params=resolver, inputs=inputs, db=read_db,
            write_db=write_db, population=population, evidence=evidence_builder,
            log=log, check_cancelled=check_cancelled,
            mapping=MappingView(read_db, run.mapping_version_id, run.snapshot_id) if run.mapping_version_id else None,
        )
        if stage.runner is not None:
            await stage.runner(sctx)
        else:
            await run_stage_rules(sctx)
        rules_executed = sctx.rules_executed
        by_id = {r.rule_id: r for r in registry.rules_for_stage(stage.key)}
        produced: list[tuple[registry.RuleDef, FindingDraft, dict[str, Any]]] = []
        for rule_id, draft, served in sctx.produced:
            rule = by_id.get(rule_id)
            if rule is None:
                raise registry.RegistryError(f"stage '{stage.key}' emitted unknown rule '{rule_id}'")
            produced.append((rule, draft, served))

        finding_rows, evidence_rows = _build_rows(run, engagement, stage, produced)
        event_rows = [
            {"id": uuid.uuid4(), "firm_id": run.firm_id, "finding_id": f["id"], "event_type": "created",
             "from_status": None, "to_status": "open", "conclusion": None, "note": None, "actor_id": None,
             "at": f["created_at"]} for f in finding_rows
        ]
        event_rows += await findings_logic.carry_forward(write_db, run, finding_rows)

        await bulk_insert(write_db, Finding, finding_rows)
        await bulk_insert(write_db, FindingEvidence, evidence_rows)
        await bulk_insert(write_db, FindingEvent, event_rows)

        outputs = await stage.serialize_outputs(write_db, run.id) if stage.serialize_outputs else None
        ev_by_finding: dict[Any, list[dict]] = {}
        for e in evidence_rows:
            ev_by_finding.setdefault(e["finding_id"], []).append(e)
        view = sorted(
            (_finding_checksum_view(f, ev_by_finding.get(f["id"], [])) for f in finding_rows),
            key=lambda v: (v["rule_id"], v["fingerprint"]),
        )
        row.checksum = digest({"findings": view, "outputs": outputs})
        row.finding_count = len(finding_rows)
        row.rules_executed = jsonable(rules_executed)
        row.status, row.finished_at = "completed", _now()
        await write_db.commit()
    finally:
        await read_db.rollback()
        await read_db.close()


def _build_rows(
    run: AuditRun, engagement: Engagement, stage: registry.StageDef,
    produced: list[tuple[registry.RuleDef, FindingDraft, dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic rows: findings sorted by (rule, fingerprint), evidence by (role, natural key)."""
    keyed = []
    for rule, d, served in produced:
        fp = findings_logic.fingerprint(rule.rule_id, d.natural_keys)
        keyed.append((rule.rule_id, fp, rule, d, served))
    keyed.sort(key=lambda t: (t[0], t[1], t[3].title))

    seen: set[tuple[str, str]] = set()
    findings: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = []
    now = _now()
    for rule_id, fp, rule, d, served in keyed:
        if (rule_id, fp) in seen:
            raise ValueError(f"rule {rule_id} produced two findings with the same natural keys")
        seen.add((rule_id, fp))
        fid = uuid.uuid4()
        ev = sorted(d.evidence, key=lambda e: (0 if e.role == "primary" else 1, e.natural_key or "", str(e.ref_id or "")))
        kept = ev[: settings.max_evidence_per_finding]
        population = None
        if d.population is not None:
            population = jsonable({"description": d.population.description, "count": d.population.count,
                                   "amount": d.population.amount, "filters": d.population.filters})
        findings.append({
            "id": fid, "firm_id": run.firm_id, "engagement_id": engagement.id, "audit_run_id": run.id,
            "stage_key": stage.key, "module": stage.module, "rule_id": rule.rule_id, "rule_version": rule.version,
            "rule_review_status": rule.review_status, "fingerprint": fp, "category": d.category,
            "severity": d.severity or rule.default_severity, "title": d.title, "detail": d.detail,
            "amount": d.amount, "population": population, "parameters": jsonable(served) or None,
            "citations": list(rule.citations), "extra": jsonable(d.extra) if d.extra is not None else None,
            "evidence_count": len(kept), "evidence_truncated": len(ev) - len(kept), "status": "open",
            "conclusion": None, "needs_reconfirmation": False, "carried_from_finding_id": None,
            "assigned_to": None, "created_at": now, "last_event_at": now,
        })
        for seq, e in enumerate(kept, start=1):
            evidence.append({
                "id": uuid.uuid4(), "firm_id": run.firm_id, "finding_id": fid, "seq": seq,
                "evidence_type": e.evidence_type, "ref_id": e.ref_id, "natural_key": e.natural_key,
                "role": e.role, "amount": e.amount, "display": jsonable(e.display) or None,
            })
    return findings, evidence


async def _finish_run(write_db: AsyncSession, run: AuditRun, cancelled: bool) -> None:
    await write_db.refresh(run)
    stages = (await write_db.execute(
        select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id).order_by(AuditRunStage.stage_key))).scalars().all()
    completed = [s for s in stages if s.status == "completed"]
    if cancelled:
        status = "cancelled"
    elif len(completed) == len(stages):
        status = "completed"
    elif completed:
        status = "partial"
    else:
        status = "failed"
    run.status = status
    run.finished_at = _now()
    if completed:
        run.checksum = digest({s.stage_key: s.checksum for s in completed})  # stage-key order (digest sorts keys)
    failed = [s for s in stages if s.status == "failed"]
    if failed:
        run.error_summary = f"{len(failed)} stage(s) failed: " + ", ".join(f"{s.stage_key} ({s.error})" for s in failed)
    if run.reproduces_run_id and run.checksum:
        original = await write_db.get(AuditRun, run.reproduces_run_id)
        run.reproducible = bool(original and original.checksum and original.checksum == run.checksum)
    record_audit(
        write_db, firm_id=run.firm_id, action=f"audit_run.{status}", object_type="audit_run", object_id=run.id,
        detail={"stages_completed": len(completed), "stages_total": len(stages), "reproducible": run.reproducible},
    )
    await write_db.commit()


__all__ = ["execute_run", "RunCancelled"]
