"""Stage m10.tds on the golden dataset (tests/m10_dataset.py): payee and section table, deposits, every rule, inputs, the applicability gate."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit.orchestrator import execute_run
from app.models.audit_framework import Finding
from app.models.m10 import M10Clause34, M10DeductionEvent, M10Deposit, M10PayeeSection
from app.models.tenancy import Client
from app.services import audit_run_service as svc
from app.services import input_service
from tests import factories as f
from tests.m10_dataset import m10_cases
from tests.test_m6_scrutiny import m6_engagement

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m10.tds"

STATEMENTS = [{"form": "26Q", "quarter": "Q1", "filed_on": date(2025, 8, 2), "token_no": "TKN-Q1", "tds_reported": "21600.00", "includes_all_transactions": "yes"},
              {"form": "26Q", "quarter": "Q2", "filed_on": date(2025, 10, 30), "token_no": "TKN-Q2", "tds_reported": "50000.00", "includes_all_transactions": "yes"}]


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def m10_engagement(db, store, statements=True, turnover="150000000.00"):
    eng = await m6_engagement(db, store, content=f.render_xml(m10_cases()))
    if turnover:
        await input_service.put_input(db, eng.firm_id, eng.id, "tds.preceding_year_turnover", value=turnover)
    if statements:
        await input_service.put_input(db, eng.firm_id, eng.id, "tds.statements", value=STATEMENTS)
    return eng


async def run_tds(db, session_factory, eng):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def table(db, run_id):
    rows = (await db.execute(select(M10PayeeSection).where(M10PayeeSection.audit_run_id == run_id).order_by(M10PayeeSection.payee_name, M10PayeeSection.section))).scalars()
    return {(r.payee_name, r.section): r for r in rows}


async def fired(db, run_id) -> dict[str, list[Finding]]:
    out: dict[str, list[Finding]] = {}
    rows = (await db.execute(select(Finding).where(Finding.audit_run_id == run_id, Finding.stage_key == STAGE).order_by(Finding.rule_id, Finding.amount, Finding.fingerprint))).scalars()
    for r in rows:
        out.setdefault(r.rule_id, []).append(r)
    return out


async def test_payee_section_table_and_every_rule(db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store)
    run = await run_tds(db_session, session_factory, eng)
    t = await table(db_session, run.id)
    assert len(t) == 13
    row = lambda who, sec: t[(who, sec)]  # noqa: E731

    mehta = row("Mehta Associates", "194J_b")
    assert (mehta.applicability, mehta.expected_tds, mehta.deducted_tds, mehta.not_deducted_tds, mehta.interest_estimate, mehta.lead_base_40a, mehta.lead_amount_40a) == (
        "applicable", D("12000.00"), D("0.00"), D("12000.00"), D("1080.00"), D("120000.00"), D("36000.00"))
    rao = row("Rao & Co Chartered Accountants", "194J_b")
    assert (rao.deducted_tds, rao.deposited_tds, rao.max_deposit_delay_days, rao.interest_estimate, rao.lead_amount_40a) == (D("20000.00"), D("20000.00"), 18, D("600.00"), D("0.00"))
    verma = row("Verma Logistics Pvt Ltd", "194C")
    assert (verma.deductee_type, verma.expected_tds, verma.deducted_tds, verma.short_tds, verma.lead_amount_40a) == ("company", D("6600.00"), D("4600.00"), D("2000.00"), D("0.00"))  # short, not non-deduction: no 40(a) lead
    singh = row("Singh Contractors", "194C")
    assert (singh.deductee_type, singh.expected_tds, singh.deducted_tds, singh.short_tds, singh.interest_estimate) == ("individual", D("1500.00"), D("1500.00"), D("0.00"), D("0.00"))  # 1 per cent for an individual
    shah = row("Shah Brokers", "194H")
    assert (shah.pan, shah.flags["pan_missing"], shah.expected_tds, shah.deducted_tds, shah.short_tds) == (None, True, D("20000.00"), D("2000.00"), D("18000.00"))  # 206AA: 20 per cent
    kapoor = row("Kapoor Consultants", "194J_b")
    assert (kapoor.applicability, kapoor.expected_tds, kapoor.deductible_base) == ("below_threshold", D("0.00"), D("0.00"))
    iyer = row("Iyer Services", "194J_b")
    assert (iyer.deducted_tds, iyer.not_deducted_tds, iyer.interest_estimate, iyer.lead_amount_40a) == (D("10000.00"), D("0.00"), D("400.00"), D("0.00"))
    gj, gc = row("Gupta Associates", "194J_b"), row("Gupta Associates", "194C")
    assert (gj.expected_tds, gj.deducted_tds, gj.short_tds) == (D("6000.00"), D("3600.00"), D("2400.00")) and (gc.expected_tds, gc.deducted_tds, gc.excess_tds) == (D("1200.00"), D("3600.00"), D("2400.00"))
    desai = row("Desai Legal", "194J_b")
    assert (desai.deducted_tds, desai.deposited_tds, desai.interest_estimate, desai.lead_amount_40a) == (D("10000.00"), D("0.00"), D("150.00"), D("30000.00"))
    assert all(r.flags["interest_label"] == "ESTIMATE" and r.flags["lead_label"] == "LEAD" for r in t.values())

    got = await fired(db_session, run.id)
    count = lambda r: len(got.get(r, []))  # noqa: E731
    assert (count("M10.TDS.NOT_DEDUCTED"), count("M10.TDS.SHORT_DEDUCTED"), count("M10.TDS.LATE_DEDUCTION"), count("M10.TDS.LATE_DEPOSIT"), count("M10.TDS.NOT_DEPOSITED")) == (3, 3, 1, 1, 1)
    assert (count("M10.TDS.40A_IA_LEAD"), count("M10.TDS.NO_PAN_206AA"), count("M10.TDS.UNTAGGED_EXPENSE_WITH_PARTY_PAYMENTS"), count("M10.TDS.194Q_CHECK"), count("M10.TDS.194A_THRESHOLD_REVIEW")) == (4, 1, 2, 1, 1)
    assert (count("M10.TDS.STATEMENTS_LATE_OR_MISSING"), count("M10.TDS.INTEREST_201_1A"), count("M10.TDS.ALLOCATION_ESTIMATED"), count("M10.TDS.NOT_APPLICABLE_NOTE")) == (4, 9, 1, 0)
    nd = {x.extra["payee_key"]: x for x in got["M10.TDS.NOT_DEDUCTED"]}
    assert set(nd) == {"ledger:mehta associates", "ledger:partner b capital", "ledger:rakesh kumar"} and nd["ledger:mehta associates"].severity == "high" and "Mehta" in nd["ledger:mehta associates"].detail
    assert nd["ledger:partner b capital"].extra["section"] == "194T" and nd["ledger:partner b capital"].extra["expected"] == "4000.00" and "194T" in nd["ledger:partner b capital"].detail
    lead = {x.extra["payee_key"]: x for x in got["M10.TDS.40A_IA_LEAD"]}
    assert all(x.extra["clause_candidate"] == "21(b)" and "lead" in x.detail.lower() for x in lead.values()) and set(lead) == {"ledger:mehta associates", "ledger:desai legal", "ledger:partner b capital", "ledger:rakesh kumar"}
    assert all(x.extra["clause_candidate"] == "34(c)" and "ESTIMATE" in x.detail for x in got["M10.TDS.INTEREST_201_1A"])
    short = {x.extra["payee_key"]: x for x in got["M10.TDS.SHORT_DEDUCTED"]}
    assert short["ledger:shah brokers"].extra["implied_undeducted_base"] == "90000.00" and short["ledger:shah brokers"].extra["full_base"] == "100000.00" and "Short deduction review" in short["ledger:shah brokers"].title
    q = got["M10.TDS.194Q_CHECK"][0]
    assert q.amount == D("1000000.00") and "Bharat Steel" in q.detail
    stmts = {x.extra["form"] + x.extra["quarter"]: x for x in got["M10.TDS.STATEMENTS_LATE_OR_MISSING"]}
    assert set(stmts) == {"26QQ1", "26QQ2", "26QQ3", "26QQ4"} and "2 day(s) after" in stmts["26QQ1"].detail and "differs from the books" in stmts["26QQ2"].detail and "no statement is entered" in stmts["26QQ4"].detail
    assert all(x.extra["clause_candidate"] == "34(b)" for x in stmts.values())


async def test_events_deposits_and_clause34_outputs(db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store)
    run = await run_tds(db_session, session_factory, eng)
    events = (await db_session.execute(select(M10DeductionEvent).where(M10DeductionEvent.audit_run_id == run.id))).scalars().all()
    assert len(events) == 14 and {e.event_type for e in events} == {"credit", "payment"}
    iyer = next(e for e in events if e.payee_name == "Iyer Services")
    assert iyer.deducted_on == date(2025, 8, 30) and iyer.event_date == date(2025, 5, 20) and iyer.tds_deducted == D("10000.00") and any("deducted later" in n for n in iyer.detail["notes"])
    assert iyer.detail["parts"][0]["due"] == "2025-09-07" and iyer.detail["parts"][0]["delay_days"] == 0
    assert sum(1 for e in events if e.allocation_estimated) == 2
    deposits = (await db_session.execute(select(M10Deposit).where(M10Deposit.audit_run_id == run.id).order_by(M10Deposit.paid_on))).scalars().all()
    assert len(deposits) == 8 and sum((d.amount for d in deposits), D(0)) == D("51300.00") and {d.source for d in deposits} == {"books"} and all(d.detail["applied"] for d in deposits)
    c = {(r.row_type, r.key): r.data for r in (await db_session.execute(select(M10Clause34).where(M10Clause34.audit_run_id == run.id))).scalars()}
    a_j = c[("34a", "194J_b")]
    assert a_j["total_payment"] == "625000.00" and a_j["expected_tax"] == "58000.00" and a_j["required_to_deduct"] == "580000.00"  # Kapoor stays below 50,000
    assert a_j["nature"] == "Fees for professional services" and a_j["deducted_not_deposited"] == "10000.00"
    assert c[("34c", "194J_b")]["label"] == "ESTIMATE" and ("34b", "26Q-Q1") in c and c[("34b", "26Q-Q1")]["late_days"] == 2 and c[("34b", "26Q-Q3")]["entered"] is False


async def test_subsequent_payment_input_clears_the_undeposited_tax(db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "tds.subsequent_payments", value=[
        {"month": "2026-03", "section": "194J", "amount": "10000.00", "paid_on": "2026-04-28", "challan_no": "CH-0428"}])
    run = await run_tds(db_session, session_factory, eng)
    t = await table(db_session, run.id)
    desai = t[("Desai Legal", "194J_b")]
    assert (desai.deposited_tds, desai.max_deposit_delay_days, desai.lead_amount_40a, desai.interest_estimate) == (D("10000.00"), 0, D("0.00"), D("0.00"))  # paid 28 April: in time and before the return date
    got = await fired(db_session, run.id)
    assert "M10.TDS.NOT_DEPOSITED" not in got and len(got["M10.TDS.40A_IA_LEAD"]) == 3  # Mehta, partner B and the lender (not deducted) are left
    deps = (await db_session.execute(select(M10Deposit).where(M10Deposit.audit_run_id == run.id, M10Deposit.source == "input"))).scalars().all()
    assert len(deps) == 1 and deps[0].challan_no == "CH-0428" and deps[0].month == "2026-03"


async def test_return_due_date_defaults_from_the_pack_and_is_used(db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store)
    items = {i["key"]: i for i in (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"]}
    assert items["tds.return_due_date"]["source"] == "derived" and str(items["tds.return_due_date"]["value"]).startswith("2026-10-31")
    await input_service.put_input(db_session, eng.firm_id, eng.id, "tds.return_due_date", value="2025-06-30")  # an earlier date: more deposits count as late for 40(a)
    run = await run_tds(db_session, session_factory, eng)
    t = await table(db_session, run.id)
    assert t[("Rao & Co Chartered Accountants", "194J_b")].lead_amount_40a > 0  # deposited 25 July, after the hypothetical return due date


async def test_individual_client_gate_and_turnover_requirement(db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store, turnover=None)
    client = await db_session.get(Client, eng.client_id)
    client.constitution, client.pan, client.pan_holder_type = "individual", "ABCPK1234F", "P"
    await db_session.commit()
    with pytest.raises(Exception) as err:
        await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    assert any(e["code"] == "STAGE_REQUIREMENT_INPUT" and "tds.preceding_year_turnover" in e["message"] for e in err.value.errors)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "tds.preceding_year_turnover", value="5000000.00")  # below Rs 1 crore
    run = await run_tds(db_session, session_factory, eng)
    t = await table(db_session, run.id)
    assert t[("Mehta Associates", "194J_b")].applicability == "not_applicable_entity" and t[("Mehta Associates", "194J_b")].expected_tds == 0
    got = await fired(db_session, run.id)
    assert len(got["M10.TDS.NOT_APPLICABLE_NOTE"]) == 1 and "M10.TDS.NOT_DEDUCTED" not in got and "M10.TDS.194Q_CHECK" not in got  # the buyer test fails at Rs 50 lakh
