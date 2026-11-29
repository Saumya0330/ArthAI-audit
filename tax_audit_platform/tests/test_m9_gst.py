"""Stage m9.gst on the golden dataset (tests/m9_dataset.py): uploads, matching, every rule, decisions, clause 44, staleness."""
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import staleness
from app.audit.orchestrator import execute_run
from app.models.audit_framework import Finding
from app.models.m9 import M9Clause44, M9Match, PortalDocument, PortalFile
from app.models.onboarding import ClientGstRegistration
from app.models.tenancy import Client, Engagement
from app.services import audit_run_service as svc
from app.services import input_service, portal_service
from app.services.errors import ConflictError
from tests import factories as f
from tests.m9_dataset import (
    C1, C2, S1, S2, S5, S6, ZE, gstr1_xlsx, gstr2b_xlsx, gstr3b_json, m9_cases, tally_style_3b_skeleton, _tax,
)
from tests.test_m6_scrutiny import m6_engagement

pytestmark = pytest.mark.db
D = Decimal
STAGE = "m9.gst"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


class Up:
    """What FastAPI's UploadFile offers ``receive_upload``."""

    def __init__(self, content: bytes, filename: str):
        self.content, self.filename, self.size, self._pos = content, filename, len(content), 0

    async def read(self, size: int = -1) -> bytes:
        chunk = self.content[self._pos:] if size < 0 else self.content[self._pos: self._pos + size]
        self._pos += len(chunk)
        return chunk


async def m9_engagement(db, store):
    eng = await m6_engagement(db, store, content=f.render_xml(m9_cases()))
    client = await db.get(Client, eng.client_id)
    gstin = f.synthetic_gstin(client.pan, "27")
    db.add(ClientGstRegistration(firm_id=eng.firm_id, client_id=client.id, gstin=gstin, state_code="27", is_primary=True))
    await db.commit()
    return eng, gstin


def inv(gstin, name, no, day, taxable, igst="0", cgst="0", sgst="0", **kw):
    return {"gstin": gstin, "name": name, "no": no, "date": day, "taxable": taxable, "igst": igst, "cgst": cgst, "sgst": sgst, **kw}


def portal_files(own: str) -> list[tuple[str, str, bytes]]:
    """(kind, filename, content) of every synthetic portal file of the scenario."""
    aug_2b = [inv(S1, "Sunrise Industrial Supplies", "SIP/2025-26/0101", date(2025, 8, 12), "100000", cgst="9000", sgst="9000"),
              inv(S2, "Kaveri Packaging Pvt Ltd", "KP7788", date(2025, 8, 22), "50000", igst="9000"),
              inv(S1, "Sunrise Industrial Supplies", "SIP/2025-26/0107", date(2025, 8, 25), "40000", cgst="3600", sgst="3500"),
              inv(ZE, "Zenith Electricals", "ZE/2025/311", date(2025, 8, 18), "25000", cgst="2250", sgst="2250")]
    sep_2b = [inv(S5, "Shree Ram Caterers", "SRC/55", date(2025, 9, 14), "20000", cgst="500", sgst="500"),
              inv(S6, "Orbit Auto Services", "OAS/9001", date(2025, 9, 18), "15000", cgst="1350", sgst="1350", itc="N", reason="Blocked u/s 17(5)"),
              inv(S2, "Kaveri Packaging Pvt Ltd", "KP-7810", date(2025, 9, 12), "30000", igst="5400")]
    cn = [{"gstin": S1, "name": "Sunrise Industrial Supplies", "no": "CN-31", "date": date(2025, 9, 28), "taxable": "5000", "igst": "0", "cgst": "450", "sgst": "450"}]
    mar_2b = [inv(S2, "Kaveri Packaging Pvt Ltd", "KP-8000", date(2026, 3, 10), "10000", igst="1800")]
    dec_2b = [inv(S1, "Sunrise Industrial Supplies", "SIP/2025-26/0555", date(2026, 3, 20), "60000", cgst="5400", sgst="5400")]
    return [
        ("gstr2b", "2b-082025.xlsx", gstr2b_xlsx(own, "2025-08", aug_2b)), ("gstr2b", "2b-092025.xlsx", gstr2b_xlsx(own, "2025-09", sep_2b, cn)),
        ("gstr2b", "2b-032026.xlsx", gstr2b_xlsx(own, "2026-03", mar_2b)), ("gstr2b", "2b-122026.xlsx", gstr2b_xlsx(own, "2026-12", dec_2b)),
        ("gstr1", "gstr1-082025.xlsx", gstr1_xlsx(own, "2025-08", [inv(C1, "", "INV-2025-26/0001", date(2025, 8, 14), "100000", cgst="9000", sgst="9000"),
                                                                    inv(C2, "", "INV-2025-26/0002", date(2025, 8, 28), "200000", igst="36000", pos="33-Tamil Nadu")],
                                                 [{"taxable": "50000", "cgst": "4500", "sgst": "4500"}])),
        ("gstr1", "gstr1-092025.xlsx", gstr1_xlsx(own, "2025-09", [inv(C1, "", "INV-2025-26/0099", date(2025, 9, 20), "30000", cgst="2700", sgst="2700")])),
        ("gstr3b", "3b-082025.json", gstr3b_json(own, "2025-08", outward=_tax(350000, 36000, 13500, 13500), rcm=_tax(30000, 0, 750, 750),
                                                 itc_other=_tax(0, 9000, 12600, 12600), itc_rcm=_tax(0, 0, 750, 750))),
        ("gstr3b", "3b-092025.json", gstr3b_json(own, "2025-09", outward=_tax(110000, 0, 3000, 3000))),
    ]


async def upload_all(db, store, eng, own):
    out = []
    for kind, name, content in portal_files(own):
        out.append(await portal_service.upload(db, store, eng.firm_id, eng.id, Up(content, name), None, kind=kind))
    return out


async def scenario(db, store, session_factory):
    eng, own = await m9_engagement(db, store)
    await input_service.put_input(db, eng.firm_id, eng.id, "m9.include_2b_periods_after_fy", value=9)  # lets the December 2026 2B in
    uploaded = await upload_all(db, store, eng, own)
    return eng, own, uploaded


async def run_gst(db, session_factory, eng):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=[STAGE]))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def fired(db, run_id) -> dict[str, list[Finding]]:
    out: dict[str, list[Finding]] = {}
    rows = (await db.execute(select(Finding).where(Finding.audit_run_id == run_id, Finding.stage_key == STAGE).order_by(Finding.rule_id, Finding.amount, Finding.fingerprint))).scalars()
    for r in rows:
        out.setdefault(r.rule_id, []).append(r)
    return out


async def matches(db, run_id, kind="itc"):
    rows = (await db.execute(select(M9Match).where(M9Match.audit_run_id == run_id, M9Match.kind == kind))).scalars()
    return {((r.summary["books"] or {}).get("number") or (r.summary["portal"] or {}).get("number")): r for r in rows}


# ----------------------------------------------------------------------------------- uploads
async def test_uploads_are_validated_and_failures_are_kept(db_session, session_factory, file_store, queued):
    eng, own = await m9_engagement(db_session, file_store)
    firm_id, eng_id = eng.firm_id, eng.id
    await input_service.put_input(db_session, firm_id, eng_id, "m9.include_2b_periods_after_fy", value=9)
    files = portal_files(own)
    ok = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(files[0][2], "a.xlsx"), None, kind="gstr2b")
    assert ok["status"] == "parsed" and ok["gstin"] == own and ok["period"] == "2025-08" and ok["row_counts"]["by_section"] == {"B2B": 3 + 1}
    with pytest.raises(ConflictError):  # identical bytes again
        await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(files[0][2], "again.xlsx"), None, kind="gstr2b")

    skeleton = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(tally_style_3b_skeleton(), "GSTR-3B.json"), None, kind="gstr3b")
    assert skeleton["status"] == "failed" and "lacks gstin and ret_period" in skeleton["error"] and "report layout" in skeleton["error"]
    other = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(gstr1_xlsx(f.synthetic_gstin("AAAPZ1234C", "27"), "2025-08", []), "x.xlsx"), None, kind="gstr1")
    assert other["status"] == "failed" and "not a registration of this client" in other["error"]
    late = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(gstr1_xlsx(own, "2027-05", []), "late.xlsx"), None, kind="gstr1")
    assert late["status"] == "failed" and "outside the financial year" in late["error"]
    wrong_kind = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(files[4][2], "g1.xlsx"), None, kind="gstr2b")
    assert wrong_kind["status"] == "failed" and "expected GSTR-2B" in wrong_kind["error"]
    pdf = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(b"%PDF-1.4 not a return", "3b.pdf"), None, kind="gstr3b")
    assert pdf["status"] == "failed" and "m9.gstr3b_manual" in pdf["error"]
    json_2b = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(b'{"gstin": "x"}', "2b.json"), None, kind="gstr2b")
    assert json_2b["status"] == "failed" and "not supported yet" in json_2b["error"]

    newer = gstr2b_xlsx(own, "2025-08", [inv(S1, "Sunrise Industrial Supplies", "SIP/2025-26/0101", date(2025, 8, 12), "100000", cgst="9000", sgst="9000")])
    second = await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(newer, "b.xlsx"), None, kind="gstr2b")
    listing = await portal_service.list_files(db_session, firm_id, eng_id)
    states = {i["portal_file_id"]: (i["status"], i["is_current"]) for i in listing["items"]}
    assert states[ok["portal_file_id"]] == ("superseded", False) and states[second["portal_file_id"]] == ("parsed", True)
    assert listing["coverage"]["gstr2b"]["2025-08"]["portal_file_id"] == second["portal_file_id"] and listing["coverage"]["gstr2b"]["2025-09"] is None
    assert len(listing["periods"]) == 21 and "2026-12" in listing["periods"]
    docs = await portal_service.documents(db_session, firm_id, uuid.UUID(second["portal_file_id"]), "B2B", 100, 0)
    assert docs["total"] == 1 and docs["items"][0]["doc_no"] == "SIP/2025-26/0101"


# ----------------------------------------------------------------------------------- the reconciliation
async def test_itc_matching_tiers_buckets_and_rules(db_session, session_factory, file_store, queued):
    eng, own, uploaded = await scenario(db_session, file_store, session_factory)
    assert all(u["status"] == "parsed" for u in uploaded)
    run = await run_gst(db_session, session_factory, eng)
    m = await matches(db_session, run.id)
    tier = lambda no: (m[no].tier, m[no].bucket)  # noqa: E731
    assert tier("SIP/2025-26/0101") == ("exact", "matched") and tier("KP-7788") == ("normalized", "matched")
    assert tier("SIP/2025-26/0107") == ("amount_differs", "matched_with_differences")
    assert m["SIP/2025-26/0107"].differences["sgst"] == {"books": "3600.00", "portal": "3500.00", "difference": "100.00"}
    assert tier("SIP/2025-26/0120")[1] == "only_in_books" and tier("DC-445")[1] == "only_in_books"
    assert tier("KP-7801") == ("probable", "probable") and m["KP-7801"].summary["portal"]["number"] == "KP-7810"
    assert tier("SRC/55") == ("exact", "matched") and tier("OAS/9001") == ("exact", "matched") and tier("KP-8000") == ("exact", "matched")
    assert tier("SIP/2025-26/0555") == ("exact", "matched") and m["SIP/2025-26/0555"].summary["portal"]["period"] == "2026-12"  # matched to a later 2B
    assert tier("ZE/2025/311")[1] == "only_in_portal" and tier("CN-31")[1] == "only_in_portal"
    assert "MR/771" not in m and "KP-7000" not in m and "SIP/2025-26/0130" not in m  # reverse charge; months with no 2B

    got = await fired(db_session, run.id)
    count = lambda r: len(got.get(r, []))  # noqa: E731
    assert (count("M9.ITC.NOT_IN_2B"), count("M9.ITC.ONLY_IN_2B"), count("M9.ITC.AMOUNT_MISMATCH"), count("M9.ITC.TIME_LIMIT"), count("M9.ITC.RULE37_180_DAYS")) == (2, 2, 1, 2, 4)
    assert (count("M9.ITC.BLOCKED_17_5"), count("M9.ITC.UNAVAILABLE_IN_2B"), count("M9.RCM.NOT_BOOKED"), count("M9.RCM.3B_MISMATCH")) == (2, 1, 1, 0)
    assert (count("M9.OUT.BOOKS_VS_GSTR1"), count("M9.OUT.GSTR1_VS_3B"), count("M9.OUT.ONLY_IN_GSTR1"), count("M9.OUT.ONLY_IN_BOOKS")) == (1, 1, 1, 1)
    assert (count("M9.GSTIN.INVALID_PARTY"), count("M9.GSTIN.TAX_TYPE_MISMATCH"), count("M9.GST.SOURCE_MISSING"), count("M9.C44.REGISTRATION_UNKNOWN"), count("M9.C44.REGISTERED_NO_GST")) == (1, 1, 3, 2, 1)
    limit = {x.severity: x for x in got["M9.ITC.TIME_LIMIT"]}
    prior = limit["high"]  # a prior-year invoice booked on 5 Dec; the one booked ON 30 Nov is not flagged
    assert "SIP/2024-25/0900" in prior.detail and "2025-11-30" in prior.detail and "booked on 2025-12-05" in prior.detail and prior.extra["basis"] == "booking_date_proxy"
    assert "SIP/2024-25/0910" not in " ".join(x.detail for x in got["M9.ITC.TIME_LIMIT"])
    second = limit["medium"]  # appears first in the December 2026 GSTR-2B
    assert "SIP/2025-26/0555" in second.detail and "2026-12" in second.detail and "2026-11-30" in second.detail and "does not prove" in second.detail
    r37 = got["M9.ITC.RULE37_180_DAYS"]
    pick = lambda text: next(x for x in r37 if text in x.detail)  # noqa: E731
    unpaid, late_one, half = pick("SIP/2025-26/0130"), pick("SIP/2025-26/0050"), pick("SIP/2025-26/0055")
    assert "181 days" in unpaid.detail and unpaid.amount == D("3600.00")  # 0131 is exactly 180 days: not flagged
    assert "paid late (193 days" in late_one.detail and late_one.amount == D("3600.00")
    assert half.amount == D("900.00") and half.extra["unpaid_share"] == "0.5000" and "SIP/2025-26/0052" not in " ".join(x.detail for x in r37) and "SIP/2025-26/0131" not in " ".join(x.detail for x in r37)
    assert sum(1 for x in r37 if x.severity == "info") == 1 and "no bill allocation" in next(x for x in r37 if x.severity == "info").detail
    assert all("Requires auditor review" in x.detail or x.rule_id == "M9.GST.SOURCE_MISSING" for xs in got.values() for x in xs)
    missing = {x.title.split(" not")[0]: x for x in got["M9.GST.SOURCE_MISSING"]}
    assert set(missing) == {"GSTR-2B", "GSTR-1", "GSTR-3B"} and "2025-04" in missing["GSTR-1"].detail and "2025-08" not in missing["GSTR-1"].detail


async def test_summary_and_clause44(db_session, session_factory, file_store, queued):
    eng, own, _ = await scenario(db_session, file_store, session_factory)
    run = await run_gst(db_session, session_factory, eng)
    from app.models.m9 import M9Summary

    rows = {(s.scope, s.period): s for s in (await db_session.execute(select(M9Summary).where(M9Summary.audit_run_id == run.id))).scalars()}
    aug, sep = rows[("monthly", "2025-08")].rows, rows[("monthly", "2025-09")].rows
    assert aug["outward"]["books"]["taxable"] == "350000.00" and aug["outward"]["gstr1"]["taxable"] == "350000.00" and aug["outward"]["gstr3b"]["taxable"] == "350000.00"
    assert sep["outward"]["books"]["taxable"] == "80000.00" and sep["outward"]["gstr1"]["taxable"] == "30000.00" and sep["outward"]["gstr3b"]["taxable"] == "110000.00"
    assert aug["rcm"] == {"books": {"tax": "1500.00"}, "gstr3b": {"tax": "1500.00"}} and rows[("monthly", "2025-10")].rows["outward"]["gstr1"] is None
    assert rows[("annual", "FY")].sources == {"gstr1": True, "gstr2b": True, "gstr3b": True, "gstr3b_source": ["file"]}

    c44 = {(r.row_type, r.key): r.data for r in (await db_session.execute(select(M9Clause44).where(M9Clause44.audit_run_id == run.id))).scalars()}
    table = c44[("table", "clause44")]
    assert D(table["total"]) == D("833000.00")
    assert D(table["total"]) == D(table["total_registered"]) + D(table["composition"]) + D(table["unregistered"])
    assert D(table["total_registered"]) == D(table["exempt_nil"]) + D(table["other_registered"])
    # no ledger is listed as exempt, so the registered supplier's voucher without GST stays in "other" and is reported (memo)
    assert D(table["exempt_nil"]) == 0 and D(table["registered_no_gst_unclassified"]) == D("8000.00") and D(table["composition"]) == D("12000.00")
    assert D(table["unregistered_unknown"]) == D("13000.00") and D(table["unregistered"]) == D("68000.00") and D(table["other_registered"]) == D("753000.00")
    salaries = next(d for (t, _k), d in c44.items() if t == "excluded" and d["ledger"] == "Salaries")
    bad = next(d for (t, _k), d in c44.items() if t == "excluded" and d["ledger"] == "Bad Debts")
    assert salaries["amount"] == "50000.00" and bad["amount"] == "4000.00" and "out_of_scope" in salaries["reason"] + bad["reason"] or "not a supply" in bad["reason"]
    assert any(d["registration_type"] == "composition" for (t, _k), d in c44.items() if t == "party")


# ----------------------------------------------------------------------------------- decisions and staleness
async def test_probable_pairs_need_a_decision_and_changes_make_the_stage_stale(db_session, session_factory, file_store, queued):
    eng, own, _ = await scenario(db_session, file_store, session_factory)
    firm_id, eng_id = eng.firm_id, eng.id
    first = await run_gst(db_session, session_factory, eng)
    probable = (await matches(db_session, first.id))["KP-7801"]
    books_key, portal_key = probable.books_key, probable.portal_key
    assert probable.bucket == "probable" and probable.decision_applied is None

    engagement = await db_session.get(Engagement, eng_id)
    assert not {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}[STAGE].stale
    await portal_service.decide(db_session, firm_id, eng_id, None, {"kind": "itc", "books_key": books_key, "portal_key": portal_key, "decision": "accept", "note": "same bill"})
    assert {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}[STAGE].stale  # decisions are frozen with the run
    second = await run_gst(db_session, session_factory, eng)
    accepted = (await matches(db_session, second.id))["KP-7801"]
    assert (accepted.tier, accepted.bucket, accepted.decision_applied) == ("probable", "matched_with_differences", "accept")

    await portal_service.decide(db_session, firm_id, eng_id, None, {"kind": "itc", "books_key": books_key, "portal_key": portal_key, "decision": "reject"})
    third = await run_gst(db_session, session_factory, eng)
    m3 = await matches(db_session, third.id)
    assert m3["KP-7801"].bucket == "only_in_books" and m3["KP-7810"].bucket == "only_in_portal"  # a rejected pair is never offered again

    # a newer file for the same return supersedes the older one and so changes the digest
    newer = gstr2b_xlsx(own, "2025-09", [inv(S5, "Shree Ram Caterers", "SRC/55", date(2025, 9, 14), "20000", cgst="500", sgst="500")])
    await portal_service.upload(db_session, file_store, firm_id, eng_id, Up(newer, "sep-v2.xlsx"), None, kind="gstr2b")
    assert {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}[STAGE].stale
    assert len((await db_session.execute(select(PortalFile).where(PortalFile.engagement_id == eng_id, PortalFile.status == "superseded"))).scalars().all()) == 1
    assert (await db_session.execute(select(PortalDocument.id).limit(1))).first() is not None


async def test_exempt_ledger_input_moves_expenditure_to_the_exempt_column(db_session, session_factory, file_store, queued):
    eng, own, _ = await scenario(db_session, file_store, session_factory)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m9.clause44_exempt_ledgers", value=[{"ledger_name": "books and periodicals"}])
    run = await run_gst(db_session, session_factory, eng)
    table = next(r.data for r in (await db_session.execute(select(M9Clause44).where(M9Clause44.audit_run_id == run.id))).scalars() if r.row_type == "table")
    assert D(table["exempt_nil"]) == D("8000.00") and D(table["other_registered"]) == D("745000.00") and D(table["registered_no_gst_unclassified"]) == 0
    assert "M9.C44.REGISTERED_NO_GST" not in await fired(db_session, run.id)
