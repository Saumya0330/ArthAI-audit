"""M6 HTTP surface: cash summary, holiday calendar, rule precision metrics; and the generic metrics service."""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.audit_framework import Finding
from app.services import audit_run_service as svc
from app.services import finding_service
from tests.test_m6_scrutiny import findings, m6_engagement, run_m6

pytestmark = pytest.mark.db
API = "/api/v1"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def test_cash_summary_and_calendar_endpoints(api_client, db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    run = await run_m6(db_session, session_factory, eng)
    body = (await api_client.get(f"{API}/audit-runs/{run.id}/m6/cash-summary")).json()["items"]
    contra = next(r for r in body if r["head_code"] == "CONTRA")
    assert contra == {"month": "2025-04", "head_code": "CONTRA", "cash_payments": "0.00", "cash_receipts": "0.00", "bank_to_cash": "50000.00",
                      "cash_to_bank": "100000.00", "voucher_count": 2}
    assert [r["month"] for r in body] == sorted(r["month"] for r in body)
    only = (await api_client.get(f"{API}/audit-runs/{run.id}/m6/cash-summary", params={"head": "EQ.DRAWINGS", "month": "2025-09"})).json()["items"]
    assert len(only) == 1 and only[0]["cash_payments"] == "30000.00"
    assert (await api_client.get(f"{API}/audit-runs/{run.id}/m6/cash-summary", headers={"X-Firm-Id": str(uuid.uuid4())})).status_code in (401, 403, 404)
    assert (await api_client.get(f"{API}/audit-runs/{uuid.uuid4()}/m6/cash-summary")).status_code == 404

    cal = (await api_client.get(f"{API}/calendars/india/2026")).json()
    assert cal["year"] == 2026 and {"date": "2026-01-26", "description": "Republic Day"} in cal["holidays"] and "NOT listed" in open(
        "rules/calendars/india/2026.yaml", encoding="utf-8").read()
    assert (await api_client.get(f"{API}/calendars/india/1999")).status_code == 404


async def test_rule_precision_metrics(api_client, db_session, session_factory, file_store, queued):
    eng = await m6_engagement(db_session, file_store)
    run = await run_m6(db_session, session_factory, eng)
    rule = "M6.CASH.40A3_DAY_LIMIT"
    url = f"{API}/rules/{rule}/metrics"
    empty = (await api_client.get(url)).json()
    assert empty["findings"] == 2 and empty["precision"] is None and empty["false_positive_rate"] is None and empty["median_seconds_to_close"] is None
    assert empty["by_status"]["open"] == 2 and set(empty["closed_by_conclusion"]) == {"no_exception", "exception_reportable", "exception_not_reportable"}

    found = (await findings(db_session, run.id))[rule]
    for fnd, conclusion in zip(found, ("exception_reportable", "no_exception")):
        await finding_service.transition(db_session, eng.firm_id, fnd.id, "investigating", None, None)
        await finding_service.transition(db_session, eng.firm_id, fnd.id, "closed", conclusion, "checked")
    # one more rule with no closed findings, and a rule that is not in the library
    metrics = (await api_client.get(url)).json()
    assert metrics["by_status"]["closed"] == 2 and metrics["closed_by_conclusion"]["exception_reportable"] == 1 and metrics["closed_by_conclusion"]["no_exception"] == 1
    assert (metrics["precision"], metrics["false_positive_rate"]) == ("0.5000", "0.5000") and metrics["median_seconds_to_close"] >= 0
    assert "firm" not in str(metrics).lower() and "name" not in metrics  # counts and ratios only
    assert (await api_client.get(f"{API}/rules/M6.NOPE/metrics")).status_code == 404

    future = (await api_client.get(url, params={"from": "2999-01-01"})).json()
    assert future["findings"] == 0 and future["precision"] is None
    window = (await api_client.get(url, params={"from": "2000-01-01", "to": "2999-12-31"})).json()
    assert window["findings"] == 2 and window["from"] == "2000-01-01"
    before = (await api_client.get(url, params={"to": "2000-01-01"})).json()
    assert before["findings"] == 0
    other_firm = (await api_client.get(url, headers={"X-Firm-Id": str(uuid.uuid4())}))
    assert other_firm.status_code in (401, 403, 404) or other_firm.json()["findings"] == 0  # another firm never sees these findings
    total = len((await db_session.execute(select(Finding).where(Finding.rule_id == rule))).scalars().all())
    assert total == 2 and Decimal(metrics["precision"]) == Decimal("0.5")
