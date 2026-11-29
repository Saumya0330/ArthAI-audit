"""M3 HTTP surface: library, inputs, runs, findings, suggestions, lifecycle, bulk disposition."""
import uuid
from copy import deepcopy

import pytest

from app.audit.orchestrator import execute_run
from app.models.audit_framework import AuditRun
from app.models.tenancy import Engagement
from app.services import audit_run_service
from tests import factories as f

pytestmark = pytest.mark.db
API = "/api/v1"
SELFTEST = "framework.selftest"


@pytest.fixture
def worker(session_factory, monkeypatch):
    """Capture enqueued runs; ``await worker.drain()`` executes them like the Dramatiq worker would."""
    queued: list[uuid.UUID] = []
    monkeypatch.setattr(audit_run_service, "enqueue_audit_run", lambda run_id: queued.append(run_id))

    class Worker:
        ids = queued

        async def drain(self):
            while queued:
                await execute_run(queued.pop(0), session_factory)

    return Worker()


async def start(api, eng, stages=(SELFTEST,), **body):
    return await api.post(f"{API}/engagements/{eng.id}/audit-runs", json={"stages": list(stages), **body})


# ------------------------------------------------------------------- library
async def test_stage_rule_and_pack_library(api_client, db_session, file_store):
    await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    stages = (await api_client.get(f"{API}/stages")).json()
    st = next(s for s in stages if s["key"] == SELFTEST)
    assert st["module"] == "framework" and st["depends_on"] == [] and "title" in st and st["requires"] == {}
    rules = (await api_client.get(f"{API}/rules?stage={SELFTEST}")).json()
    assert [r["rule_id"] for r in rules] == ["SELFTEST.LARGE_VOUCHER", "SELFTEST.TB_NET_ZERO"]
    assert rules[0]["params"] == ["selftest.large_voucher_threshold"] and rules[0]["review_status"] == "draft"
    assert (await api_client.get(f"{API}/rules?module=nope")).json() == []

    packs = {p["pack_id"]: p for p in (await api_client.get(f"{API}/rule-packs")).json()}
    assert packs["it1961"]["version"] == "1.10.0" and packs["it1961"]["supported_fy_from"] == "2025-04-01"
    params = (await api_client.get(f"{API}/rule-packs/it1961/1.10.0/params?prefix=sec44ab.")).json()
    assert [p["key"] for p in params] == [
        "sec44ab.business_turnover_limit", "sec44ab.business_turnover_limit_low_cash",
        "sec44ab.cash_ratio_limit_pct", "sec44ab.profession_receipts_limit"]
    first = params[0]
    assert first["windows"] == [{"value": "10000000.00", "effective_from": "2025-04-01", "effective_to": None}]
    assert first["citations"] == ["ITA1961:S44AB"] and first["verify_status"] == "unverified" and first["type"] == "money"
    assert (await api_client.get(f"{API}/rule-packs/it1961/9.9.9/params")).status_code == 404


async def test_law_reference_search_and_lookup(api_client, db_session, file_store):
    await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    hit = (await api_client.get(f"{API}/law-references?search=audit documentation")).json()
    assert hit["total"] >= 1 and hit["items"][0]["ref_id"] == "SA230"
    assert (await api_client.get(f"{API}/law-references?source_type=secondary")).json()["total"] == 2  # CORAA practice reference + Nigrini (M7)
    assert (await api_client.get(f"{API}/law-references?search=zzzzqqqq")).json()["items"] == []
    ref = (await api_client.get(f"{API}/law-references/ITA1961:S139(1)")).json()
    assert ref["source_type"] == "act" and ref["authority_level"] == 1
    assert (await api_client.get(f"{API}/law-references/NOPE")).status_code == 404


async def test_library_requires_identity(api_client):
    r = await api_client.get(f"{API}/stages", headers={"X-Firm-Id": str(uuid.uuid4())})
    assert r.status_code == 401


# ------------------------------------------------------------------- runs
async def test_gate_failure_is_409_with_all_codes(api_client, db_session, file_store):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None, members=False, profile=False)
    r = await start(api_client, eng, stages=[SELFTEST, "nope.stage"])
    assert r.status_code == 409 and r.json()["detail"] == "Audit run cannot start"
    codes = {e["code"] for e in r.json()["errors"]}
    assert {"READINESS_MEMBERS", "READINESS_PROFILE", "SNAPSHOT_MISSING", "STAGE_UNKNOWN"} <= codes
    assert all(e["message"] for e in r.json()["errors"])
    assert (await api_client.post(f"{API}/engagements/{eng.id}/audit-runs", json={"stages": []})).status_code == 422


async def test_full_run_lifecycle_over_http(api_client, db_session, file_store, worker):
    eng = await f.make_audit_ready(db_session, file_store)
    r = await start(api_client, eng)
    assert r.status_code == 202
    run_id = r.json()["audit_run_id"]
    assert r.json()["stages_planned"] == [SELFTEST] and worker.ids == [uuid.UUID(run_id)]

    queued = (await api_client.get(f"{API}/audit-runs/{run_id}")).json()
    assert queued["status"] == "queued" and queued["rule_pack"] == {"pack_id": "it1961", "version": "1.10.0"}
    assert queued["stages"][0]["status"] == "pending" and queued["checksum"] is None

    board = (await api_client.get(f"{API}/engagements/{eng.id}/stage-status")).json()["stages"]
    assert next(s for s in board if s["stage_key"] == SELFTEST)["running"] is True
    assert (await start(api_client, eng)).json()["errors"][0]["code"] == "RUN_IN_PROGRESS"

    await worker.drain()
    done = (await api_client.get(f"{API}/audit-runs/{run_id}")).json()
    assert done["status"] == "completed" and len(done["checksum"]) == 64 and done["finished_at"]
    stage = done["stages"][0]
    assert stage["finding_count"] == 2 and {r["rule_id"] for r in stage["rules_executed"]} == {"SELFTEST.TB_NET_ZERO", "SELFTEST.LARGE_VOUCHER"}

    board = {s["stage_key"]: s for s in (await api_client.get(f"{API}/engagements/{eng.id}/stage-status")).json()["stages"]}
    head = board[SELFTEST]
    assert head["running"] is False and head["stale"] is False and head["head"]["audit_run_id"] == run_id
    assert head["head"]["finding_counts"] == {"high": 0, "medium": 0, "low": 0, "info": 2}

    history = (await api_client.get(f"{API}/engagements/{eng.id}/audit-runs")).json()
    assert history["total"] == 1 and history["items"][0]["id"] == run_id

    # reproduce -> identical checksum, flagged reproducible
    again = await api_client.post(f"{API}/audit-runs/{run_id}/reproduce")
    assert again.status_code == 202
    await worker.drain()
    repro = (await api_client.get(f"{API}/audit-runs/{again.json()['audit_run_id']}")).json()
    assert repro["reproduces_run_id"] == run_id and repro["reproducible"] is True and repro["checksum"] == done["checksum"]
    assert (await api_client.get(f"{API}/engagements/{eng.id}/audit-runs?limit=1")).json()["total"] == 2


async def test_cancel_endpoint(api_client, db_session, file_store, worker, session_factory):
    eng = await f.make_audit_ready(db_session, file_store)
    run_id = (await start(api_client, eng)).json()["audit_run_id"]
    r = await api_client.post(f"{API}/audit-runs/{run_id}/cancel")
    assert r.status_code == 202 and r.json()["cancel_requested"] is True
    await worker.drain()
    final = (await api_client.get(f"{API}/audit-runs/{run_id}")).json()
    assert final["status"] == "cancelled" and final["stages"][0]["status"] == "skipped"
    assert (await api_client.post(f"{API}/audit-runs/{run_id}/cancel")).status_code == 409


async def test_runs_are_firm_scoped(api_client, db_session, file_store, worker):
    eng = await f.make_audit_ready(db_session, file_store)
    run_id = (await start(api_client, eng)).json()["audit_run_id"]
    other = await f.make_firm(db_session, "Other CA")
    await db_session.commit()
    h = {"X-Firm-Id": str(other.id)}
    for method, path in (("get", f"/audit-runs/{run_id}"), ("post", f"/audit-runs/{run_id}/cancel"),
                         ("post", f"/audit-runs/{run_id}/reproduce"), ("get", f"/engagements/{eng.id}/audit-runs"),
                         ("get", f"/engagements/{eng.id}/stage-status"), ("get", f"/engagements/{eng.id}/findings"),
                         ("get", f"/engagements/{eng.id}/inputs"), ("get", f"/engagements/{eng.id}/suggestions")):
        assert (await getattr(api_client, method)(API + path, headers=h)).status_code == 404, path
    assert (await api_client.post(f"{API}/engagements/{eng.id}/audit-runs", json={"stages": [SELFTEST]}, headers=h)).status_code == 404


# ------------------------------------------------------------------- findings
async def test_findings_workbench_over_http(api_client, db_session, file_store, worker):
    eng = await f.make_audit_ready(db_session, file_store)
    assert (await api_client.get(f"{API}/engagements/{eng.id}/findings")).json() == {"items": [], "total": 0, "limit": 50, "offset": 0}
    await start(api_client, eng)
    await worker.drain()

    page = (await api_client.get(f"{API}/engagements/{eng.id}/findings?sort=amount")).json()
    assert page["total"] == 2
    top = page["items"][0]
    assert top["amount"] == "5900.00" and isinstance(top["amount"], str)  # money is a decimal STRING
    assert (top["rule_id"], top["rule_review_status"], top["severity"], top["status"], top["conclusion"]) == (
        "SELFTEST.LARGE_VOUCHER", "draft", "info", "open", None)
    assert top["needs_reconfirmation"] is False and top["citations"] == ["SA500"]
    assert top["population"]["count"] == 8 and top["population"]["amount"] == "16760.00"
    assert "requires" not in top["detail"] and "disallow" not in top["detail"].lower()

    assert (await api_client.get(f"{API}/engagements/{eng.id}/findings?status=closed")).json()["total"] == 0
    assert (await api_client.get(f"{API}/engagements/{eng.id}/findings?severity=bogus")).status_code == 422
    assert (await api_client.get(f"{API}/engagements/{eng.id}/findings?sort=nonsense")).status_code == 422
    assert (await api_client.get(f"{API}/engagements/{eng.id}/findings?search=3500")).json()["total"] == 1

    detail = (await api_client.get(f"{API}/findings/{top['id']}")).json()
    assert detail["finding"]["id"] == top["id"] and [c["ref_id"] for c in detail["citations"]] == ["SA500"]
    ev = detail["evidence"][0]
    assert (ev["evidence_type"], ev["role"], ev["amount"]) == ("voucher", "primary", "5900.00")
    assert ev["display"]["voucher_type"] == "Sales" and ev["display"]["date"] == "2025-10-05" and ev["display"]["debit"] == "5900.00"
    assert [e["event_type"] for e in detail["events"]] == ["created"]
    assert (await api_client.get(f"{API}/findings/{top['id']}?evidence_offset=1")).json()["evidence"] == []

    fid = top["id"]
    bad = await api_client.post(f"{API}/findings/{fid}/transition", json={"to_status": "closed", "conclusion": "no_exception", "note": "x"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["code"] == "INVALID_TRANSITION"
    ok = await api_client.post(f"{API}/findings/{fid}/transition", json={"to_status": "investigating"})
    assert ok.status_code == 200 and ok.json()["status"] == "investigating"
    miss = await api_client.post(f"{API}/findings/{fid}/transition", json={"to_status": "closed"})
    assert {e["code"] for e in miss.json()["errors"]} == {"NOTE_REQUIRED", "CONCLUSION_REQUIRED"}
    closed = await api_client.post(f"{API}/findings/{fid}/transition",
                                   json={"to_status": "closed", "conclusion": "exception_not_reportable", "note": "immaterial"})
    assert closed.json()["status"] == "closed" and closed.json()["conclusion"] == "exception_not_reportable"

    c = await api_client.post(f"{API}/findings/{fid}/comments", json={"note": "discussed with client"})
    assert c.status_code == 201 and c.json()["event_type"] == "comment"
    user = await f.make_user(db_session, await f.default_firm(db_session))
    await db_session.commit()
    assert (await api_client.post(f"{API}/findings/{fid}/assign", json={"user_id": str(user.id)})).json()["assigned_to"] == str(user.id)
    assert (await api_client.post(f"{API}/findings/{fid}/assign", json={"user_id": str(uuid.uuid4())})).status_code == 404

    other = page["items"][1]["id"]
    bulk = (await api_client.post(f"{API}/findings/bulk-transition", json={
        "finding_ids": [fid, other, str(uuid.uuid4())], "to_status": "investigating"})).json()["results"]
    assert [(r["ok"]) for r in bulk] == [False, True, False]
    assert bulk[0]["errors"][0]["code"] == "INVALID_TRANSITION" and bulk[2]["detail"] == "Finding not found"
    assert (await api_client.post(f"{API}/findings/bulk-transition", json={"finding_ids": [], "to_status": "open"})).status_code == 422

    after = (await api_client.get(f"{API}/findings/{fid}")).json()
    assert [e["event_type"] for e in after["events"]] == ["created", "status_changed", "status_changed", "comment", "assigned"]


# ------------------------------------------------------------------- inputs
async def test_inputs_over_http(api_client, db_session, file_store):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    defs = (await api_client.get(f"{API}/engagements/{eng.id}/input-definitions")).json()
    assert {"materiality.overall", "materiality.performance", "materiality.basis_note", "engagement.team"} <= {d["key"] for d in defs}
    team = next(d for d in defs if d["key"] == "engagement.team")
    assert team["type"] == "table" and [c["name"] for c in team["table_columns"]] == ["user_id", "role"]

    cur = (await api_client.get(f"{API}/engagements/{eng.id}/inputs")).json()
    sources = {i["key"]: i["source"] for i in cur["items"]}
    assert cur["missing_required"] == {"m8.statements": ["fs.entity_level"], "m9.gst": ["m9.company_gstin"]} and sources["materiality.overall"] == "missing"
    assert sources["m4.arithmetic_tolerance"] == "default"  # definition default served until the user saves one
    put = await api_client.put(f"{API}/engagements/{eng.id}/inputs/materiality.overall", json={"value": "50000.00", "note": "5% of PBT"})
    assert put.status_code == 200 and (put.json()["version"], put.json()["value"]) == (1, "50000.00")
    await api_client.put(f"{API}/engagements/{eng.id}/inputs/materiality.overall", json={"value": "60000.00"})
    hist = (await api_client.get(f"{API}/engagements/{eng.id}/inputs/materiality.overall/history")).json()
    assert [(h["version"], h["value"], h["is_current"]) for h in hist] == [(2, "60000.00", True), (1, "50000.00", False)]
    bad = await api_client.put(f"{API}/engagements/{eng.id}/inputs/materiality.overall", json={"value": "lots"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "value"
    assert (await api_client.put(f"{API}/engagements/{eng.id}/inputs/nope", json={"value": "x"})).status_code == 404

    up = await api_client.post(f"{API}/engagements/{eng.id}/input-files", files={"file": ("stock.pdf", b"%PDF-1.4 fake")})
    assert up.status_code == 201 and len(up.json()["sha256"]) == 64
    assert (await api_client.post(f"{API}/engagements/{eng.id}/input-files", files={"file": ("stock.pdf", b"%PDF-1.4 fake")})).status_code == 409
    uploads = (await api_client.get(f"{API}/engagements/{eng.id}/uploads")).json()
    assert uploads["total"] == 0  # input documents are not Tally exports
    assert (await api_client.post(f"{API}/uploads/{up.json()['file_id']}/ingest", json={})).status_code == 409


# ------------------------------------------------------------------- suggestions
async def test_suggestions_over_http(api_client, db_session, file_store):
    from app.services import suggestion_service

    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    s = await suggestion_service.create(db_session, firm_id=eng.firm_id, engagement_id=eng.id, kind="triage_rank", payload={"text": "x"})
    page = (await api_client.get(f"{API}/engagements/{eng.id}/suggestions?kind=triage_rank&status=pending")).json()
    assert page["total"] == 1 and page["items"][0]["id"] == str(s.id) and page["items"][0]["status"] == "pending"
    assert (await api_client.get(f"{API}/engagements/{eng.id}/suggestions?kind=bogus")).status_code == 422
    no_applier = await api_client.post(f"{API}/suggestions/{s.id}/accept", json={})
    assert no_applier.status_code == 422 and no_applier.json()["errors"][0]["code"] == "NO_APPLIER"
    assert (await api_client.post(f"{API}/suggestions/{s.id}/reject", json={"note": " "})).status_code == 422
    rej = await api_client.post(f"{API}/suggestions/{s.id}/reject", json={"note": "not useful"})
    assert rej.json()["status"] == "rejected" and rej.json()["decision_note"] == "not useful"
    assert (await api_client.post(f"{API}/suggestions/{s.id}/accept")).status_code == 409
    assert (await api_client.post(f"{API}/suggestions/{uuid.uuid4()}/accept")).status_code == 404


# ------------------------------------------------------------------- bulk disposition (gap G4)
async def test_bulk_disposition_over_http(api_client, db_session, file_store):
    ds = deepcopy(f.minimal_valid_fy2025())
    ds["vouchers"][6]["DATE"] = "20260415"  # out of period -> DQ007 warning
    ds["vouchers"][5]["VOUCHERNUMBER"] = "1"  # + DQ008 duplicate number
    ds["ledgers"][0].pop("INCOMETAXNUMBER")
    ds["ledgers"][0].pop("PARTYGSTIN")  # + DQ014 info
    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds), activate=False)
    job = (await api_client.get(f"{API}/engagements/{eng.id}/ingestion-jobs")).json()["items"][0]
    base = f"{API}/ingestion-jobs/{job['id']}"
    warnings = (await api_client.get(f"{base}/issues?severity=warning")).json()
    assert len(warnings) >= 1

    r = await api_client.post(f"{base}/issues/bulk-disposition", json={"filter": {"severity": "warning"}, "disposition": "acknowledged", "note": "reviewed with client"})
    assert r.status_code == 200
    body = r.json()
    assert body["updated"] == len(warnings) and body["failed"] == 0 and all(x["ok"] for x in body["results"])
    after = (await api_client.get(f"{base}/issues?severity=warning")).json()
    assert all(i["disposition"] == "acknowledged" and i["disposition_note"] == "reviewed with client" for i in after)

    by_ids = await api_client.post(f"{base}/issues/bulk-disposition", json={
        "issue_ids": [warnings[0]["id"], str(uuid.uuid4())], "disposition": "needs_fix"})
    assert [x["ok"] for x in by_ids.json()["results"]] == [True, False] and by_ids.json()["results"][1]["detail"] == "Issue not found in this job"
    by_code = await api_client.post(f"{base}/issues/bulk-disposition", json={"filter": {"code": "dq014"}, "disposition": "acknowledged"})
    assert by_code.json()["updated"] >= 1
    assert (await api_client.post(f"{base}/issues/bulk-disposition", json={"disposition": "waived"})).status_code == 422
    assert (await api_client.post(f"{base}/issues/bulk-disposition", json={"filter": {}, "disposition": "waived"})).status_code == 422
    assert (await api_client.post(f"{API}/ingestion-jobs/{uuid.uuid4()}/issues/bulk-disposition",
                                  json={"filter": {"severity": "info"}, "disposition": "acknowledged"})).status_code == 404


async def test_bulk_disposition_cannot_waive_blocking(api_client, db_session, file_store):
    ds = deepcopy(f.minimal_valid_fy2025())
    ds["vouchers"][1]["ALLLEDGERENTRIES.LIST"][1]["AMOUNT"] = "3900.00"  # unbalanced -> blocking DQ003
    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds), activate=False)
    job = (await api_client.get(f"{API}/engagements/{eng.id}/ingestion-jobs")).json()["items"][0]
    base = f"{API}/ingestion-jobs/{job['id']}"
    r = await api_client.post(f"{base}/issues/bulk-disposition", json={"filter": {"severity": "blocking"}, "disposition": "waived"})
    body = r.json()
    assert r.status_code == 200 and body["updated"] == 0 and body["failed"] >= 1
    assert all("cannot be waived" in x["detail"] for x in body["results"])
    ok = await api_client.post(f"{base}/issues/bulk-disposition", json={"filter": {"severity": "blocking"}, "disposition": "needs_fix"})
    assert ok.json()["failed"] == 0


# ------------------------------------------------------------------- lifecycle
async def test_archive_engagement_rules(api_client, db_session, file_store, worker):
    eng = await f.make_audit_ready(db_session, file_store, activate=False, content=None)
    r = await api_client.post(f"{API}/engagements/{eng.id}/archive")  # 'active' needs no note
    assert r.status_code == 200 and r.json()["status"] == "archived"
    assert (await api_client.post(f"{API}/engagements/{eng.id}/archive")).status_code == 200  # idempotent

    eng2 = await f.make_audit_ready(db_session, file_store, fy_label="2025-26", load_rules_first=False)
    assert (await start(api_client, eng2)).status_code == 202  # first run moves it to in_audit
    assert (await db_session.get(Engagement, eng2.id)) is not None
    await db_session.refresh(await db_session.get(Engagement, eng2.id))
    r = await api_client.post(f"{API}/engagements/{eng2.id}/archive")
    assert r.status_code == 422 and r.json()["errors"][0]["code"] == "NOTE_REQUIRED"
    ok = await api_client.post(f"{API}/engagements/{eng2.id}/archive", json={"note": "client left the firm"})
    assert ok.status_code == 200 and ok.json()["status"] == "archived"


async def test_locked_engagement_blocks_m2_writes_and_runs_block_member_removal(api_client, db_session, file_store, worker):
    eng = await f.make_audit_ready(db_session, file_store)
    members = (await api_client.get(f"{API}/engagements/{eng.id}/members")).json()
    assert (await start(api_client, eng)).status_code == 202
    r = await api_client.delete(f"{API}/engagement-members/{members[0]['id']}")  # now an audit run exists
    assert r.status_code == 409 and "audit run" in r.json()["detail"]
    await worker.drain()

    run = (await db_session.execute(__import__("sqlalchemy").select(AuditRun))).scalar_one()
    assert run.status == "completed"
    e = await db_session.get(Engagement, eng.id)
    e.status = "signed_off"
    await db_session.commit()
    profile = {"activity_type": "business", "audited_under_other_law": "no"}
    assert (await api_client.put(f"{API}/engagements/{eng.id}/profile", json=profile)).status_code == 409
    assert (await api_client.post(f"{API}/engagements/{eng.id}/members", json={"name": "X", "role": "partner"})).status_code == 409
    assert (await api_client.patch(f"{API}/engagement-members/{members[0]['id']}", json={"name": "Y"})).status_code == 409
    assert (await api_client.put(f"{API}/engagements/{eng.id}/inputs/materiality.overall", json={"value": "1.00"})).status_code == 409
    gate = await start(api_client, eng)
    assert gate.status_code == 409 and "ENGAGEMENT_LOCKED" in {x["code"] for x in gate.json()["errors"]}
    # reads and client-level data stay open
    assert (await api_client.get(f"{API}/engagements/{eng.id}/members")).status_code == 200
    client_id = (await api_client.get(f"{API}/engagements/{eng.id}")).json()["client_id"]
    assert (await api_client.patch(f"{API}/clients/{client_id}", json={"trade_name": "still editable"})).status_code == 200
