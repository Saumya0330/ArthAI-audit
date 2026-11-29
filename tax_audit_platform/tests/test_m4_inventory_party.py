"""Stages m4.inventory and m4.party_balances on the golden dataset."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.m4 import M4OpenBill, M4PartyBalance, M4StockSummary, M4StockTotals
from app.services import audit_run_service as svc
from app.services import input_service
from tests import factories as f
from tests.test_m4_trial_balance import findings_by_rule, m4_engagement, run_stages

pytestmark = pytest.mark.db
D = Decimal
INV, PARTY = "m4.inventory", "m4.party_balances"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def test_inventory_roll_forward_and_rules(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [INV])
    assert run.status == "completed", run.error_summary
    items = {r.item_name: r for r in (await db_session.execute(select(M4StockSummary).where(M4StockSummary.audit_run_id == run.id))).scalars()}
    a, b, c, d = (items[n] for n in sorted(items))
    assert (a.opening_qty, a.inward_qty, a.outward_qty, a.computed_closing_qty) == (D("10"), D("5"), D("20"), D("-5"))
    assert (a.export_closing_qty, a.export_closing_value) == (D("-4"), D("0.00")) and a.inward_value == D("500.00") and a.outward_value == D("3000.00")
    assert (b.computed_closing_qty, b.export_closing_qty, b.export_closing_value) == (D("15"), D("15"), D("500.00"))
    assert (c.computed_closing_qty, c.opening_value) == (D("3"), D("0"))
    assert (d.computed_closing_qty, d.export_closing_qty) == (D("4"), None)
    t = (await db_session.execute(select(M4StockTotals).where(M4StockTotals.audit_run_id == run.id))).scalar_one()
    assert (t.opening_per_items, t.opening_per_ledgers, t.opening_difference) == (D("1540.00"), D("30000.00"), D("-28460.00"))
    assert (t.closing_per_input, t.closing_per_export, t.closing_difference) == (None, D("650.00"), None)

    by = await findings_by_rule(db_session, run.id, INV)
    assert {k: len(v) for k, v in by.items()} == {
        "M4.INV.NEGATIVE_STOCK": 1, "M4.INV.QTY_RECON_MISMATCH": 1, "M4.INV.OPENING_LEDGER_VS_ITEMS": 1,
        "M4.INV.CLOSING_NOT_PROVIDED": 1, "M4.INV.ITEM_WITHOUT_MOVEMENT_WITH_STOCK": 1}
    assert by["M4.INV.NEGATIVE_STOCK"][0].amount == D("5.0000") or by["M4.INV.NEGATIVE_STOCK"][0].amount == D("5.00")
    assert by["M4.INV.QTY_RECON_MISMATCH"][0].amount in (D("1.00"), D("1.0000"))
    assert by["M4.INV.OPENING_LEDGER_VS_ITEMS"][0].amount == D("28460.00")


async def test_closing_stock_input_changes_findings(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "inventory.closing_stock_value", value="1000.00")
    run = await run_stages(db_session, session_factory, eng, [INV])
    by = await findings_by_rule(db_session, run.id, INV)
    assert "M4.INV.CLOSING_NOT_PROVIDED" not in by
    assert by["M4.INV.CLOSING_INPUT_VS_EXPORT"][0].amount == D("350.00")  # 1,000 entered vs 650 exported


async def test_inventory_stage_skipped_without_stock(db_session, session_factory, file_store, queued):
    ds = f.m4_cases()
    ds["stock_items"] = []
    ds["vouchers"] = [v for v in ds["vouchers"] if "ALLINVENTORYENTRIES.LIST" not in v]
    for led in ds["ledgers"]:
        if led["NAME"] == "Stock in Hand":
            led["PARENT"] = "Current Assets"  # no stock-in-hand ledger either, so nothing to roll forward
    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds), ack_warnings=True)
    run = await run_stages(db_session, session_factory, eng, [INV])
    assert run.status == "completed" and await findings_by_rule(db_session, run.id, INV) == {}


async def test_party_balances_bills_ageing_and_rules(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [PARTY])
    assert run.status == "completed", run.error_summary
    parties = {p.ledger_name: p for p in (await db_session.execute(select(M4PartyBalance).where(M4PartyBalance.audit_run_id == run.id))).scalars()}
    assert set(parties) == {"Debtor A", "Old Debtor", "Debtor B", "Creditor X", "Creditor Y"}
    a = parties["Debtor A"]
    assert (a.party_side, a.is_bill_wise, a.closing_net) == ("receivable", True, D("7200.00"))
    assert (a.billwise_outstanding_net, a.advance_net, a.on_account_net, a.unallocated_net) == (D("7800.00"), D("-500.00"), D("-200.00"), D("100.00"))
    assert parties["Creditor X"].party_side == "payable" and parties["Debtor B"].is_bill_wise is False

    bills = {}
    for bl in (await db_session.execute(select(M4OpenBill).where(M4OpenBill.audit_run_id == run.id))).scalars():
        led = next(n for n, p in parties.items() if p.ledger_id == bl.ledger_id)
        bills[(led, bl.bill_name)] = bl
    old1 = bills[("Debtor A", "OLD-1")]
    assert (old1.origin, old1.bill_date, old1.outstanding_amount, old1.age_days, old1.age_bucket, old1.due_date) == (
        "opening", date(2024, 1, 15), D("4000.00"), 806, ">365", date(2024, 2, 14))  # credit period 30 from the ledger
    inv1, inv5 = bills[("Debtor A", "INV-1")], bills[("Debtor A", "INV-5")]
    assert (inv1.original_amount, inv1.settled_amount, inv1.outstanding_amount, inv1.age_days, inv1.age_bucket) == (D("5900.00"), D("3000.00"), D("2900.00"), 355, "181-365")
    assert inv5.outstanding_amount == D("900.00") and inv5.age_days == 26 and inv5.age_bucket == "0-30"
    unknown = bills[("Old Debtor", "Opening balance")]
    assert (unknown.origin, unknown.age_days, unknown.age_bucket, unknown.due_date) == ("opening", None, "Unknown age", None)
    receipt = bills[("Debtor B", "Receipt 4")]  # a credit balance is explained by the latest credit movement
    assert (receipt.origin, receipt.side, receipt.original_amount, receipt.outstanding_amount, receipt.settled_amount) == ("fifo", "cr", D("1800.00"), D("800.00"), D("1000.00"))
    x = sorted((bl.bill_name, bl.outstanding_amount) for (n, _), bl in bills.items() if n == "Creditor X")
    assert x == [("Purchase 1", D("5000.00")), ("Purchase 2", D("6000.00"))]

    by = await findings_by_rule(db_session, run.id, PARTY)
    assert {k: len(v) for k, v in by.items()} == {"M4.PARTY.BILLWISE_NOT_TIED": 1, "M4.PARTY.OLD_RECEIVABLES": 1, "M4.PARTY.ON_ACCOUNT_UNADJUSTED": 1}
    assert by["M4.PARTY.BILLWISE_NOT_TIED"][0].amount == D("100.00")
    assert by["M4.PARTY.OLD_RECEIVABLES"][0].amount == D("4000.00") and by["M4.PARTY.OLD_RECEIVABLES"][0].extra["bill_names"] == ["OLD-1"]
    assert by["M4.PARTY.ON_ACCOUNT_UNADJUSTED"][0].amount == D("200.00")


async def test_changing_ageing_buckets_changes_old_payables(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    buckets = [{"label": "0-100", "from_days": 0, "to_days": 100}, {"label": ">100", "from_days": 101, "to_days": 99999}]
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m4.ageing_buckets", value=buckets)
    run = await run_stages(db_session, session_factory, eng, [PARTY])
    by = await findings_by_rule(db_session, run.id, PARTY)
    assert by["M4.PARTY.OLD_PAYABLES"][0].amount == D("11000.00")  # both Creditor X purchases are over 100 days old at 31-Mar-2026
    assert by["M4.PARTY.OLD_RECEIVABLES"][0].amount == D("6900.00")  # OLD-1 4,000 + INV-1 2,900


async def test_all_four_stages_reproduce_the_same_checksum(db_session, session_factory, file_store, queued):
    from app.audit.orchestrator import execute_run

    eng = await m4_engagement(db_session, file_store)
    first = await run_stages(db_session, session_factory, eng, ["m4.trial_balance", "m4.opening_balances", INV, PARTY])
    assert first.status == "completed" and sorted(first.stages_planned) == sorted(["m4.trial_balance", "m4.opening_balances", INV, PARTY])
    again = await svc.reproduce_run(db_session, eng.firm_id, first.id)
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.reproducible is True and again.checksum == first.checksum
