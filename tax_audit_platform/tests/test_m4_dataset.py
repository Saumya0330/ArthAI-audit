"""The M4 golden dataset itself: it must ingest cleanly through M1 and agree with the hand-derived numbers."""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.canonical import Ledger
from app.models.aggregates import LedgerPeriodBalance
from tests import factories as f
from tests.m4_dataset import EXPECTED_CLOSING_NET

pytestmark = pytest.mark.db


async def test_m4_cases_ingests_and_closings_match_hand_numbers(db_session, file_store):
    eng = await f.make_engagement(db_session, fy_start=f.date(2025, 4, 1), fy_end=f.date(2026, 3, 31))
    job = await f.ingest(db_session, file_store, eng, f.render_xml(f.m4_cases()))
    codes = await f.issue_codes(db_session, job.id)
    assert job.status == "completed" and job.gate_result in ("pass", "pass_with_warnings"), codes
    assert not [c for c, sev in codes.items() if sev == "blocking"]

    snap = await f.snapshot_of(db_session, job.id)
    names = {l.id: l.name for l in (await db_session.execute(select(Ledger).where(Ledger.snapshot_id == snap.id))).scalars()}
    lpb = {names[r.ledger_id]: r.closing_debit - r.closing_credit for r in (await db_session.execute(
        select(LedgerPeriodBalance).where(LedgerPeriodBalance.snapshot_id == snap.id, LedgerPeriodBalance.period_key == "FY"))).scalars()}
    # M1 aggregates INCLUDE the optional voucher (Rent +900, HDFC -900), exclude the cancelled one
    assert lpb["Rent"] == Decimal(EXPECTED_CLOSING_NET["Rent"] + 900)
    assert lpb["HDFC Bank"] == Decimal(EXPECTED_CLOSING_NET["HDFC Bank"] - 900)
    for name, net in EXPECTED_CLOSING_NET.items():
        if name not in ("Rent", "HDFC Bank"):
            assert lpb[name] == Decimal(net), name
