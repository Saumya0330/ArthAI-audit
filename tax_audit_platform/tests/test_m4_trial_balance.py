"""Stage m4.trial_balance against the hand-computed golden dataset (tests/m4_dataset.py)."""
from collections import Counter
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.audit.orchestrator import execute_run
from app.models.aggregates import LedgerPeriodBalance
from app.models.audit_framework import AuditRun, AuditRunStage, Finding, FindingEvidence
from app.models.m4 import M4CashDayBalance, M4TbLine, M4TbSummary
from app.services import audit_run_service as svc
from tests import factories as f
from tests.m4_dataset import EXPECTED_CLOSING_NET

pytestmark = pytest.mark.db
TB = "m4.trial_balance"
D = Decimal


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def m4_engagement(db, store, **kw):
    return await f.make_audit_ready(db, store, content=f.render_xml(f.m4_cases()), ack_warnings=True, **kw)


async def run_stages(db, session_factory, eng, stages, **kw):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=list(stages), **kw))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    return run


async def findings_by_rule(db, run_id, stage=None):
    q = select(Finding).where(Finding.audit_run_id == run_id)
    if stage:
        q = q.where(Finding.stage_key == stage)
    out: dict[str, list[Finding]] = {}
    for fnd in (await db.execute(q.order_by(Finding.rule_id, Finding.fingerprint))).scalars():
        out.setdefault(fnd.rule_id, []).append(fnd)
    return out


async def test_tb_lines_summary_and_cash_days(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [TB])
    assert run.status == "completed", run.error_summary

    lines = {l.ledger_name: l for l in (await db_session.execute(select(M4TbLine).where(M4TbLine.audit_run_id == run.id))).scalars()}
    assert len(lines) == 15
    for name, net in EXPECTED_CLOSING_NET.items():
        assert lines[name].closing_debit - lines[name].closing_credit == D(net), name
        assert lines[name].closing_debit == 0 or lines[name].closing_credit == 0
    cash = lines["Cash"]
    assert (cash.opening_debit, cash.period_debit, cash.period_credit, cash.closing_debit) == (D("5000"), D("6000"), D("6000"), D("5000"))
    assert cash.group_path == "Primary > Current Assets > Cash-in-Hand" and cash.nature == "asset" and cash.voucher_count == 3
    assert str(cash.last_voucher_date) == "2025-09-10"
    assert lines["Debtor B"].group_path == "Primary > Current Assets > Sundry Debtors > Retail Debtors"
    assert lines["Old Debtor"].voucher_count == 0 and lines["Old Debtor"].last_voucher_date is None
    # optional voucher J2 is excluded from the audit figures but reconciles with M1's aggregate
    rent = lines["Rent"]
    assert rent.closing_debit == D("6000") and rent.optional_effect_net == D("900") and rent.lpb_closing_net == D("6900")
    assert lines["HDFC Bank"].optional_effect_net == D("-900")
    assert lines["Debtor B"].closing_credit == D("800")  # cancelled S3 excluded (would have been 700)

    s = (await db_session.execute(select(M4TbSummary).where(M4TbSummary.audit_run_id == run.id))).scalar_one()
    assert (s.opening_debit_total, s.opening_credit_total, s.opening_difference_net) == (D("141500.00"), D("141500.00"), D("0"))
    assert (s.period_debit_total, s.period_credit_total) == (D("60240.00"), D("60240.00"))
    assert (s.closing_debit_total, s.closing_credit_total, s.closing_net) == (D("177200.00"), D("177200.00"), D("0"))
    assert (s.ledger_count, s.zero_activity_ledger_count, s.optional_voucher_count, s.optional_effect_total) == (15, 4, 1, D("900.00"))

    days = (await db_session.execute(select(M4CashDayBalance).where(M4CashDayBalance.audit_run_id == run.id).order_by(M4CashDayBalance.day))).scalars().all()
    assert [(str(d.day), d.opening_net, d.debit, d.credit, d.closing_net) for d in days] == [
        ("2025-04-05", D("5000"), D("0"), D("2000"), D("3000")),
        ("2025-09-01", D("3000"), D("0"), D("4000"), D("-1000")),
        ("2025-09-10", D("-1000"), D("6000"), D("0"), D("5000"))]


async def test_tb_findings_match_the_hand_derived_list(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [TB])
    by = await findings_by_rule(db_session, run.id)
    assert Counter({k: len(v) for k, v in by.items()}) == Counter({
        "M4.TB.OPTIONAL_VOUCHERS_EFFECT": 1, "M4.TB.SUSPENSE_BALANCE": 1, "M4.TB.PL_LEDGER_OPENING": 1,
        "M4.TB.CONTRA_BALANCE_PARTY": 2, "M4.TB.BANK_CREDIT_BALANCE": 1, "M4.TB.CASH_NEGATIVE_DAY": 1,
        "M4.TB.BILL_ALLOCATION_SUM": 1, "M4.TB.INVENTORY_LINE_ARITHMETIC": 1, "M4.TB.ZERO_ACTIVITY_WITH_BALANCE": 2})

    opt = by["M4.TB.OPTIONAL_VOUCHERS_EFFECT"][0]
    assert opt.amount == D("900.00") and opt.severity == "info" and "1 optional voucher(s)" in opt.detail and "2 ledger(s)" in opt.detail
    susp = by["M4.TB.SUSPENSE_BALANCE"][0]
    assert susp.amount == D("7000.00") and susp.severity == "medium" and "Suspense Ledger" in susp.detail and "7000.00 Dr" in susp.detail
    assert by["M4.TB.PL_LEDGER_OPENING"][0].amount == D("1000.00") and "Interest Received" in by["M4.TB.PL_LEDGER_OPENING"][0].detail
    contra = {x.fingerprint: x for x in by["M4.TB.CONTRA_BALANCE_PARTY"]}
    assert sorted(x.amount for x in contra.values()) == [D("800.00"), D("3000.00")]
    assert by["M4.TB.BANK_CREDIT_BALANCE"][0].amount == D("20000.00") and "ICICI OD" in by["M4.TB.BANK_CREDIT_BALANCE"][0].detail

    cash = by["M4.TB.CASH_NEGATIVE_DAY"][0]
    assert cash.amount == D("1000.00") and cash.severity == "high" and cash.extra == {"negative_days": ["2025-09-01"]}
    ev = (await db_session.execute(select(FindingEvidence).where(FindingEvidence.finding_id == cash.id))).scalars().all()
    assert [(e.evidence_type, e.display["number"], e.display["voucher_type"], e.display["credit"]) for e in ev] == [("voucher", "4", "Payment", "4000.00")]

    bill = by["M4.TB.BILL_ALLOCATION_SUM"][0]
    assert bill.amount == D("100.00") and "line amount 1000.00 but bill allocations add up to 900.00" in bill.detail and bill.severity == "low"
    inv = by["M4.TB.INVENTORY_LINE_ARITHMETIC"][0]
    assert inv.amount == D("10.00") and "10.000000 x 20.000000 = 200.00" not in inv.detail  # qty/rate shown at stored precision
    assert "item 'Item B'" in inv.detail and "stated amount is 190.00" in inv.detail

    zero = {x.title: x for x in by["M4.TB.ZERO_ACTIVITY_WITH_BALANCE"]}
    assert zero["Balances without movement (asset)"].amount == D("52500.00")  # 30,000 stock + 20,000 OD + 2,500 old debtor
    assert zero["Balances without movement (income)"].amount == D("1000.00")
    assert all("requires auditor review" in x.detail.lower() for rules in by.values() for x in rules)
    assert all(x.rule_review_status == "draft" and x.module == "M4" and x.stage_key == TB for rules in by.values() for x in rules)


async def test_materiality_sets_severity(db_session, session_factory, file_store, queued):
    from app.services import input_service

    eng = await m4_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.performance", value="50000.00")
    run = await run_stages(db_session, session_factory, eng, [TB])
    susp = (await findings_by_rule(db_session, run.id))["M4.TB.SUSPENSE_BALANCE"][0]
    assert susp.severity == "medium"  # 7,000 >= 10% of 50,000 -> medium
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.performance", value="5000.00")
    run2 = await run_stages(db_session, session_factory, eng, [TB])
    assert (await findings_by_rule(db_session, run2.id))["M4.TB.SUSPENSE_BALANCE"][0].severity == "high"  # >= materiality
    await input_service.put_input(db_session, eng.firm_id, eng.id, "materiality.performance", value="1000000.00")
    run3 = await run_stages(db_session, session_factory, eng, [TB])
    assert (await findings_by_rule(db_session, run3.id))["M4.TB.SUSPENSE_BALANCE"][0].severity == "medium"  # floor is medium


async def test_reperformance_mismatch_when_the_stored_aggregate_is_tampered(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    from app.models.canonical import Ledger

    ledger_id = (await db_session.execute(select(Ledger.id).where(Ledger.name == "Rent"))).scalar_one()
    await db_session.execute(update(LedgerPeriodBalance).where(
        LedgerPeriodBalance.ledger_id == ledger_id, LedgerPeriodBalance.period_key == "FY").values(closing_debit=D("7500.00")))
    await db_session.commit()
    run = await run_stages(db_session, session_factory, eng, [TB])
    (mismatch,) = (await findings_by_rule(db_session, run.id))["M4.TB.REPERFORMANCE_MISMATCH"]
    assert mismatch.severity == "high" and mismatch.amount == D("600.00") and "Rent" in mismatch.detail  # 7,500 - 900 optional = 6,600 vs 6,000


async def test_stage_is_deterministic_and_reproducible(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    original = await run_stages(db_session, session_factory, eng, [TB])
    again = await svc.reproduce_run(db_session, eng.firm_id, original.id)
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.checksum == original.checksum and again.reproducible is True
    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == original.id))).scalar_one()
    assert stage.finding_count == 11 and len(stage.checksum) == 64 and stage.rules_executed[0]["rule_id"] == "M4.TB.BANK_CREDIT_BALANCE"
    assert (await db_session.get(AuditRun, original.id)).status == "completed"


# ----------------------------------------------------------------------- defensive rules, fed with crafted output rows
async def test_defensive_rules_on_crafted_tables(db_session, session_factory, file_store, queued):
    """Opening/closing differences cannot arise from a gate-passing ingestion (M1 DQ011 blocks them), so the
    rules are exercised by writing the stage's output tables by hand and calling the rules directly."""
    import logging
    import uuid

    from app.audit.context import EvidenceBuilder, FrozenInputs, PopulationHelper, RuleContext
    from app.audit.resolver import ParamResolver
    from app.m4 import rules_tb

    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [TB])
    await db_session.execute(update(M4TbSummary).where(M4TbSummary.audit_run_id == run.id).values(
        opening_debit_total=D("1000.00"), opening_credit_total=D("900.00"), opening_difference_net=D("100.00"),
        closing_debit_total=D("5000.00"), closing_credit_total=D("4000.00"), closing_net=D("1000.00")))
    await db_session.commit()

    async def nothing():
        return None

    ctx = RuleContext(engagement=None, snapshot_id=uuid.uuid4(), mapping_version_id=None, params=ParamResolver({"params": {}}, eng.fy_end),
                      inputs=FrozenInputs({}), db=db_session, population=PopulationHelper(uuid.uuid4()), evidence=EvidenceBuilder(),
                      log=logging.getLogger("t"), check_cancelled=nothing, audit_run_id=run.id)
    (od,) = await rules_tb.opening_difference(ctx)
    assert od.amount == D("100.00") and "1000.00" in od.detail and "900.00" in od.detail
    (cz,) = await rules_tb.closing_not_zero(ctx)
    assert cz.amount == D("1000.00") and cz.natural_keys == ["m4:closing_not_zero"]


async def test_unknown_nature_rule_on_crafted_line(db_session, session_factory, file_store, queued):
    import logging
    import uuid

    from app.audit.context import EvidenceBuilder, FrozenInputs, PopulationHelper, RuleContext
    from app.audit.resolver import ParamResolver
    from app.m4 import rules_tb

    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [TB])
    await db_session.execute(update(M4TbLine).where(M4TbLine.audit_run_id == run.id, M4TbLine.ledger_name == "Rent").values(nature=None))
    await db_session.commit()

    async def nothing():
        return None

    ctx = RuleContext(engagement=None, snapshot_id=uuid.uuid4(), mapping_version_id=None, params=ParamResolver({"params": {}}, eng.fy_end),
                      inputs=FrozenInputs({}), db=db_session, population=PopulationHelper(uuid.uuid4()), evidence=EvidenceBuilder(),
                      log=logging.getLogger("t"), check_cancelled=nothing, audit_run_id=run.id)
    (u,) = await rules_tb.unknown_nature(ctx)
    assert u.amount == D("6000.00") and "Rent" in u.detail and u.severity is None  # default severity applied by the framework
