"""Data-quality checks with injected defects, plus gate logic."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.ingestion.context import IssueCollector, MAX_ISSUES_PER_CODE
from app.quality.codes import DEFAULT_SEVERITY, DQCode, Severity
from app.quality.engine import REGISTERED_CHECKS, determine_gate
from tests import factories as f


# ---- pure tests (no DB) --------------------------------------------------------------------
def issue(sev):
    return SimpleNamespace(severity=sev)


def test_gate_logic():
    assert determine_gate([]) == "pass"
    assert determine_gate([issue("info")]) == "pass"
    assert determine_gate([issue("info"), issue("warning")]) == "pass_with_warnings"
    assert determine_gate([issue("warning"), issue("blocking"), issue("info")]) == "fail"


def test_all_seventeen_checks_registered_exactly_once():
    from app.quality import checks  # noqa: F401

    codes = sorted(c.code for c in REGISTERED_CHECKS)
    assert codes == [f"DQ{n:03d}" for n in range(1, 18)]
    for cls in REGISTERED_CHECKS:
        assert cls.severity == DEFAULT_SEVERITY[DQCode(cls.code)].value and cls.description


def test_collector_caps_and_summarises():
    c = IssueCollector(job_id=__import__("uuid").uuid4())
    for i in range(MAX_ISSUES_PER_CODE + 25):
        c.add(DQCode.DQ004, f"unresolved {i}")
    assert c.count(DQCode.DQ004) == MAX_ISSUES_PER_CODE + 25
    popped = c.pop(DQCode.DQ004)
    assert len(popped) == MAX_ISSUES_PER_CODE + 1
    assert popped[-1].context == {"suppressed": 25} and popped[-1].severity == "blocking"
    assert c.pop(DQCode.DQ004) == []


def test_collector_severity_override():
    c = IssueCollector(job_id=__import__("uuid").uuid4())
    c.add(DQCode.DQ013, "x", severity=Severity.BLOCKING)
    c.add(DQCode.DQ013, "y")
    assert [i.severity for i in c.pop(DQCode.DQ013)] == ["blocking", "warning"]


# ---- DB tests ---------------------------------------------------------------------------------
def mutate(fn):
    ds = deepcopy(f.minimal_valid())
    fn(ds)
    return f.render_xml(ds)


async def run(db, store, content):
    eng = await f.make_engagement(db)
    job = await f.ingest(db, store, eng, content)
    return job, await f.issues_of(db, job.id)


def by_code(issues, code):
    return [i for i in issues if i.code == code]


@pytest.mark.db
async def test_dq003_message_and_context(db_session, file_store):
    job, issues = await run(db_session, file_store, f.render_xml(f.unbalanced_voucher()))
    (dq3,) = by_code(issues, "DQ003")
    assert dq3.severity == "blocking" and dq3.context["difference"] == "60.00"
    assert dq3.source_record_id is not None


@pytest.mark.db
async def test_dq005_group_cycle_and_unknown_group(db_session, file_store):
    def m(ds):
        ds["groups"] += [{"NAME": "Loop A", "PARENT": "Loop B", "GUID": "g-a"},
                         {"NAME": "Loop B", "PARENT": "Loop A", "GUID": "g-b"},
                         {"NAME": "Dangling", "PARENT": "Nowhere", "GUID": "g-c"}]
        ds["ledgers"].append({"NAME": "Under Loop", "PARENT": "Loop A", "GUID": "l-x", "OPENINGBALANCE": "0"})
        ds["ledgers"].append({"NAME": "Under Void", "PARENT": "Not A Group", "GUID": "l-y", "OPENINGBALANCE": "0"})

    job, issues = await run(db_session, file_store, mutate(m))
    msgs = " | ".join(i.message for i in by_code(issues, "DQ005"))
    assert "cycle" in msgs and "unknown parent group 'Nowhere'" in msgs
    assert "Ledger 'Under Loop' references unknown group" in msgs
    assert "Ledger 'Under Void' references unknown group 'Not A Group'" in msgs
    assert job.gate_result == "fail"


@pytest.mark.db
async def test_dq008_duplicate_voucher_number(db_session, file_store):
    def m(ds):
        ds["vouchers"][1]["VOUCHERNUMBER"] = "1"  # two Sales #1

    _, issues = await run(db_session, file_store, mutate(m))
    (dq8,) = by_code(issues, "DQ008")
    assert dq8.severity == "warning" and dq8.context == {"voucher_type": "Sales", "voucher_number": "1", "count": 2}


@pytest.mark.db
async def test_dq010_closing_balance_cross_check(db_session, file_store):
    def good(ds):
        ds["ledgers"][0]["CLOSINGBALANCE"] = "-16260.00"

    def bad(ds):
        ds["ledgers"][0]["CLOSINGBALANCE"] = "-16000.00"

    job, issues = await run(db_session, file_store, mutate(good))
    assert not by_code(issues, "DQ010") and job.gate_result == "pass"
    job, issues = await run(db_session, file_store, mutate(bad))
    (dq10,) = by_code(issues, "DQ010")
    assert dq10.severity == "blocking" and "differs" in dq10.message and job.gate_result == "fail"


@pytest.mark.db
async def test_dq011_trial_balance_off(db_session, file_store):
    def m(ds):
        ds["ledgers"][3]["OPENINGBALANCE"] = "59000.00"  # capital no longer matches opening assets

    _, issues = await run(db_session, file_store, mutate(m))
    (dq11,) = by_code(issues, "DQ011")
    assert dq11.severity == "blocking" and dq11.context["net"] == "1000.00"


@pytest.mark.db
async def test_dq012_unusual_signs(db_session, file_store):
    def m(ds):
        ds["ledgers"].append({"NAME": "Overdrawn Cash", "PARENT": "Cash-in-Hand", "GUID": "l-c",
                              "OPENINGBALANCE": "700.00"})  # credit balance on a cash ledger
        ds["ledgers"].append({"NAME": "Refund Income", "PARENT": "Indirect Incomes", "GUID": "l-i",
                              "OPENINGBALANCE": "-300.00"})  # debit balance on income
        ds["ledgers"][3]["OPENINGBALANCE"] = "59600.00"  # keeps the TB balanced: Dr 60300 = Cr 60300

    _, issues = await run(db_session, file_store, mutate(m))
    msgs = {i.context["amount"]: i.message for i in by_code(issues, "DQ012")}
    assert set(msgs) == {"700.00", "300.00"}
    assert "Overdrawn Cash" in msgs["700.00"] and "cash/bank" in msgs["700.00"]
    assert "Refund Income" in msgs["300.00"]
    assert all(i.severity == "warning" for i in by_code(issues, "DQ012"))
    assert not by_code(issues, "DQ011")


@pytest.mark.db
async def test_dq013_unparseable_date_and_amount(db_session, file_store):
    def m(ds):
        ds["vouchers"][0]["DATE"] = "10-04-2024"
        ds["vouchers"][1]["ALLLEDGERENTRIES.LIST"][1]["AMOUNT"] = "twelve"
        ds["ledgers"][1]["OPENINGBALANCE"] = "N/A"

    job, issues = await run(db_session, file_store, mutate(m))
    dq13 = by_code(issues, "DQ013")
    assert {i.context["field"] for i in dq13} == {"DATE", "AMOUNT", "OPENINGBALANCE"}
    assert all(i.severity == "blocking" for i in dq13)
    assert {i.context["raw"] for i in dq13} == {"10-04-2024", "twelve", "N/A"}  # raw text retained
    assert job.gate_result == "fail"


@pytest.mark.db
async def test_dq013_bad_optional_date_is_only_a_warning(db_session, file_store):
    def m(ds):
        ds["vouchers"][0]["EFFECTIVEDATE"] = "soon"

    job, issues = await run(db_session, file_store, mutate(m))
    (dq13,) = by_code(issues, "DQ013")
    assert dq13.severity == "warning" and job.gate_result == "pass_with_warnings"


@pytest.mark.db
async def test_dq014_party_without_identifiers(db_session, file_store):
    def m(ds):
        for k in ("INCOMETAXNUMBER", "PARTYGSTIN"):
            ds["ledgers"][0].pop(k)

    job, issues = await run(db_session, file_store, mutate(m))
    (dq14,) = by_code(issues, "DQ014")
    assert dq14.severity == "info" and "ABC Traders" in dq14.message and job.gate_result == "pass"


@pytest.mark.db
async def test_unknown_voucher_type_is_blocking_dq004(db_session, file_store):
    def m(ds):
        ds["vouchers"][0]["VOUCHERTYPENAME"] = "Mystery Voucher"

    job, issues = await run(db_session, file_store, mutate(m))
    (dq4,) = by_code(issues, "DQ004")
    assert dq4.context["field"] == "VOUCHERTYPENAME" and job.gate_result == "fail"


@pytest.mark.db
async def test_custom_voucher_type_resolves(db_session, file_store):
    def m(ds):
        ds["voucher_types"] = [{"NAME": "Tax Invoice", "PARENT": "Sales", "GUID": "vt-1"}]
        ds["vouchers"][0]["VOUCHERTYPENAME"] = "Tax Invoice"

    job, issues = await run(db_session, file_store, mutate(m))
    assert not by_code(issues, "DQ004")
    assert job.control_totals["voucher_by_type"]["Tax Invoice"] == 1
