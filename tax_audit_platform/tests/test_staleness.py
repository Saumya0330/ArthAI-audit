"""Stage heads, staleness, dependency planning (M3 §9.4)."""
import shutil
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import inputs as inputs_mod
from app.audit import registry, staleness
from app.audit.context import FindingDraft
from app.audit.registry import define_stage, register_rule
from app.models.audit_framework import AuditRun, AuditRunStage
from app.models.source import SourceFile
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import input_service, snapshot_service
from app.services.errors import GateFailedError
from tests import factories as f

pytestmark = pytest.mark.db
SELFTEST = "framework.selftest"
FLAKY = {"fail": False}


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


@pytest.fixture
def stages():
    """t.a -> t.b chain, t.inp (declares an input), t.flaky; restored afterwards."""
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    saved = (dict(registry._STAGES), dict(registry._RULES))
    saved_ext = inputs_mod.clear_extensions_for_tests()
    FLAKY["fail"] = False
    define_stage(key="t.a", module="MT", title="A")
    define_stage(key="t.b", module="MT", title="B", depends_on=["t.a"])
    define_stage(key="t.inp", module="MT", title="Input user")
    define_stage(key="t.flaky", module="MT", title="Flaky")

    @register_rule(rule_id="T.A", version="1.0.0", stage="t.a", title="a", default_severity="low")
    async def a(ctx):
        return [FindingDraft(title="a", detail="d", natural_keys=["a"], amount=Decimal("1.00"))]

    @register_rule(rule_id="T.B", version="1.0.0", stage="t.b", title="b")
    async def b(ctx):
        return []

    @register_rule(rule_id="T.INP", version="1.0.0", stage="t.inp", title="i", inputs=["materiality.overall"])
    async def inp(ctx):
        return []

    @register_rule(rule_id="T.FLAKY", version="1.0.0", stage="t.flaky", title="f")
    async def flaky(ctx):
        if FLAKY["fail"]:
            raise RuntimeError("boom")
        return [FindingDraft(title="x", detail="d", natural_keys=["x"], severity="high")]

    yield
    registry.restore_registry(saved)
    inputs_mod.restore_extensions(saved_ext)


async def run(db, session_factory, eng, keys, **kw):
    from app.audit.orchestrator import execute_run

    r = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=list(keys), **kw))
    await execute_run(r.id, session_factory)
    await db.refresh(r)
    return r


async def status_of(db, eng, key):
    engagement = await db.get(Engagement, eng.id)
    return next(s for s in await staleness.stage_statuses(db, engagement) if s.stage_key == key)


async def test_never_run_stage_has_no_head(db_session, file_store, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    st = await status_of(db_session, eng, "t.a")
    assert (st.head, st.stale, st.stale_reasons, st.running) == (None, False, [], False)
    assert st.module == "MT" and st.title == "A" and (await status_of(db_session, eng, "t.b")).depends_on == ["t.a"]


async def test_head_counts_and_fresh_state(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    r = await run(db_session, session_factory, eng, ["t.flaky", "t.a"])
    st = await status_of(db_session, eng, "t.flaky")
    assert st.head.audit_run_id == r.id and st.stale is False and st.stale_reasons == []
    assert st.head.finding_counts == {"high": 1, "medium": 0, "low": 0, "info": 0}
    assert (await status_of(db_session, eng, "t.a")).head.finding_counts["low"] == 1
    assert (await status_of(db_session, eng, SELFTEST)).head is None  # not part of that run


async def test_new_active_snapshot_makes_heads_stale(db_session, session_factory, file_store, queued, stages):
    from app.ingestion.pipeline import run_ingestion_pipeline

    eng = await f.make_audit_ready(db_session, file_store)
    await run(db_session, session_factory, eng, ["t.a"])
    sf = (await db_session.execute(select(SourceFile))).scalars().first()
    job = await f.make_job(db_session, sf)
    await run_ingestion_pipeline(job.id, db_session, file_store)
    await snapshot_service.activate_snapshot(db_session, eng.firm_id, (await f.snapshot_of(db_session, job.id)).id)
    st = await status_of(db_session, eng, "t.a")
    assert st.stale and st.stale_reasons == ["SNAPSHOT_CHANGED"] and st.head is not None


async def test_declared_input_change_is_stale_undeclared_is_not(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    await run(db_session, session_factory, eng, ["t.inp", "t.a"])
    # undeclared key: nobody reads it -> not stale
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.basis_note", value="irrelevant")
    assert (await status_of(db_session, eng, "t.inp")).stale is False
    assert (await status_of(db_session, eng, "t.a")).stale is False
    # declared key: stale for the stage that reads it only
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.overall", value="1.00")
    assert (await status_of(db_session, eng, "t.inp")).stale_reasons == ["INPUTS_CHANGED"]
    assert (await status_of(db_session, eng, "t.a")).stale is False
    # re-running makes it current again
    await run(db_session, session_factory, eng, ["t.inp"])
    assert (await status_of(db_session, eng, "t.inp")).stale is False


async def test_digest_provider_drives_inputs_changed(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    state = {"adjustments": ["adj-1"]}

    @inputs_mod.register_digest_provider("adjustments", stages=["t.a"])
    async def provider(db, engagement):
        return {"ids": list(state["adjustments"])}

    r = await run(db_session, session_factory, eng, ["t.a", "t.flaky"])
    assert r.inputs_frozen["providers"] == {"adjustments": {"ids": ["adj-1"]}}  # frozen copy stored with the run
    assert (await status_of(db_session, eng, "t.a")).stale is False
    state["adjustments"].append("adj-2")
    assert (await status_of(db_session, eng, "t.a")).stale_reasons == ["INPUTS_CHANGED"]
    assert (await status_of(db_session, eng, "t.flaky")).stale is False  # provider lists only t.a


async def test_dependency_newer_marks_dependents_stale(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    await run(db_session, session_factory, eng, ["t.b"])  # plans t.a first
    assert (await status_of(db_session, eng, "t.b")).stale is False
    await run(db_session, session_factory, eng, ["t.a"])  # a newer head for the dependency
    st = await status_of(db_session, eng, "t.b")
    assert st.stale and st.stale_reasons == ["DEPENDENCY_RERUN"]


async def test_dependency_planning(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    first = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.b"]))
    assert first.stages_planned == ["t.a", "t.b"] and first.stages_requested == ["t.b"]  # t.a has no head yet
    first.status = "cancelled"
    await db_session.commit()

    with pytest.raises(GateFailedError) as exc:
        await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.b"], include_dependencies=False))
    assert [e["code"] for e in exc.value.errors] == ["STAGE_REQUIREMENT_DEPENDENCY"]

    await run(db_session, session_factory, eng, ["t.a"])  # now t.a is current
    second = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.b"]))
    assert second.stages_planned == ["t.b"]  # a current dependency is not re-run
    second.status = "cancelled"
    await db_session.commit()
    third = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.b"], include_dependencies=False))
    assert third.stages_planned == ["t.b"]


async def test_failed_later_run_does_not_hide_an_earlier_good_head(db_session, session_factory, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    good = await run(db_session, session_factory, eng, ["t.flaky"])
    FLAKY["fail"] = True
    bad = await run(db_session, session_factory, eng, ["t.flaky"])
    assert (good.status, bad.status) == ("completed", "failed")
    head = (await status_of(db_session, eng, "t.flaky")).head
    assert head.audit_run_id == good.id  # never "latest run by timestamp"


async def test_running_flag_while_a_run_is_active(db_session, file_store, queued, stages):
    eng = await f.make_audit_ready(db_session, file_store)
    assert (await status_of(db_session, eng, "t.a")).running is False
    await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.a"]))
    assert (await status_of(db_session, eng, "t.a")).running is True
    assert (await status_of(db_session, eng, "t.flaky")).running is False


async def test_newer_rule_pack_available(db_session, session_factory, file_store, queued, stages, tmp_path):
    from app.audit.packs import load_rules
    from app.config import settings

    eng = await f.make_audit_ready(db_session, file_store)
    await run(db_session, session_factory, eng, ["t.a"])
    assert (await status_of(db_session, eng, "t.a")).newer_rule_pack_available is False

    rules = tmp_path / "rules"
    shutil.copytree(settings.rules_path, rules)
    pack_yaml = rules / "packs" / "it1961" / "pack.yaml"
    pack_yaml.write_text(pack_yaml.read_text(encoding="utf-8").replace('version: "1.10.0"', 'version: "1.10.1"'), encoding="utf-8")
    await load_rules(db_session, rules, enable_selftest=True)
    assert (await status_of(db_session, eng, "t.a")).newer_rule_pack_available is True
    # new runs pick the latest loaded version by default; the old run keeps its pin
    nxt = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["t.a"]))
    assert {"pack_id": "it1961", "version": "1.10.1"} in nxt.params_resolved["packs"]
    old = (await db_session.execute(select(AuditRun).where(AuditRun.status == "completed"))).scalar_one()
    assert {"pack_id": "it1961", "version": "1.10.0"} in old.params_resolved["packs"]
    assert (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == nxt.id))).scalar_one().stage_key == "t.a"
