"""Suggestions: create/list/accept/reject through registered appliers (M3 §9.7)."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import appliers
from app.models.audit_framework import Finding
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import finding_service, suggestion_service
from app.services.errors import ConflictError, GateFailedError, NotFoundError, ValidationFailedError
from tests import factories as f

pytestmark = pytest.mark.db


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


@pytest.fixture
def fake_applier():
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()  # real appliers must be registered BEFORE the snapshot, or the restore would wipe them for later tests
    saved = appliers._APPLIERS.copy()
    applied = []

    @appliers.register_applier("tax_tag")
    class Fake:
        def validate(self, payload):
            return [] if payload.get("tag") else [{"code": "FIELD_REQUIRED", "field": "tag", "message": "tag required"}]

        async def apply(self, db, suggestion, payload):
            applied.append(payload)
            return f"tag:{payload['tag']}"

    yield applied
    appliers.restore_appliers(saved)


async def make(db, eng, kind="tax_tag", payload=None, **kw):
    return await suggestion_service.create(db, firm_id=eng.firm_id, engagement_id=eng.id, kind=kind,
                                           payload=payload if payload is not None else {"tag": "sec:43B"}, **kw)


async def test_accept_runs_the_applier_and_records_the_decision(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await make(db_session, eng, rationale="name suggests rent", confidence=Decimal("0.8123"), provider="fake",
                   model_id="m-1", task_alias="mapping_suggest", prompt_version="v1", cited_evidence=[{"ledger": "x"}])
    assert (s.status, s.verifier_status) == ("pending", "not_required")
    user = await f.make_user(db_session, await f.default_firm(db_session))
    await db_session.commit()

    done = await suggestion_service.accept(db_session, eng.firm_id, s.id, note="agreed", actor_id=user.id)
    assert (done.status, done.applied_ref, done.decided_by, done.decision_note) == ("accepted", "tag:sec:43B", user.id, "agreed")
    assert done.decided_at and fake_applier == [{"tag": "sec:43B"}]
    with pytest.raises(ConflictError, match="already accepted"):
        await suggestion_service.accept(db_session, eng.firm_id, s.id)


async def test_edits_modify_the_payload_before_applying(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await make(db_session, eng, payload={"tag": "sec:43B", "ledger": "Rent"})
    done = await suggestion_service.accept(db_session, eng.firm_id, s.id, edits={"tag": "sec:40A(3)"})
    assert fake_applier == [{"tag": "sec:40A(3)", "ledger": "Rent"}] and done.applied_ref == "tag:sec:40A(3)"
    assert done.payload == {"tag": "sec:40A(3)", "ledger": "Rent"}  # the accepted (edited) version is what is stored


async def test_invalid_payload_after_edits_is_rejected_and_nothing_applied(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await make(db_session, eng)
    with pytest.raises(ValidationFailedError) as exc:
        await suggestion_service.accept(db_session, eng.firm_id, s.id, edits={"tag": ""})
    assert exc.value.errors[0]["code"] == "FIELD_REQUIRED" and fake_applier == []
    await db_session.refresh(s)
    assert s.status == "pending"


async def test_no_applier_is_422_and_verifier_failed_is_409(db_session, file_store):
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    saved = appliers.clear_appliers_for_tests()
    try:
        s = await make(db_session, eng, kind="triage_rank", payload={"text": "x"})
        with pytest.raises(ValidationFailedError) as exc:
            await suggestion_service.accept(db_session, eng.firm_id, s.id)
        assert exc.value.errors[0]["code"] == "NO_APPLIER"
    finally:
        appliers.restore_appliers(saved)
    failed = await make(db_session, eng, verifier_status="failed", verifier_report={"mismatch": ["amount"]})
    with pytest.raises(GateFailedError) as exc:
        await suggestion_service.accept(db_session, eng.firm_id, failed.id)
    assert exc.value.errors[0]["code"] == "SUGGESTION_VERIFIER_FAILED"
    await db_session.refresh(failed)
    assert failed.status == "pending"


async def test_reject_needs_a_note_and_is_final(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await make(db_session, eng)
    with pytest.raises(ValidationFailedError):
        await suggestion_service.reject(db_session, eng.firm_id, s.id, note="  ")
    r = await suggestion_service.reject(db_session, eng.firm_id, s.id, note="wrong head")
    assert (r.status, r.decision_note) == ("rejected", "wrong head") and fake_applier == []
    with pytest.raises(ConflictError):
        await suggestion_service.accept(db_session, eng.firm_id, s.id)


async def test_listing_filters_and_isolation(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    a, b = await make(db_session, eng), await make(db_session, eng, kind="finding_lead", payload={"title": "t", "detail": "d"})
    await suggestion_service.reject(db_session, eng.firm_id, a.id, note="no")
    rows, total = await suggestion_service.list_suggestions(db_session, eng.firm_id, eng.id, kind=None, status=None, limit=50, offset=0)
    assert total == 2
    rows, _ = await suggestion_service.list_suggestions(db_session, eng.firm_id, eng.id, kind=None, status="pending", limit=50, offset=0)
    assert [r.id for r in rows] == [b.id]
    rows, _ = await suggestion_service.list_suggestions(db_session, eng.firm_id, eng.id, kind="tax_tag", status=None, limit=50, offset=0)
    assert [r.id for r in rows] == [a.id]

    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    with pytest.raises(NotFoundError):
        await suggestion_service.list_suggestions(db_session, other.id, eng.id, kind=None, status=None, limit=5, offset=0)
    with pytest.raises(NotFoundError):
        await suggestion_service.accept(db_session, other.id, b.id)
    with pytest.raises(ValidationFailedError):
        await make(db_session, eng, kind="bogus")


async def test_locked_engagement_blocks_decisions(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await make(db_session, eng)
    (await db_session.get(Engagement, eng.id)).status = "archived"
    await db_session.commit()
    with pytest.raises(ConflictError, match="archived"):
        await suggestion_service.accept(db_session, eng.firm_id, s.id)


async def test_supersede_marks_pending_only(db_session, file_store, fake_applier):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    a, b = await make(db_session, eng), await make(db_session, eng)
    await suggestion_service.reject(db_session, eng.firm_id, b.id, note="x")
    assert await suggestion_service.supersede(db_session, [a.id, b.id]) == 1
    await db_session.refresh(a)
    assert a.status == "superseded"


async def test_finding_lead_applier_creates_a_manual_finding(db_session, session_factory, file_store, queued):
    from app.audit.orchestrator import execute_run

    eng = await f.make_audit_ready(db_session, file_store)
    s = await make(db_session, eng, kind="finding_lead", payload={"title": "Cash loan from a relative", "detail": "Narration suggests a cash loan. Requires auditor review.",
                                                                    "severity": "medium", "amount": "250000.00"})
    s_id, firm_id, eng_id = s.id, eng.firm_id, eng.id  # a failed accept rolls back, expiring ORM objects
    with pytest.raises(ConflictError, match="finished audit run"):  # nothing to attach to yet
        await suggestion_service.accept(db_session, firm_id, s_id)
    assert (await db_session.get(type(s), s_id)).status == "pending"

    run = await svc.start_run(db_session, firm_id, eng_id, svc.StartRequest(stages=["framework.selftest"]))
    await execute_run(run.id, session_factory)
    done = await suggestion_service.accept(db_session, firm_id, s_id, edits={"severity": "high"})
    assert done.applied_ref.startswith("finding:")
    lead = (await db_session.execute(select(Finding).where(Finding.module == "MANUAL"))).scalar_one()
    assert (lead.rule_id, lead.stage_key, lead.audit_run_id, lead.severity, lead.status) == (
        "MANUAL.FINDING_LEAD", "manual.leads", run.id, "high", "open")
    assert lead.amount == Decimal("250000.00") and lead.extra == {"suggestion_id": str(s_id)} and len(lead.fingerprint) == 64
    # manual leads are part of the "current" findings, and the auditor works them like any other
    rows, _ = await finding_service.list_findings(db_session, firm_id, eng_id, finding_service.FindingFilters(), 50, 0)
    assert lead.id in {r.id for r in rows}
    await finding_service.transition(db_session, firm_id, lead.id, "investigating", None, None)


async def test_finding_lead_validation():
    applier = appliers.get_applier("finding_lead")
    assert applier.validate({"title": "t", "detail": "d"}) == []
    codes = {(p["code"], p["field"]) for p in applier.validate({"title": " ", "severity": "huge", "amount": 1.5})}
    assert codes == {("FIELD_REQUIRED", "title"), ("FIELD_REQUIRED", "detail"), ("FIELD_INVALID", "severity"), ("FIELD_INVALID", "amount")}
