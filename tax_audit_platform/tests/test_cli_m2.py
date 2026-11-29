"""M2 CLI smoke tests against a mocked HTTP server (no database / API needed)."""
import json

import httpx
from typer.testing import CliRunner

from app.cli import commands
from app.config import settings

runner = CliRunner()


def mock(handler):
    return lambda: httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler),
                                headers=commands._identity_headers())


def test_validate_pan_valid_and_company(monkeypatch):
    def handler(req):
        pan = json.loads(req.content)["pan"]
        if pan.startswith("ABCC"):
            return httpx.Response(200, json={"valid": False, "normalized": pan, "holder_type": "C", "allowed_constitutions": [],
                                             "errors": [{"code": "PAN_COMPANY_NOT_SUPPORTED", "message": "Companies are not supported"}],
                                             "warnings": []})
        return httpx.Response(200, json={"valid": True, "normalized": pan, "holder_type": "F",
                                         "allowed_constitutions": ["partnership_firm", "llp"], "errors": [], "warnings": []})

    monkeypatch.setattr(commands, "_client", mock(handler))
    ok = runner.invoke(commands.app, ["client", "validate-pan", "ABCFX1234F"])
    assert ok.exit_code == 0 and "Valid" in ok.output and "partnership_firm" in ok.output
    bad = runner.invoke(commands.app, ["client", "validate-pan", "ABCCX1234F"])
    assert bad.exit_code == 1 and "PAN_COMPANY_NOT_SUPPORTED" in bad.output


def test_client_create_list_add_gstin(monkeypatch):
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, req.content))
        if req.method == "POST" and req.url.path == "/api/v1/clients":
            body = json.loads(req.content)
            assert body["gst_registration_status"] == "registered" and body["constitution"] == "partnership_firm"
            return httpx.Response(201, json={"id": "c1", "onboarding_status": "draft", "name": body["name"]})
        if req.method == "GET":
            return httpx.Response(200, json={"items": [{"id": "c1", "name": "X", "pan": "ABCFX1234F", "constitution": "partnership_firm",
                                                        "onboarding_status": "complete"}], "total": 1, "limit": 50, "offset": 0})
        return httpx.Response(201, json={"id": "r1", "state_code": "27"})

    monkeypatch.setattr(commands, "_client", mock(handler))
    r = runner.invoke(commands.app, ["client", "create", "--pan", "ABCFX1234F", "--name", "X", "-c", "partnership_firm", "--gst-status", "registered"])
    assert r.exit_code == 0 and "Created client c1" in r.output
    assert "1 client(s)" in runner.invoke(commands.app, ["client", "list", "--search", "x"]).output
    assert "Added GSTIN" in runner.invoke(commands.app, ["client", "add-gstin", "c1", "27ABCFX1234F1ZD", "--primary"]).output


def test_engagement_create_and_readiness(monkeypatch):
    def handler(req):
        if req.url.path.endswith("/engagements"):
            assert json.loads(req.content) == {"fy_label": "2025-26"}
            return httpx.Response(201, json={"id": "e1", "fy_label": "2025-26", "assessment_year": "2026-27", "rule_pack": "it1961"})
        return httpx.Response(200, json={"engagement_id": "e1", "ready_for_audit": False, "items": [
            {"key": "members", "status": "missing", "blocking": True, "message": "A partnership firm needs at least 2 partners."},
            {"key": "gst_status", "status": "warning", "blocking": False, "message": "GST registration status not stated."}]})

    monkeypatch.setattr(commands, "_client", mock(handler))
    out = runner.invoke(commands.app, ["engagement", "create", "c1", "--fy", "2025-26"]).output
    assert "AY 2026-27" in out and "it1961" in out
    out = runner.invoke(commands.app, ["engagement", "readiness", "e1"]).output
    assert "members" in out and "gst_status" in out and "Not ready for audit" in out  # table text wraps in narrow terminals


def test_validation_errors_and_401_hint(monkeypatch):
    def handler(req):
        if req.method == "POST" and req.url.path.endswith("/clients"):
            return httpx.Response(422, json={"detail": "Client validation failed", "errors": [
                {"code": "CONSTITUTION_PAN_MISMATCH", "field": "constitution", "message": "bad"}]})
        return httpx.Response(401, json={"detail": "No firm context"})

    monkeypatch.setattr(commands, "_client", mock(handler))
    r = runner.invoke(commands.app, ["client", "create", "--pan", "ABCPX1234F", "--name", "X", "-c", "llp"])
    assert r.exit_code == 1 and "CONSTITUTION_PAN_MISMATCH" in r.output
    r = runner.invoke(commands.app, ["client", "list"])
    assert r.exit_code == 1 and "AUDIT_CLI_USER_ID" in r.output


def test_identity_headers_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "cli_user_id", "u-1")
    monkeypatch.setattr(settings, "cli_firm_id", "f-1")
    assert commands._identity_headers() == {"X-User-Id": "u-1", "X-Firm-Id": "f-1"}
    monkeypatch.setattr(settings, "cli_user_id", None)
    monkeypatch.setattr(settings, "cli_firm_id", None)
    assert commands._identity_headers() == {}
