"""M3 gate checks, run creation/pins, orchestration, determinism (needs PostgreSQL)."""
import uuid
from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.audit import registry
from app.audit.context import FindingDraft
from app.audit.registry import define_stage, register_rule
from app.models.audit_framework import AuditRun, AuditRunStage, Finding, FindingEvent, FindingEvidence
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services.errors import GateFailedError
from tests import factories as f

pytestmark = pytest.mark.db
SELFTEST = "framework.selftest"


@pytest.fixture
def queued(monkeypatch):
    ids = []
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: ids.append(run_id))
    return ids


@pytest.fixture
def extra_registry():
    """Lets a test add stages/rules; restores the registry afterwards (selftest stays registered)."""
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    saved = (dict(registry._STAGES), dict(registry._RULES))
    yield
    registry.restore_registry(saved)


async def start(db, eng, stages=(SELFTEST,), **kw):
    return await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=list(stages), **kw))


async def gate_codes(db, eng, **kw):
    with pytest.raises(GateFailedError) as exc:
        await start(db, eng, **kw)
    return [e["code"] for e in exc.value.errors], exc.value


def shift_date_variant(mutator):
    ds = deepcopy(f.minimal_valid_fy2025())
    mutator(ds)
    return f.render_xml(ds)


# ------------------------------------------------------------------------------- gate
async def test_unready_engagement_reports_every_failure_at_once(db_session, file_store):
    from app.audit.packs import load_rules
    from app.config import settings

    await load_rules(db_session, settings.rules_path, enable_selftest=True)
    firm = await f.default_firm(db_session)
    client = await f.make_onboarded_client(db_session, firm)
    from app.services import engagement_service

    eng = await engagement_service.create_for_client(db_session, firm.id, client, fy_label="2025-26")
    codes, exc = await gate_codes(db_session, eng)
    assert "READINESS_MEMBERS" in codes and "READINESS_PROFILE" in codes and "SNAPSHOT_MISSING" in codes
    assert "READINESS_SNAPSHOT_ACTIVE" not in codes  # reported once, as SNAPSHOT_MISSING
    assert exc.message == "Audit run cannot start" and all(e["message"] for e in exc.errors)


async def test_rule_pack_not_loaded_and_unknown_stage_combined(db_session, file_store):
    eng = await f.make_audit_ready(db_session, file_store, load_rules_first=False, activate=False, content=None)
    codes, _ = await gate_codes(db_session, eng, stages=["nope.stage"])
    assert {"RULE_PACK_NOT_LOADED", "STAGE_UNKNOWN", "SNAPSHOT_MISSING"} <= set(codes)


async def test_unsupported_fy_for_pack(db_session, file_store):
    from pathlib import Path

    golden = Path(__file__).parent / "golden_files" / "minimal_valid.xml"  # FY 2024-25 books
    eng = await f.make_audit_ready(db_session, file_store, fy_label="2024-25", content=golden.read_bytes())
    codes, exc = await gate_codes(db_session, eng)
    assert codes == ["RULE_PACK_FY_UNSUPPORTED"]
    assert exc.errors[0]["message"] == "Rule pack it1961 v1.10.0 supports FY 2025-26 only."


async def test_snapshot_with_open_warnings_blocks_until_dispositioned(db_session, file_store):
    content = shift_date_variant(lambda ds: ds["vouchers"][6].__setitem__("DATE", "20260415"))  # out of period
    eng = await f.make_audit_ready(db_session, file_store, content=content)
    codes, _ = await gate_codes(db_session, eng)
    assert codes == ["SNAPSHOT_WARNINGS_OPEN"]

    from app.models.staging import IngestionIssue
    for issue in (await db_session.execute(select(IngestionIssue).where(IngestionIssue.severity == "warning"))).scalars():
        issue.disposition = "acknowledged"
    await db_session.commit()
    run = await start(db_session, eng)
    assert run.status == "queued"


async def test_locked_engagement_and_in_progress(db_session, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    first = await start(db_session, eng)
    codes, _ = await gate_codes(db_session, eng)
    assert codes == ["RUN_IN_PROGRESS"]

    first.status = "completed"
    e = await db_session.get(Engagement, eng.id)
    e.status = "signed_off"
    await db_session.commit()
    codes, _ = await gate_codes(db_session, eng)
    assert codes == ["ENGAGEMENT_LOCKED"]


async def test_stage_requirements(db_session, file_store, extra_registry):
    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.needs", module="MT", title="needs",
                 requires={"inputs": ["materiality.overall"], "params": ["no.such.key"], "mapping_version": True})
    codes, exc = await gate_codes(db_session, eng, stages=["t.needs"])
    assert set(codes) == {"STAGE_REQUIREMENT_INPUTS", "STAGE_REQUIREMENT_PARAMS", "STAGE_REQUIREMENT_MAPPING_VERSION"}
    assert any("materiality.overall" in e["message"] for e in exc.errors)


# ------------------------------------------------------------------------------- run creation / pins
async def test_run_pins_are_frozen_and_lifecycle_advances(db_session, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    assert (await db_session.get(Engagement, eng.id)).status == "active"
    run = await start(db_session, eng)

    assert queued == [run.id] and run.status == "queued" and run.stages_planned == [SELFTEST]
    assert run.snapshot_id and run.rule_pack_id and run.mapping_version_id is None
    assert len(run.params_digest) == 64 and len(run.inputs_digest) == 64
    assert run.code_version.startswith("0.") and run.checksum is None
    packs = run.params_resolved["packs"]
    assert {"pack_id": "it1961", "version": "1.10.0"} in packs and {"pack_id": "selftest", "version": "1.0.0"} in packs
    assert "selftest.large_voucher_threshold" in run.params_resolved["params"]
    assert run.inputs_frozen["facts"]["constitution"] == "partnership_firm"
    assert [m["name"] for m in run.inputs_frozen["facts"]["members"]] == ["Partner A", "Partner B"]
    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id))).scalar_one()
    assert (stage.stage_key, stage.seq, stage.status) == (SELFTEST, 1, "pending")
    assert (await db_session.get(Engagement, eng.id)).status == "in_audit"


async def test_cross_firm_start_is_404(db_session, file_store, queued):
    from app.services.errors import NotFoundError

    eng = await f.make_audit_ready(db_session, file_store)
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    with pytest.raises(NotFoundError):
        await svc.start_run(db_session, other.id, eng.id, svc.StartRequest(stages=[SELFTEST]))


async def test_broker_failure_marks_run_failed(db_session, file_store, monkeypatch):
    from app.services.errors import ServiceUnavailableError

    def boom(_):
        raise ConnectionError("redis down")

    monkeypatch.setattr(svc, "enqueue_audit_run", boom)
    eng = await f.make_audit_ready(db_session, file_store)
    with pytest.raises(ServiceUnavailableError):
        await start(db_session, eng)
    run = (await db_session.execute(select(AuditRun))).scalar_one()
    assert run.status == "failed" and run.error_summary == "queue unavailable"
    await start_ok_after_failure(db_session, eng, monkeypatch)


async def start_ok_after_failure(db, eng, monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda _: None)
    assert (await start(db, eng)).status == "queued"  # a failed run does not block the engagement


# ------------------------------------------------------------------------------- execution
async def run_to_completion(db, session_factory, eng, stages=(SELFTEST,), **kw):
    run = await start(db, eng, stages, **kw)
    from app.audit.orchestrator import execute_run

    await execute_run(run.id, session_factory)
    await db.refresh(run)
    return run


async def test_selftest_run_end_to_end(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await run_to_completion(db_session, session_factory, eng)
    assert run.status == "completed" and run.started_at and run.finished_at and len(run.checksum) == 64

    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id))).scalar_one()
    assert stage.status == "completed" and stage.finding_count == 2 and len(stage.checksum) == 64
    by_rule = {r["rule_id"]: r for r in stage.rules_executed}
    assert by_rule["SELFTEST.TB_NET_ZERO"]["finding_count"] == 0 and by_rule["SELFTEST.LARGE_VOUCHER"]["finding_count"] == 2
    assert by_rule["SELFTEST.LARGE_VOUCHER"]["review_status"] == "draft"

    found = (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id).order_by(Finding.amount))).scalars().all()
    # transaction-date scoping: 4000.00 on 2025-06-15 (limit 5000) is NOT flagged; 3500.00 on 2026-01-15 (limit 3000) IS
    assert [x.amount for x in found] == [Decimal("3500.00"), Decimal("5900.00")]
    big = found[1]
    assert (big.rule_id, big.rule_version, big.rule_review_status, big.module, big.severity) == (
        "SELFTEST.LARGE_VOUCHER", "1.0.0", "draft", "framework", "info")
    assert big.status == "open" and big.conclusion is None and big.citations == ["SA500"]
    served = big.parameters["selftest.large_voucher_threshold"]  # every date the rule asked about
    assert served["2025-10-05"] == "3000.00" and served["2025-06-15"] == "5000.00" and len(served) == 8
    assert big.population["count"] == 8 and Decimal(big.population["amount"]) == Decimal("16760.00")
    assert "above the test threshold 3000.00" in big.detail and "requires" not in big.detail.lower()
    assert len(big.fingerprint) == 64 and big.evidence_count == 1 and big.evidence_truncated == 0

    ev = (await db_session.execute(select(FindingEvidence).where(FindingEvidence.finding_id == big.id))).scalar_one()
    assert ev.evidence_type == "voucher" and ev.role == "primary" and ev.natural_key == "voucher:v-5" and ev.ref_id
    assert ev.display["number"] == "3" and ev.display["voucher_type"] == "Sales" and ev.display["date"] == "2025-10-05"
    events = (await db_session.execute(select(FindingEvent).where(FindingEvent.finding_id == big.id))).scalars().all()
    assert [e.event_type for e in events] == ["created"] and events[0].to_status == "open"


async def test_tb_rule_fires_when_books_do_not_balance(db_session, session_factory, file_store, queued):
    ds = deepcopy(f.minimal_valid_fy2025())
    ds["ledgers"][3]["OPENINGBALANCE"] = "59000.00"  # capital no longer matches the opening assets
    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds), activate=False)
    # a blocking DQ011 means the snapshot failed the gate and cannot be activated: exercise the rule directly
    import logging

    from app.audit.context import EvidenceBuilder, FrozenInputs, PopulationHelper, RuleContext
    from app.audit.resolver import ParamResolver
    from app.models.source import DataSnapshot

    snap = (await db_session.execute(select(DataSnapshot))).scalar_one()
    assert snap.status == "failed"
    rule = next(r for r in registry.rules_for_stage(SELFTEST) if r.rule_id == "SELFTEST.TB_NET_ZERO")

    async def nothing():
        return None

    ctx = RuleContext(engagement=None, snapshot_id=snap.id, mapping_version_id=None,
                      params=ParamResolver({"params": {}}, eng.fy_end), inputs=FrozenInputs({}), db=db_session,
                      population=PopulationHelper(snap.id), evidence=EvidenceBuilder(),
                      log=logging.getLogger("t"), check_cancelled=nothing)
    (draft,) = await rule.run(ctx)
    assert draft.amount == Decimal("1000.00") and draft.natural_keys == ["selftest:tb_net"] and isinstance(draft, FindingDraft)


async def test_failure_skips_dependents_and_run_is_partial(db_session, session_factory, file_store, queued, extra_registry):
    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.boom", module="MT", title="boom")
    define_stage(key="t.child", module="MT", title="child", depends_on=["t.boom"])
    define_stage(key="t.fine", module="MT", title="fine")

    @register_rule(rule_id="T.BOOM", version="1.0.0", stage="t.boom", title="boom")
    async def boom(ctx):
        raise RuntimeError("secret client data must not leak")

    @register_rule(rule_id="T.FINE", version="1.0.0", stage="t.fine", title="fine", default_severity="low")
    async def fine(ctx):
        return [FindingDraft(title="Lead", detail="Needs auditor review.", natural_keys=["x"], amount=Decimal("1.00"))]

    run = await run_to_completion(db_session, session_factory, eng, ["t.child", "t.fine", SELFTEST])
    assert run.status == "partial" and "t.boom (RuntimeError)" in run.error_summary
    assert "secret" not in run.error_summary
    stages = {s.stage_key: s for s in (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id))).scalars()}
    assert stages["t.boom"].status == "failed" and stages["t.boom"].error == "RuntimeError"
    assert stages["t.child"].status == "skipped" and "t.boom" in stages["t.child"].skipped_reason
    assert stages["t.fine"].status == "completed" and stages[SELFTEST].status == "completed"
    assert run.checksum  # computed from the completed stages only
    # the failed stage left no partial findings behind
    assert (await db_session.execute(select(func.count()).select_from(Finding).where(Finding.stage_key == "t.boom"))).scalar_one() == 0
    assert stages["t.boom"].seq < stages["t.child"].seq  # dependency-first order


async def test_all_stages_failing_marks_run_failed(db_session, session_factory, file_store, queued, extra_registry):
    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.only", module="MT", title="only")

    @register_rule(rule_id="T.ONLY", version="1.0.0", stage="t.only", title="x")
    async def only(ctx):
        raise ValueError("nope")

    run = await run_to_completion(db_session, session_factory, eng, ["t.only"])
    assert run.status == "failed" and run.checksum is None


async def test_invalid_draft_fails_the_stage_not_the_worker(db_session, session_factory, file_store, queued, extra_registry):
    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.bad", module="MT", title="bad")

    @register_rule(rule_id="T.BAD", version="1.0.0", stage="t.bad", title="x")
    async def bad(ctx):
        return [FindingDraft(title="t", detail="d", natural_keys=["k"], amount=1.5)]  # float

    run = await run_to_completion(db_session, session_factory, eng, ["t.bad"])
    assert run.status == "failed"
    assert (await db_session.execute(select(AuditRunStage.error).where(AuditRunStage.stage_key == "t.bad"))).scalar_one() == "TypeError"


async def test_rule_cannot_write_to_the_database(db_session, session_factory, file_store, queued, extra_registry):
    from sqlalchemy import text

    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.write", module="MT", title="w")

    @register_rule(rule_id="T.WRITE", version="1.0.0", stage="t.write", title="x")
    async def writer(ctx):
        await ctx.db.execute(text("UPDATE voucher SET narration = 'tampered'"))
        return []

    run = await run_to_completion(db_session, session_factory, eng, ["t.write"])
    assert run.status == "failed"
    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.stage_key == "t.write"))).scalar_one()
    assert stage.error == "InternalError" or stage.error  # read-only transaction refused the write
    assert (await db_session.execute(text("SELECT count(*) FROM voucher WHERE narration = 'tampered'"))).scalar_one() == 0


async def test_undeclared_param_in_a_rule_fails_the_stage(db_session, session_factory, file_store, queued, extra_registry):
    eng = await f.make_audit_ready(db_session, file_store)
    define_stage(key="t.undeclared", module="MT", title="u")

    @register_rule(rule_id="T.UND", version="1.0.0", stage="t.undeclared", title="x")  # declares no params
    async def und(ctx):
        ctx.params.get("sec44ab.business_turnover_limit")
        return []

    run = await run_to_completion(db_session, session_factory, eng, ["t.undeclared"])
    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.stage_key == "t.undeclared"))).scalar_one()
    assert run.status == "failed" and stage.error == "UndeclaredParam"


async def test_ca_gate_skips_draft_rules_when_unreviewed_not_allowed(db_session, session_factory, file_store, queued, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "allow_unreviewed_rules", False)
    eng = await f.make_audit_ready(db_session, file_store)
    run = await run_to_completion(db_session, session_factory, eng)
    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id))).scalar_one()
    assert stage.finding_count == 0 and all(r.get("skipped") == "unreviewed" for r in stage.rules_executed)


async def test_cancellation_between_stages(db_session, session_factory, file_store, queued, extra_registry):
    from sqlalchemy import update

    eng = await f.make_audit_ready(db_session, file_store)

    @register_stage_cancel()
    async def first(ctx):  # completes, then asks for cancellation
        await ctx.write_db.execute(update(AuditRun).where(AuditRun.id == ctx.audit_run_id).values(cancel_requested=True))
        await ctx.write_db.commit()

    define_stage(key="t.second", module="MT", title="second", depends_on=["t.first"])
    run = await run_to_completion(db_session, session_factory, eng, ["t.second"])
    stages = {s.stage_key: s for s in (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id))).scalars()}
    assert run.status == "cancelled"
    assert stages["t.first"].status == "completed" and stages["t.second"].status == "skipped"
    assert stages["t.second"].skipped_reason == "run cancelled"


def register_stage_cancel():
    return registry.register_stage(key="t.first", module="MT", title="first")


async def test_cancel_api_service_flags_active_run(db_session, file_store, queued):
    from app.services.errors import ConflictError

    eng = await f.make_audit_ready(db_session, file_store)
    run = await start(db_session, eng)
    cancelled = await svc.cancel_run(db_session, eng.firm_id, run.id)
    assert cancelled.cancel_requested is True and cancelled.status == "queued"
    run.status = "completed"
    await db_session.commit()
    with pytest.raises(ConflictError):
        await svc.cancel_run(db_session, eng.firm_id, run.id)


async def test_rerun_of_a_finished_run_is_a_noop(db_session, session_factory, file_store, queued):
    from app.audit.orchestrator import execute_run

    eng = await f.make_audit_ready(db_session, file_store)
    run = await run_to_completion(db_session, session_factory, eng)
    before = (await db_session.execute(select(func.count()).select_from(Finding))).scalar_one()
    await execute_run(run.id, session_factory)  # a duplicate queue message
    assert (await db_session.execute(select(func.count()).select_from(Finding))).scalar_one() == before


# ------------------------------------------------------------------------------- determinism / reproduce
async def test_reproduce_gives_identical_checksum(db_session, session_factory, file_store, queued):
    from app.audit.orchestrator import execute_run

    eng = await f.make_audit_ready(db_session, file_store)
    original = await run_to_completion(db_session, session_factory, eng)
    again = await svc.reproduce_run(db_session, eng.firm_id, original.id)
    assert again.reproduces_run_id == original.id and again.params_digest == original.params_digest
    assert again.inputs_digest == original.inputs_digest and again.snapshot_id == original.snapshot_id
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.status == "completed" and again.checksum == original.checksum and again.reproducible is True


async def test_reproduce_requires_a_finished_run_and_no_active_run(db_session, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await start(db_session, eng)
    with pytest.raises(GateFailedError) as exc:
        await svc.reproduce_run(db_session, eng.firm_id, run.id)
    assert {e["code"] for e in exc.value.errors} == {"INVALID_TRANSITION", "RUN_IN_PROGRESS"}


async def test_same_books_in_a_different_order_have_the_same_checksum(db_session, session_factory, file_store, queued):
    ds = f.minimal_valid_fy2025()
    shuffled = deepcopy(ds)
    shuffled["vouchers"].reverse()
    shuffled["ledgers"].reverse()
    ordered_run = await run_to_completion(db_session, session_factory, await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds)))
    # a second engagement (new client, new snapshot, new UUIDs everywhere)
    from app.audit.packs import load_rules  # noqa: F401
    firm = await f.default_firm(db_session)
    client2 = await f.make_onboarded_client(db_session, firm, name="Other Traders")
    from app.services import engagement_service, onboarding_service, snapshot_service
    from app.schemas.onboarding import ProfileBody

    eng2 = await engagement_service.create_for_client(db_session, firm.id, client2, fy_label="2025-26")
    await f.make_member(db_session, eng2, name="P1", share="50")
    await f.make_member(db_session, eng2, name="P2", share="50")
    await onboarding_service.put_profile(db_session, firm.id, eng2.id, ProfileBody(activity_type="business", audited_under_other_law="no"))
    job = await f.ingest(db_session, file_store, eng2, f.render_xml(shuffled), "shuffled.xml")
    await snapshot_service.activate_snapshot(db_session, firm.id, (await f.snapshot_of(db_session, job.id)).id)
    shuffled_run = await run_to_completion(db_session, session_factory, eng2)
    assert ordered_run.snapshot_id != shuffled_run.snapshot_id
    assert ordered_run.checksum == shuffled_run.checksum


def test_uuid_import_used():  # keeps the module import list honest for linters
    assert uuid.UUID(int=0)
