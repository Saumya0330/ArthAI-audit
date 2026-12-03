"""M13 endpoints: AI settings (off by default), agent runs (403 when off), ask your books, saved queries without the model, law answers, usage and the accepted review order."""
import pytest

from app.agents import service
from app.llm import llm_service as llm
from tests.test_m11_form3cd import make_engagement, queued, run_stages  # noqa: F401

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "fake")
    llm.reset_fakes()
    yield
    llm.reset_fakes()


async def test_settings_default_on_switched_off_runs_refused_then_enabled_ask_save_rerun_and_usage(api_client, db_session, session_factory, file_store, queued, monkeypatch):
    sent = []
    monkeypatch.setattr(service, "enqueue_run", lambda run_id: sent.append(run_id))
    eng = await make_engagement(db_session, file_store)
    eid = eng.id
    base = f"{API}/engagements/{eid}"

    s = (await api_client.get(f"{API}/firm/ai-settings")).json()
    assert s["enabled"] is True and s["allow_party_names"] is True and s["use_firm_history"] is False and "verifier" in s["aliases"]  # AI is on by default
    assert (await api_client.put(f"{API}/firm/ai-settings", json={"enabled": False})).status_code == 200  # switched off: runs are refused
    refused = await api_client.post(f"{base}/agents/triage/run", json={})
    assert refused.status_code == 403 and refused.json()["code"] == "LLMDisabled"
    assert (await api_client.post(f"{base}/ask", json={"question": "x"})).status_code == 403
    assert (await api_client.put(f"{API}/firm/ai-settings", json={"enabled": "yes"})).status_code == 422
    assert (await api_client.put(f"{API}/firm/ai-settings", json={"nope": 1})).status_code == 422
    assert (await api_client.put(f"{API}/firm/ai-settings", json={"alias_flags": {"bogus": False}})).status_code == 422

    on = await api_client.put(f"{API}/firm/ai-settings", json={"enabled": True, "monthly_budget_usd": "25.00", "style_guide": "Short sentences.", "alias_flags": {"narration_leads": False}})
    assert on.status_code == 200 and on.json()["enabled"] and on.json()["monthly_budget_usd"] == "25.00" and on.json()["alias_flags"] == {"narration_leads": False}
    assert (await api_client.post(f"{base}/agents/narration_leads/run", json={})).status_code == 403  # one agent switched off
    assert (await api_client.post(f"{base}/agents/verifier/run", json={})).status_code == 422
    started = await api_client.post(f"{base}/agents/triage/run", json={"scope": {}})
    assert started.status_code == 202 and started.json()["status"] == "queued" and len(sent) == 1
    run = (await api_client.get(f"{API}/agent-runs/{started.json()['agent_run_id']}")).json()
    assert run["alias"] == "triage" and run["status"] == "queued"
    assert len((await api_client.get(f"{base}/agent-runs")).json()) == 1

    plan = {"entity": "vouchers", "group_by": ["voucher_type"], "aggregates": [{"fn": "count", "as": "n"}], "limit": 10}
    llm.register_fake("query_plan", lambda req: {"plan": plan, "explanation": "By type."})
    ans = (await api_client.post(f"{base}/ask", json={"question": "Vouchers by type?"})).json()
    assert ans["validation"]["valid"] and ans["rows"] and ans["plan_id"]
    assert (await api_client.post(f"{base}/ask", json={"question": " "})).status_code == 422
    saved = await api_client.post(f"{base}/saved-queries", json={"plan_id": ans["plan_id"], "name": "By type"})
    assert saved.status_code == 201
    assert [q["name"] for q in (await api_client.get(f"{base}/saved-queries")).json()] == ["By type"]
    llm.reset_fakes()  # the re-run must not call the model
    again = (await api_client.post(f"{API}/saved-queries/{ans['plan_id']}/run")).json()
    assert again["rows"] == ans["rows"] and again["validation"]["valid"]

    use = (await api_client.get(f"{API}/firm/ai-usage")).json()
    assert any(i["alias"] == "query_plan" and i["calls"] == 1 for i in use["items"]) and float(use["month_cost_usd"]) >= 0
    assert (await api_client.post(f"{API}/law/ask", json={"question": ""})).status_code == 422
    nothing = (await api_client.post(f"{API}/law/ask", json={"question": "zzzz qqqq", "engagement_id": str(eid)})).json()
    assert nothing["found"] is False
    order = (await api_client.get(f"{base}/review-order")).json()
    assert order == {"order": [], "groups": [], "reasons": {}, "suggestion_id": None}
