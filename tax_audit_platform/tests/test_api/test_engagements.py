import uuid

import pytest

from tests import factories as f

pytestmark = pytest.mark.db


async def test_health(api_client):
    r = await api_client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_create_and_get_engagement(api_client, db_session):
    firm = await f.make_firm(db_session)
    client = await f.make_client(db_session, firm)
    await db_session.commit()

    r = await api_client.post("/api/v1/engagements", json={
        "client_id": str(client.id), "fy_start": "2024-04-01", "fy_end": "2025-03-31",
        "assessment_year": "2025-26"}, headers={"X-Firm-Id": str(firm.id)})
    assert r.status_code == 201
    body = r.json()
    assert body["firm_id"] == str(firm.id) and body["status"] == "active"

    r = await api_client.get(f"/api/v1/engagements/{body['id']}", headers={"X-Firm-Id": str(firm.id)})
    assert r.status_code == 200 and r.json()["assessment_year"] == "2025-26"


async def test_create_engagement_unknown_client_404(api_client):
    r = await api_client.post("/api/v1/engagements", json={
        "client_id": str(uuid.uuid4()), "fy_start": "2024-04-01", "fy_end": "2025-03-31",
        "assessment_year": "2025-26"})
    assert r.status_code == 404


async def test_create_engagement_validates_period(api_client):
    r = await api_client.post("/api/v1/engagements", json={
        "client_id": str(uuid.uuid4()), "fy_start": "2025-04-01", "fy_end": "2024-03-31",
        "assessment_year": "x"})
    assert r.status_code == 422


async def test_get_missing_engagement_404(api_client):
    assert (await api_client.get(f"/api/v1/engagements/{uuid.uuid4()}")).status_code == 404
    assert (await api_client.get("/api/v1/engagements/not-a-uuid")).status_code == 422
