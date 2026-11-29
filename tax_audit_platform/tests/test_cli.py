"""CLI tests against a mocked HTTP server (no database / API needed)."""
import json

import httpx
from typer.testing import CliRunner

from app.cli import commands

runner = CliRunner()

REPORT = {
    "job_id": "j1", "status": "completed", "gate_result": "pass_with_warnings",
    "counts": {"voucher": 8, "ledger": 5}, "duration_seconds": 1.5,
    "issue_summary": {"blocking": 0, "warning": 1, "info": 2},
    "control_totals": {"total_debit": "13620.00", "tb_net": "0.00", "canonical_content_hash": "ab" * 32},
}


def _mock_client(handler):
    return lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))


def test_ingest_uploads_triggers_polls_and_prints_report(tmp_path, monkeypatch):
    export = tmp_path / "t.xml"
    export.write_bytes(b"<ENVELOPE/>")
    calls = []
    statuses = iter(["parsing", "loading", "completed"])

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path.endswith("/uploads"):
            return httpx.Response(201, json={"file_id": "f1", "sha256": "a" * 64, "size_bytes": 11})
        if req.url.path.endswith("/ingest"):
            assert json.loads(req.content) == {"force": True}
            return httpx.Response(202, json={"job_id": "j1"})
        if req.url.path.endswith("/report"):
            return httpx.Response(200, json=REPORT)
        return httpx.Response(200, json={"status": next(statuses)})

    monkeypatch.setattr(commands, "_client", _mock_client(handler))
    monkeypatch.setattr(commands, "POLL_SECONDS", 0)
    result = runner.invoke(commands.app, ["ingest", str(export), "-e", "eng-1", "--force"])
    assert result.exit_code == 0, result.output
    assert "pass_with_warnings" in result.output and "13620.00" in result.output
    assert calls[0] == ("POST", "/api/v1/engagements/eng-1/uploads")
    assert sum(1 for m, p in calls if p == "/api/v1/ingestion-jobs/j1") == 3


def test_report_and_issues_commands(monkeypatch):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/report"):
            return httpx.Response(200, json=REPORT)
        assert req.url.params["severity"] == "blocking"
        return httpx.Response(200, json=[{"severity": "blocking", "code": "DQ003", "message": "does not balance"}])

    monkeypatch.setattr(commands, "_client", _mock_client(handler))
    assert "warning" in runner.invoke(commands.app, ["report", "j1"]).output
    out = runner.invoke(commands.app, ["issues", "j1", "--severity", "blocking"])
    assert out.exit_code == 0 and "DQ003" in out.output and "1 issue(s)" in out.output


def test_api_errors_exit_nonzero_with_message(tmp_path, monkeypatch):
    export = tmp_path / "t.xml"
    export.write_bytes(b"x")
    monkeypatch.setattr(commands, "_client", _mock_client(
        lambda req: httpx.Response(409, json={"detail": "Identical file already uploaded for this engagement"})))
    result = runner.invoke(commands.app, ["ingest", str(export), "-e", "e"])
    assert result.exit_code == 1 and "already uploaded" in result.output
