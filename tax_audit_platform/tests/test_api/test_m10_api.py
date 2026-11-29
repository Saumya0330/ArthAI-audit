"""M10 HTTP surface (deductor side): payee x section table, events, deposits calendar, clause 34."""
import uuid
from decimal import Decimal

import pytest

from app.services import audit_run_service as svc
from tests.test_m10_tds import m10_engagement, run_tds

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def test_api_surface(api_client, db_session, session_factory, file_store, queued):
    eng = await m10_engagement(db_session, file_store)
    run = await run_tds(db_session, session_factory, eng)
    base = f"{API}/audit-runs/{run.id}/m10"

    t = (await api_client.get(f"{base}/payee-sections")).json()
    assert t["total"] == 13 and t["labels"]["interest_estimate"] == "ESTIMATE" and "LEAD" in t["labels"]["lead_amount_40a"] and Decimal(t["totals"]["not_deducted_tds"]) == Decimal("12000.00") + Decimal("4000.00") + Decimal("4500.00")
    by = {(r["payee_name"], r["section"]): r for r in t["items"]}
    assert by[("Mehta Associates", "194J_b")]["issues"] == ["not_deducted", "lead_40a"] and by[("Singh Contractors", "194C")]["issues"] == []
    assert by[("Shah Brokers", "194H")]["issues"] == ["short_deducted", "no_pan"] and by[("Desai Legal", "194J_b")]["issues"] == ["not_deposited", "lead_40a"]
    assert by[("Rao & Co Chartered Accountants", "194J_b")]["issues"] == ["late_deposit"]

    only_c = (await api_client.get(f"{base}/payee-sections", params={"section": "194C"})).json()
    assert {r["payee_name"] for r in only_c["items"]} == {"Verma Logistics Pvt Ltd", "Singh Contractors", "Gupta Associates"}
    assert (await api_client.get(f"{base}/payee-sections", params={"status": "short"})).json()["total"] == 3
    assert (await api_client.get(f"{base}/payee-sections", params={"status": "below_threshold"})).json()["total"] == 1
    assert (await api_client.get(f"{base}/payee-sections", params={"search": "kapoor"})).json()["total"] == 1
    assert (await api_client.get(f"{base}/payee-sections", params={"status": "nonsense"})).status_code == 422
    assert (await api_client.get(f"{API}/audit-runs/{uuid.uuid4()}/m10/payee-sections")).status_code == 404

    ev = (await api_client.get(f"{base}/events", params={"payee_key": by[("Verma Logistics Pvt Ltd", "194C")]["payee_key"], "section": "194C"})).json()
    assert ev["total"] == 2 and [e["tds_deducted"] for e in ev["items"]] == ["1600.00", "3000.00"] and ev["items"][1]["expected_tds"] == "5000.00" and ev["items"][0]["parts"][0]["delay_days"] == 0

    dep = (await api_client.get(f"{base}/deposits")).json()
    assert len(dep["items"]) == 8
    cal = {c["month"]: c for c in dep["calendar"]}
    assert cal["2025-06"]["status"] == "late" and cal["2025-06"]["delay_days"] == 18 and cal["2026-03"]["status"] == "not_deposited" and cal["2026-03"]["uncovered"] == "10000.00"
    assert cal["2025-05"]["status"] == "in_time" and cal["2025-05"]["due_date"] == "2025-06-07"

    c34 = (await api_client.get(f"{base}/clause34")).json()
    assert {r["section"] for r in c34["34a"]} >= {"194C", "194H", "194J_b"} and c34["34c"][0]["label"] == "ESTIMATE" and len(c34["34b"]) == 4 and "VERIFY" in c34["note"]
