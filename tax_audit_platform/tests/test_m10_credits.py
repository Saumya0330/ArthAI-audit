"""M10 deductee side: the 26AS / AIS parsers on the sample layouts, the upload rules, stage m10.credits (buckets and rules) and its HTTP surface."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit.orchestrator import execute_run
from app.m10 import portal
from app.models.audit_framework import Finding
from app.models.m10 import M10CreditRecon
from app.models.tenancy import Client
from app.services import audit_run_service as svc
from app.services import tds_file_service
from app.services.errors import ConflictError
from tests import factories as f
from tests.m10_credits_dataset import SAMPLE_PAN, m10_credits_cases, sample, sample_26as_with_zeta
from tests.test_m6_scrutiny import m6_engagement
from tests.test_m9_gst import Up

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m10.credits"
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


# ----------------------------------------------------------------------------------- parsers (no database)
def test_26as_sample_is_read_with_its_totals_checked():
    p = portal.parse("26as", sample("sample-26as-layout.txt", SAMPLE_PAN))
    assert (p.pan, p.financial_year, p.row_counts) == (SAMPLE_PAN, "2025-26", {"entries": 5, "deductors": 2, "ignored_parts": ["PART-II", "PART-VII"]})
    rev = next(e for e in p.entries if e["amount_paid_credited"] < 0)
    assert (rev["deductor_tan"], rev["section"], rev["transaction_date"], rev["tds_deposited"], rev["raw"]["remarks"], rev["quarter"]) == ("MUME22222E", "194A", date(2026, 1, 1), D("-500.00"), "G", "Q4")
    assert sum((e["amount_paid_credited"] for e in p.entries if e["deductor_tan"] == "MUME22222E"), D(0)) == D("20000.00")
    assert {e["status"] for e in p.entries} == {"F"} and next(e for e in p.entries if e["section"] == "194")["quarter"] == "Q4" and p.entries[1]["quarter"] == "Q1"


def test_26as_refusals():
    text = sample("sample-26as-layout.txt", SAMPLE_PAN).decode("utf-8")
    with pytest.raises(portal.ParseFailure, match="do not add up"):
        portal.parse("26as", text.replace("10000.00                       1000.00                  1000.00\n  Sr. No.", "10001.00                       1000.00                  1000.00\n  Sr. No.", 1).encode())
    with pytest.raises(portal.ParseFailure, match="expected 26AS"):
        portal.parse("26as", sample("sample-tis-layout.txt", SAMPLE_PAN))
    with pytest.raises(portal.ParseFailure, match="PDF is not read"):
        portal.parse("26as", b"%PDF-1.4 blank form")
    with pytest.raises(portal.ParseFailure, match="PAN or the financial year"):
        portal.parse("26as", text.replace(SAMPLE_PAN, "XXXX").encode())


def test_tis_rows_are_read_by_the_columns_of_each_row():
    p = portal.parse("ais", sample("sample-tis-layout.txt", SAMPLE_PAN))
    assert (p.pan, p.financial_year, p.row_counts) == (SAMPLE_PAN, "2025-26", {"entries": 5, "tds_rows": 2, "other_rows": 3, "unread_rows": 0})
    tds = {e["deductor_tan"]: e for e in p.entries if e["raw"]["kind"] == "tds"}
    assert tds["MUMD33333D"]["deductor_name"] == "DELTA CONSULTING PRIVATE LIMITED" and tds["MUMD33333D"]["section"] == "194J" and tds["MUMD33333D"]["amount_paid_credited"] == D("100000.00")
    assert tds["MUMA11111A"]["section"] == "194" and tds["MUMA11111A"]["amount_paid_credited"] == D("10000.00")
    other = {e["section"]: e for e in p.entries if e["raw"]["kind"] == "other"}
    assert set(other) == {"SFT-015", "SFT-018", "SFT-016"} and other["SFT-018"]["deductor_name"] == "Registrar Services Limited - BETA Asset Management Company Limited"
    with pytest.raises(portal.ParseFailure, match="capital-gains table"):
        portal.parse("ais", sample("sample-ais-cg-layout.txt", SAMPLE_PAN))


def test_name_bridging_key():
    from app.m10.credits import name_key

    assert name_key("ALPHA INDUSTRIES LIMITED") == name_key("Alpha Industries Ltd.") == "alpha industries" and name_key("Shah & Sons Pvt. Ltd") == name_key("SHAH AND SONS PRIVATE LIMITED")
    assert name_key("Delta Consulting Private Limited") == "delta consulting"


# ----------------------------------------------------------------------------------- upload and stage
async def credits_engagement(db, store):
    eng = await m6_engagement(db, store, content=f.render_xml(m10_credits_cases()))
    pan = (await db.get(Client, eng.client_id)).pan
    return eng, pan


async def test_upload_rules(db_session, session_factory, file_store, queued):
    eng, pan = await credits_engagement(db_session, file_store)
    firm_id, eng_id = eng.firm_id, eng.id
    wrong = await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(sample("sample-26as-layout.txt", SAMPLE_PAN), "a.txt"), None, kind="26as")
    assert wrong["status"] == "failed" and "not the client's PAN" in wrong["error"]
    other_year = sample("sample-26as-layout.txt", pan).decode().replace("2025-26", "2024-25").encode()
    assert (await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(other_year, "b.txt"), None, kind="26as"))["error"].startswith("The file is for the financial year 2024-25")
    ok_bytes = sample("sample-26as-layout.txt", pan)
    ok = await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(ok_bytes, "c.txt"), None, kind="26as")
    assert ok["status"] == "parsed" and ok["row_counts"]["entries"] == 5 and ok["pan"] == pan
    with pytest.raises(ConflictError):
        await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(ok_bytes, "again.txt"), None, kind="26as")
    newer = await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(sample_26as_with_zeta(pan), "d.txt"), None, kind="26as")
    listing = await tds_file_service.list_files(db_session, firm_id, eng_id)
    states = {i["tds_file_id"]: i["status"] for i in listing["items"]}
    assert states[ok["tds_file_id"]] == "superseded" and states[newer["tds_file_id"]] == "parsed" and len(listing["items"]) == 4
    page = await tds_file_service.entries(db_session, firm_id, uuid.UUID(newer["tds_file_id"]), 100, 0)
    assert page["total"] == 6 and {i["deductor_name"] for i in page["items"]} == {"ALPHA INDUSTRIES LIMITED", "EPSILON BANK LIMITED", "ZETA CORPORATION LIMITED"}
    assert (await tds_file_service.list_files(db_session, firm_id, eng_id, "ais"))["items"] == []
    bad_kind = None
    try:
        await tds_file_service.upload(db_session, file_store, firm_id, eng_id, Up(b"x", "e.txt"), None, kind="form16")
    except Exception as exc:  # noqa: BLE001
        bad_kind = exc
    assert bad_kind is not None


async def run_credits(db, session_factory, eng):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def test_reconciliation_buckets_and_rules(api_client, db_session, session_factory, file_store, queued):
    eng, pan = await credits_engagement(db_session, file_store)
    firm_id, eng_id = eng.firm_id, eng.id

    first = await run_credits(db_session, session_factory, eng)  # no file yet: skipped with an info finding
    got = [x.rule_id for x in (await db_session.execute(select(Finding).where(Finding.audit_run_id == first.id, Finding.stage_key == STAGE))).scalars()]
    assert got == ["M10.CR.SOURCE_MISSING"]

    r26 = await api_client.post(f"{API}/engagements/{eng_id}/tds-files", data={"kind": "26as"}, files={"file": ("26as.txt", sample_26as_with_zeta(pan))})
    rais = await api_client.post(f"{API}/engagements/{eng_id}/tds-files", data={"kind": "ais"}, files={"file": ("tis.txt", sample("sample-tis-layout.txt", pan))})
    assert r26.status_code == 201 and rais.status_code == 201 and r26.json()["status"] == "parsed" and rais.json()["status"] == "parsed"
    assert (await api_client.post(f"{API}/engagements/{eng_id}/tds-files", data={"kind": "form16"}, files={"file": ("x.txt", b"x")})).status_code == 422
    entries = (await api_client.get(f"{API}/tds-files/{r26.json()['tds_file_id']}/entries", params={"limit": 2})).json()
    assert entries["total"] == 6 and len(entries["items"]) == 2 and (await api_client.get(f"{API}/tds-files/{uuid.uuid4()}/entries")).status_code == 404

    run = await run_credits(db_session, session_factory, eng)
    rows = {r.deductor_name: r for r in (await db_session.execute(select(M10CreditRecon).where(M10CreditRecon.audit_run_id == run.id))).scalars()}
    assert {n: r.bucket for n, r in rows.items()} == {"ALPHA INDUSTRIES LIMITED": "matched", "EPSILON BANK LIMITED": "matched", "DELTA CONSULTING PRIVATE LIMITED": "variance", "Omega Traders": "books_only",
                                                       "ZETA CORPORATION LIMITED": "26as_only"}
    delta = rows["DELTA CONSULTING PRIVATE LIMITED"]
    assert delta.portal["source"] == "ais" and delta.differences == {"amount": "20000.00", "tds": None} and delta.books == {"income": "80000.00", "tds": "8000.00", "vouchers": 1}
    eps = rows["EPSILON BANK LIMITED"]
    assert eps.portal["amount"] == "20000.00" and eps.portal["tds"] == "2000.00" and eps.portal["sections"] == ["194A"]

    findings: dict[str, list[Finding]] = {}
    for x in (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id, Finding.stage_key == STAGE).order_by(Finding.amount, Finding.fingerprint))).scalars():
        findings.setdefault(x.rule_id, []).append(x)
    assert {k: len(v) for k, v in findings.items()} == {"M10.CR.26AS_INCOME_NOT_IN_BOOKS": 2, "M10.CR.TDS_NOT_IN_26AS": 2, "M10.CR.TDS_IN_26AS_NOT_BOOKED": 1, "M10.CR.AIS_OTHER_INFORMATION": 3}
    income = {x.amount: x for x in findings["M10.CR.26AS_INCOME_NOT_IN_BOOKS"]}
    assert set(income) == {D("20000.00"), D("50000.00")} and all("not a conclusion" in x.detail for x in income.values()) and income[D("50000.00")].severity in ("medium", "high")
    assert {x.amount for x in findings["M10.CR.TDS_NOT_IN_26AS"]} == {D("8000.00"), D("500.00")} and findings["M10.CR.TDS_IN_26AS_NOT_BOOKED"][0].amount == D("5000.00")
    assert all(x.severity == "info" for x in findings["M10.CR.AIS_OTHER_INFORMATION"])

    api = f"{API}/audit-runs/{run.id}/m10/credits"
    out = (await api_client.get(api)).json()
    assert out["total"] == 5 and out["bucket_counts"] == {"matched": 2, "variance": 1, "books_only": 1, "26as_only": 1}
    assert [r["deductor_name"] for r in (await api_client.get(api, params={"bucket": "26as_only"})).json()["items"]] == ["ZETA CORPORATION LIMITED"]
    assert (await api_client.get(api, params={"bucket": "nonsense"})).status_code == 422
