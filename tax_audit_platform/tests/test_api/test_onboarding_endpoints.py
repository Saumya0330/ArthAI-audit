"""Validation / lookup / reference endpoints, firm context, CORS (needs PostgreSQL for the firm lookup)."""
import uuid

import pytest

from tests import factories as f

pytestmark = pytest.mark.db
API = "/api/v1"


async def test_pan_validate_ok_and_normalises(api_client):
    r = await api_client.post(f"{API}/onboarding/pan/validate", json={"pan": "abcfx1234f"})
    assert r.status_code == 200
    assert r.json() == {"valid": True, "normalized": "ABCFX1234F", "holder_type": "F",
                        "allowed_constitutions": ["partnership_firm", "llp"], "errors": [], "warnings": []}


async def test_pan_validate_company_is_200_with_error(api_client):
    r = await api_client.post(f"{API}/onboarding/pan/validate", json={"pan": "ABCCX1234F"})
    body = r.json()
    assert r.status_code == 200 and body["valid"] is False
    assert body["errors"][0]["code"] == "PAN_COMPANY_NOT_SUPPORTED" and "non-corporate" in body["errors"][0]["message"]


async def test_pan_validate_with_constitution(api_client):
    r = await api_client.post(f"{API}/onboarding/pan/validate", json={"pan": "ABCPX1234F", "constitution": "llp"})
    assert r.json()["errors"][0]["code"] == "CONSTITUTION_PAN_MISMATCH"
    assert (await api_client.post(f"{API}/onboarding/pan/validate", json={})).json()["errors"][0]["code"] == "PAN_FORMAT"


async def test_gstin_validate(api_client):
    g = f.synthetic_gstin("ABCFX1234F")
    r = (await api_client.post(f"{API}/onboarding/gstin/validate", json={"gstin": g.lower(), "pan": "ABCFX1234F"})).json()
    assert r == {"valid": True, "normalized": g, "state_code": "27", "state_name": "Maharashtra",
                 "pan_segment": "ABCFX1234F", "errors": [], "warnings": []}
    bad = (await api_client.post(f"{API}/onboarding/gstin/validate", json={"gstin": g, "pan": "ZZZFX1234F"})).json()
    assert bad["valid"] is False and bad["errors"][0]["code"] == "GSTIN_PAN_MISMATCH"
    legacy = (await api_client.post(f"{API}/onboarding/gstin/validate", json={"gstin": f.synthetic_gstin("ABCFX1234F", "25")})).json()
    assert legacy["valid"] and legacy["warnings"][0]["code"] == "GSTIN_LEGACY_STATE"


async def test_lookup_manual_provider(api_client):
    assert (await api_client.post(f"{API}/onboarding/lookup", json={"pan": "ABCFX1234F"})).json() == {"found": False, "provider": "manual"}
    assert (await api_client.post(f"{API}/onboarding/lookup", json={"gstin": f.synthetic_gstin("ABCFX1234F")})).json() == {"found": False, "provider": "manual"}
    assert (await api_client.post(f"{API}/onboarding/lookup", json={})).status_code == 422
    assert (await api_client.post(f"{API}/onboarding/lookup", json={"pan": "a", "gstin": "b"})).status_code == 422


async def test_reference_endpoints(api_client):
    cons = {c["code"]: c for c in (await api_client.get(f"{API}/reference/constitutions")).json()}
    assert set(cons) == {"individual", "huf", "partnership_firm", "llp", "aop", "boi", "trust", "ajp", "local_authority", "government"}
    assert cons["partnership_firm"] == {"code": "partnership_firm", "label": "Partnership firm", "pan_chars": ["F"],
                                        "required_member_roles": {"partner": 2}}
    assert "company" not in cons
    states = (await api_client.get(f"{API}/reference/gst-states")).json()
    assert {"code": "27", "name": "Maharashtra", "legacy": False} in states
    assert {s["code"] for s in states if s["legacy"]} == {"25", "28"}


async def test_firm_context_resolution(api_client, db_session, monkeypatch):
    from app.config import settings

    url = f"{API}/reference/gst-states"
    firm = await f.default_firm(db_session)
    user = await f.make_user(db_session, firm)
    await db_session.commit()

    assert (await api_client.get(url, headers={"X-Firm-Id": ""})).status_code in (200, 401)  # empty header ignored
    no_headers = {"X-Firm-Id": None}
    # 1. user header wins
    r = await api_client.get(f"{API}/clients", headers={"X-User-Id": str(user.id), "X-Firm-Id": str(uuid.uuid4())})
    assert r.status_code == 200
    # 2. nothing -> 401
    bare = await api_client.get(url, headers={"X-Firm-Id": str(uuid.uuid4())})
    assert bare.status_code == 401 and "firm context" in bare.json()["detail"].lower()
    # unknown user and no valid firm -> 401
    assert (await api_client.get(url, headers={"X-User-Id": str(uuid.uuid4()), "X-Firm-Id": str(uuid.uuid4())})).status_code == 401
    # malformed ids -> 400
    assert (await api_client.get(url, headers={"X-User-Id": "nope"})).status_code == 400
    assert (await api_client.get(url, headers={"X-Firm-Id": "nope"})).status_code == 400
    # 3. firm header disabled -> only users work
    monkeypatch.setattr(settings, "allow_firm_header", False)
    assert (await api_client.get(url)).status_code == 401
    assert (await api_client.get(url, headers={"X-User-Id": str(user.id)})).status_code == 200
    del no_headers


async def test_cors_headers(api_client):
    r = await api_client.options(
        f"{API}/clients",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                 "Access-Control-Request-Headers": "x-firm-id,content-type"},
    )
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:5173"
    bad = await api_client.options(f"{API}/clients", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers
