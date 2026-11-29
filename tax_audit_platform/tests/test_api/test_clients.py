"""M2 client + GST registration API tests (needs PostgreSQL)."""
import uuid

import pytest

from tests import factories as f

pytestmark = pytest.mark.db
API = "/api/v1"

BODY = {
    "pan": "ABCFX1234F", "constitution": "partnership_firm", "name": "X Traders", "state_code": "27",
    "gst_registration_status": "registered", "commencement_date": "2015-06-01",
    "address": {"line1": "1 MG Road", "city": "Pune", "state_code": "27", "pincode": "411001"},
}


async def create(client, **over):
    return await client.post(f"{API}/clients", json={**BODY, **over})


async def test_create_client_normalises_and_derives(api_client):
    r = await create(api_client, pan=" abcfx 1234f ")
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["pan"] == "ABCFX1234F" and c["pan_holder_type"] == "F"
    assert c["onboarding_status"] == "complete" and c["needs_revalidation"] is False
    assert c["firm_id"] == str(api_client.default_firm_id) and c["lookup_source"] == "manual"


async def test_incomplete_client_is_draft(api_client):
    r = await api_client.post(f"{API}/clients", json={"pan": "ABCPX1234F", "constitution": "individual", "name": "A"})
    assert r.status_code == 201 and r.json()["onboarding_status"] == "draft"


async def test_duplicate_pan_409_and_archived_pan_reusable(api_client):
    first = (await create(api_client)).json()
    r = await create(api_client)
    assert r.status_code == 409 and "PAN" in r.json()["detail"]
    assert (await api_client.post(f"{API}/clients/{first['id']}/archive")).status_code == 200
    assert (await create(api_client)).status_code == 201  # live-PAN uniqueness only


async def test_same_pan_allowed_in_another_firm(api_client, db_session):
    assert (await create(api_client)).status_code == 201
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    r = await api_client.post(f"{API}/clients", json=BODY, headers={"X-Firm-Id": str(other.id)})
    assert r.status_code == 201


async def test_company_pan_rejected_with_codes(api_client):
    r = await create(api_client, pan="ABCCX1234F", constitution="individual")
    assert r.status_code == 422
    assert [e["code"] for e in r.json()["errors"]] == ["PAN_COMPANY_NOT_SUPPORTED"]
    assert r.json()["errors"][0]["field"] == "pan"


async def test_all_validation_errors_returned_together(api_client):
    r = await create(api_client, pan="ABCPX1234F", constitution="llp", state_code="99X", llpin=None)
    assert r.status_code == 422
    codes = {e["code"] for e in r.json()["errors"]}
    assert codes == {"CONSTITUTION_PAN_MISMATCH", "LLPIN_FORMAT", "GSTIN_STATE_CODE"}


async def test_llp_needs_llpin(api_client):
    ok = await create(api_client, pan="ABCFX1234F", constitution="llp", llpin="aab-1234")
    assert ok.status_code == 201 and ok.json()["llpin"] == "AAB-1234"


async def test_request_shape_errors_use_fastapi_array(api_client):
    r = await api_client.post(f"{API}/clients", json={"pan": "x"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], list)


async def test_get_detail_list_search_and_paging(api_client):
    a = (await create(api_client, pan="ABCFX1111A", name="Alpha Traders")).json()
    await create(api_client, pan="ABCPX2222B", constitution="individual", name="Beta")
    await create(api_client, pan="ABCPX3333C", constitution="individual", name="Gamma")

    page = (await api_client.get(f"{API}/clients?limit=2&offset=0")).json()
    assert page["total"] == 3 and len(page["items"]) == 2 and page["limit"] == 2
    assert [c["name"] for c in (await api_client.get(f"{API}/clients?search=alp")).json()["items"]] == ["Alpha Traders"]
    assert [c["pan"] for c in (await api_client.get(f"{API}/clients?search=abcpx22")).json()["items"]] == ["ABCPX2222B"]
    assert (await api_client.get(f"{API}/clients?status=archived")).json()["total"] == 0
    assert (await api_client.get(f"{API}/clients?status=bogus")).status_code == 422
    assert (await api_client.get(f"{API}/clients?limit=501")).status_code == 422

    d = (await api_client.get(f"{API}/clients/{a['id']}")).json()
    assert d["gst_registrations"] == [] and d["engagements"] == [] and d["name"] == "Alpha Traders"


async def test_cross_firm_access_is_404(api_client, db_session):
    c = (await create(api_client)).json()
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    h = {"X-Firm-Id": str(other.id)}
    for method, path in (
        ("get", f"/clients/{c['id']}"), ("patch", f"/clients/{c['id']}"), ("post", f"/clients/{c['id']}/archive"),
        ("get", f"/clients/{c['id']}/gst-registrations"), ("get", f"/clients/{c['id']}/engagements"),
    ):
        r = await getattr(api_client, method)(API + path, headers=h, **({"json": {}} if method == "patch" else {}))
        assert r.status_code == 404, path
    assert (await api_client.get(f"{API}/clients", headers=h)).json()["total"] == 0


async def test_patch_rules(api_client, db_session):
    c = (await create(api_client)).json()
    r = await api_client.patch(f"{API}/clients/{c['id']}", json={"name": "X Traders & Co", "trade_name": "XT"})
    assert r.status_code == 200 and r.json()["name"] == "X Traders & Co" and r.json()["updated_at"]
    # constitution change is re-validated against the PAN
    bad = await api_client.patch(f"{API}/clients/{c['id']}", json={"constitution": "individual"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["code"] == "CONSTITUTION_PAN_MISMATCH"
    assert (await api_client.patch(f"{API}/clients/{c['id']}", json={"constitution": "llp", "llpin": "AAB-1234"})).status_code == 200
    # PAN may change until an engagement exists...
    assert (await api_client.patch(f"{API}/clients/{c['id']}", json={"pan": "ABCFX9999Z"})).json()["pan"] == "ABCFX9999Z"
    eng = await api_client.post(f"{API}/clients/{c['id']}/engagements", json={"fy_label": "2025-26"})
    assert eng.status_code == 201
    # ...and not afterwards
    r = await api_client.patch(f"{API}/clients/{c['id']}", json={"pan": "ABCFX8888Z"})
    assert r.status_code == 409 and "engagement" in r.json()["detail"]
    # same PAN value is fine
    assert (await api_client.patch(f"{API}/clients/{c['id']}", json={"pan": "abcfx9999z"})).status_code == 200


async def test_patch_pan_to_another_clients_pan_409(api_client):
    await create(api_client, pan="ABCFX1111A")
    b = (await create(api_client, pan="ABCFX2222B")).json()
    assert (await api_client.patch(f"{API}/clients/{b['id']}", json={"pan": "ABCFX1111A"})).status_code == 409


async def test_legacy_client_flagged_and_upgradable(api_client, db_session):
    firm = await f.default_firm(db_session)
    legacy = await f.make_client(db_session, firm, pan="ABCFX7777A")  # M1-style row (constitution 'company')
    legacy.onboarding_status = "legacy"
    await db_session.commit()

    got = (await api_client.get(f"{API}/clients/{legacy.id}")).json()
    assert got["needs_revalidation"] is True and got["onboarding_status"] == "legacy"
    # a rename alone does not pretend the identity is valid
    r = await api_client.patch(f"{API}/clients/{legacy.id}", json={"name": "Renamed"})
    assert r.status_code == 200 and r.json()["onboarding_status"] == "draft"
    # fixing the constitution + state upgrades it
    r = await api_client.patch(f"{API}/clients/{legacy.id}", json={"constitution": "partnership_firm", "state_code": "27"})
    assert r.status_code == 200 and r.json()["onboarding_status"] == "complete"
    # touching an invalid identity field is rejected
    r = await api_client.patch(f"{API}/clients/{legacy.id}", json={"constitution": "company"})
    assert r.status_code == 422


async def test_archive(api_client):
    c = (await create(api_client)).json()
    r = await api_client.post(f"{API}/clients/{c['id']}/archive")
    assert r.json()["onboarding_status"] == "archived" and r.json()["archived_at"]
    assert (await api_client.post(f"{API}/clients/{c['id']}/archive")).status_code == 200  # idempotent
    assert (await api_client.patch(f"{API}/clients/{c['id']}", json={"name": "z"})).status_code == 409
    assert (await api_client.post(f"{API}/clients/{c['id']}/engagements", json={"fy_label": "2025-26"})).status_code == 409


# ---------------------------------------------------------------- GST registrations
def gst(pan="ABCFX1234F", state="27", entity="1"):
    return f.synthetic_gstin(pan, state, entity)


async def test_add_list_and_patch_gstin(api_client):
    c = (await create(api_client)).json()
    r = await api_client.post(f"{API}/clients/{c['id']}/gst-registrations", json={"gstin": gst().lower(), "is_primary": True})
    assert r.status_code == 201, r.text
    reg = r.json()
    assert reg["gstin"] == gst() and reg["state_code"] == "27" and reg["is_primary"] and reg["source"] == "manual"

    second = (await api_client.post(f"{API}/clients/{c['id']}/gst-registrations",
                                    json={"gstin": gst(state="29"), "is_primary": True})).json()
    listing = (await api_client.get(f"{API}/clients/{c['id']}/gst-registrations")).json()
    assert {x["gstin"]: x["is_primary"] for x in listing} == {gst(): False, gst(state="29"): True}

    r = await api_client.patch(f"{API}/gst-registrations/{reg['id']}", json={"status": "cancelled", "cancelled_from": "2025-09-30"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["updated_at"]
    r = await api_client.patch(f"{API}/gst-registrations/{second['id']}", json={"status": "cancelled"})
    assert r.status_code == 422  # cancelled needs a date
    detail = (await api_client.get(f"{API}/clients/{c['id']}")).json()
    assert len(detail["gst_registrations"]) == 2


async def test_gstin_validation_failures_and_duplicates(api_client):
    c = (await create(api_client)).json()
    url = f"{API}/clients/{c['id']}/gst-registrations"
    r = await api_client.post(url, json={"gstin": gst(pan="ABCFX9999Z")})
    assert r.status_code == 422 and [e["code"] for e in r.json()["errors"]] == ["GSTIN_PAN_MISMATCH"]
    r = await api_client.post(url, json={"gstin": "27ABCFX1234F1ZX"})
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "GSTIN_CHECKSUM"
    assert (await api_client.post(url, json={"gstin": gst()})).status_code == 201
    assert (await api_client.post(url, json={"gstin": gst()})).status_code == 409
    assert (await api_client.post(url, json={"gstin": gst(), "status": "cancelled"})).status_code == 422


async def test_gst_registration_cross_firm_404(api_client, db_session):
    c = (await create(api_client)).json()
    reg = (await api_client.post(f"{API}/clients/{c['id']}/gst-registrations", json={"gstin": gst()})).json()
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    r = await api_client.patch(f"{API}/gst-registrations/{reg['id']}", json={"trade_name": "x"}, headers={"X-Firm-Id": str(other.id)})
    assert r.status_code == 404
    assert (await api_client.patch(f"{API}/gst-registrations/{uuid.uuid4()}", json={})).status_code == 404


async def test_audit_events_mask_identifiers(api_client, db_session):
    from sqlalchemy import select

    from app.models.audit import AuditEvent

    c = (await create(api_client)).json()
    await api_client.post(f"{API}/clients/{c['id']}/gst-registrations", json={"gstin": gst()})
    events = (await db_session.execute(select(AuditEvent))).scalars().all()
    blob = " ".join(str(e.detail) for e in events)
    assert "ABCFX1234F" not in blob and gst() not in blob
    assert "ABCFX****F" in blob
