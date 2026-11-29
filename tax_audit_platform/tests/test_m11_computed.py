"""Computed Form 3CD clauses (18, 20(b), 21(c), 22, 25, 26, 31) on the M10 golden books, with the engagement inputs of pack 1.10.0."""
import pytest
from sqlalchemy import select

from app.models.audit_framework import Finding
from app.services import input_service
from tests.test_m11_form3cd import STAGE, make_engagement, run_stages, clauses, API  # noqa: F401
from tests.test_m11_form3cd import queued  # noqa: F401

pytestmark = pytest.mark.db


async def put(db, eng, key, rows):
    await input_service.put_input(db, eng.firm_id, eng.id, key, value=rows)


async def findings(db, run_id):
    out = {}
    for f in (await db.execute(select(Finding).where(Finding.audit_run_id == run_id, Finding.stage_key == STAGE))).scalars():
        out.setdefault(f.rule_id, []).append(f)
    return out


async def test_without_inputs_nothing_is_assumed(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [STAGE])
    c = await clauses(db_session, run.id)
    assert c["18"].status == "needs_input" and c["18"].value is None and "never taken as zero" in c["18"].note  # opening WDV is a data gap, not zero
    for k in ("20(b)", "22", "25", "26"):
        assert c[k].status == "needs_input" and c[k].value == "Nil", k
    assert c["21(c)"].status == "needs_input" and "deed particulars not entered" in c["21(c)"].note  # the partners are in the books; the deed is not
    assert c["31(a)"].status == "source_missing" and c["31(c)"].status == "source_missing" and c["31(b)"].status == "needs_input"
    assert not any(k.startswith(("M11.DEP", "M11.36", "M11.43", "M11.41")) for k in await findings(db_session, run.id))


async def test_clauses_18_20b_21c_22_25_with_inputs(api_client, db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    eng_id = eng.id
    await put(db_session, eng, "c18.blocks", [
        {"block": "plant_machinery", "description": "Plant", "rate_pct": "0", "opening_wdv": "1000000.00", "additions_180_days_or_more": "200000.00", "additions_under_180_days": "100000.00", "deductions": "50000.00", "additional_depreciation": "0"},
        {"block": "solar_pump", "description": "Solar pump (Appendix I III.3(xiii))", "rate_pct": "40", "opening_wdv": "50000.00", "additions_180_days_or_more": "0", "additions_under_180_days": "0", "deductions": "0", "additional_depreciation": "0"}])
    await put(db_session, eng, "c20b.deposits", [
        {"fund": "pf", "month": "2025-12", "amount_deducted": "1000.00", "deposited_on": "2026-01-15", "due_date": ""},
        {"fund": "pf", "month": "2026-01", "amount_deducted": "2000.00", "deposited_on": "2026-02-16", "due_date": ""}])
    await put(db_session, eng, "c21c.partners", [
        {"partner": "Partner A Capital", "working_partner": "yes", "authorised_by_deed": "yes", "deed_interest_rate_pct": "0", "deed_date": "2024-04-01"},
        {"partner": "Partner B Capital", "working_partner": "no", "authorised_by_deed": "yes", "deed_interest_rate_pct": "0", "deed_date": "2024-04-01"}])
    await put(db_session, eng, "c22.vendors", [
        {"ledger": "Mehta Associates", "enterprise_type": "small", "written_agreement": "no", "agreed_days": 0, "udyam_no": "", "interest_section_23": "0"},
        {"ledger": "Rao & Co Chartered Accountants", "enterprise_type": "trader", "written_agreement": "no", "agreed_days": 0, "udyam_no": "", "interest_section_23": "0"}])
    await put(db_session, eng, "c25.items", [{"description": "Creditor written back", "amount": "7500.00", "basis": "unclaimed balance"}])
    run = await run_stages(db_session, session_factory, eng, [STAGE])
    c = await clauses(db_session, run.id)

    d = c["18"].value
    assert c["18"].status == "auto" and [r["block"] for r in d["rows"]] == ["plant_machinery", "solar_pump"] and d["total_depreciation"] == "200000.00"
    assert (d["rows"][0]["rate_pct"], d["rows"][0]["depreciation"], d["rows"][0]["closing_wdv"]) == ("15", "180000.00", "1070000.00") and d["rows"][1]["depreciation"] == "20000.00"

    e = c["20(b)"].value
    assert [(r["due_date"], r["in_time"]) for r in e["rows"]] == [("2026-01-15", True), ("2026-02-15", False)] and e["inadmissible"] == "2000.00"

    b = c["21(c)"].value
    by = {r["partner"]: r for r in b["rows"]}
    assert by["Partner A Capital"]["remuneration_booked"] == "60000.00" and by["Partner B Capital"]["remuneration_booked"] == "40000.00"
    assert by["Partner B Capital"]["inadmissible_remuneration"] == "40000.00" and by["Partner A Capital"]["inadmissible_remuneration"] == "0.00"  # a non-working partner cannot be paid remuneration
    assert b["remuneration_to_authorised_working_partners"] == "60000.00" and b["allowed_remuneration_limit"] is not None and c["21(c)"].status == "auto"

    m = c["22"].value["rows"]
    assert [(r["ledger"], r["limit_days"]) for r in m] == [("Mehta Associates", 15)] and c["22"].status == "needs_input" and c["22"].lineage["left_out"][0]["ledger"] == "Rao & Co Chartered Accountants"
    assert c["25"].value == {"rows": [{"description": "Creditor written back", "amount": "7500.00", "basis": "unclaimed balance"}], "total": "7500.00"}

    f = await findings(db_session, run.id)
    assert [x.amount for x in f["M11.36_1_VA.LATE_DEPOSIT"]] == [__import__("decimal").Decimal("2000.00")]
    assert [x.amount for x in f["M11.40B.INADMISSIBLE"]] == [__import__("decimal").Decimal("40000.00")] and len(f["M11.41_1.ITEM"]) == 1 and "M11.DEP.NEGATIVE_BLOCK" not in f

    # the work tables are served by the run
    got = (await api_client.get(f"{API}/audit-runs/{run.id}/m11/depreciation")).json()
    assert got["total"] == 2 and got["items"][0]["block"] == "plant_machinery"
    assert (await api_client.get(f"{API}/audit-runs/{run.id}/m11/partners-40b")).json()["total"] == 2
    assert (await api_client.get(f"{API}/audit-runs/{run.id}/m11/nonsense")).status_code == 404
    _ = eng_id
