"""End-to-end pipeline tests against golden files (needs PostgreSQL)."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.models.aggregates import LedgerPeriodBalance
from app.models.canonical import (
    BillAllocation, Ledger, LedgerGroup, StockItem, Voucher, VoucherInventoryLine, VoucherLine,
)
from tests import factories as f

GOLDEN = Path(__file__).parent / "golden_files"
EXPECTED = GOLDEN / "expected"

pytestmark = pytest.mark.db


async def _count(db, model, **where):
    q = select(func.count()).select_from(model)
    for k, v in where.items():
        q = q.where(getattr(model, k) == v)
    return (await db.execute(q)).scalar_one()


async def test_minimal_valid_xml_full_pipeline(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())

    assert job.status == "completed"
    assert job.gate_result == "pass"
    assert job.adapter_profile == "tally_xml_v1"
    assert job.started_at and job.finished_at
    assert job.counts == json.loads((EXPECTED / "minimal_valid_counts.json").read_text())
    assert await f.issues_of(db_session, job.id) == json.loads((EXPECTED / "minimal_valid_issues.json").read_text())

    snap = await f.snapshot_of(db_session, job.id)
    assert snap.status == "ready" and snap.snapshot_no == 1 and snap.is_active is False

    # canonical row counts
    assert await _count(db_session, Voucher, snapshot_id=snap.id) == 8
    assert await _count(db_session, Ledger, snapshot_id=snap.id) == 5
    assert await _count(db_session, VoucherLine) == 16
    assert await _count(db_session, BillAllocation) == 1

    # control totals == hand-computed golden values
    expected = json.loads((EXPECTED / "minimal_valid_control_totals.json").read_text())
    actual = job.control_totals
    for key, want in expected.items():
        if key.startswith("_"):
            continue
        got = actual[key]
        if isinstance(want, dict):
            assert {k: Decimal(str(v)) if "." in str(v) else v for k, v in got.items()} == \
                   {k: Decimal(str(v)) if "." in str(v) else v for k, v in want.items()}, key
        elif isinstance(want, str) and want.replace(".", "", 1).replace("-", "", 1).isdigit():
            assert Decimal(got) == Decimal(want), key
        else:
            assert got == want, key
    assert actual["parsed_vs_stored"]["voucher"] == [8, 8]
    assert len(actual["canonical_content_hash"]) == 64


async def test_opening_balances_and_sign_conversion(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    snap = await f.snapshot_of(db_session, job.id)
    ledgers = {l.name: l for l in (await db_session.execute(select(Ledger).where(Ledger.snapshot_id == snap.id))).scalars()}
    assert (ledgers["ABC Traders"].opening_debit, ledgers["ABC Traders"].opening_credit) == (Decimal("10000.00"), 0)
    assert (ledgers["Owner Capital"].opening_debit, ledgers["Owner Capital"].opening_credit) == (0, Decimal("60000.00"))
    assert ledgers["ABC Traders"].gstin == "27AAAPA1234A1Z5" and ledgers["ABC Traders"].pan == "AAAPA1234A"

    # every voucher line has exactly one non-zero side
    bad = (await db_session.execute(text(
        "SELECT count(*) FROM voucher_line WHERE (debit > 0 AND credit > 0) OR (debit = 0 AND credit = 0)"))).scalar_one()
    assert bad == 0


async def test_reserved_groups_are_seeded_with_nature(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    snap = await f.snapshot_of(db_session, job.id)
    groups = {g.name: g for g in (await db_session.execute(select(LedgerGroup).where(LedgerGroup.snapshot_id == snap.id))).scalars()}
    assert groups["Sundry Debtors"].nature == "asset" and groups["Sundry Debtors"].attrs is None  # from the file
    assert groups["Indirect Expenses"].attrs == {"synthetic": True} and groups["Indirect Expenses"].nature == "expense"
    assert groups["Bank Accounts"].parent_id == groups["Current Assets"].id


async def test_period_balances_opening_plus_movement_equals_closing(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    snap = await f.snapshot_of(db_session, job.id)
    rows = (await db_session.execute(select(LedgerPeriodBalance).where(LedgerPeriodBalance.snapshot_id == snap.id))).scalars().all()
    assert len(rows) == 5 * 13  # 12 months + FY per ledger
    for r in rows:
        assert (r.opening_debit - r.opening_credit) + r.debit_total - r.credit_total == r.closing_debit - r.closing_credit
        assert r.opening_debit == 0 or r.opening_credit == 0
        assert r.closing_debit == 0 or r.closing_credit == 0
    names = {l.id: l.name for l in (await db_session.execute(select(Ledger).where(Ledger.snapshot_id == snap.id))).scalars()}
    fy = {names[r.ledger_id]: r for r in rows if r.period_key == "FY"}
    assert fy["ABC Traders"].closing_debit == Decimal("16260.00")
    assert fy["Sales"].closing_credit == Decimal("9440.00")
    april = next(r for r in rows if r.period_key == "2024-04" and names[r.ledger_id] == "ABC Traders")
    assert (april.opening_debit, april.debit_total, april.closing_debit) == (Decimal("10000.00"), Decimal("1180.00"), Decimal("11180.00"))
    # month chain: each month opens where the previous closed
    chain = sorted((r for r in rows if names[r.ledger_id] == "HDFC Bank" and r.period_key != "FY"), key=lambda r: r.period_key)
    for prev, nxt in zip(chain, chain[1:]):
        assert (prev.closing_debit, prev.closing_credit) == (nxt.opening_debit, nxt.opening_credit)


async def test_xml_and_json_produce_identical_canonical_hash(db_session, file_store):
    eng_x = await f.make_engagement(db_session)
    eng_j = await f.make_engagement(db_session)
    jx = await f.ingest(db_session, file_store, eng_x, (GOLDEN / "minimal_valid.xml").read_bytes())
    jj = await f.ingest(db_session, file_store, eng_j, (GOLDEN / "minimal_valid.json").read_bytes(), "export.json")
    assert jj.adapter_profile == "tally_json_v1" and jj.gate_result == "pass"
    assert jx.control_totals["canonical_content_hash"] == jj.control_totals["canonical_content_hash"]
    assert jx.counts == jj.counts


async def test_hash_changes_when_data_changes(db_session, file_store):
    eng = await f.make_engagement(db_session)
    a = await f.ingest(db_session, file_store, eng, f.render_xml(f.minimal_valid()))
    b = await f.ingest(db_session, file_store, eng, f.render_xml(f.out_of_period()), "b.xml")
    assert a.control_totals["canonical_content_hash"] != b.control_totals["canonical_content_hash"]


async def test_single_element_lists_and_inventory_postings(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "single_element_lists.xml").read_bytes())
    assert job.gate_result in ("pass", "pass_with_warnings"), await f.issue_codes(db_session, job.id)
    snap = await f.snapshot_of(db_session, job.id)
    # party line from ALLLEDGERENTRIES + Sales credit from inventory ACCOUNTINGALLOCATIONS
    lines = (await db_session.execute(select(VoucherLine))).scalars().all()
    assert sorted((l.debit, l.credit) for l in lines) == [(0, Decimal("1180.00")), (Decimal("1180.00"), 0)]
    inv = (await db_session.execute(select(VoucherInventoryLine))).scalar_one()
    stock = (await db_session.execute(select(StockItem))).scalar_one()
    assert inv.stock_item_id == stock.id
    assert (inv.qty, inv.rate, inv.amount) == (Decimal("5"), Decimal("236.00"), Decimal("1180.00"))
    assert (inv.godown, inv.batch) == ("Main Location", "Primary Batch")
    assert (stock.unit, stock.opening_qty, stock.opening_value, stock.hsn) == ("Nos", Decimal("10"), Decimal("1000.00"), "8471")
    bill = (await db_session.execute(select(BillAllocation))).scalar_one()
    assert (bill.bill_name, bill.bill_type, bill.amount) == ("INV-1", "new_ref", Decimal("1180.00"))
    assert snap.status.startswith("ready")


async def test_soft_state_vouchers_are_stored_with_flags(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "edge_cases.xml").read_bytes())
    snap = await f.snapshot_of(db_session, job.id)
    ct = job.control_totals
    assert (ct["voucher_cancelled"], ct["voucher_optional"], ct["voucher_post_dated"]) == (1, 1, 1)
    assert await _count(db_session, Voucher, snapshot_id=snap.id) == 11  # nothing dropped
    codes = await f.issue_codes(db_session, job.id)
    assert "DQ004" not in codes, "NFC / case / whitespace variants must resolve"
    assert codes["DQ009"] == "info" and codes["DQ014"] == "info" and "DQ015" in codes
    # 'Petty Cash' / 'PETTY CASH' collide on name_key → loader warning (+ DQ015 info from SQL)
    severities = {i.severity for i in await f.issues_of(db_session, job.id) if i.code == "DQ015"}
    assert severities == {"warning", "info"}
    assert job.gate_result == "pass_with_warnings"
    # the cancelled voucher's 100.00 is excluded from period totals (13,620 + 50 + 10 only)
    assert Decimal(ct["total_debit"]) == Decimal("13680.00")
    # original name preserved, key normalised
    names = {l.name: l.name_key for l in (await db_session.execute(select(Ledger))).scalars()}
    assert names["Café Supplies"] == "café supplies" and "Petty Cash" in names


@pytest.mark.parametrize("variant, content_fn, gate, expected_codes", [
    ("unbalanced", f.unbalanced_voucher, "fail", {"DQ003": "blocking", "DQ011": "blocking"}),
    ("missing ref", f.missing_ledger_ref, "fail", {"DQ004": "blocking"}),
    ("dup guid", f.duplicate_guid, "fail", {"DQ006": "blocking"}),
    ("out of period", f.out_of_period, "pass_with_warnings", {"DQ007": "warning"}),
])
async def test_injected_defects_hit_the_gate(db_session, file_store, variant, content_fn, gate, expected_codes):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, f.render_xml(content_fn()))
    assert job.status == "completed" and job.gate_result == gate, variant
    codes = await f.issue_codes(db_session, job.id)
    for code, sev in expected_codes.items():
        assert codes.get(code) == sev, (variant, codes)
    snap = await f.snapshot_of(db_session, job.id)
    assert snap.status == {"fail": "failed", "pass_with_warnings": "ready_with_warnings"}[gate]


async def test_out_of_period_voucher_stored_but_excluded(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, f.render_xml(f.out_of_period()))
    v = (await db_session.execute(select(Voucher).where(Voucher.voucher_date == date(2025, 4, 15)))).scalar_one()
    assert v.in_period is False and v.exclusion_reason == "out_of_period"
    assert job.control_totals["voucher_out_of_period"] == 1
    assert Decimal(job.control_totals["tb_net"]) == 0  # excluded on both sides


async def test_unresolved_line_is_not_created_and_voucher_not_double_reported(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, f.render_xml(f.missing_ledger_ref()))
    issues = await f.issues_of(db_session, job.id)
    dq4 = [i for i in issues if i.code == "DQ004"]
    assert len(dq4) == 1 and dq4[0].context == {"unresolved_name": "No Such Ledger", "field": "LEDGERNAME"}
    assert dq4[0].source_record_id is not None
    assert not [i for i in issues if i.code == "DQ003"]  # skipped line must not also read as "unbalanced"


async def test_unsupported_format_fails_cleanly_without_snapshot(db_session, file_store):
    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, b"a,b,c\n1,2,3\n", "export.csv")
    assert job.status == "failed" and job.gate_result == "fail"
    assert (await f.issue_codes(db_session, job.id)) == {"DQ001": "blocking"}
    assert await f.snapshot_of(db_session, job.id) is None


async def test_truncated_json_is_dq001(db_session, file_store):
    eng = await f.make_engagement(db_session)
    content = f.render_json(f.minimal_valid())[:-200]
    job = await f.ingest(db_session, file_store, eng, content, "cut.json")
    assert job.status == "failed" and "DQ001" in await f.issue_codes(db_session, job.id)


async def test_company_period_not_covering_engagement_fy(db_session, file_store):
    eng = await f.make_engagement(db_session, fy_start=date(2025, 4, 1), fy_end=date(2026, 3, 31))
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    assert (await f.issue_codes(db_session, job.id))["DQ002"] == "blocking"
    assert job.gate_result == "fail"


async def test_parse_count_equals_stored_count_and_dq016_trips_on_loss(db_session, file_store):
    from app.quality.checks import DQ016ParsedEqualsStored
    from app.ingestion.context import PipelineContext

    eng = await f.make_engagement(db_session)
    job = await f.ingest(db_session, file_store, eng, (GOLDEN / "minimal_valid.xml").read_bytes())
    snap = await f.snapshot_of(db_session, job.id)
    ok = PipelineContext(job_id=job.id, record_counts={"company": 1, "group": 3, "ledger": 5, "voucher": 8})
    assert await DQ016ParsedEqualsStored().run(job.id, snap.id, db_session, ok) == []
    lossy = PipelineContext(job_id=job.id, record_counts={"company": 1, "group": 3, "ledger": 5, "voucher": 9})
    found = await DQ016ParsedEqualsStored().run(job.id, snap.id, db_session, lossy)
    assert [i.code for i in found] == ["DQ016"] and found[0].severity == "blocking"
