"""Engagement creation under a client, profile, members, readiness, T12 list endpoints."""
import uuid
from pathlib import Path

import pytest

from app.ingestion.pipeline import run_ingestion_pipeline
from tests import factories as f

pytestmark = pytest.mark.db
API = "/api/v1"
GOLDEN = Path(__file__).resolve().parents[1] / "golden_files"


async def new_client(api, **over):
    body = {"pan": "ABCFX1234F", "constitution": "partnership_firm", "name": "X Traders", "state_code": "27",
            "gst_registration_status": "registered", "commencement_date": "2015-06-01"}
    r = await api.post(f"{API}/clients", json={**body, **over})
    assert r.status_code == 201, r.text
    return r.json()


async def new_engagement(api, client_id, **body):
    r = await api.post(f"{API}/clients/{client_id}/engagements", json=body or {"fy_label": "2025-26"})
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- engagement under a client
async def test_engagement_from_fy_label(api_client):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2025-26")
    assert (e["fy_start"], e["fy_end"], e["assessment_year"]) == ("2025-04-01", "2026-03-31", "2026-27")
    assert (e["fy_label"], e["rule_pack"], e["status"]) == ("2025-26", "it1961", "active")
    assert e["firm_id"] == str(api_client.default_firm_id)


async def test_engagement_errors(api_client):
    c = await new_client(api_client)
    cid = c["id"]
    for body, code in (
        ({"fy_label": "2025-27"}, "FY_INVALID"),
        ({"fy_label": "2025-26", "assessment_year": "2025-26"}, "AY_MISMATCH"),
        ({"fy_start": "2025-04-01", "fy_end": "2026-02-28"}, "FY_INVALID"),
        ({}, "FY_INVALID"),
    ):
        r = await api_client.post(f"{API}/clients/{cid}/engagements", json=body)
        assert r.status_code == 422 and r.json()["errors"][0]["code"] == code, body
    await new_engagement(api_client, cid, fy_label="2025-26")
    dup = await api_client.post(f"{API}/clients/{cid}/engagements", json={"fy_label": "2025-26"})
    assert dup.status_code == 409


async def test_new_business_late_start_and_commencement(api_client):
    c = await new_client(api_client, pan="ABCPX1234F", constitution="individual", commencement_date="2025-08-01")
    bad = await api_client.post(f"{API}/clients/{c['id']}/engagements", json={"fy_start": "2025-07-15", "fy_end": "2026-03-31"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["code"] == "FY_INVALID"
    ok = await api_client.post(f"{API}/clients/{c['id']}/engagements", json={"fy_start": "2025-08-10", "fy_end": "2026-03-31"})
    assert ok.status_code == 201 and ok.json()["fy_start"] == "2025-08-10" and ok.json()["fy_label"] == "2025-26"


async def test_it2025_rule_pack_for_fy_2026_27(api_client):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2026-27")
    assert e["rule_pack"] == "it2025" and e["assessment_year"] == "2027-28"


async def test_list_engagements_paged_newest_first(api_client):
    c = await new_client(api_client)
    for label in ("2023-24", "2024-25", "2025-26"):
        await new_engagement(api_client, c["id"], fy_label=label)
    page = (await api_client.get(f"{API}/clients/{c['id']}/engagements?limit=2")).json()
    assert page["total"] == 3 and [e["fy_label"] for e in page["items"]] == ["2025-26", "2024-25"]
    detail = (await api_client.get(f"{API}/clients/{c['id']}")).json()
    assert [e["fy_label"] for e in detail["engagements"]] == ["2025-26", "2024-25", "2023-24"]


async def test_m1_engagement_endpoint_uses_shared_rules(api_client):
    c = await new_client(api_client)
    r = await api_client.post(f"{API}/engagements", json={"client_id": c["id"], "fy_start": "2024-04-01",
                                                          "fy_end": "2025-03-31", "assessment_year": "2025-26"})
    assert r.status_code == 201 and r.json()["fy_label"] == "2024-25" and r.json()["rule_pack"] == "it1961"
    assert (await api_client.post(f"{API}/engagements", json={"client_id": c["id"], "fy_start": "2024-04-01",
                                                              "fy_end": "2025-03-31", "assessment_year": "2025-26"})).status_code == 409
    assert (await api_client.post(f"{API}/engagements", json={"client_id": c["id"], "fy_start": "2023-04-01",
                                                              "fy_end": "2024-03-30", "assessment_year": "2024-25"})).status_code == 422
    assert (await api_client.post(f"{API}/engagements", json={"client_id": c["id"], "fy_start": "2023-04-01",
                                                              "fy_end": "2024-03-31", "assessment_year": "2023-24"})).status_code == 422


# ---------------------------------------------------------------- profile
async def test_profile_defaults_then_upsert(api_client):
    e = await new_engagement(api_client, (await new_client(api_client))["id"])
    url = f"{API}/engagements/{e['id']}/profile"
    default = (await api_client.get(url)).json()
    assert default["activity_type"] == "unknown" and default["declared_turnover"] is None
    assert default["engagement_id"] == e["id"] and default["updated_at"] is None

    body = {"activity_type": "business", "cash_receipts_within_limit": "yes", "cash_payments_within_limit": "unknown",
            "presumptive_scheme": "none", "audited_under_other_law": "no", "tax_regime_opted": "not_applicable",
            "income_exceeds_basic_exemption": "yes", "declared_turnover": "12500000.00"}
    r = await api_client.put(url, json=body)
    assert r.status_code == 200
    saved = r.json()
    assert saved["declared_turnover"] == "12500000.00" and saved["updated_at"] and saved["activity_type"] == "business"
    assert (await api_client.get(url)).json()["cash_receipts_within_limit"] == "yes"
    # PUT replaces: omitted fields go back to defaults
    r = await api_client.put(url, json={"activity_type": "profession", "profession_category": "legal"})
    assert r.json()["declared_turnover"] is None and r.json()["audited_under_other_law"] == "unknown"


async def test_profile_validation(api_client):
    e = await new_engagement(api_client, (await new_client(api_client))["id"])
    url = f"{API}/engagements/{e['id']}/profile"
    r = await api_client.put(url, json={"audited_under_other_law": "yes"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "other_law_name"
    ok = await api_client.put(url, json={"audited_under_other_law": "yes", "other_law_name": "LLP Act 2008",
                                         "other_audit_report_date": "2026-05-01"})
    assert ok.status_code == 200 and ok.json()["other_audit_report_date"] == "2026-05-01"
    assert (await api_client.put(url, json={"activity_type": "nonsense"})).status_code == 422
    assert (await api_client.put(url, json={"declared_turnover": "-1"})).status_code == 422
    assert (await api_client.get(f"{API}/engagements/{uuid.uuid4()}/profile")).status_code == 404


# ---------------------------------------------------------------- members
async def test_members_crud(api_client):
    e = await new_engagement(api_client, (await new_client(api_client))["id"])
    base = f"{API}/engagements/{e['id']}/members"
    r = await api_client.post(base, json={"name": "Partner A", "pan": "abcpx1111a", "role": "partner",
                                          "profit_share_pct": "50", "is_working_partner": True,
                                          "capital_interest_rate_per_deed": "12", "capital_ledger_name": "Partner A Capital"})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["pan"] == "ABCPX1111A" and m["profit_share_pct"] == "50.0000" and m["capital_interest_rate_per_deed"] == "12.0000"
    # a company may be a partner: PAN format only
    assert (await api_client.post(base, json={"name": "B Ltd", "pan": "ABCCX2222B", "role": "partner"})).status_code == 201
    bad = await api_client.post(base, json={"name": "C", "pan": "123", "role": "partner"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["code"] == "PAN_FORMAT"
    assert (await api_client.post(base, json={"name": "C", "role": "boss"})).status_code == 422
    assert (await api_client.post(base, json={"name": "C", "role": "partner", "profit_share_pct": "101"})).status_code == 422

    assert len((await api_client.get(base)).json()) == 2
    r = await api_client.patch(f"{API}/engagement-members/{m['id']}", json={"profit_share_pct": "60.5", "left_on": "2026-01-01"})
    assert r.status_code == 200 and r.json()["profit_share_pct"] == "60.5000" and r.json()["left_on"] == "2026-01-01"
    assert (await api_client.patch(f"{API}/engagement-members/{m['id']}", json={"pan": "bad"})).status_code == 422
    assert (await api_client.delete(f"{API}/engagement-members/{m['id']}")).status_code == 204
    assert len((await api_client.get(base)).json()) == 1
    assert (await api_client.delete(f"{API}/engagement-members/{m['id']}")).status_code == 404


async def test_member_delete_blocked_once_audit_runs_exist(api_client, monkeypatch):
    from app.services import onboarding_service

    e = await new_engagement(api_client, (await new_client(api_client))["id"])
    m = (await api_client.post(f"{API}/engagements/{e['id']}/members", json={"name": "P", "role": "partner"})).json()

    async def yes(db, engagement_id):
        return True

    monkeypatch.setattr(onboarding_service, "has_audit_runs", yes)  # M3 will provide the real answer
    r = await api_client.delete(f"{API}/engagement-members/{m['id']}")
    assert r.status_code == 409 and "audit run" in r.json()["detail"]


async def test_members_and_profile_cross_firm_404(api_client, db_session):
    e = await new_engagement(api_client, (await new_client(api_client))["id"])
    m = (await api_client.post(f"{API}/engagements/{e['id']}/members", json={"name": "P", "role": "partner"})).json()
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    h = {"X-Firm-Id": str(other.id)}
    assert (await api_client.get(f"{API}/engagements/{e['id']}/members", headers=h)).status_code == 404
    assert (await api_client.get(f"{API}/engagements/{e['id']}/profile", headers=h)).status_code == 404
    assert (await api_client.get(f"{API}/engagements/{e['id']}/readiness", headers=h)).status_code == 404
    assert (await api_client.patch(f"{API}/engagement-members/{m['id']}", json={"name": "x"}, headers=h)).status_code == 404
    assert (await api_client.delete(f"{API}/engagement-members/{m['id']}", headers=h)).status_code == 404


# ---------------------------------------------------------------- readiness end-to-end
def by_key(readiness):
    return {i["key"]: i for i in readiness["items"]}


async def test_readiness_progresses_to_ready_after_ingestion(api_client, db_session, file_store):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2024-25")
    url = f"{API}/engagements/{e['id']}/readiness"

    r = (await api_client.get(url)).json()
    assert r["ready_for_audit"] is False
    k = by_key(r)
    assert [i["key"] for i in r["items"]] == ["client_valid", "client_scope", "gst_status", "members", "member_shares",
                                              "profile", "snapshot_active", "warnings_dispositioned"]
    assert k["client_valid"]["status"] == "ok"
    assert k["members"]["status"] == "missing" and "at least 2 partners" in k["members"]["message"]
    assert k["profile"]["status"] == "missing" and k["snapshot_active"]["status"] == "missing"
    assert k["gst_status"]["status"] == "warning" and k["gst_status"]["blocking"] is False

    # members
    for name, share in (("A", "60"), ("B", "30")):
        await api_client.post(f"{API}/engagements/{e['id']}/members", json={"name": name, "role": "partner", "profit_share_pct": share})
    k = by_key((await api_client.get(url)).json())
    assert k["members"]["status"] == "ok" and k["member_shares"]["status"] == "warning" and "90" in k["member_shares"]["message"]
    await api_client.patch(f"{API}/engagement-members/{(await api_client.get(f'{API}/engagements/{e['id']}/members')).json()[1]['id']}",
                           json={"profit_share_pct": "40"})
    assert by_key((await api_client.get(url)).json())["member_shares"]["status"] == "ok"

    # gst + profile
    await api_client.post(f"{API}/clients/{c['id']}/gst-registrations", json={"gstin": f.synthetic_gstin("ABCFX1234F")})
    await api_client.put(f"{API}/engagements/{e['id']}/profile", json={"activity_type": "business", "audited_under_other_law": "no"})
    k = by_key((await api_client.get(url)).json())
    assert k["profile"]["status"] == "ok" and k["gst_status"]["status"] == "ok"

    # ingest minimal_valid (clean) -> snapshot exists but is not active yet
    content = (GOLDEN / "minimal_valid.xml").read_bytes()
    up = await api_client.post(f"{API}/engagements/{e['id']}/uploads", files={"file": ("t.xml", content)})
    job_id = (await api_client.post(f"{API}/uploads/{up.json()['file_id']}/ingest", json={})).json()["job_id"]
    await run_ingestion_pipeline(uuid.UUID(job_id), db_session, file_store)
    assert by_key((await api_client.get(url)).json())["snapshot_active"]["status"] == "missing"

    snap = (await api_client.get(f"{API}/engagements/{e['id']}/snapshots")).json()[0]
    assert (await api_client.post(f"{API}/snapshots/{snap['id']}/activate")).status_code == 200
    final = (await api_client.get(url)).json()
    assert final["ready_for_audit"] is True, final
    assert by_key(final)["snapshot_active"]["status"] == "ok"


async def test_readiness_blocks_on_undispositioned_warnings(api_client, db_session, file_store):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2024-25")
    up = await api_client.post(f"{API}/engagements/{e['id']}/uploads", files={"file": ("t.xml", f.render_xml(f.out_of_period()))})
    job_id = (await api_client.post(f"{API}/uploads/{up.json()['file_id']}/ingest", json={})).json()["job_id"]
    await run_ingestion_pipeline(uuid.UUID(job_id), db_session, file_store)
    snap = (await api_client.get(f"{API}/engagements/{e['id']}/snapshots")).json()[0]
    assert snap["status"] == "ready_with_warnings"
    await api_client.post(f"{API}/snapshots/{snap['id']}/activate")

    url = f"{API}/engagements/{e['id']}/readiness"
    k = by_key((await api_client.get(url)).json())
    assert k["warnings_dispositioned"]["status"] == "missing" and "1 ingestion warning" in k["warnings_dispositioned"]["message"]
    issue = (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?severity=warning")).json()[0]
    await api_client.post(f"{API}/ingestion-issues/{issue['id']}/disposition", json={"disposition": "acknowledged"})
    assert by_key((await api_client.get(url)).json())["warnings_dispositioned"]["status"] == "ok"


@pytest.mark.parametrize("constitution, pan, roles, expect_ok, fragment", [
    ("huf", "ABCHX1234F", [], False, "exactly 1 karta"),
    ("huf", "ABCHX1234F", ["karta"], True, ""),
    ("huf", "ABCHX1234F", ["karta", "karta"], False, "exactly 1 karta"),
    ("llp", "ABCFX1234F", ["partner", "partner"], False, "designated partner"),
    ("llp", "ABCFX1234F", ["designated_partner", "designated_partner"], True, ""),
    ("aop", "ABCAX1234F", ["member"], False, "at least 2 members"),
    ("boi", "ABCBX1234F", ["member", "member"], True, ""),
    ("trust", "ABCTX1234F", [], False, "at least 1 trustee"),
    ("trust", "ABCTX1234F", ["trustee"], True, ""),
    ("individual", "ABCPX1234F", [], True, ""),
    ("ajp", "ABCJX1234F", [], True, ""),
])
async def test_members_rule_per_constitution(api_client, constitution, pan, roles, expect_ok, fragment):
    extra = {"llpin": "AAB-1234"} if constitution == "llp" else {}
    c = await new_client(api_client, pan=pan, constitution=constitution, **extra)
    e = await new_engagement(api_client, c["id"])
    for i, role in enumerate(roles):
        await api_client.post(f"{API}/engagements/{e['id']}/members", json={"name": f"M{i}", "role": role})
    item = by_key((await api_client.get(f"{API}/engagements/{e['id']}/readiness")).json())["members"]
    assert (item["status"] == "ok") is expect_ok, item
    assert fragment in item["message"]


async def test_readiness_flags_legacy_client_and_12ab_trust(api_client, db_session):
    firm = await f.default_firm(db_session)
    legacy = await f.make_client(db_session, firm, pan="ABCFX7777A")
    legacy.onboarding_status = "legacy"
    eng = await f.make_engagement(db_session, firm, legacy)
    k = by_key((await api_client.get(f"{API}/engagements/{eng.id}/readiness")).json())
    assert k["client_valid"]["status"] == "missing" and "re-validate" in k["client_valid"]["message"]

    trust = await new_client(api_client, pan="ABCTX9999Z", constitution="trust", is_registered_12ab=True)
    e = await new_engagement(api_client, trust["id"])
    k = by_key((await api_client.get(f"{API}/engagements/{e['id']}/readiness")).json())
    assert k["client_scope"]["status"] == "missing" and "10B" in k["client_scope"]["message"]
    assert (await api_client.get(f"{API}/engagements/{e['id']}/readiness")).json()["ready_for_audit"] is False


# ---------------------------------------------------------------- T12: upload / job listings, firm scoping of M1 routes
async def test_upload_and_job_listing(api_client, db_session, file_store):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2024-25")
    base = f"{API}/engagements/{e['id']}"
    empty = (await api_client.get(f"{base}/uploads")).json()
    assert empty == {"items": [], "total": 0, "limit": 50, "offset": 0}

    up1 = (await api_client.post(f"{base}/uploads", files={"file": ("one.xml", (GOLDEN / "minimal_valid.xml").read_bytes())})).json()
    up2 = (await api_client.post(f"{base}/uploads", files={"file": ("two.xml", b"<ENVELOPE/>")})).json()
    job = (await api_client.post(f"{API}/uploads/{up1['file_id']}/ingest", json={})).json()["job_id"]
    await run_ingestion_pipeline(uuid.UUID(job), db_session, file_store)

    page = (await api_client.get(f"{base}/uploads")).json()
    assert page["total"] == 2
    items = {i["filename"]: i for i in page["items"]}
    assert items["one.xml"]["file_id"] == up1["file_id"] and items["one.xml"]["size_bytes"] == up1["size_bytes"]
    assert items["one.xml"]["latest_job"] == {"id": job, "status": "completed", "gate_result": "pass"}
    assert items["one.xml"]["status"] == "ingested" and items["two.xml"]["latest_job"] is None
    assert [i["filename"] for i in (await api_client.get(f"{base}/uploads?limit=1")).json()["items"]] == ["two.xml"]

    jobs = (await api_client.get(f"{base}/ingestion-jobs")).json()
    assert jobs["total"] == 1 and jobs["items"][0]["id"] == job and jobs["items"][0]["gate_result"] == "pass"
    assert (await api_client.get(f"{base}/uploads?limit=0")).status_code == 422
    assert up2["file_id"]


async def test_m1_routes_are_firm_scoped(api_client, db_session, file_store):
    c = await new_client(api_client)
    e = await new_engagement(api_client, c["id"], fy_label="2024-25")
    up = (await api_client.post(f"{API}/engagements/{e['id']}/uploads", files={"file": ("a.xml", (GOLDEN / "minimal_valid.xml").read_bytes())})).json()
    job = (await api_client.post(f"{API}/uploads/{up['file_id']}/ingest", json={})).json()["job_id"]
    await run_ingestion_pipeline(uuid.UUID(job), db_session, file_store)
    snap = (await api_client.get(f"{API}/engagements/{e['id']}/snapshots")).json()[0]["id"]

    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    h = {"X-Firm-Id": str(other.id)}
    eid = e["id"]
    for method, path, kw in (
        ("get", f"/engagements/{eid}", {}), ("get", f"/engagements/{eid}/snapshots", {}),
        ("get", f"/engagements/{eid}/uploads", {}), ("get", f"/engagements/{eid}/ingestion-jobs", {}),
        ("post", f"/engagements/{eid}/uploads", {"files": {"file": ("a", b"x")}}),
        ("post", f"/uploads/{up['file_id']}/ingest", {"json": {}}),
        ("get", f"/ingestion-jobs/{job}", {}), ("get", f"/ingestion-jobs/{job}/report", {}),
        ("get", f"/ingestion-jobs/{job}/issues", {}), ("post", f"/snapshots/{snap}/activate", {}),
        ("get", f"/snapshots/{snap}/diff/{snap}", {}),
        ("post", "/engagements", {"json": {"client_id": c["id"], "fy_start": "2023-04-01", "fy_end": "2024-03-31", "assessment_year": "2024-25"}}),
    ):
        r = await getattr(api_client, method)(API + path, headers=h, **kw)
        assert r.status_code == 404, (method, path, r.status_code)
    # still reachable by the owning firm
    assert (await api_client.get(f"{API}/ingestion-jobs/{job}")).status_code == 200
    assert (await api_client.get(f"{API}/engagements/{eid}/snapshots", headers={})).status_code == 200
