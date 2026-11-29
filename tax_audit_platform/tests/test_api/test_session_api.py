"""Frontend prerequisites B1-B5 (FRONTEND_PLAN §3, contract §6L)."""
import pytest

from app.config import settings
from tests import factories as f

pytestmark = pytest.mark.db


async def _firm_with_user(db, name="Firm A", email="ritu@example.com"):
    firm = await f.make_firm(db, name)
    user = await f.make_user(db, firm, email)
    await db.commit()
    return firm, user


async def test_dev_login_finds_user_case_insensitive(api_client, db_session):
    firm, user = await _firm_with_user(db_session)
    r = await api_client.post("/api/v1/session/dev-login", json={"email": "  RITU@Example.com "})
    assert r.status_code == 200
    body = r.json()
    assert body["user"] == {"id": str(user.id), "email": "ritu@example.com", "role": "auditor"}
    assert body["firm"] == {"id": str(firm.id), "name": "Firm A"}


async def test_dev_login_unknown_and_disabled(api_client, db_session, monkeypatch):
    r = await api_client.post("/api/v1/session/dev-login", json={"email": "nobody@example.com"})
    assert r.status_code == 404 and r.json()["detail"] == "No user with this e-mail"
    await _firm_with_user(db_session)
    monkeypatch.setattr(settings, "allow_dev_login", False)
    r = await api_client.post("/api/v1/session/dev-login", json={"email": "ritu@example.com"})
    assert r.status_code == 404


async def test_me(api_client, db_session):
    firm, user = await _firm_with_user(db_session)
    r = await api_client.get("/api/v1/me", headers={"X-User-Id": str(user.id)})
    assert r.status_code == 200 and r.json()["firm"]["id"] == str(firm.id)
    r = await api_client.get("/api/v1/me")
    assert r.status_code == 401


async def test_firm_users_list_and_create(api_client, db_session):
    firm, user = await _firm_with_user(db_session)
    other_firm, _ = await _firm_with_user(db_session, "Firm B", "b@example.com")
    h = {"X-User-Id": str(user.id)}
    r = await api_client.get("/api/v1/firm/users", headers=h)
    assert r.status_code == 200 and [u["email"] for u in r.json()] == ["ritu@example.com"]

    r = await api_client.post("/api/v1/firm/users", json={"email": "new@example.com"}, headers=h)
    assert r.status_code == 201 and r.json()["role"] == "auditor"
    r = await api_client.post("/api/v1/firm/users", json={"email": "NEW@example.com"}, headers=h)
    assert r.status_code == 409
    r = await api_client.post("/api/v1/firm/users", json={"email": "not-an-email"}, headers=h)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "email"
    r = await api_client.post("/api/v1/firm/users", json={"email": "x@example.com", "role": "emperor"}, headers=h)
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "ROLE_UNKNOWN"
    # same e-mail is allowed in another firm
    r = await api_client.get("/api/v1/firm/users", headers={"X-Firm-Id": str(other_firm.id)})
    assert [u["email"] for u in r.json()] == ["b@example.com"]


async def test_engagement_list_firm_scoped_and_search(api_client, db_session):
    firm, user = await _firm_with_user(db_session)
    c1 = await f.make_client(db_session, firm, name="Mehta Hardware", pan="AABFM4821K")
    c2 = await f.make_client(db_session, firm, name="Shah Textiles", pan="AABFS1234K")
    e1 = await f.make_engagement(db_session, firm, c1)
    await f.make_engagement(db_session, firm, c2)
    other = await f.make_firm(db_session, "Other")
    oc = await f.make_client(db_session, other, name="Mehta Other", pan="AABFM9999K")
    await f.make_engagement(db_session, other, oc)
    await db_session.commit()
    h = {"X-User-Id": str(user.id)}

    r = await api_client.get("/api/v1/engagements", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and body["limit"] == 50
    item = next(i for i in body["items"] if i["id"] == str(e1.id))
    assert item["client_name"] == "Mehta Hardware" and item["active_snapshot"] is None

    r = await api_client.get("/api/v1/engagements", params={"search": "mehta"}, headers=h)
    assert [i["client_name"] for i in r.json()["items"]] == ["Mehta Hardware"]
    r = await api_client.get("/api/v1/engagements", params={"search": "aabfs"}, headers=h)
    assert [i["client_name"] for i in r.json()["items"]] == ["Shah Textiles"]
    r = await api_client.get("/api/v1/engagements", params={"status": "archived"}, headers=h)
    assert r.json()["total"] == 0


async def test_dashboard(api_client, db_session):
    firm, user = await _firm_with_user(db_session)
    c1 = await f.make_client(db_session, firm, name="Mehta Hardware", pan="AABFM4821K")
    e1 = await f.make_engagement(db_session, firm, c1)
    await db_session.commit()
    r = await api_client.get("/api/v1/dashboard", headers={"X-User-Id": str(user.id)})
    assert r.status_code == 200
    body = r.json()
    assert body["counts"]["clients"] == 1
    assert body["counts"]["engagements_by_status"] == {"active": 1}
    assert body["open_findings_by_severity"] == {"high": 0, "medium": 0, "low": 0, "info": 0}
    reasons = {(a["engagement_id"], a["reason_code"]) for a in body["attention"]}
    assert (str(e1.id), "READINESS_BLOCKED") in reasons
    assert any(a["action"] == "session.dev_login" for a in body["recent_activity"]) is False
    r = await api_client.get("/api/v1/dashboard", headers={"X-User-Id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 401 or r.json()["counts"]["clients"] == 0
