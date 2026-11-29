"""M5 HTTP surface and CLI."""
import io
import uuid

import httpx
import pytest
from typer.testing import CliRunner

from app.cli import commands
from tests.test_m5_service import m5_engagement

pytestmark = pytest.mark.db
API = "/api/v1"


async def make_draft(api, eng, source="scratch"):
    resp = await api.post(f"{API}/engagements/{eng.id}/mapping-versions", json={"from": source})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def entry_ids(api, version_id, **params):
    page = (await api.get(f"{API}/mapping-versions/{version_id}/entries", params={"limit": 500, **params})).json()
    return {i["ledger_name"]: i for i in page["items"]}, page


async def test_reference_endpoints(api_client, db_session, file_store):
    await m5_engagement(db_session, file_store)
    taxonomies = (await api_client.get(f"{API}/fs-taxonomies")).json()
    assert taxonomies == [{"code": "icai_nce", "version": "1.0.0", "title": "ICAI non-corporate financial statement heads", "review_status": "draft"}]
    tree = (await api_client.get(f"{API}/fs-taxonomies/icai_nce/1.0.0/heads")).json()["heads"]
    cash = next(h for h in tree if h["code"] == "BS.CA.CASH_BANK")
    assert [c["code"] for c in cash["sub_heads"]] == ["BS.CA.CASH_BANK.CASH", "BS.CA.CASH_BANK.BANK", "BS.CA.CASH_BANK.FD"] and cash["mappable"] is True
    assert next(h for h in tree if h["code"] == "PL.EXP.INV_CHANGE")["mappable"] is False
    assert (await api_client.get(f"{API}/fs-taxonomies/icai_nce/9.9.9/heads")).status_code == 404
    tags = (await api_client.get(f"{API}/tax-tags", params={"category": "tds"})).json()
    assert len(tags) == 14 and {t["exclusive_group"] for t in tags} == {"tds_section"} and tags[0]["pack"]["version"] == "1.10.0"
    assert len((await api_client.get(f"{API}/tax-tags")).json()) == 66 and (await api_client.get(f"{API}/tax-tags", params={"pack_version": "0.0.1"})).json() == []


async def test_full_workflow_over_http(api_client, db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    summary = (await api_client.get(f"{API}/engagements/{eng.id}/mapping")).json()
    assert summary == {"approved": None, "draft": None, "coverage_ok": False}

    v = await make_draft(api_client, eng)
    assert v["status"] == "draft" and v["version_no"] == 1 and v["taxonomy"] == {"code": "icai_nce", "version": "1.0.0"} and v["rule_pack"]["version"] == "1.10.0"
    assert (await api_client.post(f"{API}/engagements/{eng.id}/mapping-versions", json={})).status_code == 409
    vid = v["id"]
    assert (await api_client.get(f"{API}/mapping-versions/{vid}")).json()["stats"]["unmapped"] == 1

    all_, page = await entry_ids(api_client, vid)
    assert page["total"] == 48 and all_["Office Rent"]["head_code"] == "PL.EXP.OTHER" and all_["Office Rent"]["closing_debit"] == "1000.00"
    assert all_["Office Rent"]["confidence"] == "0.8000" and all_["Cash"]["closing_debit"] == "5000.00" and all_["Cash"]["group_path"].endswith("Cash-in-Hand")
    assert (all_["Salaries"]["closing_debit"], all_["Salaries"]["closing_credit"]) == ("5000.00", "0.00")
    unmapped, _ = await entry_ids(api_client, vid, filter="unmapped")
    assert list(unmapped) == ["Delhi Branch"]
    assert set((await entry_ids(api_client, vid, tag="tds:review"))[0]) == {"Office Rent"}
    assert set((await entry_ids(api_client, vid, head="PL.EXP.OTHER.FREIGHT"))[0]) == {"Freight Outward", "Freight Inward"}
    assert set((await entry_ids(api_client, vid, search="roadways"))[0]) == {"Punjab Roadways"}
    assert set((await entry_ids(api_client, vid, provenance="member"))[0]) == {"Partner A Capital", "Partner B Capital"}
    assert (await api_client.get(f"{API}/mapping-versions/{vid}/entries", params={"filter": "bogus"})).status_code == 422
    paged = (await api_client.get(f"{API}/mapping-versions/{vid}/entries", params={"limit": 10, "offset": 40})).json()
    assert len(paged["items"]) == 8 and paged["total"] == 48

    # validate: one blocker, remembered warnings
    result = (await api_client.post(f"{API}/mapping-versions/{vid}/validate")).json()
    assert [b["code"] for b in result["blockers"]] == ["MAP_UNMAPPED_IN_SCOPE"] and result["blockers"][0]["ledger_keys"] == ["delhi branch"]
    assert (await api_client.post(f"{API}/mapping-versions/{vid}/approve", json={})).status_code == 409

    # patch, with an invalid change refused as 422 carrying codes
    branch = unmapped["Delhi Branch"]
    bad = await api_client.patch(f"{API}/mapping-entries/{branch['id']}", json={"head_code": "PL.NOPE"})
    assert bad.status_code == 422 and bad.json()["errors"][0]["code"] == "MAP_UNKNOWN_CODE"
    assert (await api_client.patch(f"{API}/mapping-entries/{branch['id']}", json={"surprise": 1})).status_code == 422
    ok = (await api_client.patch(f"{API}/mapping-entries/{branch['id']}", json={"head_code": "BS.CL.OTHER", "note": "Branch current account"})).json()
    assert ok["head_code"] == "BS.CL.OTHER" and ok["provenance"] == "manual" and ok["confidence"] == "1.0000" and ok["reviewed"] is True and ok["note"] == "Branch current account"
    assert (await api_client.patch(f"{API}/mapping-entries/{uuid.uuid4()}", json={"note": "x"})).status_code == 404

    # bulk
    ids = [all_["Salaries"]["id"], all_["Bonus"]["id"], str(uuid.uuid4())]
    bulk = (await api_client.post(f"{API}/mapping-versions/{vid}/entries/bulk", json={"entry_ids": ids, "changes": {"reviewed": True}})).json()["results"]
    assert [r["status"] for r in bulk] == ["updated", "updated", "not_found"]
    assert (await api_client.post(f"{API}/mapping-versions/{vid}/entries/bulk", json={"entry_ids": [], "changes": {}})).status_code == 422

    # preview, head totals, auto-map, change log
    prev = (await api_client.post(f"{API}/mapping-versions/{vid}/preview", json={"changes": [{"entry_id": all_["Cash"]["id"], "head_code": "BS.CA.OTHER"}]})).json()
    assert prev["ledgers_moved"][0]["ledger_key"] == "cash" and prev["head_totals"]
    totals = (await api_client.get(f"{API}/mapping-versions/{vid}/head-totals")).json()
    assert totals["unmapped"]["ledgers"] == 0 and totals["mapped_net"] == totals["trial_balance_net"] == "0.00" and totals["ties_to_trial_balance"] is True
    assert (await api_client.post(f"{API}/mapping-versions/{vid}/auto-map", json={"scope": "unmapped"})).json() == {"created": 0, "updated": 0, "unchanged": 0}
    assert (await api_client.post(f"{API}/mapping-versions/{vid}/auto-map", json={"scope": "x"})).status_code == 422
    log = (await api_client.get(f"{API}/mapping-versions/{vid}/changes", params={"ledger_key": "Delhi Branch"})).json()
    assert [(c["field"], c["source"]) for c in log["items"]] == [("entry", "auto"), ("head_code", "manual"), ("reviewed", "manual"), ("note", "manual")]

    # approve; the version is frozen
    approved = (await api_client.post(f"{API}/mapping-versions/{vid}/approve", json={"note": "ok"})).json()
    assert approved["status"] == "approved" and len(approved["checksum"]) == 64 and approved["note"] == "ok"
    frozen = await api_client.patch(f"{API}/mapping-entries/{branch['id']}", json={"note": "late"})
    assert frozen.status_code == 409 and frozen.json()["errors"][0]["code"] == "MAP_NOT_DRAFT"
    assert (await api_client.post(f"{API}/mapping-versions/{vid}/discard")).status_code == 409
    summary = (await api_client.get(f"{API}/engagements/{eng.id}/mapping")).json()
    assert summary["approved"]["version_no"] == 1 and summary["coverage_ok"] is True and summary["draft"] is None
    assert [x["version_no"] for x in (await api_client.get(f"{API}/engagements/{eng.id}/mapping-versions")).json()] == [1]

    # a second draft, a diff, then discard
    second = await make_draft(api_client, eng, "latest_approved")
    some, _ = await entry_ids(api_client, second["id"])
    await api_client.patch(f"{API}/mapping-entries/{some['Cash']['id']}", json={"add_tags": ["fixed_deposit"]})
    diff = (await api_client.get(f"{API}/mapping-versions/{vid}/diff/{second['id']}")).json()
    assert [c["ledger_key"] for c in diff["changed"]] == ["cash"] and diff["added"] == [] and diff["removed"] == []
    assert (await api_client.post(f"{API}/mapping-versions/{second['id']}/discard")).json()["status"] == "discarded"


async def test_csv_endpoints(api_client, db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await make_draft(api_client, eng)
    exported = await api_client.get(f"{API}/mapping-versions/{v['id']}/export.csv")
    assert exported.status_code == 200 and exported.headers["content-type"].startswith("text/csv") and exported.content.startswith(b"\xef\xbb\xbf")
    same = await api_client.post(f"{API}/mapping-versions/{v['id']}/import", files={"file": ("m.csv", exported.content, "text/csv")})
    assert same.json() == {"rows": 48, "updated": 0, "unchanged": 48}
    edited = exported.content.decode("utf-8-sig").replace("Delhi Branch,Primary > Branch / Divisions,1000.00 Cr,", "Delhi Branch,Primary > Branch / Divisions,1000.00 Cr,BS.CL.OTHER")
    assert edited != exported.content.decode("utf-8-sig")
    done = await api_client.post(f"{API}/mapping-versions/{v['id']}/import", files={"file": ("m.csv", edited.encode(), "text/csv")})
    assert done.json()["updated"] == 1
    broken = exported.content.decode("utf-8-sig").replace("PL.EXP.EMPLOYEE", "PL.NOPE", 1)
    refused = await api_client.post(f"{API}/mapping-versions/{v['id']}/import", files={"file": ("m.csv", broken.encode(), "text/csv")})
    assert refused.status_code == 422 and refused.json()["errors"][0]["code"] == "MAP_UNKNOWN_CODE" and "row " in refused.json()["errors"][0]["field"]


async def test_other_firm_and_missing_ids(api_client, db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await make_draft(api_client, eng)
    other = {"X-Firm-Id": str(uuid.uuid4())}
    for method, path in (("GET", f"{API}/mapping-versions/{v['id']}"), ("GET", f"{API}/engagements/{eng.id}/mapping"),
                         ("POST", f"{API}/mapping-versions/{v['id']}/validate")):
        resp = await api_client.request(method, path, headers=other)
        assert resp.status_code in (401, 403, 404), (path, resp.status_code)
    assert (await api_client.get(f"{API}/mapping-versions/{uuid.uuid4()}")).status_code == 404
    assert (await api_client.post(f"{API}/engagements/{uuid.uuid4()}/mapping-versions", json={})).status_code == 404


def test_cli_mapping_commands(monkeypatch, tmp_path):
    runner = CliRunner()
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        path = req.url.path
        if path.endswith("/mapping") and req.method == "GET":
            return httpx.Response(200, json={"approved": {"id": "A", "version_no": 2, "approved_at": None, "uncovered_ledgers": 0},
                                             "draft": {"id": "D", "version_no": 3, "stats": {"entries": 5}}, "coverage_ok": True})
        if path.endswith("/mapping-versions") and req.method == "POST":
            body = req.content.decode()
            return httpx.Response(201, json={"id": "D", "version_no": 3, "stats": {"scratch": "scratch" in body}})
        if path.endswith("/export.csv"):
            return httpx.Response(200, content=b"ledger_name\r\nCash\r\n")
        if path.endswith("/import"):
            assert b"ledger_name" in req.content
            return httpx.Response(200, json={"rows": 1, "updated": 1, "unchanged": 0})
        if path.endswith("/approve"):
            return httpx.Response(200, json={"version_no": 3, "checksum": "a" * 64})
        return httpx.Response(404, json={"detail": "x"})

    monkeypatch.setattr(commands, "_client", lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler)))
    status = runner.invoke(commands.app, ["mapping", "status", "E1"])
    assert status.exit_code == 0 and "version 2" in status.output and "version 3" in status.output and "Coverage OK: True" in status.output
    assert "'scratch': True" in runner.invoke(commands.app, ["mapping", "draft", "E1", "--scratch"]).output
    assert "'scratch': False" in runner.invoke(commands.app, ["mapping", "draft", "E1"]).output
    csv_path = tmp_path / "m.csv"
    csv_path.write_bytes(b"ledger_name\r\nCash\r\n")
    assert "1 changed" in runner.invoke(commands.app, ["mapping", "import", "V1", str(csv_path)]).output
    assert "approved" in runner.invoke(commands.app, ["mapping", "approve", "V1", "--note", "ok"]).output
    exported = runner.invoke(commands.app, ["mapping", "export", "V1"])
    assert exported.exit_code == 0 and "ledger_name" in exported.output
    assert io.BytesIO(b"").read() == b""
