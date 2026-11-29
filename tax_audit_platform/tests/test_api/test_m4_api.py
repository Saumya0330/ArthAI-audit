"""M4 HTTP surface: explorer, run-pinned outputs, prior-year helpers, suggestion applier, CLI."""
import json
import uuid
from decimal import Decimal

import httpx
import pytest
from typer.testing import CliRunner

from app.cli import commands
from app.m4.prior_year import link_rows
from app.services import audit_run_service as svc
from app.services import input_service, suggestion_service
from app.services.errors import ValidationFailedError
from tests.test_m4_opening_balances import LINK, make_prior_year
from tests.test_m4_trial_balance import m4_engagement, run_stages

pytestmark = pytest.mark.db
API = "/api/v1"
D = Decimal


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


def base(eng):
    return f"{API}/engagements/{eng.id}/explorer"


async def ledger_id(api, eng, name):
    page = (await api.get(f"{base(eng)}/ledgers", params={"search": name, "limit": 50})).json()
    return next(i["ledger_id"] for i in page["items"] if i["ledger_name"] == name)


def find_group(nodes, name):
    for n in nodes:
        if n["name"] == name:
            return n
        hit = find_group(n["children"], name)
        if hit:
            return hit
    return None


# ------------------------------------------------------------------------------ groups / ledgers
async def test_group_tree_rolls_up(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    body = (await api_client.get(f"{base(eng)}/groups")).json()
    debtors = find_group(body["groups"], "Sundry Debtors")
    assert (debtors["closing_debit"], debtors["closing_credit"], debtors["ledger_count"]) == ("8900.00", "0.00", 3)  # 7,200 + 2,500 - 800
    assert find_group(debtors["children"], "Retail Debtors")["closing_credit"] == "800.00"
    cur = find_group(body["groups"], "Current Assets")
    assert cur["path"] == "Primary > Current Assets" and D(cur["closing_debit"]) > D(debtors["closing_debit"])
    with_opt = (await api_client.get(f"{base(eng)}/groups", params={"include_optional": "true"})).json()
    assert find_group(with_opt["groups"], "Indirect Expenses")["closing_debit"] == "6900.00"  # optional J2 adds 900 to Rent
    assert find_group(body["groups"], "Indirect Expenses")["closing_debit"] == "6000.00"


async def test_ledger_list_filters_paging_and_money_strings(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    page = (await api_client.get(f"{base(eng)}/ledgers", params={"limit": 5})).json()
    assert page["total"] == 15 and len(page["items"]) == 5 and page["limit"] == 5
    assert all(isinstance(page["items"][0][k], str) for k in ("opening_debit", "closing_credit", "period_debit"))
    names = lambda r: sorted(i["ledger_name"] for i in r["items"])  # noqa: E731
    assert names((await api_client.get(f"{base(eng)}/ledgers", params={"search": "debtor"})).json()) == ["Debtor A", "Debtor B", "Old Debtor"]
    assert names((await api_client.get(f"{base(eng)}/ledgers", params={"nature": "income"})).json()) == ["Interest Received", "Sales"]
    groups = (await api_client.get(f"{base(eng)}/groups")).json()["groups"]
    gid = find_group(groups, "Sundry Debtors")["group_id"]
    assert len((await api_client.get(f"{base(eng)}/ledgers", params={"group_id": gid})).json()["items"]) == 3
    assert (await api_client.get(f"{base(eng)}/ledgers", params={"group_id": str(uuid.uuid4())})).status_code == 404
    rest = (await api_client.get(f"{base(eng)}/ledgers", params={"limit": 5, "offset": 10})).json()
    assert len(rest["items"]) == 5 and rest["offset"] == 10


async def test_ledger_detail_with_monthly_summary_and_optional_toggle(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    lid = await ledger_id(api_client, eng, "HDFC Bank")
    body = (await api_client.get(f"{base(eng)}/ledgers/{lid}")).json()
    assert body["ledger"]["name"] == "HDFC Bank" and body["ledger"]["group_path"] == "Primary > Current Assets > Bank Accounts"
    assert body["totals"]["closing_debit"] == "99660.00" and body["monthly"][0]["month"] == "2025-05"
    assert body["monthly"][-1]["closing_net"] == "99660.00" and body["monthly"][-1]["closing_side"] == "Dr"
    opt = (await api_client.get(f"{base(eng)}/ledgers/{lid}", params={"include_optional": "true"})).json()
    assert opt["totals"]["closing_debit"] == "98760.00"
    assert body["ledger"]["source_record_id"]
    rec = (await api_client.get(f"{base(eng)}/source-records/{body['ledger']['source_record_id']}")).json()
    assert rec["record_type"] and rec["payload"] and len(rec["payload_sha256"]) == 64
    assert (await api_client.get(f"{base(eng)}/source-records/{uuid.uuid4()}")).status_code == 404
    assert (await api_client.get(f"{base(eng)}/ledgers/{uuid.uuid4()}")).status_code == 404


# ------------------------------------------------------------------------------ statement
async def test_statement_running_balance_pagination_and_csv(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    lid = await ledger_id(api_client, eng, "Cash")
    url = f"{base(eng)}/ledgers/{lid}/statement"
    full = (await api_client.get(url)).json()
    assert (full["opening_balance"], full["opening_side"], full["next_cursor"]) == ("5000.00", "Dr", None)
    assert [(i["date"], i["voucher_type"], i["number"], i["counter_ledgers"], i["debit"], i["credit"], i["running_balance"], i["running_side"])
            for i in full["items"]] == [
        ("2025-04-05", "Payment", "3", ["Rent"], "0.00", "2000.00", "3000.00", "Dr"),
        ("2025-09-01", "Payment", "4", ["Rent"], "0.00", "4000.00", "1000.00", "Cr"),
        ("2025-09-10", "Receipt", "5", ["Sales"], "6000.00", "0.00", "5000.00", "Dr")]
    assert full["items"][0]["flags"] == [] and full["items"][0]["voucher_id"]

    first = (await api_client.get(url, params={"limit": 2})).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (await api_client.get(url, params={"limit": 2, "cursor": first["next_cursor"]})).json()
    assert [i["number"] for i in second["items"]] == ["5"] and second["next_cursor"] is None
    assert second["items"][0]["running_balance"] == "5000.00"  # running balance continues across pages

    ranged = (await api_client.get(url, params={"from": "2025-09-01"})).json()
    assert [i["running_balance"] for i in ranged["items"]] == ["1000.00", "5000.00"]  # carried from before the range
    assert (await api_client.get(url, params={"cursor": "not-a-cursor"})).status_code in (400, 422)

    csv = await api_client.get(f"{url}.csv")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert csv.content.startswith(b"\xef\xbb\xbf") and b"2025-09-01,Payment,4,Rent,,0.00,4000.00,1000.00,Cr" in csv.content


async def test_statement_optional_toggle_changes_rows(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    lid = await ledger_id(api_client, eng, "Rent")
    url = f"{base(eng)}/ledgers/{lid}/statement"
    assert len((await api_client.get(url)).json()["items"]) == 2
    with_opt = (await api_client.get(url, params={"include_optional": "true"})).json()
    assert len(with_opt["items"]) == 3 and "optional" in [f for i in with_opt["items"] for f in i["flags"]]


# ------------------------------------------------------------------------------ vouchers
async def register(api, eng, **params):
    out, cursor = [], None
    while True:
        page = (await api.get(f"{base(eng)}/vouchers", params={**params, **({"cursor": cursor} if cursor else {})})).json()
        out += page["items"]
        cursor = page["next_cursor"]
        if not cursor:
            return out


async def test_voucher_register_filters_flags_and_paging(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    assert len(await register(api_client, eng)) == 19
    assert len(await register(api_client, eng, include_optional="true")) == 20
    assert len(await register(api_client, eng, include_optional="true", include_cancelled="true")) == 21
    assert [v["number"] for v in await register(api_client, eng, flags="optional")] == ["2"]
    assert [v["number"] for v in await register(api_client, eng, flags="cancelled")] == ["3"]
    assert len(await register(api_client, eng, type="Payment")) == 4
    assert len(await register(api_client, eng, ledger_id=await ledger_id(api_client, eng, "Cash"))) == 3
    assert len(await register(api_client, eng, min_amount="5000")) == 6
    assert len(await register(api_client, eng, **{"from": "2026-01-01", "to": "2026-03-31"})) == 5
    paged = await register(api_client, eng, limit=5)
    assert len(paged) == 19 and len({v["voucher_id"] for v in paged}) == 19
    assert [v["date"] for v in paged] == sorted(v["date"] for v in paged)
    assert (await api_client.get(f"{base(eng)}/vouchers", params={"flags": "bogus"})).status_code in (400, 422)

    csv = await api_client.get(f"{base(eng)}/vouchers.csv", params={"type": "Payment"})
    assert csv.content.startswith(b"\xef\xbb\xbf") and csv.content.count(b"\n") == 5


async def test_voucher_detail(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    by_key = {(v["voucher_type"], v["number"]): v["voucher_id"] for v in await register(api_client, eng)}
    sale = (await api_client.get(f"{base(eng)}/vouchers/{by_key[('Sales', '1')]}")).json()
    assert sale["date"] == "2025-04-10" and sale["party"] == "Debtor A" and sale["flags"] == []
    assert [(ln["ledger"], ln["debit"], ln["credit"]) for ln in sale["lines"]] == [("Debtor A", "5900.00", "0.00"), ("Sales", "0.00", "5900.00")]
    assert [(b["bill_name"], b["bill_type"], b["amount"]) for b in sale["bill_allocations"]] == [("INV-1", "new_ref", "5900.00")]
    purchase = (await api_client.get(f"{base(eng)}/vouchers/{by_key[('Purchase', '3')]}")).json()
    assert [(i["item"], i["qty"], i["side"]) for i in purchase["inventory_lines"]] == [("Item A", "5.0000", "debit")] or purchase["inventory_lines"][0]["item"] == "Item A"
    assert sale["source_record_id"] and (await api_client.get(f"{base(eng)}/vouchers/{uuid.uuid4()}")).status_code == 404
    items = (await api_client.get(f"{base(eng)}/stock-items")).json()["items"]
    a = next(i for i in items if i["name"] == "Item A")
    assert (a["opening_qty"], a["inward_qty"], a["outward_qty"], a["closing_qty"]) == ("10.0000", "5.0000", "20.0000", "-5.0000")
    assert len((await api_client.get(f"{base(eng)}/stock-items", params={"search": "item b"})).json()["items"]) == 1


async def test_scoping_other_firm_and_foreign_snapshot(db_session, file_store, api_client, session_factory):
    eng = await m4_engagement(db_session, file_store)
    other = await api_client.get(f"{base(eng)}/groups", headers={"X-Firm-Id": str(uuid.uuid4())})
    assert other.status_code in (401, 403, 404)
    assert (await api_client.get(f"{base(eng)}/groups", params={"snapshot_id": str(uuid.uuid4())})).status_code == 404
    assert (await api_client.get(f"{API}/engagements/{uuid.uuid4()}/explorer/groups")).status_code == 404


# ------------------------------------------------------------------------------ run outputs
async def test_run_output_endpoints(db_session, session_factory, file_store, api_client, queued):
    eng = await m4_engagement(db_session, file_store)
    await make_prior_year(db_session, file_store, eng)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.ledger_links", value=LINK)
    run = await run_stages(db_session, session_factory, eng, ["m4.opening_balances", "m4.inventory", "m4.party_balances"])
    assert run.status == "completed", run.error_summary
    url = f"{API}/audit-runs/{run.id}/m4"

    tb = (await api_client.get(f"{url}/trial-balance", params={"limit": 4})).json()
    assert tb["total"] == 15 and len(tb["items"]) == 4 and tb["summary"]["closing_debit_total"] == "177200.00"
    assert "firm_id" not in tb["items"][0] and tb["items"][0]["closing_debit"] is not None
    assert (await api_client.get(f"{url}/trial-balance", params={"nature": "income"})).json()["total"] == 2
    assert (await api_client.get(f"{url}/trial-balance", params={"search": "bank"})).json()["total"] == 1

    cmp_ = (await api_client.get(f"{url}/opening-comparison", params={"status": "differs"})).json()["items"]
    assert sorted(i["cy_ledger_key"] for i in cmp_) == ["hdfc bank", "owner capital"]
    stock = (await api_client.get(f"{url}/stock-summary")).json()
    assert len(stock["items"]) == 4 and stock["totals"]["opening_difference"] == "-28460.00"
    payables = (await api_client.get(f"{url}/party-balances", params={"side": "payable"})).json()["items"]
    assert sorted(p["ledger_name"] for p in payables) == ["Creditor X", "Creditor Y"]
    assert len((await api_client.get(f"{url}/party-balances", params={"search": "debtor a"})).json()["items"]) == 1
    debtor_a = await ledger_id(api_client, eng, "Debtor A")
    bills = (await api_client.get(f"{url}/open-bills", params={"ledger_id": debtor_a})).json()["items"]
    assert sorted(b["bill_name"] for b in bills) == ["INV-1", "INV-5", "OLD-1"]
    assert [b["bill_name"] for b in (await api_client.get(f"{url}/open-bills", params={"bucket": ">365"})).json()["items"]] == ["OLD-1"]
    days = (await api_client.get(f"{url}/cash-day-balances", params={"negative_only": "true"})).json()["items"]
    assert [(d["day"], d["closing_net"]) for d in days] == [("2025-09-01", "-1000.00")]

    assert (await api_client.get(f"{API}/audit-runs/{uuid.uuid4()}/m4/trial-balance")).status_code == 404
    assert (await api_client.get(f"{url}/trial-balance", headers={"X-Firm-Id": str(uuid.uuid4())})).status_code in (401, 403, 404)


async def test_prior_year_candidates_and_template(db_session, file_store, api_client):
    eng = await m4_engagement(db_session, file_store)
    empty = (await api_client.get(f"{API}/engagements/{eng.id}/prior-year/candidates")).json()
    assert empty == {"candidates": [], "selected_engagement_id": None, "unlinked_prior_year": [], "unlinked_current_year": []}
    py_eng = await make_prior_year(db_session, file_store, eng)
    body = (await api_client.get(f"{API}/engagements/{eng.id}/prior-year/candidates")).json()
    assert body["selected_engagement_id"] == str(py_eng.id) and body["candidates"][0]["has_active_snapshot"] is True
    assert sorted(i["ledger_name"] for i in body["unlinked_prior_year"]) == ["Proprietor Capital", "Retired Loan"]
    assert sorted(i["ledger_name"] for i in body["unlinked_current_year"]) == ["ICICI OD", "Owner Capital"]
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.ledger_links", value=LINK)
    after = (await api_client.get(f"{API}/engagements/{eng.id}/prior-year/candidates")).json()
    assert [i["ledger_name"] for i in after["unlinked_prior_year"]] == ["Retired Loan"]
    assert [i["ledger_name"] for i in after["unlinked_current_year"]] == ["ICICI OD"]

    tpl = await api_client.get(f"{API}/m4/templates/prior-year-tb.csv")
    assert tpl.status_code == 200 and tpl.text.strip() == "ledger_name,group_name,closing_debit,closing_credit"


# ------------------------------------------------------------------------------ applier
async def test_py_ledger_link_suggestion_applier(db_session, file_store):
    eng = await m4_engagement(db_session, file_store)

    async def link_values():
        items = (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"]
        return link_rows(next(i["value"] for i in items if i["key"] == "prior_year.ledger_links"))

    payload = {"py_ledger_name": "Proprietor Capital", "cy_ledger_name": "Owner Capital"}
    s = await suggestion_service.create(db_session, firm_id=eng.firm_id, engagement_id=eng.id, kind="py_ledger_link", payload=payload)
    done = await suggestion_service.accept(db_session, eng.firm_id, s.id)
    assert done.status == "accepted" and done.applied_ref == "input:prior_year.ledger_links"
    assert await link_values() == [payload]
    again = await suggestion_service.create(db_session, firm_id=eng.firm_id, engagement_id=eng.id, kind="py_ledger_link", payload=payload)
    await suggestion_service.accept(db_session, eng.firm_id, again.id)
    assert await link_values() == [payload]  # no duplicate row
    other = await suggestion_service.create(db_session, firm_id=eng.firm_id, engagement_id=eng.id, kind="py_ledger_link",
                                            payload={"py_ledger_name": "A", "cy_ledger_name": "B"})
    await suggestion_service.accept(db_session, eng.firm_id, other.id)
    assert len(await link_values()) == 2
    bad = await suggestion_service.create(db_session, firm_id=eng.firm_id, engagement_id=eng.id, kind="py_ledger_link", payload={"py_ledger_name": "A"})
    with pytest.raises(ValidationFailedError):
        await suggestion_service.accept(db_session, eng.firm_id, bad.id)


# ------------------------------------------------------------------------------ CLI
def test_cli_tb_and_ledger(monkeypatch):
    runner = CliRunner()
    led = {"ledger_id": "L1", "ledger_name": "Cash", "group_path": "Primary > Cash-in-Hand", "opening_debit": "5000.00", "opening_credit": "0.00",
           "period_debit": "6000.00", "period_credit": "6000.00", "closing_debit": "5000.00", "closing_credit": "0.00"}

    def handler(req):
        path = req.url.path
        if path.endswith("/explorer/ledgers"):
            return httpx.Response(200, json={"items": [led], "total": 1, "limit": 500, "offset": 0})
        if path.endswith("/statement"):
            return httpx.Response(200, json={"opening_balance": "5000.00", "opening_side": "Dr", "next_cursor": None, "items": [
                {"date": "2025-04-05", "voucher_type": "Payment", "number": "3", "counter_ledgers": ["Rent"], "debit": "0.00",
                 "credit": "2000.00", "running_balance": "3000.00", "running_side": "Dr"}]})
        return httpx.Response(404, json={"detail": "x"})

    monkeypatch.setattr(commands, "_client", lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler)))
    table = runner.invoke(commands.app, ["tb", "E1"])
    assert table.exit_code == 0 and "Cash" in table.output and "1 ledger(s)" in table.output
    csv = runner.invoke(commands.app, ["tb", "E1", "--csv"])
    assert csv.exit_code == 0 and csv.output.splitlines()[0].startswith("ledger_name,group_path") and "Cash,Primary > Cash-in-Hand,5000.00" in csv.output
    out = runner.invoke(commands.app, ["ledger", "E1", "cash"])
    assert out.exit_code == 0 and "3000.00 Dr" in out.output and "Rent" in out.output
    assert json.dumps(led)  # sanity: fixture is serialisable
