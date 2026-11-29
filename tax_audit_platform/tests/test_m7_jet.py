"""Stage m7.jet on the golden dataset (tests/m7_dataset.py): reconciliation, attributes, scores, every rule, inputs, determinism."""
import dataclasses
import types
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import staleness
from app.audit.orchestrator import execute_run
from app.m4 import queries
from app.models.audit_framework import Finding, FindingEvidence
from app.models.m7 import M7EntryScore, M7Profile
from app.models.tenancy import Engagement
from app.services import audit_run_service as svc
from app.services import input_service
from tests import factories as f
from tests.m7_dataset import m7_cases
from tests.test_m6_scrutiny import m6_engagement

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m7.jet"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def jet_engagement(db, store, content=None, benford_min=60):
    eng = await m6_engagement(db, store, content=content or f.render_xml(m7_cases()))
    if benford_min is not None:
        await input_service.put_input(db, eng.firm_id, eng.id, "m7.benford_min_population", value=benford_min)
    return eng


async def run_jet(db, session_factory, eng):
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


async def scores(db, run_id) -> dict[tuple[str, str], M7EntryScore]:
    rows = (await db.execute(select(M7EntryScore).where(M7EntryScore.audit_run_id == run_id))).scalars()
    return {(r.voucher_type, str(r.amount)): r for r in rows}


async def test_golden_run_profile_scores_and_every_rule(db_session, session_factory, file_store, queued):
    eng = await jet_engagement(db_session, file_store)
    run = await run_jet(db_session, session_factory, eng)
    assert "m6.scrutiny" in run.stages_planned and run.stages_planned.index("m6.scrutiny") < run.stages_planned.index(STAGE)  # M6 is planned first

    prof = (await db_session.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one()
    assert prof.reconciled is True and prof.reconciliation["voucher_count"] == 131 == prof.reconciliation["counted_vouchers"]
    assert prof.reconciliation["population_debit"] == prof.reconciliation["tb_debit"] and prof.reconciliation["difference_credit"] == "0.00"
    assert prof.population["by_voucher_type"]["Journal"]["vouchers"] == 109 and prof.population["by_user"]["intern"]["vouchers"] == 2
    assert prof.attribute_counts["MANUAL"] == 109 and prof.attribute_counts["POST_CLOSING"] == 1 and prof.attribute_counts["REVERSED"] == 1
    assert any("creation-sequence proxy" in n for n in prof.notes) and not any("not computable" in n for n in prof.notes)
    assert prof.benford["PL.EXP.OTHER"]["conforms"] is False and prof.benford["BS.CA.CASH_BANK"] == {"skipped": True, "lines": 22, "minimum": 60}
    assert len(prof.benford["PL.EXP.OTHER"]["digits"]) == 9 and "voucher_keys" not in prof.benford["PL.EXP.OTHER"]

    sc = await scores(db_session, run.id)
    assert sc[("Journal", "80000.00")].attributes == ["MANUAL", "ROUND", "UNUSUAL_COMBINATION", "RARE_PAIR", "SELDOM_USED", "REVENUE_OR_CASH_VIA_JOURNAL"]
    assert sc[("Journal", "750000.00")].attributes == ["MANUAL", "PERIOD_END", "HIGH_VALUE", "ROUND", "REVERSED"] and sc[("Journal", "750000.00")].score == 5
    assert sc[("Payment", "2222.22")].attributes == ["PERIOD_END", "POST_CLOSING"]
    assert "ALTERED" in sc[("Payment", "1111.11")].attributes and "HOLIDAY" in sc[("Payment", "2345.67")].attributes
    assert "ENDING_DIGITS" in sc[("Payment", "48999.00")].attributes and "ENDING_DIGITS" in sc[("Payment", "77777.00")].attributes
    assert "NO_NARRATION" in sc[("Payment", "3456.78")].attributes and "RELATED_PARTY" in sc[("Payment", "4500.00")].attributes
    assert sc[("Payment", "5100.10")].entered_by == "intern" and "RARE_USER" in sc[("Payment", "5100.10")].attributes
    assert ("Payment", "60000.00") in sc and "RARE_USER" not in sc[("Payment", "60000.00")].attributes

    by = await findings(db_session, run.id)
    assert {k: len(v) for k, v in by.items()} == {
        "M7.JET.HIGH_RISK_ENTRY": 8, "M7.JET.POST_CLOSING_ENTRIES": 1, "M7.JET.PERIOD_END_MANUAL_HIGH_VALUE": 1, "M7.JET.UNUSUAL_COMBINATIONS": 4,
        "M7.JET.YEAR_END_REVERSALS": 1, "M7.JET.SELDOM_USED_ACCOUNTS": 2, "M7.JET.RARE_USER_ENTRIES": 1, "M7.JET.BENFORD_FIRST_DIGIT": 2,
        "M7.JET.ENDING_DIGITS_CLUSTER": 2}
    allf = [x for v in by.values() for x in v]
    assert all("requires auditor review" in x.detail.lower() and "fraud" not in x.detail.lower() and x.module == "M7" for x in allf)
    assert all("population reconciled to the trial balance" in x.population["description"] for x in allf if x.population)

    high = {x.amount: x for x in by["M7.JET.HIGH_RISK_ENTRY"]}
    assert high[D("80000.00")].severity == "high" and high[D("80000.00")].extra["score"] == 6 and high[D("30000.00")].severity == "medium"
    assert high[D("750000.00")].extra["attributes"] == ["MANUAL", "PERIOD_END", "HIGH_VALUE", "ROUND", "REVERSED"] and high[D("4500.00")].severity == "medium"
    assert "Risk characteristics (SA 240)" in high[D("80000.00")].detail and "Examine support and authorisation" in high[D("80000.00")].detail
    close = by["M7.JET.POST_CLOSING_ENTRIES"][0]
    assert (close.severity, close.amount, close.extra["method"]) == ("high", D("2222.22"), "master_id_proxy")
    assert by["M7.JET.PERIOD_END_MANUAL_HIGH_VALUE"][0].amount == D("750000.00") and by["M7.JET.PERIOD_END_MANUAL_HIGH_VALUE"][0].severity == "high"
    combos = {x.extra["combination"]: x for x in by["M7.JET.UNUSUAL_COMBINATIONS"]}
    assert set(combos) == {"CAPITAL_TO_REVENUE", "ASSET_FROM_EXPENSE", "EXPENSE_TO_RECEIVABLES", "CASH_TO_OTHER_INCOME"} and combos["CASH_TO_OTHER_INCOME"].amount == D("600000.00")
    assert combos["CASH_TO_OTHER_INCOME"].severity == "medium"
    rev = by["M7.JET.YEAR_END_REVERSALS"][0]
    assert rev.extra["reversal_date"] == "2026-04-02" and (await db_session.execute(select(FindingEvidence).where(FindingEvidence.finding_id == rev.id))).scalars().all().__len__() == 2
    assert sorted(x.extra["ledger"] for x in by["M7.JET.SELDOM_USED_ACCOUNTS"]) == ["Cash", "Other Income"]
    rare = by["M7.JET.RARE_USER_ENTRIES"][0]
    assert rare.extra["user"] == "intern" and rare.extra["share_percent"] == "1.5267" and rare.amount == D("10300.30")
    heads = sorted(x.extra["head_code"] for x in by["M7.JET.BENFORD_FIRST_DIGIT"])
    assert heads == ["BS.CL.PROVISIONS", "PL.EXP.OTHER"] and {x.severity for x in by["M7.JET.BENFORD_FIRST_DIGIT"]} == {"info"}
    assert next(x for x in by["M7.JET.BENFORD_FIRST_DIGIT"] if x.extra["head_code"] == "PL.EXP.OTHER").extra["digit"] == 9
    assert ("user", "partner") in {(x.extra["kind"], x.extra["key"]) for x in by["M7.JET.ENDING_DIGITS_CLUSTER"]}


async def test_unreconciled_population_is_a_finding_and_flags_everything(db_session, session_factory, file_store, queued, monkeypatch):
    from app.m7 import stage as stage_mod

    eng = await jet_engagement(db_session, file_store)
    real = queries.ledger_tb

    async def skewed(*a, **kw):
        rows = await real(*a, **kw)
        rows[0] = dataclasses.replace(rows[0], period_debit=rows[0].period_debit + D("100.00"))  # the trial balance disagrees with the vouchers
        return rows

    monkeypatch.setattr(stage_mod, "queries", types.SimpleNamespace(ledger_tb=skewed, population_sql=queries.population_sql))
    run = await run_jet(db_session, session_factory, eng)
    by = await findings(db_session, run.id)
    (miss,) = by["M7.JET.POPULATION_COMPLETENESS"]
    assert miss.severity == "high" and miss.amount == D("100.00") and miss.extra["difference_debit"] == "-100.00" and "flagged" in miss.detail
    assert "M7.JET.HIGH_RISK_ENTRY" in by  # every other rule still ran
    assert all("NOT reconciled" in x.population["description"] and x.population["filters"]["population_reconciled"] is False
               for k, v in by.items() if k != "M7.JET.POPULATION_COMPLETENESS" for x in v if x.population)
    prof = (await db_session.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one()
    assert prof.reconciled is False and prof.notes[0].startswith("Population NOT reconciled")


async def test_inputs_change_the_results_and_defaults_are_derived(db_session, session_factory, file_store, queued):
    eng = await jet_engagement(db_session, file_store)
    listing = {i["key"]: i for i in (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"]}
    assert (listing["m7.high_value_threshold"]["source"], listing["m7.high_value_threshold"]["value"]) == ("derived", "500000.00")
    assert listing["m7.books_close_date"]["value"] == "2026-03-31" and listing["m7.score_threshold"]["value"] == 3
    assert listing["m7.rare_user_max_share_pct"]["value"] == "5.0000" and listing["m7.authorised_journal_users"]["value"]["rows"] == []

    await input_service.put_input(db_session, eng.firm_id, eng.id, "m7.score_threshold", value=6)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m7.authorised_journal_users", value=[{"user_name": "accounts"}])
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.performance", value="70000.00")
    run = await run_jet(db_session, session_factory, eng)
    by = await findings(db_session, run.id)
    # threshold 6: the 80,000 journal (now also high-value and posted by an unauthorised user) and the 60,000 journal (unauthorised user) remain
    assert [x.amount for x in by["M7.JET.HIGH_RISK_ENTRY"]] == [D("60000.00"), D("80000.00")]
    assert {x.amount: x.extra["score"] for x in by["M7.JET.HIGH_RISK_ENTRY"]} == {D("60000.00"): 6, D("80000.00"): 8}
    rare = {x.extra["user"]: x for x in by["M7.JET.RARE_USER_ENTRIES"]}
    assert rare["partner"].extra["unauthorised_journals"] == 3 and rare["intern"].extra["share_percent"] == "1.5267"  # partner journals are outside the authorised list
    assert len(by["M7.JET.SELDOM_USED_ACCOUNTS"]) >= 3  # the high-value threshold followed performance materiality (70,000)


async def test_attribute_gaps_are_reported_not_hidden(db_session, session_factory, file_store, queued):
    ds = m7_cases()
    ds["vouchers"] = [v for v in ds["vouchers"] if not v["DATE"].startswith("202604")]  # nothing dated after the year end
    for v in ds["vouchers"]:
        v.pop("ENTEREDBY", None)
    eng = await jet_engagement(db_session, file_store, content=f.render_xml(ds))
    run = await run_jet(db_session, session_factory, eng)
    prof = (await db_session.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one()
    assert any("POST_CLOSING not computable" in n for n in prof.notes) and any("RARE_USER not computable" in n for n in prof.notes)
    by = await findings(db_session, run.id)
    assert "M7.JET.POST_CLOSING_ENTRIES" not in by and "M7.JET.RARE_USER_ENTRIES" not in by and "M7.JET.YEAR_END_REVERSALS" not in by  # the reversal sat after the year end


async def test_post_closing_from_voucher_timestamps(db_session, session_factory, file_store, queued):
    ds = m7_cases()
    ds["vouchers"][10]["CREATEDDATETIME"] = "20260405 11:00:00"
    ds["vouchers"][11]["CREATEDDATETIME"] = "20250601 11:00:00"
    eng = await jet_engagement(db_session, file_store, content=f.render_xml(ds))
    run = await run_jet(db_session, session_factory, eng)
    by = await findings(db_session, run.id)
    (only,) = by["M7.JET.POST_CLOSING_ENTRIES"]
    assert only.extra["method"] == "timestamp"
    prof = (await db_session.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one()
    assert any("computed from voucher date-times" in n for n in prof.notes)


async def test_determinism_and_staleness(db_session, session_factory, file_store, queued):
    eng = await jet_engagement(db_session, file_store)
    first = await run_jet(db_session, session_factory, eng)
    again = await svc.reproduce_run(db_session, eng.firm_id, first.id)
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.reproducible is True and again.checksum == first.checksum

    async def status():
        engagement = await db_session.get(Engagement, eng.id)
        return {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}

    assert (await status())[STAGE].stale is False
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m6.round_amount_min", value="40000.00")  # an M6 input M7 also reads
    assert "INPUTS_CHANGED" in (await status())[STAGE].stale_reasons
