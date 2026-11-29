"""M9 HTTP surface: portal-file upload and listing, parsed documents, reconciliation rows, summary, clause 44, match decisions."""
import uuid

import pytest

from app.services import audit_run_service as svc
from app.services import input_service
from tests.test_m9_gst import m9_engagement, portal_files, run_gst

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def test_api_surface(api_client, db_session, session_factory, file_store, queued):
    eng, own = await m9_engagement(db_session, file_store)
    eng_id = eng.id
    await input_service.put_input(db_session, eng.firm_id, eng_id, "m9.include_2b_periods_after_fy", value=9)
    uploaded = []
    files = portal_files(own)
    for kind, name, content in files:
        r = await api_client.post(f"{API}/engagements/{eng_id}/portal-files", data={"kind": kind}, files={"file": (name, content)})
        assert r.status_code == 201, r.text
        uploaded.append(r.json())
    assert all(u["status"] == "parsed" for u in uploaded) and uploaded[0]["gstin"] == own
    dup = await api_client.post(f"{API}/engagements/{eng_id}/portal-files", data={"kind": "gstr2b"}, files={"file": ("again.xlsx", files[0][2])})
    assert dup.status_code == 409
    assert (await api_client.post(f"{API}/engagements/{eng_id}/portal-files", data={"kind": "gstr9"}, files={"file": ("x.xlsx", b"x")})).status_code == 422
    assert (await api_client.post(f"{API}/engagements/{eng_id}/portal-files", data={"kind": "gstr1", "period": "nonsense"}, files={"file": ("y.xlsx", b"yy")})).status_code == 422

    listing = (await api_client.get(f"{API}/engagements/{eng_id}/portal-files", params={"kind": "gstr2b"})).json()
    assert len(listing["items"]) == 4 and listing["coverage"]["gstr2b"]["2025-09"]["gstin"] == own and listing["coverage"]["gstr1"]["2025-09"] is None
    docs = (await api_client.get(f"{API}/portal-files/{uploaded[1]['portal_file_id']}/documents", params={"section": "CDNR"})).json()
    assert docs["total"] == 1 and docs["items"][0]["doc_type"] == "credit_note" and docs["items"][0]["doc_no"] == "CN-31"
    assert (await api_client.get(f"{API}/portal-files/{uuid.uuid4()}/documents")).status_code == 404

    run = await run_gst(db_session, session_factory, eng)
    run_id = run.id
    m = (await api_client.get(f"{API}/audit-runs/{run_id}/m9/matches", params={"kind": "itc"})).json()
    counts = m["bucket_counts"]
    assert counts["only_in_books"] == 2 and counts["probable"] == 1 and counts["only_in_portal"] == 2 and m["total"] == sum(counts.values())
    only = (await api_client.get(f"{API}/audit-runs/{run_id}/m9/matches", params={"kind": "itc", "bucket": "only_in_portal", "supplier": "zenith"})).json()
    assert only["total"] == 1 and only["items"][0]["portal"]["number"] == "ZE/2025/311" and only["items"][0]["books"] is None
    out = (await api_client.get(f"{API}/audit-runs/{run_id}/m9/matches", params={"kind": "outward"})).json()
    assert out["bucket_counts"] == {"matched": 2, "only_in_books": 1, "only_in_portal": 1}
    assert (await api_client.get(f"{API}/audit-runs/{run_id}/m9/matches", params={"kind": "nonsense"})).status_code == 422
    s = (await api_client.get(f"{API}/audit-runs/{run_id}/m9/summary")).json()
    assert s["gstin"] == own and len(s["monthly"]) == 12 and s["annual"]["period"] == "FY" and s["monthly"][4]["rows"]["outward"]["books"]["taxable"] == "350000.00"
    c = (await api_client.get(f"{API}/audit-runs/{run_id}/m9/clause44")).json()
    assert c["table"]["total"] == "833000.00" and {p["registration_type"] for p in c["parties"]} >= {"regular", "composition", "unregistered", "unknown"} and c["excluded"]
    assert (await api_client.get(f"{API}/audit-runs/{uuid.uuid4()}/m9/summary")).status_code == 404

    probable = next(i for i in m["items"] if i["bucket"] == "probable")
    d = await api_client.post(f"{API}/engagements/{eng_id}/gst-match-decisions",
                              json={"kind": "itc", "books_key": probable["books_key"], "portal_key": probable["portal_key"], "decision": "accept", "note": "same bill"})
    assert d.status_code == 201 and d.json()["decision"] == "accept"
    assert (await api_client.post(f"{API}/engagements/{eng_id}/gst-match-decisions", json={"kind": "itc", "books_key": "a", "portal_key": "b", "decision": "maybe"})).status_code == 422
    assert (await api_client.post(f"{API}/engagements/{eng_id}/gst-match-decisions", json={"kind": "itc", "books_key": "", "portal_key": "b", "decision": "accept"})).status_code == 422
