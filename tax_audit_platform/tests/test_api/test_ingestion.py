"""Ingest trigger, job status/report/issues, disposition, snapshots (activate + diff)."""
import uuid
from copy import deepcopy
from pathlib import Path

import pytest

from app.ingestion.pipeline import run_ingestion_pipeline
from tests import factories as f

GOLDEN = Path(__file__).resolve().parents[1] / "golden_files"
pytestmark = pytest.mark.db
API = "/api/v1"


async def upload(client, eid, content, name="t.xml"):
    r = await client.post(f"{API}/engagements/{eid}/uploads", files={"file": (name, content)})
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


async def ingest_via_api(client, db, store, eid, content, name="t.xml"):
    """Upload → POST ingest (queues) → run the pipeline in-process as the worker would."""
    file_id = await upload(client, eid, content, name)
    r = await client.post(f"{API}/uploads/{file_id}/ingest", json={})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    await run_ingestion_pipeline(uuid.UUID(job_id), db, store)
    return file_id, job_id


async def test_ingest_queues_a_job_and_blocks_duplicates(api_client, db_session):
    eng = await f.make_engagement(db_session)
    file_id = await upload(api_client, eng.id, b"<ENVELOPE/>")

    r = await api_client.post(f"{API}/uploads/{file_id}/ingest", json={"force": False})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    assert api_client.queued_jobs == [uuid.UUID(job_id)]

    st = (await api_client.get(f"{API}/ingestion-jobs/{job_id}")).json()
    assert st["status"] == "queued" and st["gate_result"] is None

    # second trigger while the first is still in flight
    assert (await api_client.post(f"{API}/uploads/{file_id}/ingest", json={})).status_code == 409
    # report is not available until the job has finished
    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/report")).status_code == 409


async def test_ingest_without_body_and_unknown_file(api_client, db_session):
    eng = await f.make_engagement(db_session)
    file_id = await upload(api_client, eng.id, b"x")
    assert (await api_client.post(f"{API}/uploads/{file_id}/ingest")).status_code == 202
    assert (await api_client.post(f"{API}/uploads/{uuid.uuid4()}/ingest")).status_code == 404


async def test_full_flow_report_issues_and_force(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    content = (GOLDEN / "minimal_valid.xml").read_bytes()
    file_id, job_id = await ingest_via_api(api_client, db_session, file_store, eng.id, content)

    st = (await api_client.get(f"{API}/ingestion-jobs/{job_id}")).json()
    assert st["status"] == "completed" and st["gate_result"] == "pass" and st["adapter_profile"] == "tally_xml_v1"

    rep = (await api_client.get(f"{API}/ingestion-jobs/{job_id}/report")).json()
    assert rep["gate_result"] == "pass" and rep["issue_summary"] == {"blocking": 0, "warning": 0, "info": 0}
    assert rep["counts"]["voucher"] == 8 and rep["control_totals"]["tb_net"] in ("0.00", "0")
    assert rep["duration_seconds"] is not None

    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues")).json() == []

    # already ingested → needs force
    r = await api_client.post(f"{API}/uploads/{file_id}/ingest", json={})
    assert r.status_code == 409 and "force" in r.json()["detail"]
    assert (await api_client.post(f"{API}/uploads/{file_id}/ingest", json={"force": True})).status_code == 202


async def test_issue_listing_filters_and_disposition(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    content = f.render_xml(f.out_of_period())  # one DQ007 warning
    _fid, job_id = await ingest_via_api(api_client, db_session, file_store, eng.id, content)

    issues = (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues")).json()
    assert [i["code"] for i in issues] == ["DQ007"]
    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?severity=warning")).json() == issues
    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?severity=blocking")).json() == []
    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?code=dq007")).json() == issues
    assert (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?severity=bogus")).status_code == 422

    user = await f.make_user(db_session, await f.default_firm(db_session))
    await db_session.commit()
    r = await api_client.post(
        f"{API}/ingestion-issues/{issues[0]['id']}/disposition",
        json={"disposition": "acknowledged", "note": "client confirmed"},
        headers={"X-User-Id": str(user.id)},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["disposition"] == "acknowledged" and body["disposition_note"] == "client confirmed"
    assert body["disposition_by"] == str(user.id) and body["disposition_at"]


async def test_blocking_issue_cannot_be_waived(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    _fid, job_id = await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(f.unbalanced_voucher()))
    blocking = (await api_client.get(f"{API}/ingestion-jobs/{job_id}/issues?severity=blocking")).json()
    assert blocking
    r = await api_client.post(f"{API}/ingestion-issues/{blocking[0]['id']}/disposition", json={"disposition": "waived"})
    assert r.status_code == 422
    r = await api_client.post(f"{API}/ingestion-issues/{blocking[0]['id']}/disposition", json={"disposition": "needs_fix"})
    assert r.status_code == 200
    assert (await api_client.post(f"{API}/ingestion-issues/{uuid.uuid4()}/disposition", json={"disposition": "waived"})).status_code == 404
    assert (await api_client.post(f"{API}/ingestion-issues/{blocking[0]['id']}/disposition", json={"disposition": "nope"})).status_code == 422


async def test_unknown_job_404(api_client):
    for suffix in ("", "/report", "/issues"):
        assert (await api_client.get(f"{API}/ingestion-jobs/{uuid.uuid4()}{suffix}")).status_code == 404


async def test_bad_user_header_rejected(api_client, db_session):
    eng = await f.make_engagement(db_session)
    r = await api_client.post(f"{API}/engagements/{eng.id}/uploads", files={"file": ("a", b"x")}, headers={"X-User-Id": "nope"})
    assert r.status_code == 400


# ---- snapshots -----------------------------------------------------------------------------
async def test_snapshot_listing_activation_and_switching(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    _f1, j1 = await ingest_via_api(api_client, db_session, file_store, eng.id, (GOLDEN / "minimal_valid.xml").read_bytes(), "a.xml")
    _f2, j2 = await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(f.out_of_period()), "b.xml")
    _f3, j3 = await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(f.unbalanced_voucher()), "c.xml")

    snaps = (await api_client.get(f"{API}/engagements/{eng.id}/snapshots")).json()
    assert [s["snapshot_no"] for s in snaps] == [3, 2, 1]
    assert [s["status"] for s in snaps] == ["failed", "ready_with_warnings", "ready"]
    assert not any(s["is_active"] for s in snaps)
    s1, s2, s3 = (s["id"] for s in reversed(snaps))

    assert (await api_client.post(f"{API}/snapshots/{s3}/activate")).status_code == 409  # failed gate
    assert (await api_client.post(f"{API}/snapshots/{s1}/activate")).json()["is_active"] is True
    assert (await api_client.post(f"{API}/snapshots/{s1}/activate")).status_code == 200  # idempotent

    assert (await api_client.post(f"{API}/snapshots/{s2}/activate")).json()["is_active"] is True
    active = [s["snapshot_no"] for s in (await api_client.get(f"{API}/engagements/{eng.id}/snapshots")).json() if s["is_active"]]
    assert active == [2]  # previous one deactivated

    assert (await api_client.post(f"{API}/snapshots/{uuid.uuid4()}/activate")).status_code == 404
    assert (await api_client.get(f"{API}/engagements/{uuid.uuid4()}/snapshots")).status_code == 404


async def test_failed_ingest_leaves_previous_active_snapshot_untouched(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    await ingest_via_api(api_client, db_session, file_store, eng.id, (GOLDEN / "minimal_valid.xml").read_bytes(), "a.xml")
    s1 = (await api_client.get(f"{API}/engagements/{eng.id}/snapshots")).json()[0]["id"]
    await api_client.post(f"{API}/snapshots/{s1}/activate")
    await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(f.unbalanced_voucher()), "bad.xml")
    snaps = (await api_client.get(f"{API}/engagements/{eng.id}/snapshots")).json()
    assert [(s["snapshot_no"], s["is_active"]) for s in snaps] == [(2, False), (1, True)]


async def test_snapshot_diff_by_guid_and_alter_id(api_client, db_session, file_store):
    eng = await f.make_engagement(db_session)
    base = f.minimal_valid()
    changed = deepcopy(base)
    changed["vouchers"][0]["ALTERID"] = "99"  # edited in Tally
    changed["vouchers"].pop(7)  # v-8 deleted
    changed["vouchers"].append(f.voucher("v-new", "Journal", "9", "20250320", alter_id=1, entries=[
        f.debit("Office Rent", "5.00"), f.credit("Owner Capital", "5.00")]))  # added
    await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(base), "a.xml")
    await ingest_via_api(api_client, db_session, file_store, eng.id, f.render_xml(changed), "b.xml")
    a, b = (s["id"] for s in reversed((await api_client.get(f"{API}/engagements/{eng.id}/snapshots")).json()))

    d = (await api_client.get(f"{API}/snapshots/{a}/diff/{b}")).json()
    assert (d["added_count"], d["removed_count"], d["changed_count"]) == (1, 1, 1)
    assert d["added"] == [{"tally_guid": "v-new", "alter_id_a": None, "alter_id_b": 1}]
    assert d["removed"][0]["tally_guid"] == "v-8"
    assert d["changed"] == [{"tally_guid": "v-1", "alter_id_a": 11, "alter_id_b": 99}]

    same = (await api_client.get(f"{API}/snapshots/{a}/diff/{a}")).json()
    assert (same["added_count"], same["removed_count"], same["changed_count"]) == (0, 0, 0)

    other = await f.make_engagement(db_session)
    await ingest_via_api(api_client, db_session, file_store, other.id, f.render_xml(base), "c.xml")
    c = (await api_client.get(f"{API}/engagements/{other.id}/snapshots")).json()[0]["id"]
    assert (await api_client.get(f"{API}/snapshots/{a}/diff/{c}")).status_code == 422
    assert (await api_client.get(f"{API}/snapshots/{a}/diff/{uuid.uuid4()}")).status_code == 404
