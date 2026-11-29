"""Helpers for stage runners (M3 section 6.1). The default runner and custom runners (stages that
write their own output tables first, e.g. M4) execute their registered rules the same way."""
from __future__ import annotations

import time

from app.audit import registry
from app.audit.context import RuleContext, StageContext
from app.config import settings


async def run_stage_rules(sctx: StageContext, rule_ids: list[str] | None = None) -> None:
    """Run the stage's registered rules in rule-id order (optionally only ``rule_ids``).

    Each rule gets a RuleContext restricted to the params/inputs it declared; the CA gate skips
    ``draft`` rules when ``AUDIT_ALLOW_UNREVIEWED_RULES=false``. Findings land on ``sctx``.
    """
    for rule in registry.rules_for_stage(sctx.stage_key):
        if rule_ids is not None and rule.rule_id not in rule_ids:
            continue
        if rule.review_status == "draft" and not settings.allow_unreviewed_rules:
            sctx.rules_executed.append({
                "rule_id": rule.rule_id, "version": rule.version, "review_status": rule.review_status,
                "finding_count": 0, "duration_ms": 0, "skipped": "unreviewed"})
            continue
        await sctx.check_cancelled()
        params = sctx.params.restricted(rule.params)
        ctx = RuleContext(
            engagement=sctx.engagement, snapshot_id=sctx.snapshot_id, mapping_version_id=sctx.mapping_version_id,
            params=params, inputs=sctx.inputs.restricted(rule.inputs), db=sctx.db, population=sctx.population,
            evidence=sctx.evidence, log=sctx.log, check_cancelled=sctx.check_cancelled,
            audit_run_id=sctx.audit_run_id, mapping=sctx.mapping,
        )
        started = time.perf_counter()
        drafts = await rule.run(ctx)
        sctx.add_findings(rule.rule_id, drafts, params.served)
        sctx.rules_executed.append({
            "rule_id": rule.rule_id, "version": rule.version, "review_status": rule.review_status,
            "finding_count": len(drafts), "duration_ms": int((time.perf_counter() - started) * 1000)})
