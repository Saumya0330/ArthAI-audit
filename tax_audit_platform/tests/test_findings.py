"""Finding status model, fingerprints, carry-forward, actions (M3 §7, T7)."""
from copy import deepcopy
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import enums
from app.audit.findings import fingerprint, validate_transition
from app.models.audit_framework import AuditRun, Finding, FindingEvent
from app.models.source import SourceFile
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import finding_service, snapshot_service
from app.services.errors import ConflictError, NotFoundError, ValidationFailedError
from tests import factories as f

SELFTEST = "framework.selftest"


# ------------------------------------------------------------------ pure: fingerprint + machine
def test_fingerprint_is_order_independent_and_excludes_version_and_uuids():
    a = fingerprint("M6.X", ["voucher:g1", "ledger:cash"])
    assert a == fingerprint("M6.X", ["ledger:cash", "voucher:g1"])
    assert a != fingerprint("M6.Y", ["voucher:g1", "ledger:cash"]) and a != fingerprint("M6.X", ["voucher:g2", "ledger:cash"])
    assert len(a) == 64


def codes(problems):
    return [p["code"] for p in problems]


@pytest.mark.parametrize("current, to, concl, note, expected", [
    ("open", "investigating", None, None, []),
    ("investigating", "closed", "no_exception", "explained", []),
    ("investigating", "closed", "exception_reportable", "confirmed", []),
    ("investigating", "closed", "exception_not_reportable", "immaterial", []),
    ("open", "escalated", None, "needs partner", []),
    ("investigating", "escalated", None, "needs partner", []),
    ("escalated", "closed", "no_exception", "partner agreed", []),
    ("closed", "open", None, "new evidence", []),
    # invalid arrows
    ("open", "closed", "no_exception", "x", ["INVALID_TRANSITION"]),
    ("open", "open", None, None, ["INVALID_TRANSITION"]),
    ("closed", "investigating", None, "x", ["INVALID_TRANSITION"]),
    ("escalated", "open", None, "x", ["INVALID_TRANSITION"]),
    ("open", "bogus", None, None, ["INVALID_TRANSITION"]),
    # requirements
    ("investigating", "closed", None, "x", ["CONCLUSION_REQUIRED"]),
    ("investigating", "closed", "made_up", "x", ["CONCLUSION_REQUIRED"]),
    ("investigating", "closed", "no_exception", "  ", ["NOTE_REQUIRED"]),
    ("investigating", "closed", None, None, ["NOTE_REQUIRED", "CONCLUSION_REQUIRED"]),
    ("open", "escalated", None, None, ["NOTE_REQUIRED"]),
    ("closed", "open", None, "", ["NOTE_REQUIRED"]),
    ("open", "investigating", "no_exception", None, ["INVALID_TRANSITION"]),  # conclusion only when closing
])
def test_status_machine(current, to, concl, note, expected):
    assert codes(validate_transition(current, to, concl, note)) == expected


def test_machine_matches_the_documented_diagram():
    assert enums.FINDING_TRANSITIONS == {
        "open": ("investigating", "escalated"), "investigating": ("escalated", "closed"),
        "escalated": ("closed",), "closed": ("open",),
    }


# ------------------------------------------------------------------ DB
pytestmark_db = pytest.mark.db


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def execute(db, session_factory, eng, stages=(SELFTEST,)):
    from app.audit.orchestrator import execute_run

    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=list(stages)))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    return run


async def findings_of(db, run_id):
    return {x.amount: x for x in (await db.execute(select(Finding).where(Finding.audit_run_id == run_id))).scalars()}


async def close(db, eng, finding, conclusion="no_exception", note="explained by auditor"):
    firm = eng.firm_id
    await finding_service.transition(db, firm, finding.id, "investigating", None, None)
    return await finding_service.transition(db, firm, finding.id, "closed", conclusion, note)


async def reingest(db, store, eng, content=None):
    """New snapshot of the engagement (same bytes -> second job on the same file) and activate it."""
    from app.ingestion.pipeline import run_ingestion_pipeline

    if content is None:
        sf = (await db.execute(select(SourceFile).where(SourceFile.engagement_id == eng.id))).scalars().first()
        job = await f.make_job(db, sf)
        await run_ingestion_pipeline(job.id, db, store)
    else:
        job = await f.ingest(db, store, eng, content, "v2.xml")
    snap = await f.snapshot_of(db, job.id)
    await snapshot_service.activate_snapshot(db, eng.firm_id, snap.id)
    return snap


@pytest.mark.db
async def test_same_data_new_snapshot_keeps_fingerprints_and_carries_decisions(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run1 = await execute(db_session, session_factory, eng)
    first = await findings_of(db_session, run1.id)
    big, medium = first[Decimal("5900.00")], first[Decimal("3500.00")]
    closed = await close(db_session, eng, big)
    assert closed.status == "closed" and closed.conclusion == "no_exception"

    snap2 = await reingest(db_session, file_store, eng)  # new snapshot, new canonical UUIDs everywhere
    run2 = await execute(db_session, session_factory, eng)
    assert run2.snapshot_id == snap2.id != run1.snapshot_id
    second = await findings_of(db_session, run2.id)
    assert {x.fingerprint for x in second.values()} == {x.fingerprint for x in first.values()}  # snapshot independent

    carried = second[Decimal("5900.00")]
    assert (carried.status, carried.conclusion, carried.needs_reconfirmation) == ("closed", "no_exception", False)
    assert carried.carried_from_finding_id == big.id
    events = (await db_session.execute(select(FindingEvent).where(FindingEvent.finding_id == carried.id).order_by(FindingEvent.at))).scalars().all()
    assert [e.event_type for e in events] == ["created", "carried_forward"]
    assert events[1].to_status == "closed" and events[1].conclusion == "no_exception"

    untouched = second[Decimal("3500.00")]  # never actioned -> nothing to carry
    assert (untouched.status, untouched.carried_from_finding_id) == ("open", None)
    # earlier findings are never edited by later runs
    await db_session.refresh(big)
    await db_session.refresh(medium)
    assert (big.status, medium.status) == ("closed", "open") and big.audit_run_id == run1.id


@pytest.mark.db
async def test_amount_change_forces_reconfirmation_not_auto_close(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run1 = await execute(db_session, session_factory, eng)
    first = await findings_of(db_session, run1.id)
    await close(db_session, eng, first[Decimal("5900.00")], "exception_reportable", "confirmed with client")

    ds = deepcopy(f.minimal_valid_fy2025())
    for entry in next(v for v in ds["vouchers"] if v["GUID"] == "v-5")["ALLLEDGERENTRIES.LIST"]:
        entry["AMOUNT"] = "-6500.00" if entry["ISDEEMEDPOSITIVE"] == "Yes" else "6500.00"
    await reingest(db_session, file_store, eng, f.render_xml(ds))
    run2 = await execute(db_session, session_factory, eng)
    second = await findings_of(db_session, run2.id)
    changed = second[Decimal("6500.00")]
    assert changed.fingerprint == first[Decimal("5900.00")].fingerprint
    assert (changed.status, changed.needs_reconfirmation) == ("investigating", True)
    assert changed.conclusion == "exception_reportable"  # the earlier decision stays visible for reference
    events = (await db_session.execute(select(FindingEvent).where(FindingEvent.finding_id == changed.id).order_by(FindingEvent.at, FindingEvent.event_type))).scalars().all()
    assert {e.event_type for e in events} == {"created", "carried_forward", "reconfirmation_required"}
    assert "5900.00" in next(e for e in events if e.event_type == "reconfirmation_required").note

    # the auditor re-closing clears the flag
    again = await finding_service.transition(db_session, eng.firm_id, changed.id, "closed", "exception_reportable", "reconfirmed at 6500")
    assert again.needs_reconfirmation is False and again.status == "closed"


@pytest.mark.db
async def test_investigating_and_escalated_states_carry_forward(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run1 = await execute(db_session, session_factory, eng)
    first = await findings_of(db_session, run1.id)
    await finding_service.transition(db_session, eng.firm_id, first[Decimal("5900.00")].id, "investigating", None, None)
    await finding_service.transition(db_session, eng.firm_id, first[Decimal("3500.00")].id, "escalated", None, "partner to look")
    await reingest(db_session, file_store, eng)
    second = await findings_of(db_session, (await execute(db_session, session_factory, eng)).id)
    assert second[Decimal("5900.00")].status == "investigating" and second[Decimal("3500.00")].status == "escalated"


@pytest.mark.db
async def test_transition_service_records_events_and_enforces_rules(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await execute(db_session, session_factory, eng)
    fnd = (await findings_of(db_session, run.id))[Decimal("5900.00")]

    with pytest.raises(ValidationFailedError) as exc:
        await finding_service.transition(db_session, eng.firm_id, fnd.id, "closed", "no_exception", "x")
    assert exc.value.errors[0]["code"] == "INVALID_TRANSITION" and exc.value.errors[0]["field"] == "to_status"
    await finding_service.transition(db_session, eng.firm_id, fnd.id, "investigating", None, None)
    with pytest.raises(ValidationFailedError) as exc:
        await finding_service.transition(db_session, eng.firm_id, fnd.id, "closed", None, None)
    assert {e["code"] for e in exc.value.errors} == {"NOTE_REQUIRED", "CONCLUSION_REQUIRED"}

    await finding_service.transition(db_session, eng.firm_id, fnd.id, "closed", "exception_not_reportable", "below materiality")
    reopened = await finding_service.transition(db_session, eng.firm_id, fnd.id, "open", None, "new evidence")
    assert (reopened.status, reopened.conclusion) == ("open", None)  # reopen clears the conclusion
    events = (await db_session.execute(select(FindingEvent).where(FindingEvent.finding_id == fnd.id).order_by(FindingEvent.at, FindingEvent.id))).scalars().all()
    assert [(e.event_type, e.from_status, e.to_status, e.conclusion) for e in events] == [
        ("created", None, "open", None), ("status_changed", "open", "investigating", None),
        ("status_changed", "investigating", "closed", "exception_not_reportable"),
        ("status_changed", "closed", "open", None)]
    assert events[2].note == "below materiality"


@pytest.mark.db
async def test_bulk_transition_reports_per_finding_results(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await execute(db_session, session_factory, eng)
    import uuid

    a, b = (await findings_of(db_session, run.id)).values()
    a_id, b_id, ghost = a.id, b.id, uuid.uuid4()  # a rollback inside bulk_transition expires ORM objects
    await finding_service.transition(db_session, eng.firm_id, b_id, "investigating", None, None)

    results = await finding_service.bulk_transition(
        db_session, eng.firm_id, [a_id, b_id, ghost], "investigating", None, None)
    by_id = {r["finding_id"]: r for r in results}
    assert by_id[str(a_id)]["ok"] is True and by_id[str(a_id)]["status"] == "investigating"
    assert by_id[str(b_id)]["ok"] is False and by_id[str(b_id)]["errors"][0]["code"] == "INVALID_TRANSITION"
    assert by_id[str(ghost)]["ok"] is False and by_id[str(ghost)]["detail"] == "Finding not found"
    assert (await db_session.get(Finding, a_id)).status == "investigating"  # the good one still committed


@pytest.mark.db
async def test_comments_assignment_and_cross_firm_isolation(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await execute(db_session, session_factory, eng)
    fnd = next(iter((await findings_of(db_session, run.id)).values()))
    user = await f.make_user(db_session, await f.default_firm(db_session))
    other_firm = await f.make_firm(db_session, "Other CA")
    foreign_user = await f.make_user(db_session, other_firm, "x@other.example")
    await db_session.commit()

    c = await finding_service.add_comment(db_session, eng.firm_id, fnd.id, "  asked client for the bill  ", user.id)
    assert (c.event_type, c.note, c.actor_id) == ("comment", "asked client for the bill", user.id)
    with pytest.raises(ValidationFailedError):
        await finding_service.add_comment(db_session, eng.firm_id, fnd.id, "   ")
    assigned = await finding_service.assign(db_session, eng.firm_id, fnd.id, user.id)
    assert assigned.assigned_to == user.id
    with pytest.raises(NotFoundError):
        await finding_service.assign(db_session, eng.firm_id, fnd.id, foreign_user.id)
    assert (await finding_service.assign(db_session, eng.firm_id, fnd.id, None)).assigned_to is None

    for call in (
        finding_service.get_finding_detail(db_session, other_firm.id, fnd.id),
        finding_service.transition(db_session, other_firm.id, fnd.id, "investigating", None, None),
        finding_service.add_comment(db_session, other_firm.id, fnd.id, "x"),
    ):
        with pytest.raises(NotFoundError):
            await call


@pytest.mark.db
async def test_signed_off_engagement_blocks_finding_writes(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    run = await execute(db_session, session_factory, eng)
    fnd = next(iter((await findings_of(db_session, run.id)).values()))
    (await db_session.get(Engagement, eng.id)).status = "signed_off"
    await db_session.commit()
    for call in (
        finding_service.transition(db_session, eng.firm_id, fnd.id, "investigating", None, None),
        finding_service.add_comment(db_session, eng.firm_id, fnd.id, "x"),
        finding_service.assign(db_session, eng.firm_id, fnd.id, None),
    ):
        with pytest.raises(ConflictError, match="signed_off"):
            await call
    assert (await finding_service.get_finding_detail(db_session, eng.firm_id, fnd.id))["finding"].id == fnd.id  # reads still work


@pytest.mark.db
async def test_listing_scope_filters_sort_and_detail(db_session, session_factory, file_store, queued):
    eng = await f.make_audit_ready(db_session, file_store)
    assert await finding_service.list_findings(db_session, eng.firm_id, eng.id, finding_service.FindingFilters(), 50, 0) == ([], 0)
    run1 = await execute(db_session, session_factory, eng)
    first = await findings_of(db_session, run1.id)
    await close(db_session, eng, first[Decimal("5900.00")])
    await reingest(db_session, file_store, eng)
    run2 = await execute(db_session, session_factory, eng)

    Flt = finding_service.FindingFilters
    current, total = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(), 50, 0)
    assert total == 2 and {x.audit_run_id for x in current} == {run2.id}  # head findings only
    _, total_all = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(scope="all"), 50, 0)
    assert total_all == 4
    only_run1, _ = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(audit_run_id=run1.id), 50, 0)
    assert {x.audit_run_id for x in only_run1} == {run1.id}

    by_amount, _ = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(sort="amount"), 50, 0)
    assert [x.amount for x in by_amount] == [Decimal("5900.00"), Decimal("3500.00")]
    closed, n = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(status="closed", conclusion="no_exception"), 50, 0)
    assert n == 1 and closed[0].amount == Decimal("5900.00")
    _, n = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(search="3500"), 50, 0)
    assert n == 1
    _, n = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(severity="high"), 50, 0)
    assert n == 0
    page, n = await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(), 1, 1)
    assert n == 2 and len(page) == 1
    with pytest.raises(ValidationFailedError):
        await finding_service.list_findings(db_session, eng.firm_id, eng.id, Flt(sort="nonsense"), 50, 0)

    detail = await finding_service.get_finding_detail(db_session, eng.firm_id, current[0].id)
    assert detail["finding"].id == current[0].id and len(detail["evidence"]) == 1
    assert [c.ref_id for c in detail["citations"]] == ["SA500"] and detail["events"][0].event_type == "created"
    assert (await db_session.get(AuditRun, run2.id)).status == "completed"
