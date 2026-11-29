"""Stage m8.statements on the golden M7 dataset: statements, notes, tie-outs, rules, adjustments register, staleness, API."""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import staleness
from app.audit.orchestrator import execute_run
from app.models.audit_framework import Finding
from app.models.m8 import M8Note, M8StatementLine, M8TieOut
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import fs_adjustment_service as adj_svc
from app.services import input_service
from tests import factories as f
from tests.m7_dataset import m7_cases
from tests.test_m6_scrutiny import m6_engagement

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m8.statements"
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def m8_engagement(db, store, level="II"):
    eng = await m6_engagement(db, store, content=f.render_xml(m7_cases()))
    if level:
        await input_service.put_input(db, eng.firm_id, eng.id, "fs.entity_level", value=level)
    return eng


async def run_m8(db, session_factory, eng):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def lines(db, run_id):
    rows = (await db.execute(select(M8StatementLine).where(M8StatementLine.audit_run_id == run_id).order_by(M8StatementLine.statement, M8StatementLine.sort))).scalars()
    return {r.line_code: r for r in rows}


async def rules_fired(db, run_id):
    rows = (await db.execute(select(Finding.rule_id).where(Finding.audit_run_id == run_id, Finding.stage_key == STAGE))).scalars()
    return sorted(set(rows))


async def test_statements_tie_out_and_notes(db_session, session_factory, file_store, queued):
    eng = await m8_engagement(db_session, file_store)
    run = await run_m8(db_session, session_factory, eng)
    ls = await lines(db_session, run.id)
    tie = {t.check_code: t for t in (await db_session.execute(select(M8TieOut).where(M8TieOut.audit_run_id == run.id))).scalars()}
    assert all(t.ok for t in tie.values()) and set(tie) == {"BS_BALANCE", "TB_TIE", "PROFIT_TO_CAPITAL_TIE"}
    assert ls["BS.TOTAL_EL"].current_amount == ls["BS.TOTAL_AS"].current_amount == D("1613787.92")
    assert ls["PL.PAT"].current_amount == ls["BS.OF.PROFIT"].current_amount == D("-1004867.18")
    assert ls["BS.OF.CAPITAL"].current_amount == D("1665000.00") and ls["BS.CL.TRADE_PAYABLES.OTHERS"].current_amount == D("40000.00")
    assert "BS.CL.TRADE_PAYABLES.MSE" not in ls and "BS.CA.INVENTORIES" not in ls  # zero lines are left out
    assert all(r.previous_amount is None for r in ls.values())  # no previous-year data in this engagement
    notes = {n.note_code: n for n in (await db_session.execute(select(M8Note).where(M8Note.audit_run_id == run.id))).scalars()}
    assert notes["CAPITAL"].note_no == 1 and notes["INVENTORIES"].suppressed and notes["INVENTORIES"].suppression_reason == "no balance in this note"
    assert notes["TRADE_PAYABLES"].content["rows"][0][0].startswith("(i)")
    assert ls["BS.OF.CAPITAL"].note_ref == "CAPITAL" and ls["BS.CL.TRADE_PAYABLES"].components
    assert await rules_fired(db_session, run.id) == ["M8.FS.MATURITY_BASIS_MISSING", "M8.FS.MSE_STATUS_UNKNOWN", "M8.FS.PROVISIONAL_DEPRECIATION"]


async def test_adjustments_register_flow_and_staleness(db_session, session_factory, file_store, queued):
    eng = await m8_engagement(db_session, file_store)
    run = await run_m8(db_session, session_factory, eng)
    firm_id, eng_id = eng.firm_id, eng.id
    base = (await lines(db_session, run.id))["PL.PAT"].current_amount

    body = {"type": "adjustment", "description": "Provide for audit fee", "reason": "accrual missing",
            "lines": [{"head_code": "PL.EXP.OTHER", "debit": "10000", "credit": "0"}, {"head_code": "BS.CL.PROVISIONS", "debit": "0", "credit": "10000"}]}
    created = await adj_svc.create(db_session, firm_id, eng_id, None, body)
    assert created["adj_no"] == 1 and created["status"] == "proposed" and created["version"] == 1
    bad_cases = ({**body, "lines": [body["lines"][0]]},
                 {**body, "lines": [body["lines"][0], {"head_code": "BS.CL.PROVISIONS", "debit": "0", "credit": "9000"}]},
                 {**body, "type": "journal"},
                 {**body, "lines": [{"ledger_key": "x", "head_code": "y", "debit": "1", "credit": "0"}, body["lines"][1]]})
    for bad in bad_cases:
        with pytest.raises(Exception):
            await adj_svc.create(db_session, firm_id, eng_id, None, bad)

    first_id = uuid.UUID(created["id"])
    edited = await adj_svc.update(db_session, firm_id, first_id, None, {"description": "Provide for audit fee FY"})
    assert edited["version"] == 2 and edited["description"].endswith("FY")
    with pytest.raises(Exception):  # the first version is no longer current
        await adj_svc.update(db_session, firm_id, first_id, None, {"description": "x"})
    history = await adj_svc.list_adjustments(db_session, firm_id, eng_id, history=True)
    assert [h["version"] for h in history] == [1, 2] and len(await adj_svc.list_adjustments(db_session, firm_id, eng_id)) == 1

    # a proposed adjustment does not change the statements but makes the stage stale and is reported
    engagement = await db_session.get(Engagement, eng_id)
    stale = {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}
    assert stale[STAGE].stale and "INPUTS_CHANGED" in stale[STAGE].stale_reasons
    run2 = await run_m8(db_session, session_factory, eng)
    assert (await lines(db_session, run2.id))["PL.PAT"].current_amount == base
    assert "M8.FS.PROPOSED_ADJUSTMENTS_OPEN" in await rules_fired(db_session, run2.id)

    current_id = uuid.UUID(edited["id"])
    with pytest.raises(Exception):
        await adj_svc.decide(db_session, firm_id, current_id, None, {"decision": "rejected"})  # a rejection needs a note
    decided = await adj_svc.decide(db_session, firm_id, current_id, None, {"decision": "accepted", "client_acknowledged": True})
    assert decided["status"] == "accepted" and decided["version"] == 3 and decided["client_acknowledged"] is True
    with pytest.raises(Exception):
        await adj_svc.update(db_session, firm_id, uuid.UUID(decided["id"]), None, {"description": "late"})

    run3 = await run_m8(db_session, session_factory, eng)
    ls = await lines(db_session, run3.id)
    assert ls["PL.PAT"].current_amount == base - D("10000") and ls["BS.CL.PROVISIONS"].current_amount == D("848655.10") + D("10000")
    assert ls["BS.TOTAL_EL"].current_amount == ls["BS.TOTAL_AS"].current_amount
    assert "M8.FS.PROPOSED_ADJUSTMENTS_OPEN" not in await rules_fired(db_session, run3.id)
    assert ls["BS.CL.PROVISIONS"].components[-1]["adjustments"] == [1]


async def test_current_tax_input_adds_provision(db_session, session_factory, file_store, queued):
    eng = await m8_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "fs.current_tax", value="5000.00")
    run = await run_m8(db_session, session_factory, eng)
    ls = await lines(db_session, run.id)
    assert ls["PL.TAX"].current_amount == D("5000.00") and ls["PL.PAT"].current_amount == D("-1009867.18")
    assert ls["BS.TOTAL_EL"].current_amount == ls["BS.TOTAL_AS"].current_amount


async def test_rounding_and_level_gate(db_session, session_factory, file_store, queued):
    eng = await m8_engagement(db_session, file_store, level=None)
    with pytest.raises(Exception) as err:
        await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    assert any(e["code"] == "STAGE_REQUIREMENT_INPUTS" and "fs.entity_level" in e["message"] for e in err.value.errors)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "fs.entity_level", value="III")
    await input_service.put_input(db_session, eng.firm_id, eng.id, "fs.rounding", value="thousands")
    run = await run_m8(db_session, session_factory, eng)
    ls = await lines(db_session, run.id)
    assert ls["BS.TOTAL_EL"].current_amount == D("1613787.92") and ls["BS.TOTAL_EL"].current_rounded == D("1614000.00")


async def test_api_surface(api_client, db_session, session_factory, file_store, queued):
    eng = await m8_engagement(db_session, file_store)
    run = await run_m8(db_session, session_factory, eng)
    eng_id, run_id = eng.id, run.id
    st = (await api_client.get(f"{API}/audit-runs/{run_id}/m8/statements")).json()
    assert st["tie_outs_ok"] is True and st["balance_sheet"][0]["line_code"] == "BS.H_EQL" and st["profit_and_loss"][-1]["line_code"] == "PL.PAT"
    capital = next(line for line in st["balance_sheet"] if line["line_code"] == "BS.OF.CAPITAL")
    assert capital["note_no"] == 1 and capital["current"] == "1665000.00" and capital["previous"] is None
    notes = (await api_client.get(f"{API}/audit-runs/{run_id}/m8/notes")).json()
    assert [n["note_no"] for n in notes] == list(range(1, len(notes) + 1))
    assert len((await api_client.get(f"{API}/audit-runs/{run_id}/m8/notes", params={"include_suppressed": True})).json()) > len(notes)
    assert (await api_client.get(f"{API}/audit-runs/{run_id}/m8/notes/CAPITAL")).json()["title"].startswith("Owners")
    assert (await api_client.get(f"{API}/audit-runs/{run_id}/m8/notes/NOPE")).status_code == 404
    assert {t["check_code"] for t in (await api_client.get(f"{API}/audit-runs/{run_id}/m8/tie-outs")).json()} == {"BS_BALANCE", "TB_TIE", "PROFIT_TO_CAPITAL_TIE"}
    drill = (await api_client.get(f"{API}/audit-runs/{run_id}/m8/lines/BS.CL.TRADE_PAYABLES/drill")).json()
    assert drill["components"] and (await api_client.get(f"{API}/audit-runs/{run_id}/m8/lines/NOPE/drill")).status_code == 404

    body = {"type": "reclassification", "description": "Move to other liabilities",
            "lines": [{"head_code": "BS.CL.PROVISIONS", "debit": "100", "credit": "0"}, {"head_code": "BS.CL.OTHER", "debit": "0", "credit": "100"}]}
    made = await api_client.post(f"{API}/engagements/{eng_id}/fs-adjustments", json=body)
    assert made.status_code == 201
    aid = made.json()["id"]
    assert (await api_client.post(f"{API}/engagements/{eng_id}/fs-adjustments", json={**body, "lines": []})).status_code == 422
    patched = (await api_client.patch(f"{API}/fs-adjustments/{aid}", json={"reason": "presentation"})).json()
    assert patched["version"] == 2 and patched["reason"] == "presentation"
    decided = await api_client.post(f"{API}/fs-adjustments/{patched['id']}/decide", json={"decision": "rejected", "note": "not needed"})
    assert decided.json()["status"] == "rejected"
    assert (await api_client.post(f"{API}/fs-adjustments/{decided.json()['id']}/decide", json={"decision": "accepted"})).status_code == 409
    listed = (await api_client.get(f"{API}/engagements/{eng_id}/fs-adjustments", params={"status": "rejected"})).json()
    assert len(listed) == 1 and listed[0]["decision_note"] == "not needed"


async def test_suggestion_appliers_create_proposed_items_only(db_session, session_factory, file_store, queued):
    from app.services import suggestion_service

    eng = await m8_engagement(db_session, file_store)
    firm_id, eng_id = eng.firm_id, eng.id
    payload = {"type": "reclassification", "description": "Reclass", "lines": [{"head_code": "BS.CL.PROVISIONS", "debit": "5", "credit": "0"},
                                                                            {"head_code": "BS.CL.OTHER", "debit": "0", "credit": "5"}]}
    s = await suggestion_service.create(db_session, firm_id=firm_id, engagement_id=eng_id, kind="fs_adjustment", payload=payload)
    done = await suggestion_service.accept(db_session, firm_id, s.id)
    assert done.applied_ref.startswith("fs_adjustment:")
    adjustments = await adj_svc.list_adjustments(db_session, firm_id, eng_id)
    assert [(a["status"], a["adj_no"]) for a in adjustments] == [("proposed", 1)]  # never accepted automatically
    bad = await suggestion_service.create(db_session, firm_id=firm_id, engagement_id=eng_id, kind="fs_adjustment", payload={"type": "adjustment", "lines": []})
    with pytest.raises(Exception):
        await suggestion_service.accept(db_session, firm_id, bad.id)

    for text in ("First draft", "Second draft"):
        t = await suggestion_service.create(db_session, firm_id=firm_id, engagement_id=eng_id, kind="draft_text", payload={"note_code": "PPE", "text": text})
        assert (await suggestion_service.accept(db_session, firm_id, t.id)).applied_ref == "input:fs.notes_text"
    run = await run_m8(db_session, session_factory, eng)
    notes = {n.note_code: n for n in (await db_session.execute(select(M8Note).where(M8Note.audit_run_id == run.id))).scalars()}
    assert notes["PPE"].text == "Second draft"  # the code appears once; the later text replaces the earlier


async def test_previous_year_comparatives_and_unclassified(db_session, session_factory, file_store, queued):
    from tests.test_m4_opening_balances import make_prior_year

    eng = await m8_engagement(db_session, file_store)
    await make_prior_year(db_session, file_store, eng)
    run = await run_m8(db_session, session_factory, eng)
    ls = await lines(db_session, run.id)
    assert ls["BS.CA.CASH_BANK"].previous_amount == D("104000.00") and ls["BS.CA.CASH_BANK"].current_amount == D("1229287.92")
    assert ls["BS.SUSPENSE"].previous_amount == D("-104000.00")  # the unlinked previous-year capital ledger is shown, not hidden
    assert ls["BS.OF.CAPITAL"].previous_amount == D("0.00")
    assert "M8.FS.CASH_FLOW_STATEMENT_LEVEL_I" not in await rules_fired(db_session, run.id)  # level II
    assert "M8.FS.PY_UNCLASSIFIED" in await rules_fired(db_session, run.id)
