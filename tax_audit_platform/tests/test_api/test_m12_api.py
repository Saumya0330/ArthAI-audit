"""M12 endpoints: review dashboard, sign-off, notes, transitions, export jobs and downloads."""
import pytest

from app.services import export_service, input_service
from tests import factories
from tests.test_m11_form3cd import make_engagement, queued, run_stages  # noqa: F401

pytestmark = pytest.mark.db
API = "/api/v1"


async def test_review_notes_transitions_and_exports(api_client, db_session, session_factory, file_store, queued, monkeypatch):
    from app.models.tenancy import Firm

    e = await make_engagement(db_session, file_store)
    eid, fid = e.id, e.firm_id
    firm = await db_session.get(Firm, fid)
    prep = (await factories.make_user(db_session, firm, "p@example.com")).id
    part = (await factories.make_user(db_session, firm, "q@example.com")).id
    await input_service.put_input(db_session, fid, eid, "engagement.team", value=[{"user_id": str(prep), "role": "preparer"}, {"user_id": str(part), "role": "partner"}])
    await db_session.commit()
    await run_stages(db_session, session_factory, e, ["m11.form3cd"])
    base = f"{API}/engagements/{eid}"
    as_prep, as_part = {"X-User-Id": str(prep)}, {"X-User-Id": str(part)}

    dash = (await api_client.get(f"{base}/review")).json()
    assert dash["engagement_status"] == "in_audit" and dash["locked"] is False and dash["readiness"]["signed_off"]["ready"] is False
    assert (await api_client.post(f"{base}/review/stages/m8.statements/prepare", json={})).status_code == 422  # a user is needed
    ok = await api_client.post(f"{base}/review/stages/m8.statements/prepare", json={"note": "tied out"}, headers=as_prep)
    assert ok.status_code == 200 and ok.json()["status"] == "prepared"
    assert (await api_client.post(f"{base}/review/stages/nope/prepare", json={}, headers=as_prep)).status_code == 404

    t = await api_client.post(f"{base}/transitions", json={"to": "under_review"}, headers=as_prep)
    assert t.status_code == 409 and t.json()["errors"] and all(x["code"] == "TRANSITION_CONDITION" for x in t.json()["errors"])
    assert (await api_client.post(f"{base}/transitions", json={"to": "archived"}, headers=as_prep)).status_code == 422

    n = await api_client.post(f"{base}/review-notes", json={"object_type": "finding", "object_id": "F-1", "text": "Explain"}, headers=as_part)
    assert n.status_code == 201
    note = n.json()
    r = await api_client.post(f"{base}/review-notes", json={"thread_id": note["id"], "text": "Explained"}, headers=as_prep)
    assert r.status_code == 201 and r.json()["thread_id"] == note["id"]
    listed = (await api_client.get(f"{base}/review-notes?status=answered")).json()
    assert len(listed) == 1 and len(listed[0]["replies"]) == 1
    assert (await api_client.patch(f"{API}/review-notes/{note['id']}", json={"status": "cleared"}, headers=as_prep)).status_code == 409  # only a reviewer or partner clears
    assert (await api_client.patch(f"{API}/review-notes/{note['id']}", json={"status": "cleared"}, headers=as_part)).json()["status"] == "cleared"
    assert (await api_client.patch(f"{API}/review-notes/{note['id']}", json={"status": "weird"}, headers=as_part)).status_code == 422

    # exports: the worker is replaced; the job is run directly
    sent = []
    monkeypatch.setattr(export_service, "enqueue_export", lambda job_id: sent.append(job_id))
    assert (await api_client.post(f"{base}/exports", json={"type": "bogus"})).status_code == 422
    assert (await api_client.post(f"{base}/exports", json={"type": "full_pack_zip"})).status_code in (202, 409)
    started = await api_client.post(f"{base}/exports", json={"type": "form3cd_xlsx"})
    assert started.status_code == 202 and started.json()["status"] == "queued" and len(sent) >= 1
    import uuid

    job_id = uuid.UUID(started.json()["export_job_id"])
    await export_service.run_export_job(job_id, session_factory, file_store)
    job = (await api_client.get(f"{API}/export-jobs/{job_id}")).json()
    assert job["status"] == "completed" and len(job["artifacts"]) == 1
    art = job["artifacts"][0]
    dl = await api_client.get(f"{API}/export-artifacts/{art['id']}/download")
    assert dl.status_code == 200 and dl.content[:2] == b"PK" and "spreadsheetml" in dl.headers["content-type"] and len(dl.content) == art["size_bytes"]
    assert (await api_client.get(f"{API}/export-artifacts/{uuid.uuid4()}/download")).status_code == 404
    assert any(j["type"] == "form3cd_xlsx" for j in (await api_client.get(f"{base}/exports")).json())
