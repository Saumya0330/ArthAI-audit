"""M12 review workflow on the golden books: stage sign-offs, review notes, the engagement transitions with every unmet condition, the lock, reopen and invalidation."""
import pytest

from app.models.tenancy import Firm
from app.services import export_service, form3cd_service, input_service, review_service
from app.services.errors import ConflictError, GateFailedError, InvalidRequestError
from tests import factories
from tests.test_m11_form3cd import make_engagement, queued, run_stages  # noqa: F401

pytestmark = pytest.mark.db
STAGES = ["m11.form3cd", "m6.scrutiny", "m7.jet", "m5.mapping_review"]


async def setup(db, store, session_factory):
    eng = await make_engagement(db, store)
    firm = await db.get(Firm, eng.firm_id)
    users = {}
    for role in ("preparer", "reviewer", "partner", "outsider"):
        users[role] = (await factories.make_user(db, firm, f"{role}@example.com")).id
    await input_service.put_input(db, eng.firm_id, eng.id, "engagement.team", value=[{"user_id": str(users[r]), "role": r} for r in ("preparer", "reviewer", "partner")])
    await db.commit()
    run = await run_stages(db, session_factory, eng, STAGES)
    return eng, users, run


def errors_of(exc) -> list[str]:
    return [e["message"] for e in exc.value.errors]


async def test_stage_signoff_rules(db_session, session_factory, file_store, queued):
    eng, u, run = await setup(db_session, file_store, session_factory)
    fid, eid = eng.firm_id, eng.id
    dash = await review_service.dashboard(db_session, fid, eid)
    required = [s["stage_key"] for s in dash["stages"] if s["required"]]
    assert {"m4.trial_balance", "m6.scrutiny", "m7.jet", "m8.statements", "m11.form3cd", "m5.mapping_review"} <= set(required) and "m9.gst" not in required
    assert dash["readiness"]["under_review"]["ready"] is False and len(dash["readiness"]["under_review"]["errors"]) == len(required)

    with pytest.raises(InvalidRequestError):  # no user
        await review_service.prepare_stage(db_session, fid, eid, "m8.statements", None, None)
    with pytest.raises(ConflictError, match="role"):  # a user who is not in the team
        await review_service.prepare_stage(db_session, fid, eid, "m8.statements", u["outsider"], None)
    row = await review_service.prepare_stage(db_session, fid, eid, "m8.statements", u["preparer"], "done")
    assert row["status"] == "prepared" and row["prepared_by"] == str(u["preparer"])
    with pytest.raises(ConflictError, match="already"):
        await review_service.prepare_stage(db_session, fid, eid, "m8.statements", u["preparer"], None)
    with pytest.raises(ConflictError, match="role"):  # a preparer cannot review
        await review_service.review_stage(db_session, fid, eid, "m8.statements", u["preparer"], {})
    with pytest.raises(ConflictError, match="must be prepared"):
        await review_service.review_stage(db_session, fid, eid, "m4.trial_balance", u["reviewer"], {})
    await review_service.prepare_stage(db_session, fid, eid, "m6.scrutiny", u["partner"], None)
    with pytest.raises(ConflictError, match="must not be the preparer"):  # SA 220: the reviewer is not the preparer
        await review_service.review_stage(db_session, fid, eid, "m6.scrutiny", u["partner"], {})
    with pytest.raises(ConflictError, match="open"):  # M6 has open findings on the golden books
        await review_service.review_stage(db_session, fid, eid, "m6.scrutiny", u["reviewer"], {})
    done = await review_service.review_stage(db_session, fid, eid, "m6.scrutiny", u["reviewer"], {"carry_open_note": "carried to the management letter"})
    assert done["status"] == "reviewed" and "open at sign-off" in done["note"]

    # a new run of the stage invalidates the sign-off; the old record is kept
    await run_stages(db_session, session_factory, eng, ["m8.statements"])
    dash = await review_service.dashboard(db_session, fid, eid)
    s8 = next(s for s in dash["stages"] if s["stage_key"] == "m8.statements")
    assert s8["signoff"]["status"] == "invalidated" and "run again" in s8["signoff"]["invalidated_reason"]


async def test_notes_and_the_full_lifecycle(db_session, session_factory, file_store, queued):
    eng, u, run = await setup(db_session, file_store, session_factory)
    fid, eid = eng.firm_id, eng.id
    required = [s["stage_key"] for s in (await review_service.dashboard(db_session, fid, eid))["stages"] if s["required"]]
    for k in required:
        await review_service.prepare_stage(db_session, fid, eid, k, u["preparer"], None)

    with pytest.raises(ConflictError, match="role"):
        await review_service.transition(db_session, fid, eid, u["outsider"], "under_review", None)
    with pytest.raises(ConflictError, match="cannot move"):
        await review_service.transition(db_session, fid, eid, u["partner"], "signed_off", None)  # not from in_audit
    assert (await review_service.transition(db_session, fid, eid, u["preparer"], "under_review", None))["to"] == "under_review"

    # sign-off: every unmet condition is listed at once
    note = await review_service.create_note(db_session, fid, eid, u["reviewer"], {"object_type": "clause", "object_id": "9(b)", "text": "Confirm the change in partners"})
    reply = await review_service.create_note(db_session, fid, eid, u["preparer"], {"thread_id": note["id"], "text": "No change in the year"})
    assert reply["thread_id"] == note["id"] and (await review_service.list_notes(db_session, fid, eid))[0]["status"] == "answered"
    with pytest.raises(GateFailedError) as exc:
        await review_service.transition(db_session, fid, eid, u["partner"], "signed_off", None)
    msgs = errors_of(exc)
    assert any("is not reviewed" in m for m in msgs) and any("review note thread" in m for m in msgs) and any("clause(s) still need input" in m for m in msgs)
    assert any("report particulars are not entered" in m for m in msgs) and any("final export set" in m for m in msgs)
    with pytest.raises(ConflictError, match="role"):
        await review_service.transition(db_session, fid, eid, u["reviewer"], "signed_off", None)  # only a partner signs off

    # satisfy every condition
    for k in required:
        await review_service.review_stage(db_session, fid, eid, k, u["reviewer"], {"carry_open_note": "carried"})
    await review_service.patch_note(db_session, fid, __import__("uuid").UUID(note["id"]), u["reviewer"], {"status": "cleared"})
    for c in (await form3cd_service.final_view(db_session, fid, eid))["clauses"]:
        if c["status"] in ("needs_input", "source_stale"):
            await form3cd_service.put_edit(db_session, fid, eid, c["clause"], u["preparer"], {"status": "reviewed"})
    member = (await form3cd_service.put_members(db_session, fid, [{"name": "A. Menon", "membership_no": "100001", "is_partner": True}]))[0]
    await form3cd_service.put_particulars(db_session, fid, eid, u["partner"], {"form": "3CB", "signing_member_id": member["id"], "place": "Pune", "report_date": "2026-09-20", "udin": "26100001ABCDEF1234", "observations": []})
    with pytest.raises(GateFailedError) as exc:
        await review_service.transition(db_session, fid, eid, u["partner"], "signed_off", None)
    assert errors_of(exc) == ["the final export set (full_pack_zip) has not been generated"]  # the last open condition

    job = await export_service.start_export(db_session, fid, eid, u["partner"], "full_pack_zip", {"html_only": True}, enqueue=False)
    job_id = job.id
    await export_service.run_export_job(job_id, session_factory, file_store)
    db_session.expire_all()
    done = await export_service.get_job(db_session, fid, job_id)
    assert done["status"] == "completed", done["error"]
    out = await review_service.transition(db_session, fid, eid, u["partner"], "signed_off", "signed")
    assert (out["from"], out["to"]) == ("under_review", "signed_off")
    pins = await review_service.signed_off_pins(db_session, eid)
    assert set(required) <= set(pins)

    # locked: writes and regeneration are refused, downloads stay
    with pytest.raises(ConflictError, match="signed_off"):
        await input_service.put_input(db_session, fid, eid, "engagement.team", value=[])
    with pytest.raises(ConflictError, match="downloaded but not regenerated"):
        await export_service.start_export(db_session, fid, eid, u["partner"], "findings_xlsx", None, enqueue=False)
    assert (await export_service.get_job(db_session, fid, job_id))["artifacts"]

    # reopen: partner only, a reason is required; the sign-off records are kept
    with pytest.raises(ConflictError, match="role"):
        await review_service.transition(db_session, fid, eid, u["reviewer"], "in_audit", "need to change")
    with pytest.raises(InvalidRequestError, match="reason"):
        await review_service.transition(db_session, fid, eid, u["partner"], "in_audit", " ")
    assert (await review_service.transition(db_session, fid, eid, u["partner"], "in_audit", "client sent a revised stock list"))["to"] == "in_audit"
    assert await review_service.signed_off_pins(db_session, eid) is None
    dash = await review_service.dashboard(db_session, fid, eid)
    assert dash["engagement_status"] == "in_audit" and dash["engagement_signoff"]["status"] == "invalidated" and dash["locked"] is False


async def test_report_options_are_validated_and_versioned(db_session, session_factory, file_store, queued):
    eng, u, run = await setup(db_session, file_store, session_factory)
    fid, eid = eng.firm_id, eng.id
    for bad in ({"style": "They"}, {"account_type": "x"}, {"branches": -1}, {"branches": "2"}, {"branches": True}, {"head_office": " "}, {"colour": "red"}):
        with pytest.raises(InvalidRequestError):
            await form3cd_service.put_particulars(db_session, fid, eid, u["partner"], {"form": "3CB", "report_options": bad})
    assert (await form3cd_service.get_particulars(db_session, fid, eid))["report_options"] == {}  # nothing is defaulted in the stored record
    got = await form3cd_service.put_particulars(db_session, fid, eid, u["partner"], {"form": "3CB", "report_options": {"style": "We", "head_office": " Pune ", "branches": 0}})
    assert got["version"] == 1 and got["report_options"] == {"style": "We", "head_office": "Pune", "branches": 0}
