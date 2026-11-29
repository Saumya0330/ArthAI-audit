"""M7 HTTP surface (profile, scored entries, combination catalogue) and the CLI."""
import uuid

import httpx
import pytest
from typer.testing import CliRunner

from app.cli import commands
from app.services import audit_run_service as svc
from tests.test_m7_jet import jet_engagement, run_jet

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def test_profile_entries_and_combinations(api_client, db_session, session_factory, file_store, queued):
    eng = await jet_engagement(db_session, file_store)
    run = await run_jet(db_session, session_factory, eng)
    base = f"{API}/audit-runs/{run.id}/m7"

    prof = (await api_client.get(f"{base}/profile")).json()
    assert prof["reconciled"] is True and prof["reconciliation"]["voucher_count"] == 131 and prof["attribute_counts"]["POST_CLOSING"] == 1
    assert prof["benford"]["PL.EXP.OTHER"]["digits"][8]["digit"] == 9 and prof["notes"] and "by_voucher_type" in prof["population"]

    top = (await api_client.get(f"{base}/entries", params={"min_score": 5})).json()
    assert [e["score"] for e in top["items"]] == sorted((e["score"] for e in top["items"]), reverse=True) and top["total"] == 4
    assert top["items"][0] == {**top["items"][0], "score": 6, "amount": "80000.00", "voucher_type": "Journal", "user": "partner", "date": "2025-09-12"}
    assert "CAPITAL" not in top["items"][0]["voucher_key"] and top["items"][0]["voucher_key"]
    by_amount = (await api_client.get(f"{base}/entries", params={"min_score": 5, "sort": "amount"})).json()["items"]
    assert by_amount[0]["amount"] == "750000.00"
    assert (await api_client.get(f"{base}/entries", params={"sort": "nonsense"})).status_code == 422
    assert {e["voucher_type"] for e in (await api_client.get(f"{base}/entries", params={"attribute": "REVERSED"})).json()["items"]} == {"Journal"}
    assert (await api_client.get(f"{base}/entries", params={"user": "intern"})).json()["total"] == 2
    window = (await api_client.get(f"{base}/entries", params={"from": "2026-03-01", "to": "2026-03-31"})).json()
    assert {e["date"][:7] for e in window["items"]} == {"2026-03"} and window["total"] >= 2
    page = (await api_client.get(f"{base}/entries", params={"limit": 3, "offset": 3})).json()
    assert len(page["items"]) == 3 and page["offset"] == 3

    combos = (await api_client.get(f"{API}/jet/combinations")).json()
    assert len(combos) == 10 and next(c for c in combos if c["code"] == "CASH_TO_OTHER_INCOME") == {
        "code": "CASH_TO_OTHER_INCOME", "description": "Cash debited against other income", "debit": {"heads": [], "tags": ["cash"]},
        "credit": {"heads": ["PL.REV.OTHER_INCOME"], "tags": []}}

    other = {"X-Firm-Id": str(uuid.uuid4())}
    assert (await api_client.get(f"{base}/profile", headers=other)).status_code in (401, 403, 404)
    assert (await api_client.get(f"{API}/audit-runs/{uuid.uuid4()}/m7/profile")).status_code == 404
    m6_only = await svc.get_run(db_session, eng.firm_id, run.id)
    assert m6_only.id == run.id


def test_cli_jet(monkeypatch):
    runner = CliRunner()

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p.endswith("/stage-status"):
            return httpx.Response(200, json={"stages": [{"stage_key": "m7.jet", "head": {"audit_run_id": "R1"}}]})
        if p.endswith("/m7/profile"):
            return httpx.Response(200, json={"reconciled": True, "reconciliation": {"voucher_count": 131, "population_debit": "100.00"}, "notes": ["POST_CLOSING via proxy"]})
        if p.endswith("/m7/entries"):
            assert req.url.params["min_score"] == "4"
            return httpx.Response(200, json={"items": [{"score": 6, "date": "2025-09-12", "voucher_type": "Journal", "amount": "80000.00", "user": "partner", "attributes": ["MANUAL", "ROUND"]}], "total": 1})
        return httpx.Response(404, json={"detail": "x"})

    monkeypatch.setattr(commands, "_client", lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler)))
    out = runner.invoke(commands.app, ["jet", "E1", "--min-score", "4"])
    assert out.exit_code == 0 and "reconciled" in out.output and "POST_CLOSING via proxy" in out.output and "80000.00" in out.output and "1 entry" in out.output

    def none(req):
        return httpx.Response(200, json={"stages": [{"stage_key": "m7.jet", "head": None}]})

    monkeypatch.setattr(commands, "_client", lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(none)))
    missing = runner.invoke(commands.app, ["jet", "E1"])
    assert missing.exit_code == 1 and "has not been run" in missing.output
