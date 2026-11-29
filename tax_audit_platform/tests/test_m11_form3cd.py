"""Stage m11.form3cd on the M10 golden books: assembly, statuses, imports from M8 / M9 / M10, the overlay, report particulars, firm profile."""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit.orchestrator import execute_run
from app.models.audit_framework import Finding
from app.models.m11 import Form3cdClauseValue, Form3cdDocument
from app.models.tenancy import Client
from app.services import audit_run_service as svc
from app.services import input_service
from tests.test_m10_tds import m10_engagement

pytestmark = pytest.mark.db
STAGE = "m11.form3cd"
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def make_engagement(db, store):
    eng = await m10_engagement(db, store)
    await input_service.put_input(db, eng.firm_id, eng.id, "fs.entity_level", value="II")
    return eng


async def run_stages(db, session_factory, eng, stages):
    run = await svc.start_run(db, eng.firm_id, eng.id, svc.StartRequest(stages=stages))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    assert run.status == "completed", run.error_summary
    return run


async def clauses(db, run_id):
    return {r.clause: r for r in (await db.execute(select(Form3cdClauseValue).where(Form3cdClauseValue.audit_run_id == run_id))).scalars()}


async def test_assembly_statuses_and_imports(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [STAGE])
    assert "m8.statements" in run.stages_planned and run.stages_planned.index("m8.statements") < run.stages_planned.index(STAGE)
    c = await clauses(db_session, run.id)
    assert len(c) == 83 and {r.status for r in c.values()} <= {"auto", "needs_input", "source_missing", "not_applicable"}

    client = await db_session.get(Client, eng.client_id)
    assert (c["1"].value, c["3"].value["pan"], c["5"].value["code"], c["7"].value, c["6"].value) == (client.name, client.pan, "partnership_firm", "2026-27", {"from": "2025-04-01", "to": "2026-03-31"})
    assert all(c[k].status == "auto" for k in ("1", "3", "5", "6", "7"))
    assert c["9(a)"].status == "auto" and [p["name"] for p in c["9(a)"].value["partners"]] == ["Partner A", "Partner B"] and c["9(a)"].value["total_ratio"] == "100.0000"
    assert c["9(b)"].status == "needs_input" and c["9(b)"].value == "Nil" and "only the auditor" in c["9(b)"].note
    assert c["32(b)"].status == "not_applicable" and "partnership_firm" in c["32(b)"].note  # a company-only clause
    assert c["8"].status == "needs_input" and c["8"].value["clauses"] == [] and "44AB" in c["8"].note  # no revenue in these books: not indicated
    assert c["40"].status == "needs_input" and c["40"].value["rows"][0]["particulars"].startswith("Total turnover") and "preceding-year" in c["40"].note
    for k in ("34(a)", "34(b)", "34(c)"):
        assert c[k].status == "source_missing" and "m10.tds" in c[k].note
    assert c["44"].status == "source_missing" and c["18"].status == "needs_input" and c["18"].value is None
    assert c["21(d)"].status == "source_missing" and c["35(a)"].status in ("auto", "source_missing")

    doc = (await db_session.execute(select(Form3cdDocument).where(Form3cdDocument.audit_run_id == run.id))).scalar_one()
    assert doc.form == "3CB" and doc.document["form_reason"] == "the accounts are not audited under any other law" and len(doc.document["clauses"]) == 83 and len(doc.checksum) == 64
    rules = {}
    for f in (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id, Finding.stage_key == STAGE))).scalars():
        rules.setdefault(f.rule_id, []).append(f)
    assert len(rules["M11.APPLICABILITY.NOT_INDICATED"]) == 1 and "M11.FORM.SELECTION_UNKNOWN" not in rules
    assert len(rules["M11.CLAUSE.NEEDS_INPUT"]) > 40 and all(f.severity == "info" for f in rules["M11.CLAUSE.NEEDS_INPUT"]) and len(rules["M11.CLAUSE.SOURCE_MISSING"]) >= 5

    # run M10 and M11 together: the 34 clauses are imported from the M10 head and the head is recorded
    run2 = await run_stages(db_session, session_factory, eng, [STAGE, "m10.tds"])
    c2 = await clauses(db_session, run2.id)
    a, b34, i = c2["34(a)"], c2["34(b)"], c2["34(c)"]
    assert a.status == "auto" and {r["section"] for r in a.value["rows"]} >= {"194C", "194H", "194J_b", "194T"} and a.used_heads["m10.tds"]["audit_run_id"] == str(run2.id)
    assert b34.status == "needs_input" and "has no statement entered" in b34.note and i.value["rows"][0]["label"] == "ESTIMATE"


async def test_findings_based_clause_includes_only_what_the_auditor_concluded(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [STAGE, "m10.tds"])
    c = await clauses(db_session, run.id)
    leads = [f for f in (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id, Finding.rule_id == "M10.TDS.40A_IA_LEAD"))).scalars()]
    assert len(leads) == 4 and c["21(b)"].status == "needs_input" and len(c["21(b)"].lineage["pending_findings"]) == 4 and c["21(b)"].value == "Nil"
    for f, conclusion in zip(leads, ("exception_reportable", "no_exception", "exception_not_reportable", "exception_not_reportable"), strict=True):
        f.status, f.conclusion = "closed", conclusion  # the auditor closed each lead with a conclusion
    await db_session.commit()
    run2 = await run_stages(db_session, session_factory, eng, [STAGE, "m10.tds"])
    again = [f for f in (await db_session.execute(select(Finding).where(Finding.audit_run_id == run2.id, Finding.rule_id == "M10.TDS.40A_IA_LEAD"))).scalars()]
    assert len(again) == 4  # the same fingerprints come back and the auditor's conclusion is carried forward (M3)
    c2 = await clauses(db_session, run2.id)
    assert c2["21(b)"].status == "auto" and len(c2["21(b)"].value["findings"]) == 1 and c2["21(b)"].lineage["pending_findings"] == []


async def test_overlay_final_view_and_baseline_changed(api_client, db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    eng_id = eng.id
    run = await run_stages(db_session, session_factory, eng, [STAGE])
    base = f"{API}/engagements/{eng_id}/form3cd"

    cat = (await api_client.get(f"{API}/form3cd/catalog")).json()
    assert cat["form_version"] == "AY2026-27" and len(cat["clauses"]) == 83 and cat["clauses"][0]["clause"] == "1"
    view = (await api_client.get(base)).json()
    assert view["audit_run_id"] == str(run.id) and view["form"] == "3CB" and view["total"] == 83 and view["counts"]["auto"] >= 7 and view["counts"]["needs_input"] > 40
    first = view["clauses"][0]
    assert first["clause"] == "1" and first["edited"] is False and first["baseline_changed"] is False and first["baseline"]["lineage"]["source"] == "client.name"

    # the edit overlay: validation, versions, status
    assert (await api_client.put(f"{base}/clauses/9(b)", json={"status": "nonsense"})).status_code == 422
    assert (await api_client.put(f"{base}/clauses/9(b)", json={"status": "not_applicable"})).status_code == 422  # a reason is required
    assert (await api_client.put(f"{base}/clauses/9(b)", json={"status": "edited"})).status_code == 422  # nothing to say
    assert (await api_client.put(f"{base}/clauses/10(a)", json={"status": "edited", "override_value": 5})).status_code == 422  # the wrong shape
    assert (await api_client.put(f"{base}/clauses/NOPE", json={"status": "reviewed"})).status_code == 404
    done = await api_client.put(f"{base}/clauses/9(b)", json={"status": "not_applicable", "reason": "no change in the year"})
    assert done.status_code == 200 and done.json()["status"] == "not_applicable" and done.json()["edit_version"] == 1
    edited = await api_client.put(f"{base}/clauses/1", json={"status": "edited", "override_value": "Kestrel Trading Partners (as per the deed)", "remarks": "name as per the deed"})
    assert edited.json()["value"] == "Kestrel Trading Partners (as per the deed)" and edited.json()["edited"] is True and edited.json()["baseline"]["value"] != edited.json()["value"]
    reviewed = (await api_client.put(f"{base}/clauses/7", json={"status": "reviewed"})).json()
    assert reviewed["status"] == "reviewed" and reviewed["edited"] is False and reviewed["value"] == "2026-27"
    again = (await api_client.put(f"{base}/clauses/1", json={"status": "edited", "override_value": "Kestrel Trading Partners LLP"})).json()
    assert again["edit_version"] == 2 and [h["version"] for h in again["history"]] == [1, 2] and [h["is_current"] for h in again["history"]] == [False, True]
    view2 = (await api_client.get(base)).json()
    assert view2["counts"].get("reviewed") == 1 and view2["counts"].get("edited") == 1 and view2["counts"].get("not_applicable") >= 2

    # a new run with a changed baseline flags the edit; the edit itself is kept
    client = await db_session.get(Client, eng.client_id)
    client.name = "Kestrel Trading Partners (renamed)"
    await db_session.commit()
    await run_stages(db_session, session_factory, eng, [STAGE])
    one = (await api_client.get(f"{base}/clauses/1")).json()
    assert one["baseline_changed"] is True and one["value"] == "Kestrel Trading Partners LLP" and one["baseline"]["value"] == "Kestrel Trading Partners (renamed)"
    untouched = (await api_client.get(f"{base}/clauses/7")).json()
    assert untouched["baseline_changed"] is False and untouched["status"] == "reviewed"


async def test_report_particulars_and_firm_profile(api_client, db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    eng_id = eng.id
    p = f"{API}/engagements/{eng_id}/report-particulars"
    assert (await api_client.get(p)).json() == {"version": 0, "form": None, "signing_member_id": None, "place": None, "report_date": None, "udin": None, "observations": [], "other_law": None, "other_auditor": None, "report_options": {}}
    assert (await api_client.get(f"{API}/firm-profile")).json()["firm_name"] is None
    assert (await api_client.put(f"{API}/firm-profile", json={"frn": "x"})).status_code == 422
    prof = (await api_client.put(f"{API}/firm-profile", json={"firm_name": "Bhatt and Menon Associates", "frn": "000000N", "address": {"city": "Pune"}})).json()
    assert prof == {"firm_name": "Bhatt and Menon Associates", "frn": "000000N", "address": {"city": "Pune"}}
    members = (await api_client.put(f"{API}/firm-members", json=[{"name": "A. Menon", "membership_no": "100001", "is_partner": True}, {"name": "S. Bhatt", "membership_no": "100002"}])).json()
    assert [m["name"] for m in members] == ["A. Menon", "S. Bhatt"] and members[0]["is_partner"] is True
    signer = members[0]["id"]

    assert (await api_client.put(p, json={"form": "3CX"})).status_code == 422
    assert (await api_client.put(p, json={"signing_member_id": str(uuid.uuid4())})).status_code == 422
    assert (await api_client.put(p, json={"observations": [{"text": " "}]})).status_code == 422
    v1 = (await api_client.put(p, json={"form": "3CB", "signing_member_id": signer, "place": "Pune", "report_date": "2026-09-20", "observations": [{"text": "Cash payments above the limit were noted.", "finding_ids": []}]})).json()
    assert v1["version"] == 1 and v1["udin"] is None and v1["signing_member_id"] == signer and v1["observations"][0]["text"].startswith("Cash payments")  # the UDIN is never filled automatically
    v2 = (await api_client.put(p, json={"form": "3CB", "signing_member_id": signer, "udin": "26100001ABCDEF1234"})).json()
    assert v2["version"] == 2 and (await api_client.get(p)).json()["udin"] == "26100001ABCDEF1234"
    removed = await api_client.put(f"{API}/firm-members", json=[{"id": members[1]["id"], "name": "S. Bhatt"}])
    assert removed.status_code == 409  # the member who signs the report cannot be removed
    kept = (await api_client.put(f"{API}/firm-members", json=[{"id": signer, "name": "A. Menon", "is_partner": True}])).json()
    assert [m["name"] for m in kept] == ["A. Menon"]
    _ = Decimal
