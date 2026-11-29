"""Stage m4.opening_balances: prior-year sources, linking, comparison and rules."""
import io
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import inputs as inputs_mod
from app.audit.orchestrator import execute_run
from app.m4.py_import import PYImportError, parse_py_tb
from app.models.audit_framework import Finding
from app.models.m4 import M4OpeningComparison, M4PyBalance
from app.models.tenancy import Client
from app.services import audit_run_service as svc
from app.services import engagement_service, input_service, snapshot_service, upload_service
from tests import factories as f
from tests.test_m4_trial_balance import findings_by_rule, m4_engagement, run_stages  # noqa: F401

D = Decimal
OB = "m4.opening_balances"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)


async def make_prior_year(db, store, cy_eng, ds=None, content=None):
    client = await db.get(Client, cy_eng.client_id)
    py_eng = await engagement_service.create_for_client(db, cy_eng.firm_id, client, fy_label="2024-25")
    job = await f.ingest(db, store, py_eng, content or f.render_xml(ds or f.m4_prior_year()), "py.xml")
    assert job.status == "completed" and job.gate_result in ("pass", "pass_with_warnings"), await f.issue_codes(db, job.id)
    await snapshot_service.activate_snapshot(db, py_eng.firm_id, (await f.snapshot_of(db, job.id)).id)
    return py_eng


LINK = [{"py_ledger_name": "Proprietor Capital", "cy_ledger_name": "Owner Capital"}]


async def comparison(db, run_id):
    rows = (await db.execute(select(M4OpeningComparison).where(M4OpeningComparison.audit_run_id == run_id))).scalars().all()
    return {(r.cy_ledger_key or r.py_ledger_key): r for r in rows}


# --------------------------------------------------------------------------- pure parsing
CSV = b"ledger_name,group_name,closing_debit,closing_credit\r\nCash,Cash-in-Hand,5000.00,\r\nCapital,Capital Account,0,5000.00\r\n"


def test_csv_parses_to_decimals():
    rows = parse_py_tb(CSV, "py.csv")
    assert [(r.ledger_name, r.group_name, r.closing_debit, r.closing_credit) for r in rows] == [
        ("Cash", "Cash-in-Hand", D("5000.00"), D("0")), ("Capital", "Capital Account", D("0"), D("5000.00"))]
    assert all(isinstance(r.closing_debit, Decimal) for r in rows) and parse_py_tb(b"\xef\xbb\xbf" + CSV)[0].ledger_name == "Cash"


@pytest.mark.parametrize("bad, fragment", [
    (b"name,closing_debit\r\nCash,1\r\n", "ledger_name"),
    (b"ledger_name,closing_debit,closing_credit\r\n", "no data rows"),
    (b"", "empty"),
    (b"ledger_name,closing_debit,closing_credit\r\nCash,1,1\r\n", "only one"),
    (b"ledger_name,closing_debit,closing_credit\r\nCash,1,000.5.2\r\n", "plain non-negative decimal"),
    (b"ledger_name,closing_debit,closing_credit\r\nCash,\"1,000.00\",\r\n", "plain non-negative decimal"),
    (b"ledger_name,closing_debit,closing_credit\r\nCash,-5,\r\n", "plain non-negative decimal"),
    (b"ledger_name,closing_debit,closing_credit\r\nCash,1,\r\ncash,2,\r\n", "appears twice"),
    (b"ledger_name,closing_debit,closing_credit\r\n,1,\r\n", "ledger_name is required"),
    (b"\xff\xfe\x00bad", "UTF-8"),
])
def test_csv_errors_name_the_row(bad, fragment):
    with pytest.raises(PYImportError, match=fragment):
        parse_py_tb(bad)


def test_xlsx_numeric_cells_become_exact_decimals_and_negatives_are_rejected():
    from openpyxl import Workbook

    def book(rows):
        wb = Workbook()
        ws = wb.active
        ws.append(["ledger_name", "group_name", "closing_debit", "closing_credit"])
        for r in rows:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    rows = parse_py_tb(book([["Cash", None, 1180.1, None], ["Debtors", "Sundry Debtors", "2,0", 0], ["Loan", None, None, 7]][:1]
                            + [["Loan", None, None, 7], ["Zero", None, 0, 0]]), "x.xlsx")
    assert [(r.ledger_name, r.closing_debit, r.closing_credit) for r in rows] == [
        ("Cash", D("1180.1"), D("0")), ("Loan", D("0"), D("7")), ("Zero", D("0"), D("0"))]  # float cell -> exact decimal via repr
    with pytest.raises(PYImportError, match="negative"):
        parse_py_tb(book([["Cash", None, -5, None]]), "x.xlsx")
    with pytest.raises(PYImportError, match="could not be read"):
        parse_py_tb(b"PK\x03\x04not really a workbook")


# --------------------------------------------------------------------------- stage, prior engagement
async def test_derived_source_default(db_session, session_factory, file_store):
    eng = await m4_engagement(db_session, file_store)
    listing = await input_service.list_inputs(db_session, eng.firm_id, eng.id)
    item = next(i for i in listing["items"] if i["key"] == "prior_year.source")
    assert (item["source"], item["value"]) == ("derived", "none")
    await make_prior_year(db_session, file_store, eng)
    item = next(i for i in (await input_service.list_inputs(db_session, eng.firm_id, eng.id))["items"] if i["key"] == "prior_year.source")
    assert (item["source"], item["value"]) == ("derived", "prior_engagement")


async def test_comparison_against_the_prior_engagement(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    py_eng = await make_prior_year(db_session, file_store, eng)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.ledger_links", value=LINK)
    run = await run_stages(db_session, session_factory, eng, [OB])
    assert run.status == "completed", run.error_summary
    assert run.stages_planned == ["m4.trial_balance", OB]  # the dependency was planned first
    assert run.inputs_frozen["providers"]["m4_prior_year"]["prior_snapshot_id"]  # PY snapshot frozen with the run

    py = {p.py_ledger_key: p for p in (await db_session.execute(select(M4PyBalance).where(M4PyBalance.audit_run_id == run.id))).scalars()}
    assert len(py) == 8 and {p.source for p in py.values()} == {"prior_engagement"}
    assert (py["hdfc bank"].closing_debit, py["hdfc bank"].closing_credit) == (D("99000.00"), D("0"))
    assert py["proprietor capital"].closing_credit == D("136500.00") and py["proprietor capital"].py_nature == "liability"
    assert py["proprietor capital"].py_group_path == "Primary > Capital Account" and py["interest received"].py_nature == "income"

    cmp_ = await comparison(db_session, run.id)
    status = {k: r.status for k, r in cmp_.items()}
    assert status == {"cash": "matched", "debtor a": "matched", "stock in hand": "matched", "old debtor": "matched",
                      "hdfc bank": "differs", "owner capital": "differs", "icici od": "cy_only",
                      "interest received": "pl_ledger_with_opening", "retired loan": "py_only"}
    assert (cmp_["hdfc bank"].cy_opening_net, cmp_["hdfc bank"].py_closing_net, cmp_["hdfc bank"].difference_net) == (D("100000.00"), D("99000.00"), D("1000.00"))
    assert (cmp_["owner capital"].link_method, cmp_["owner capital"].difference_net, cmp_["owner capital"].py_ledger_key) == ("manual", D("16000.00"), "proprietor capital")
    assert cmp_["old debtor"].link_method == "normalized" and cmp_["old debtor"].py_ledger_key == "old debtor a/c"
    assert cmp_["cash"].link_method == "exact" and cmp_["icici od"].link_method == "none" and cmp_["icici od"].cy_opening_net == D("-20000.00")
    assert cmp_["retired loan"].py_closing_net == D("-3000.00") and cmp_["retired loan"].cy_ledger_id is None
    assert cmp_["interest received"].difference_net == D("0.00") and cmp_["interest received"].py_closing_net == D("-1000.00")

    by = await findings_by_rule(db_session, run.id, OB)
    assert {k: len(v) for k, v in by.items()} == {"M4.OB.DIFFERS": 2, "M4.OB.PY_ONLY": 1, "M4.OB.CY_ONLY": 1,
                                                  "M4.OB.TOTAL_CAPITAL_RECON": 1, "M4.OB.PY_UNAUDITED": 1}
    assert sorted(x.amount for x in by["M4.OB.DIFFERS"]) == [D("1000.00"), D("16000.00")]
    assert by["M4.OB.PY_ONLY"][0].amount == D("3000.00") and by["M4.OB.CY_ONLY"][0].amount == D("20000.00")
    recon = by["M4.OB.TOTAL_CAPITAL_RECON"][0]
    assert recon.extra == {"cy_opening_capital_net": "-120500.00", "py_closing_capital_net": "-136500.00", "py_pl_net": "-1000.00",
                           "difference_closing_only": "16000.00", "difference_with_py_result": "17000.00"}
    assert recon.severity == "info" and "without concluding" in recon.detail
    assert by["M4.OB.PY_UNAUDITED"][0].severity == "info"
    assert py_eng.id != eng.id


async def test_audited_input_and_tolerance_change_the_findings(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await make_prior_year(db_session, file_store, eng)
    for key, value in (("prior_year.ledger_links", LINK), ("prior_year.audited", "yes"), ("m4.opening_tolerance", "1000.00")):
        await input_service.put_input(db_session, eng.firm_id, eng.id, key, value=value)
    run = await run_stages(db_session, session_factory, eng, [OB])
    by = await findings_by_rule(db_session, run.id, OB)
    assert "M4.OB.PY_UNAUDITED" not in by
    assert [x.amount for x in by["M4.OB.DIFFERS"]] == [D("16000.00")]  # HDFC's 1,000 is within the auditor's tolerance
    assert (await comparison(db_session, run.id))["hdfc bank"].status == "matched"


async def test_without_a_link_the_renamed_capital_ledger_is_unmatched_both_ways(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await make_prior_year(db_session, file_store, eng)
    run = await run_stages(db_session, session_factory, eng, [OB])
    status = {k: r.status for k, r in (await comparison(db_session, run.id)).items()}
    assert status["owner capital"] == "cy_only" and status["proprietor capital"] == "py_only"  # never auto-linked by fuzziness


async def test_no_prior_year_source(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    run = await run_stages(db_session, session_factory, eng, [OB])
    assert run.status == "completed"
    by = await findings_by_rule(db_session, run.id, OB)
    assert set(by) == {"M4.OB.NO_PRIOR_YEAR_SOURCE"} and by["M4.OB.NO_PRIOR_YEAR_SOURCE"][0].severity == "medium"
    assert await comparison(db_session, run.id) == {}


async def test_explicit_prior_engagement_source_without_one_behaves_like_none(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.source", value="prior_engagement")
    run = await run_stages(db_session, session_factory, eng, [OB])
    assert set(await findings_by_rule(db_session, run.id, OB)) == {"M4.OB.NO_PRIOR_YEAR_SOURCE"}


async def test_other_clients_prior_year_is_never_used(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    other_client = await f.make_onboarded_client(db_session, name="Other Client")
    other_py = await engagement_service.create_for_client(db_session, eng.firm_id, other_client, fy_label="2024-25")
    job = await f.ingest(db_session, file_store, other_py, f.render_xml(f.m4_prior_year()), "other.xml")
    await snapshot_service.activate_snapshot(db_session, eng.firm_id, (await f.snapshot_of(db_session, job.id)).id)
    run = await run_stages(db_session, session_factory, eng, [OB])
    assert set(await findings_by_rule(db_session, run.id, OB)) == {"M4.OB.NO_PRIOR_YEAR_SOURCE"}


# --------------------------------------------------------------------------- uploaded TB
class Upload:
    def __init__(self, name, data):
        self.filename, self.size, self._d = name, len(data), data

    async def read(self, n=-1):
        d, self._d = self._d, b""
        return d


async def use_uploaded_tb(db, store, eng, data, name="py.csv"):
    sf = await upload_service.receive_upload(db, store, eng.firm_id, eng.id, Upload(name, data), kind="input_document")
    await input_service.put_input(db, eng.firm_id, eng.id, "prior_year.source", value="uploaded_tb")
    await input_service.put_input(db, eng.firm_id, eng.id, "prior_year.tb_file", file_id=sf.id)


async def test_uploaded_csv_tb(db_session, session_factory, file_store, queued, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "file_storage_base", file_store.base_dir)
    eng = await m4_engagement(db_session, file_store)
    csv = (b"ledger_name,group_name,closing_debit,closing_credit\r\nCash,Cash-in-Hand,5000.00,0\r\nHDFC Bank,Bank Accounts,90000.00,0\r\n"
           b"Owner Capital,Capital Account,0,95000.00\r\n")
    await use_uploaded_tb(db_session, file_store, eng, csv)
    run = await run_stages(db_session, session_factory, eng, [OB])
    assert run.status == "completed", run.error_summary
    cmp_ = await comparison(db_session, run.id)
    assert cmp_["cash"].status == "matched" and cmp_["hdfc bank"].difference_net == D("10000.00") and cmp_["owner capital"].status == "differs"
    by = await findings_by_rule(db_session, run.id, OB)
    assert "M4.OB.PY_TB_UNBALANCED" not in by  # 95,000 Cr = 5,000 + 90,000 Dr


async def test_uploaded_unbalanced_tb_and_bad_file(db_session, session_factory, file_store, queued, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "file_storage_base", file_store.base_dir)
    eng = await m4_engagement(db_session, file_store)
    await use_uploaded_tb(db_session, file_store, eng, b"ledger_name,closing_debit,closing_credit\r\nCash,5000,0\r\nCapital,0,4000\r\n")
    run = await run_stages(db_session, session_factory, eng, [OB])
    (unbalanced,) = (await findings_by_rule(db_session, run.id, OB))["M4.OB.PY_TB_UNBALANCED"]
    assert unbalanced.severity == "high" and unbalanced.amount == D("1000.00") and "5000.00" in unbalanced.detail

    await use_uploaded_tb(db_session, file_store, eng, b"ledger_name,closing_debit,closing_credit\r\nCash,abc,0\r\n", "bad.csv")
    failed = await run_stages(db_session, session_factory, eng, [OB])  # the stage fails with a typed error, not a crash
    from app.models.audit_framework import AuditRunStage

    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == failed.id, AuditRunStage.stage_key == OB))).scalar_one()
    assert failed.status == "failed" and stage.status == "failed" and stage.error == "PYImportError"


async def test_uploaded_source_without_a_file_fails_the_stage_clearly(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.source", value="uploaded_tb")
    run = await run_stages(db_session, session_factory, eng, [OB])
    from app.models.audit_framework import AuditRunStage

    stage = (await db_session.execute(select(AuditRunStage).where(AuditRunStage.audit_run_id == run.id, AuditRunStage.stage_key == OB))).scalar_one()
    assert stage.status == "failed" and stage.error == "PYImportError"


# --------------------------------------------------------------------------- staleness / determinism
async def test_reingesting_the_prior_year_makes_the_stage_stale(db_session, session_factory, file_store, queued):
    from app.audit import staleness
    from app.models.source import SourceFile
    from app.models.tenancy import Engagement

    eng = await m4_engagement(db_session, file_store)
    py_eng = await make_prior_year(db_session, file_store, eng)
    await run_stages(db_session, session_factory, eng, [OB])

    async def ob_status():
        return next(s for s in await staleness.stage_statuses(db_session, await db_session.get(Engagement, eng.id)) if s.stage_key == OB)

    assert (await ob_status()).stale is False
    from app.ingestion.pipeline import run_ingestion_pipeline

    sf = (await db_session.execute(select(SourceFile).where(SourceFile.engagement_id == py_eng.id))).scalars().first()
    job = await f.make_job(db_session, sf)
    await run_ingestion_pipeline(job.id, db_session, file_store)
    await snapshot_service.activate_snapshot(db_session, py_eng.firm_id, (await f.snapshot_of(db_session, job.id)).id)
    assert "INPUTS_CHANGED" in (await ob_status()).stale_reasons


async def test_opening_balances_are_deterministic(db_session, session_factory, file_store, queued):
    eng = await m4_engagement(db_session, file_store)
    await make_prior_year(db_session, file_store, eng)
    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.ledger_links", value=LINK)
    first = await run_stages(db_session, session_factory, eng, [OB])
    again = await svc.reproduce_run(db_session, eng.firm_id, first.id)
    await execute_run(again.id, session_factory)
    await db_session.refresh(again)
    assert again.reproducible is True and again.checksum == first.checksum
    assert (await db_session.execute(select(Finding).where(Finding.audit_run_id == first.id))).scalars().all()
    assert inputs_mod is not None
