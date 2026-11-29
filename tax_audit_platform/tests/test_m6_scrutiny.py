"""Stage m6.scrutiny on the golden dataset (tests/m6_dataset.py): every rule, the statutory boundaries, toggles, determinism."""
import re
import shutil
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import staleness
from app.audit.orchestrator import execute_run
from app.audit.packs import load_rules
from app.config import settings
from app.models.audit_framework import Finding, FindingEvidence
from app.models.m6 import M6CashSummary
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import input_service
from app.services import mapping_service as ms
from tests import factories as f
from tests.m5_dataset import PARTNER_A_PAN, PARTNER_B_PAN
from tests.m6_dataset import m6_cases

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m6.scrutiny"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def m6_engagement(db, store, content=None):
    eng = await f.make_audit_ready(db, store, content=content or f.render_xml(m6_cases()), ack_warnings=True, members=False)
    a = await f.make_member(db, eng, name="Partner A", share="60", pan=PARTNER_A_PAN)
    b = await f.make_member(db, eng, name="Partner B", share="40", pan=PARTNER_B_PAN)
    a.capital_ledger_name, b.capital_ledger_name = "Partner A Capital", "Partner B Capital"
    await db.commit()
    draft = await ms.create_draft(db, eng.firm_id, eng.id, "scratch")
    await ms.approve(db, eng.firm_id, draft.id, "m6 tests")
    return eng


async def run_m6(db, session_factory, eng):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def findings(db, run_id) -> dict[str, list[Finding]]:
    out: dict[str, list[Finding]] = {}
    rows = (await db.execute(select(Finding).where(Finding.audit_run_id == run_id, Finding.stage_key == STAGE).order_by(Finding.rule_id, Finding.amount, Finding.fingerprint))).scalars()
    for r in rows:
        out.setdefault(r.rule_id, []).append(r)
    return out


def amounts(items):
    return sorted(x.amount for x in items)


def ledger_names(items):
    return sorted(re.search(r"Ledger '([^']+)'", x.detail).group(1) for x in items)


# ------------------------------------------------------------------------------ the golden run
async def test_every_rule_on_the_golden_books(db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    run = await run_m6(db_session, session_factory, eng)
    by = await findings(db_session, run.id)
    assert {k: len(v) for k, v in by.items()} == {
        "M6.CASH.40A3_DAY_LIMIT": 2, "M6.CASH.40A3A_PRIOR_LIABILITY": 1, "M6.CASH.43_1_CAPITAL": 2, "M6.CASH.SPLIT_PAYMENTS": 1,
        "M6.CASH.269ST_DAY_AGGREGATE": 3, "M6.CASH.269ST_SINGLE_TRANSACTION": 3, "M6.LOAN.269SS_ACCEPTANCE": 2, "M6.LOAN.269T_REPAYMENT": 2,
        "M6.MODE.BANK_INSTRUMENT_CASH": 1, "M6.DUP.EXACT": 1, "M6.DUP.SAME_PARTY_AMOUNT": 2, "M6.DUP.SUPPLIER_INVOICE_REF": 1,
        "M6.PAT.ROUND_AMOUNTS": 8, "M6.PAT.WEEKEND_HOLIDAY": 2, "M6.PAT.LARGE_TRANSACTIONS": 1, "M6.PAT.REVENUE_LEDGER_REVERSALS": 2,
        "M6.INT.BACKDATED_CREATION": 1, "M6.INT.ALTERED_LATER": 1, "M6.INT.POST_DATED": 1, "M6.INT.NARRATION_MISSING": 1, "M6.INT.NARRATION_GENERIC": 2,
        "M6.SUB.PERSONAL_EXPENSE": 1, "M6.SUB.CAPITAL_IN_REVENUE": 1, "M6.SUB.CASH_EXPENSE_CONCENTRATION": 1}
    everything = [x for v in by.values() for x in v]
    assert all("requires auditor review" in x.detail.lower() and x.module == "M6" and x.stage_key == STAGE and x.rule_review_status == "draft" for x in everything)

    # ---- 40A(3): exceeds, not reaches (10,000.00 and 35,000.00 are NOT flagged)
    a3 = {x.amount: x for x in by["M6.CASH.40A3_DAY_LIMIT"]}
    assert set(a3) == {D("10000.01"), D("35000.01")}
    rent, road = a3[D("10000.01")], a3[D("35000.01")]
    assert (rent.severity, rent.extra["clause_candidate"], rent.extra["limit"], rent.extra["transporter"], rent.extra["payee_identified"], rent.extra["rule_6dd_possible"]) == ("high", "21(d)", "10000.00", False, False, False)
    assert (road.extra["limit"], road.extra["transporter"], road.extra["payee_identified"]) == ("35000.00", True, True) and "'Punjab Roadways'" in road.detail
    assert "payee not identifiable" in rent.population["description"] and "presumed compliant" in rent.population["description"]
    assert "payee identified" in road.population["description"] and rent.population["filters"]["day"] == "2025-04-11"
    ev = (await db_session.execute(select(FindingEvidence).where(FindingEvidence.finding_id == rent.id))).scalars().all()
    assert len(ev) == 1 and ev[0].evidence_type == "voucher" and ev[0].display["number"] == "3" and ev[0].display["voucher_type"] == "Payment"
    assert rent.parameters["sec40a3.cash_limit_per_day"]["2025-04-11"] == "10000.00"  # the limit used is recorded, on the voucher date

    prior = by["M6.CASH.40A3A_PRIOR_LIABILITY"][0]
    assert prior.amount == D("12000.00") and "'Bharat Wholesale Supplies'" in prior.detail and prior.extra["clause_candidate"] == "21(d)"
    assert amounts(by["M6.CASH.43_1_CAPITAL"]) == [D("12000.00"), D("80000.00")] and {x.extra["clause_candidate"] for x in by["M6.CASH.43_1_CAPITAL"]} == {"18"}
    split = by["M6.CASH.SPLIT_PAYMENTS"][0]
    assert (split.amount, split.severity, split.extra["days"]) == (D("12000.00"), "medium", ["2025-05-05", "2025-05-06"]) and "lead only" in split.detail

    # ---- 269ST: or MORE (1,99,999.99 is not flagged, 2,00,000.00 is)
    assert amounts(by["M6.CASH.269ST_DAY_AGGREGATE"]) == [D("200000.00"), D("240000.00"), D("250000.00")]
    singles = by["M6.CASH.269ST_SINGLE_TRANSACTION"]
    assert amounts(singles) == [D("200000.00"), D("210000.00"), D("250000.00")]
    assert sorted(x.extra["basis"] for x in singles) == ["bill", "single_voucher", "single_voucher"]
    bill = next(x for x in singles if x.extra["basis"] == "bill")
    assert bill.extra["bill"] == "INV-9" and len((await db_session.execute(select(FindingEvidence).where(FindingEvidence.finding_id == bill.id))).scalars().all()) == 3

    # ---- 269SS / 269T
    ss = {x.extra["mode"]: x for x in by["M6.LOAN.269SS_ACCEPTANCE"]}
    assert set(ss) == {"cash", "journal"} and ss["cash"].amount == D("5000.00") and ss["cash"].extra["outstanding_before"] == "15000.00"
    assert ss["journal"].amount == D("50000.00") and ss["journal"].extra["via_journal"] is True and ss["cash"].extra["clause_candidate"] == "31(a)"
    t = by["M6.LOAN.269T_REPAYMENT"]
    assert amounts(t) == [D("5000.00"), D("25000.00")] and {x.extra["clause_candidate"] for x in t} == {"31(c)"}
    assert next(x for x in t if x.amount == D("5000.00")).extra["outstanding_before"] == "25000.00"
    assert by["M6.MODE.BANK_INSTRUMENT_CASH"][0].amount == D("15500.00")

    # ---- duplicates
    assert by["M6.DUP.EXACT"][0].amount == D("7000.00") and by["M6.DUP.EXACT"][0].extra["voucher_count"] == 2 and by["M6.DUP.EXACT"][0].severity == "medium"
    assert amounts(by["M6.DUP.SAME_PARTY_AMOUNT"]) == [D("4500.00"), D("6000.00")] and {x.severity for x in by["M6.DUP.SAME_PARTY_AMOUNT"]} == {"low"}
    assert by["M6.DUP.SUPPLIER_INVOICE_REF"][0].extra["basis"] == "invoice reference"

    # ---- patterns
    assert ledger_names(by["M6.PAT.ROUND_AMOUNTS"]) == ["Asset Vendor Co", "Gupta Traders", "Professional Fees", "Reddy Distributors", "Repairs & Maintenance",
                                                        "Sales - GST", "Sharma Electronics", "Singh Hardware"]
    assert {x.severity for x in by["M6.PAT.ROUND_AMOUNTS"]} == {"info"}
    days = {x.extra["reason"] for x in by["M6.PAT.WEEKEND_HOLIDAY"]}
    assert days == {"weekly off (SUN)", "holiday: Republic Day"} and sorted(x.population["filters"]["day"] for x in by["M6.PAT.WEEKEND_HOLIDAY"]) == ["2025-04-06", "2026-01-26"]
    big = by["M6.PAT.LARGE_TRANSACTIONS"][0]
    assert big.amount == D("650000.00") and big.extra["threshold"] == "500000.00" and big.extra["top_items"][0]["amount"] == "650000.00"
    rev = {x.category: x for x in by["M6.PAT.REVENUE_LEDGER_REVERSALS"]}
    assert rev["reversal_direction"].amount == D("5000.00") and "Sales - GST" in rev["reversal_direction"].detail
    assert (rev["reversal_noted"].severity, rev["reversal_noted"].amount, rev["reversal_noted"].extra["kinds"]) == ("info", D("3000.00"), ["debit note"])  # surfaced, not netted silently
    prior = by["M6.CASH.40A3A_PRIOR_LIABILITY"][0]
    assert prior.extra["prior_year_match"] == "estimated_fifo" and "ESTIMATE" in prior.detail  # no bill links Bharat's payment to last year
    assert rent.extra["vouchers"] == [{"voucher": rent.extra["vouchers"][0]["voucher"], "amount": "10000.01"}]

    # ---- integrity
    assert by["M6.INT.BACKDATED_CREATION"][0].amount == D("555.55") and by["M6.INT.BACKDATED_CREATION"][0].extra["tolerance_days"] == 30
    assert by["M6.INT.ALTERED_LATER"][0].amount == D("1234.56") and by["M6.INT.ALTERED_LATER"][0].extra["threshold"] == 100
    assert by["M6.INT.POST_DATED"][0].amount == D("700.25")
    assert by["M6.INT.NARRATION_MISSING"][0].extra["voucher_type"] == "Payment" and by["M6.INT.NARRATION_MISSING"][0].amount == D("60000.00")
    assert sorted(x.extra["voucher_type"] for x in by["M6.INT.NARRATION_GENERIC"]) == ["Payment", "Receipt"]

    # ---- substance
    assert ledger_names(by["M6.SUB.PERSONAL_EXPENSE"]) == ["Office Expenses"] and by["M6.SUB.PERSONAL_EXPENSE"][0].extra["keywords"] == ["school fee"]
    assert ledger_names(by["M6.SUB.CAPITAL_IN_REVENUE"]) == ["Repairs & Maintenance"] and by["M6.SUB.CAPITAL_IN_REVENUE"][0].extra["keywords"] == ["laptop", "purchase of"]
    conc = by["M6.SUB.CASH_EXPENSE_CONCENTRATION"][0]
    assert conc.extra["head_code"] == "PL.EXP.EMPLOYEE" and conc.extra["share_percent"] == "100.0" and conc.amount == D("63000.00")


async def test_cash_summary_table(db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    run = await run_m6(db_session, session_factory, eng)
    rows = {(r.month, r.head_code): r for r in (await db_session.execute(select(M6CashSummary).where(M6CashSummary.audit_run_id == run.id))).scalars()}
    contra = rows[("2025-04", "CONTRA")]
    assert (contra.bank_to_cash, contra.cash_to_bank, contra.cash_payments, contra.cash_receipts, contra.voucher_count) == (D("50000.00"), D("100000.00"), D("0"), D("0"), 2)
    receipts = rows[("2025-11", "BS.CA.TRADE_RECEIVABLES")]
    assert (receipts.cash_receipts, receipts.voucher_count) == (D("490000.00"), 3)
    assert rows[("2025-04", "PL.EXP.EMPLOYEE")].cash_payments == D("9000.00") and rows[("2025-09", "EQ.DRAWINGS")].cash_payments == D("30000.00")
    assert sum(r.cash_payments for r in rows.values()) == D("379000.02")  # rent 20,000.01 + Kumar 12,000 + Roadways 70,000.01 + advance tax 50,000 + machine 80,000 + vendor 12,000 + Bharat 12,000 + drawings 30,000 + loan 30,000 + salaries 63,000
    assert sum(r.cash_receipts for r in rows.values()) == D("490000.00") + D("250000.00") + D("210000.00") + D("399999.99") + D("5000.00") + D("19999.99") - D("250000.00")


# ------------------------------------------------------------------------------ toggles and inputs
async def test_inputs_change_the_findings_and_severity(db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    first = await run_m6(db_session, session_factory, eng)
    assert "M6.CASH.40A3_DAY_LIMIT" in await findings(db_session, first.id)
    listing = {i["key"]: i for i in (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"]}
    assert (listing["m6.large_txn_threshold"]["source"], listing["m6.large_txn_threshold"]["value"]) == ("derived", "500000.00")
    assert listing["m6.generic_narrations"]["source"] == "derived" and {r["phrase"] for r in listing["m6.generic_narrations"]["value"]["rows"]} >= {"cash", "being amount paid", "-"}
    assert listing["m6.weekly_offs"]["source"] == "default" and listing["m6.duplicate_window_days"]["value"] == 7

    for key, value in (("m6.include_govt_payments", True), ("materiality.performance", "100000.00")):
        await input_service.put_input(db_session, eng.firm_id, eng.id, key, value=value)
    second = await run_m6(db_session, session_factory, eng)
    by = await findings(db_session, second.id)
    a3 = {x.amount: x for x in by["M6.CASH.40A3_DAY_LIMIT"]}
    assert D("50000.00") in a3 and a3[D("50000.00")].extra["rule_6dd_possible"] is True  # Advance Tax: a Government payment, hinted but never excluded
    assert len(a3) == 3
    large = by["M6.PAT.LARGE_TRANSACTIONS"]  # threshold now follows performance materiality (100,000)
    assert len(large) >= 5 and {x.severity for x in large} == {"high"}
    assert by["M6.DUP.EXACT"][0].severity == "medium"  # 7,000 is below 10% of materiality (low) but the rule's floor is medium
    assert {x.severity for x in by["M6.DUP.SAME_PARTY_AMOUNT"]} == {"low"}
    assert next(iter(by["M6.INT.NARRATION_GENERIC"])).severity == "info"

    await input_service.put_input(db_session, eng.firm_id, eng.id, "m6.weekly_offs", value=[{"weekday": "SUN"}, {"weekday": "SAT"}])
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m6.additional_holidays", value=[{"date": "2025-12-15", "description": "State holiday"}])
    third = await run_m6(db_session, session_factory, eng)
    reasons = {x.extra["reason"] for x in (await findings(db_session, third.id))["M6.PAT.WEEKEND_HOLIDAY"]}
    assert "holiday: State holiday" in reasons and "weekly off (SAT)" in reasons


async def test_determinism_and_staleness(db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    first = await run_m6(db_session, session_factory, eng)
    again = await svc.reproduce_run(db_session, eng.firm_id, first.id)
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.reproducible is True and again.checksum == first.checksum

    async def status():
        engagement = await db_session.get(Engagement, eng.id)
        return {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}

    assert (await status())[STAGE].stale is False
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m6.round_amount_min", value="75000.00")
    assert "INPUTS_CHANGED" in (await status())[STAGE].stale_reasons
    draft = await ms.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    await ms.approve(db_session, eng.firm_id, draft.id, None)
    assert "MAPPING_CHANGED" in (await status())[STAGE].stale_reasons


async def test_gate_needs_an_approved_mapping(db_session, file_store, queued):
    from app.services.errors import GateFailedError

    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(m6_cases()), ack_warnings=True)
    with pytest.raises(GateFailedError) as exc:
        await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    assert "STAGE_REQUIREMENT_MAPPING_VERSION" in {e["code"] for e in exc.value.errors}


# ------------------------------------------------------------------------------ date-scoped limits
async def test_limits_are_resolved_on_the_voucher_date(db_session, session_factory, file_store, queued, tmp_path):
    eng = await m6_engagement(db_session, file_store)
    rules = tmp_path / "rules"
    shutil.copytree(settings.rules_path, rules)
    pack = rules / "packs" / "it1961"
    (pack / "pack.yaml").write_text((pack / "pack.yaml").read_text(encoding="utf-8").replace('version: "1.10.0"', 'version: "1.10.1"', 1), encoding="utf-8")
    params = (pack / "params" / "m6.yaml").read_text(encoding="utf-8")
    old = '''    - value: "10000.00"
      effective_from: 2025-04-01
      effective_to: null
      citations: ["ITA1961:S40A3"]
      note: "Rs 10,000; the rule tests 'exceeds'"'''
    assert old in params
    new = '''    - value: "10000.00"
      effective_from: 2025-04-01
      effective_to: 2025-09-30
      citations: ["ITA1961:S40A3"]
    - value: "5000.00"
      effective_from: 2025-10-01
      effective_to: null
      citations: ["ITA1961:S40A3"]'''
    (pack / "params" / "m6.yaml").write_text(params.replace(old, new, 1), encoding="utf-8")
    report = await load_rules(db_session, rules)
    assert "pack:it1961@1.10.1" in report.loaded
    run = await run_m6(db_session, session_factory, eng)
    assert run.params_resolved["packs"][0]["version"] == "1.10.1"
    a3 = {(x.amount): x for x in (await findings(db_session, run.id))["M6.CASH.40A3_DAY_LIMIT"]}
    # salaries of 9,000 are within the old 10,000 limit (April-September) but above the new 5,000 limit on 25 October
    assert D("9000.00") in a3 and a3[D("9000.00")].extra["limit"] == "5000.00" and a3[D("9000.00")].population["filters"]["day"] == "2025-10-25"
    assert D("10000.01") in a3 and a3[D("10000.01")].extra["limit"] == "10000.00"
    assert len([x for x in a3.values() if x.amount == D("9000.00")]) == 1


async def test_vouchers_without_creation_ids_are_left_out_of_the_id_rules(db_session, session_factory, file_store, queued):
    ds = m6_cases()
    for v in ds["vouchers"]:
        v.pop("MASTERID", None)
    eng = await m6_engagement(db_session, file_store, content=f.render_xml(ds))
    by = await findings(db_session, (await run_m6(db_session, session_factory, eng)).id)
    assert "M6.INT.BACKDATED_CREATION" not in by and "M6.INT.ALTERED_LATER" not in by
    assert "M6.CASH.40A3_DAY_LIMIT" in by  # everything else still runs
