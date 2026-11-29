"""``audit`` command-line client. Talks to a running API server over HTTP.

    audit ingest ./export.xml --engagement <uuid>
    audit report <job_id>
    audit issues <job_id> --severity blocking
    audit client validate-pan ABCFX1234F
    audit client create --pan ABCFX1234F --name "X Traders" --constitution partnership_firm
    audit client list --search traders
    audit client add-gstin <client_id> <GSTIN>
    audit engagement create <client_id> --fy 2025-26
    audit engagement readiness <engagement_id>
    audit rules load | audit rules list
    audit run start <engagement_id> --stage framework.selftest | audit run status <run_id> | audit run reproduce <run_id>
    audit findings <engagement_id> --stage <key> [--rule <rule_id>] --status open
    audit jet <engagement_id> [--min-score 3]
    audit tb <engagement_id> [--csv] | audit ledger <engagement_id> "<ledger name>"
    audit mapping status <engagement_id> | draft <engagement_id> [--scratch] | export <version_id> > f.csv | import <version_id> f.csv | approve <version_id> --note "..."

Identity: set AUDIT_CLI_USER_ID (preferred) or AUDIT_CLI_FIRM_ID (dev); sent as X-User-Id / X-Firm-Id.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
import typer
from rich.console import Console
from rich.table import Table

from app.config import settings

app = typer.Typer(name="audit", help="Tax Audit Platform CLI", no_args_is_help=True)
client_app = typer.Typer(help="Client onboarding (M2)", no_args_is_help=True)
engagement_app = typer.Typer(help="Engagements (M2)", no_args_is_help=True)
app.add_typer(client_app, name="client")
rules_app = typer.Typer(help="Rule packs and law references (M3)", no_args_is_help=True)
run_app = typer.Typer(help="Audit runs (M3)", no_args_is_help=True)
app.add_typer(engagement_app, name="engagement")
app.add_typer(rules_app, name="rules")
app.add_typer(run_app, name="run")
mapping_app = typer.Typer(help="Ledger mapping (M5)", no_args_is_help=True)
app.add_typer(mapping_app, name="mapping")
console = Console()

API = "/api/v1"
POLL_SECONDS = 2.0
TERMINAL_STATUSES = {"completed", "failed"}


def _identity_headers() -> dict[str, str]:
    headers: dict[str, str] = {}
    if settings.cli_user_id:
        headers["X-User-Id"] = settings.cli_user_id
    if settings.cli_firm_id:
        headers["X-Firm-Id"] = settings.cli_firm_id
    return headers


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=settings.api_url, timeout=httpx.Timeout(60.0, read=600.0), headers=_identity_headers()
    )


def _check(resp: httpx.Response) -> Any:
    if resp.is_success:
        return resp.json()
    errors: list[dict] = []
    try:
        body = resp.json()
        detail = body.get("detail", resp.text)
        errors = body.get("errors") or []
    except ValueError:
        detail = resp.text
    console.print(f"[red]Error {resp.status_code}:[/red] {detail}")
    for err in errors:
        console.print(f"  [red]{err.get('code')}[/red] {err.get('field') or ''}: {err.get('message')}")
    if resp.status_code == 401:
        console.print("Set AUDIT_CLI_USER_ID (or AUDIT_CLI_FIRM_ID in dev) to identify yourself.")
    raise typer.Exit(code=1)


def _print_report(report: dict) -> None:
    gate = report["gate_result"]
    colour = {"pass": "green", "pass_with_warnings": "yellow", "fail": "red"}.get(gate, "white")
    console.print(f"\nGate: [bold {colour}]{gate}[/bold {colour}]   status: {report['status']}")
    if report.get("duration_seconds") is not None:
        console.print(f"Duration: {report['duration_seconds']:.1f}s")

    counts = Table(title="Records parsed")
    counts.add_column("Type")
    counts.add_column("Count", justify="right")
    for rtype, n in sorted(report.get("counts", {}).items()):
        counts.add_row(rtype, str(n))
    console.print(counts)

    ct = report.get("control_totals") or {}
    if ct:
        totals = Table(title="Control totals")
        totals.add_column("Item")
        totals.add_column("Value", justify="right")
        for key in (
            "voucher_normal", "voucher_cancelled", "voucher_optional", "voucher_post_dated",
            "voucher_out_of_period", "total_debit", "total_credit", "opening_debit_total",
            "opening_credit_total", "closing_debit_total", "closing_credit_total", "tb_net",
            "min_voucher_date", "max_voucher_date", "distinct_ledgers_used",
        ):
            if key in ct:
                totals.add_row(key, str(ct[key]))
        totals.add_row("canonical_content_hash", str(ct.get("canonical_content_hash", ""))[:16] + "...")
        console.print(totals)

    summary = report.get("issue_summary", {})
    console.print(
        f"Issues: [red]{summary.get('blocking', 0)} blocking[/red], "
        f"[yellow]{summary.get('warning', 0)} warning[/yellow], {summary.get('info', 0)} info"
    )


@app.command()
def ingest(
    file: Path = typer.Argument(..., exists=True, dir_okay=False, help="Path to Tally export file"),
    engagement_id: str = typer.Option(..., "--engagement", "-e", help="Engagement UUID"),
    force: bool = typer.Option(False, "--force", "-f", help="Re-ingest even if already ingested"),
):
    """Ingest a Tally export file for an engagement."""
    with _client() as http:
        with console.status("Uploading..."), open(file, "rb") as fh:
            up = _check(http.post(
                f"{API}/engagements/{engagement_id}/uploads",
                files={"file": (file.name, fh, "application/octet-stream")},
            ))
        console.print(f"Uploaded {file.name}: sha256 {up['sha256'][:12]}..., {up['size_bytes']:,} bytes")

        job = _check(http.post(f"{API}/uploads/{up['file_id']}/ingest", json={"force": force}))
        job_id = job["job_id"]
        console.print(f"Job {job_id} queued")

        with console.status("Ingesting...") as status:
            while True:
                st = _check(http.get(f"{API}/ingestion-jobs/{job_id}"))
                status.update(f"Ingesting... [{st['status']}]")
                if st["status"] in TERMINAL_STATUSES:
                    break
                time.sleep(POLL_SECONDS)

        _print_report(_check(http.get(f"{API}/ingestion-jobs/{job_id}/report")))


@app.command("eval")
def eval_cmd(
    alias: str = typer.Argument(..., help="verifier or query_plan run free; model-backed aliases need --live --budget-usd"),
    live: bool = typer.Option(False, "--live", help="Allow calls to the live model provider (costs money)"),
    budget_usd: float = typer.Option(None, "--budget-usd", help="Spending cap of this evaluation"),
):
    """Run the evaluation harness of an agent alias (M13 section 9); results go to tests/evals/results."""
    import json as _json  # noqa: PLC0415

    from app.agents import evals  # noqa: PLC0415

    try:
        result = evals.run(alias, live=live, budget_usd=budget_usd)
    except (PermissionError, FileNotFoundError, NotImplementedError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1) from exc
    console.print_json(_json.dumps(result))


@app.command()
def report(job_id: str = typer.Argument(...)):
    """Display the ingestion report for a completed job."""
    with _client() as http:
        _print_report(_check(http.get(f"{API}/ingestion-jobs/{job_id}/report")))


@app.command()
def issues(
    job_id: str = typer.Argument(...),
    severity: str = typer.Option(None, "--severity", "-s", help="blocking | warning | info"),
):
    """List ingestion issues for a job."""
    params = {"severity": severity} if severity else {}
    with _client() as http:
        rows = _check(http.get(f"{API}/ingestion-jobs/{job_id}/issues", params=params))
    table = Table(title=f"Issues for job {job_id}")
    for col in ("Severity", "Code", "Message"):
        table.add_column(col, overflow="fold")
    style = {"blocking": "red", "warning": "yellow", "info": "dim"}
    for r in rows:
        table.add_row(f"[{style.get(r['severity'], 'white')}]{r['severity']}[/]", r["code"], r["message"])
    console.print(table)
    console.print(f"{len(rows)} issue(s)")


# ---------------------------------------------------------------------------- M2: client
@client_app.command("validate-pan")
def validate_pan_cmd(pan: str = typer.Argument(...), constitution: str = typer.Option(None, "--constitution", "-c")):
    """Validate a PAN offline (format, holder type, company rejection)."""
    with _client() as http:
        res = _check(http.post(f"{API}/onboarding/pan/validate", json={"pan": pan, "constitution": constitution}))
    if res["valid"]:
        console.print(f"[green]Valid[/green] {res['normalized']}  holder type {res['holder_type']}  "
                      f"allowed constitutions: {', '.join(res['allowed_constitutions'])}")
    else:
        console.print(f"[red]Invalid[/red] {res['normalized'] or pan}")
    for p in res["errors"]:
        console.print(f"  [red]{p['code']}[/red] {p['message']}")
    for p in res["warnings"]:
        console.print(f"  [yellow]{p['code']}[/yellow] {p['message']}")
    if not res["valid"]:
        raise typer.Exit(code=1)


@client_app.command("create")
def client_create(
    pan: str = typer.Option(..., "--pan"),
    name: str = typer.Option(..., "--name"),
    constitution: str = typer.Option(..., "--constitution", "-c"),
    gst_status: str = typer.Option("unknown", "--gst-status", help="registered | unregistered | unknown"),
    state_code: str = typer.Option(None, "--state-code", help="GST state code, e.g. 27"),
):
    """Create a client (validated; companies are rejected)."""
    body = {"pan": pan, "name": name, "constitution": constitution, "gst_registration_status": gst_status}
    if state_code:
        body["state_code"] = state_code
    with _client() as http:
        c = _check(http.post(f"{API}/clients", json=body))
    console.print(f"Created client {c['id']}  ({c['onboarding_status']})  {c['name']}")


@client_app.command("list")
def client_list(search: str = typer.Option(None, "--search", "-s"), status: str = typer.Option(None, "--status")):
    """List clients of your firm."""
    params = {k: v for k, v in {"search": search, "status": status}.items() if v}
    with _client() as http:
        page = _check(http.get(f"{API}/clients", params=params))
    table = Table(title="Clients")
    for col in ("ID", "Name", "PAN", "Constitution", "Status"):
        table.add_column(col, overflow="fold")
    for c in page["items"]:
        table.add_row(c["id"], c["name"], c["pan"] or "", c["constitution"] or "", c["onboarding_status"])
    console.print(table)
    console.print(f"{page['total']} client(s)")


@client_app.command("add-gstin")
def client_add_gstin(
    client_id: str = typer.Argument(...), gstin: str = typer.Argument(...),
    primary: bool = typer.Option(False, "--primary"),
):
    """Add a GST registration to a client (checksum and PAN match are validated)."""
    with _client() as http:
        reg = _check(http.post(f"{API}/clients/{client_id}/gst-registrations", json={"gstin": gstin, "is_primary": primary}))
    console.print(f"Added GSTIN registration {reg['id']} (state {reg['state_code']})")


# ---------------------------------------------------------------------------- M2: engagement
@engagement_app.command("create")
def engagement_create(client_id: str = typer.Argument(...), fy: str = typer.Option(..., "--fy", help="e.g. 2025-26")):
    """Create an engagement for a client and financial year."""
    with _client() as http:
        e = _check(http.post(f"{API}/clients/{client_id}/engagements", json={"fy_label": fy}))
    console.print(f"Created engagement {e['id']}  FY {e['fy_label']}  AY {e['assessment_year']}  rule pack {e['rule_pack']}")


@engagement_app.command("readiness")
def engagement_readiness(engagement_id: str = typer.Argument(...)):
    """Show what is still missing before an audit run can start."""
    with _client() as http:
        r = _check(http.get(f"{API}/engagements/{engagement_id}/readiness"))
    table = Table(title="Readiness")
    for col in ("Item", "Status", "Blocking", "Message"):
        table.add_column(col, overflow="fold")
    colour = {"ok": "green", "warning": "yellow", "missing": "red"}
    for i in r["items"]:
        table.add_row(i["key"], f"[{colour[i['status']]}]{i['status']}[/]", "yes" if i["blocking"] else "no", i["message"])
    console.print(table)
    console.print("[green]Ready for audit[/green]" if r["ready_for_audit"] else "[red]Not ready for audit[/red]")


# ---------------------------------------------------------------------------- M3
TERMINAL_RUN = ("completed", "partial", "failed", "cancelled")


@rules_app.command("load")
def rules_load(path: Path = typer.Option(None, "--path", help="rules directory (default: ./rules of the install)")):
    """Load law references and rule packs into the database (idempotent; direct DB access)."""
    import asyncio

    from app.audit.packs import load_rules
    from app.db.engine import async_session_factory, engine

    async def go():
        try:
            async with async_session_factory() as db:
                return await load_rules(db, path or settings.rules_path, enable_selftest=settings.enable_selftest)
        finally:
            await engine.dispose()

    report = asyncio.run(go())
    for label in report.loaded:
        console.print(f"[green]loaded[/green]    {label}")
    for label in report.unchanged:
        console.print(f"[dim]unchanged[/dim] {label}")
    for r in report.refused:
        console.print(f"[red]refused[/red]   {r['item']}: {r['reason']}")
    if report.refused:
        raise typer.Exit(code=1)


@rules_app.command("list")
def rules_list():
    """List loaded rule packs and the registered stages."""
    with _client() as http:
        packs = _check(http.get(f"{API}/rule-packs"))
        stages = _check(http.get(f"{API}/stages"))
    table = Table(title="Rule packs")
    for col in ("Pack", "Version", "Supported FY", "Review"):
        table.add_column(col)
    for p in packs:
        table.add_row(p["pack_id"], p["version"], f"{p['supported_fy_from']} .. {p['supported_fy_to']}", p["review_status"])
    console.print(table)
    st = Table(title="Stages")
    for col in ("Key", "Module", "Depends on", "Title"):
        st.add_column(col, overflow="fold")
    for s in stages:
        st.add_row(s["key"], s["module"], ", ".join(s["depends_on"]), s["title"])
    console.print(st)


def _print_run(run: dict) -> None:
    colour = {"completed": "green", "partial": "yellow", "failed": "red", "cancelled": "red"}.get(run["status"], "white")
    console.print(f"Run {run['id']}  [{colour}]{run['status']}[/{colour}]  pack {run['rule_pack']['pack_id']} v{run['rule_pack']['version']}")
    console.print(f"checksum {run['checksum'] or '-'}  reproducible {run['reproducible']}  code {run['code_version']}")
    table = Table()
    for col in ("Seq", "Stage", "Status", "Findings", "Note"):
        table.add_column(col, overflow="fold")
    for s in run["stages"]:
        table.add_row(str(s["seq"]), s["stage_key"], s["status"], str(s["finding_count"]), s["skipped_reason"] or s["error"] or "")
    console.print(table)


def _wait_for_run(http: httpx.Client, run_id: str, label: str) -> dict:
    with console.status(label) as status:
        while True:
            run = _check(http.get(f"{API}/audit-runs/{run_id}"))
            status.update(f"{label} [{run['status']}]")
            if run["status"] in TERMINAL_RUN:
                return run
            time.sleep(POLL_SECONDS)


@run_app.command("start")
def run_start(
    engagement_id: str = typer.Argument(...),
    stage: list[str] = typer.Option(..., "--stage", "-s", help="stage key (repeatable)"),
    no_deps: bool = typer.Option(False, "--no-deps", help="do not add dependency stages"),
    wait: bool = typer.Option(True, "--wait/--no-wait"),
):
    """Start an audit run; gate failures are listed with their codes."""
    with _client() as http:
        started = _check(http.post(f"{API}/engagements/{engagement_id}/audit-runs",
                                   json={"stages": stage, "include_dependencies": not no_deps}))
        run_id = started["audit_run_id"]
        console.print(f"Run {run_id} queued; stages: {', '.join(started['stages_planned'])}")
        if wait:
            _print_run(_wait_for_run(http, run_id, "Running..."))


@run_app.command("status")
def run_status(run_id: str = typer.Argument(...)):
    """Show a run with its stages."""
    with _client() as http:
        _print_run(_check(http.get(f"{API}/audit-runs/{run_id}")))


@run_app.command("reproduce")
def run_reproduce(run_id: str = typer.Argument(...)):
    """Re-run with identical pins and report whether the checksum matches."""
    with _client() as http:
        started = _check(http.post(f"{API}/audit-runs/{run_id}/reproduce"))
        run = _wait_for_run(http, started["audit_run_id"], "Reproducing...")
    _print_run(run)
    console.print("[green]Reproducible[/green]" if run["reproducible"] else "[red]NOT reproducible[/red]")
    if not run["reproducible"]:
        raise typer.Exit(code=1)


@app.command("findings")
def findings_cmd(
    engagement_id: str = typer.Argument(...),
    stage: str = typer.Option(None, "--stage"),
    rule: str = typer.Option(None, "--rule", help="rule id, e.g. M6.CASH.40A3_DAY_LIMIT"),
    status: str = typer.Option(None, "--status"),
    severity: str = typer.Option(None, "--severity"),
    all_runs: bool = typer.Option(False, "--all", help="include findings of earlier runs"),
):
    """List findings (head results by default)."""
    params = {k: v for k, v in {"stage": stage, "rule_id": rule, "status": status, "severity": severity}.items() if v}
    params["scope"] = "all" if all_runs else "current"
    with _client() as http:
        page = _check(http.get(f"{API}/engagements/{engagement_id}/findings", params=params))
    table = Table(title="Findings")
    for col in ("Severity", "Status", "Rule", "Title", "Amount"):
        table.add_column(col, overflow="fold")
    for f in page["items"]:
        table.add_row(f["severity"], f["status"] + (" *" if f["needs_reconfirmation"] else ""), f["rule_id"], f["title"], f["amount"] or "")
    console.print(table)
    console.print(f"{page['total']} finding(s)  (* = amount changed since your earlier conclusion)")


def _dr_cr(debit: str, credit: str) -> str:
    return debit if debit != "0.00" else credit


@app.command("tb")
def tb_cmd(
    engagement_id: str = typer.Argument(...),
    csv_out: bool = typer.Option(False, "--csv", help="print CSV instead of a table"),
    search: str = typer.Option(None, "--search", "-s"),
):
    """Trial balance of the active snapshot (explorer view, audit population)."""
    params: dict[str, Any] = {"limit": 500, "offset": 0}
    if search:
        params["search"] = search
    rows: list[dict] = []
    with _client() as http:
        while True:
            page = _check(http.get(f"{API}/engagements/{engagement_id}/explorer/ledgers", params=params))
            rows += page["items"]
            if len(rows) >= page["total"] or not page["items"]:
                break
            params["offset"] += params["limit"]
    cols = ("ledger_name", "group_path", "opening_debit", "opening_credit", "period_debit", "period_credit", "closing_debit", "closing_credit")
    if csv_out:
        import csv as _csv
        import sys

        writer = _csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(cols)
        writer.writerows([[r[c] for c in cols] for r in rows])
        return
    table = Table(title="Trial balance")
    for col in ("Ledger", "Group", "Opening Dr", "Opening Cr", "Debit", "Credit", "Closing Dr", "Closing Cr"):
        table.add_column(col, overflow="fold")
    for r in rows:
        table.add_row(*[r[c] or "" for c in cols])
    console.print(table)
    console.print(f"{len(rows)} ledger(s)")


@app.command("ledger")
def ledger_cmd(engagement_id: str = typer.Argument(...), name: str = typer.Argument(..., help="ledger name (exact, case-insensitive)"),
               limit: int = typer.Option(200, "--limit")):
    """Ledger account with running balance, in Tally order."""
    with _client() as http:
        found = _check(http.get(f"{API}/engagements/{engagement_id}/explorer/ledgers", params={"search": name, "limit": 50}))
        match = [i for i in found["items"] if i["ledger_name"].casefold() == name.casefold()] or found["items"]
        if not match:
            console.print(f"[red]No ledger matches '{name}'.[/red]")
            raise typer.Exit(code=1)
        if len(match) > 1:
            console.print("Several ledgers match; be more specific: " + ", ".join(i["ledger_name"] for i in match))
            raise typer.Exit(code=1)
        led = match[0]
        st = _check(http.get(f"{API}/engagements/{engagement_id}/explorer/ledgers/{led['ledger_id']}/statement", params={"limit": limit}))
    table = Table(title=f"{led['ledger_name']}   (opening {st['opening_balance']} {st['opening_side']})")
    for col in ("Date", "Type", "No.", "Against", "Debit", "Credit", "Balance"):
        table.add_column(col, overflow="fold")
    for i in st["items"]:
        table.add_row(i["date"], i["voucher_type"], i["number"] or "", ", ".join(i["counter_ledgers"]), i["debit"], i["credit"],
                      f"{i['running_balance']} {i['running_side']}")
    console.print(table)
    if st["next_cursor"]:
        console.print(f"(first {limit} rows shown; use --limit for more)")


@mapping_app.command("status")
def mapping_status(engagement_id: str = typer.Argument(...)):
    """Approved and draft mapping of an engagement, and whether the approved one covers the books."""
    with _client() as http:
        s = _check(http.get(f"{API}/engagements/{engagement_id}/mapping"))
    a, d = s["approved"], s["draft"]
    console.print(f"Approved: {'version ' + str(a['version_no']) + ', ' + str(a['uncovered_ledgers']) + ' ledger(s) not covered' if a else 'none'}")
    console.print(f"Draft:    {'version ' + str(d['version_no']) + '  ' + str(d['stats']) + '  id ' + d['id'] if d else 'none'}")
    console.print(f"Coverage OK: {s['coverage_ok']}")


@mapping_app.command("draft")
def mapping_draft(engagement_id: str = typer.Argument(...), scratch: bool = typer.Option(False, "--scratch", help="ignore the approved version")):
    """Create the draft mapping (from the latest approved version unless --scratch)."""
    with _client() as http:
        v = _check(http.post(f"{API}/engagements/{engagement_id}/mapping-versions", json={"from": "scratch" if scratch else "latest_approved"}))
    console.print(f"Draft version {v['version_no']} created  {v['stats']}  id {v['id']}")


@mapping_app.command("export")
def mapping_export(version_id: str = typer.Argument(...)):
    """Write the mapping as CSV to standard output (redirect it to a file)."""
    import sys

    with _client() as http:
        resp = http.get(f"{API}/mapping-versions/{version_id}/export.csv")
        if not resp.is_success:
            _check(resp)
    sys.stdout.buffer.write(resp.content)


@mapping_app.command("import")
def mapping_import(version_id: str = typer.Argument(...), file: Path = typer.Argument(..., exists=True, dir_okay=False)):
    """Apply an edited mapping CSV to the draft (all rows are checked first; nothing is applied on any error)."""
    with _client() as http:
        r = _check(http.post(f"{API}/mapping-versions/{version_id}/import", files={"file": (file.name, file.read_bytes(), "text/csv")}))
    console.print(f"Imported {r['rows']} row(s): {r['updated']} changed, {r['unchanged']} unchanged.")


@mapping_app.command("approve")
def mapping_approve(version_id: str = typer.Argument(...), note: str = typer.Option(None, "--note", "-n")):
    """Validate and approve a draft; blockers are listed and nothing is approved."""
    with _client() as http:
        v = _check(http.post(f"{API}/mapping-versions/{version_id}/approve", json={"note": note}))
    console.print(f"Mapping version {v['version_no']} approved (checksum {v['checksum'][:12]}...).")


@app.command("jet")
def jet_cmd(engagement_id: str = typer.Argument(...), min_score: int = typer.Option(3, "--min-score", help="show entries with at least this many risk attributes"),
            limit: int = typer.Option(50, "--limit")):
    """Journal entry testing: reconciliation banner, notes and the highest-scoring entries of the current m7.jet result."""
    with _client() as http:
        status = _check(http.get(f"{API}/engagements/{engagement_id}/stage-status"))
        head = next((s for s in status["stages"] if s["stage_key"] == "m7.jet" and s.get("head")), None)
        if head is None:
            console.print("[red]m7.jet has not been run for this engagement.[/red]")
            raise typer.Exit(code=1)
        run_id = head["head"]["audit_run_id"]
        prof = _check(http.get(f"{API}/audit-runs/{run_id}/m7/profile"))
        page = _check(http.get(f"{API}/audit-runs/{run_id}/m7/entries", params={"min_score": min_score, "limit": limit}))
    rec = prof["reconciliation"]
    console.print(f"Population: {rec['voucher_count']} vouchers, debits {rec['population_debit']} - " + ("[green]reconciled[/green]" if prof["reconciled"] else "[red]NOT reconciled[/red]"))
    for note in prof["notes"]:
        console.print(f"  note: {note}")
    table = Table(title=f"Entries with score >= {min_score}")
    for col in ("Score", "Date", "Type", "Amount", "User", "Attributes"):
        table.add_column(col, overflow="fold")
    for e in page["items"]:
        table.add_row(str(e["score"]), e["date"], e["voucher_type"], e["amount"], e["user"] or "", ", ".join(e["attributes"]))
    console.print(table)
    console.print(f"{page['total']} entr{'y' if page['total'] == 1 else 'ies'}")


if __name__ == "__main__":
    app()
