"""M12 exports: workbook structure and cells, Decimal precision, deterministic content, stale heads and drafts, the e-filing JSON validation report, the PDF fallback."""
import io
import tracemalloc
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.m12 import efiling, render
from app.m12.doc import Doc, Sheet, content_checksum, indian
from app.services import export_service, input_service
from app.services.errors import GateFailedError
from tests.test_m11_form3cd import make_engagement, queued, run_stages  # noqa: F401

D = Decimal


def test_indian_grouping_and_decimal_cells_are_exact():
    assert [indian(D(x)) for x in ("0", "999.5", "1234.5", "123456.78", "12345678.9", "-1234567.891")] == ["0.00", "999.50", "1,234.50", "1,23,456.78", "1,23,45,678.90", "-12,34,567.89"]
    total = D("0.10") + D("0.20")  # 0.30 exactly, never 0.30000000000000004
    data = render.to_xlsx(Doc("t", [Sheet("Money", ["Amount"], [[total], [D("1234567.80")]])]))
    ws = load_workbook(io.BytesIO(data))["Money"]
    assert [ws.cell(row=r, column=1).value for r in (2, 3)] == [0.3, 1234567.8] and "0.00" in ws.cell(row=2, column=1).number_format and ws.freeze_panes == "A2"
    import zipfile  # the stored text is the exact decimal, not a float rendering

    xml = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
    assert "<v>0.30</v>" in xml or "<v>0.3</v>" in xml


def test_content_checksum_ignores_nothing_but_generation_time_and_streams_large_sheets():
    rows = [[f"voucher {i}", D(i) / 100, date(2025, 4, 1)] for i in range(50000)]
    doc = Doc("big", [Sheet("Evidence", ["Voucher", "Amount", "Date"], rows)])
    tracemalloc.start()
    data = render.to_xlsx(doc)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 150 * 1024 * 1024 and len(data) > 100_000  # streamed (write-only), not built cell by cell in memory
    assert content_checksum(doc) == content_checksum(Doc("big", [Sheet("Evidence", ["Voucher", "Amount", "Date"], [list(r) for r in rows])]))
    assert content_checksum(Doc("big", [Sheet("Evidence", ["Voucher", "Amount", "Date"], rows[:-1])])) != content_checksum(doc)


async def make_job(db, eng, actor_type, options=None, run=True, session_factory=None, store=None):
    job = await export_service.start_export(db, eng["firm"], eng["id"], None, actor_type, options, enqueue=False)
    job_id = job.id
    if run:
        await export_service.run_export_job(job_id, session_factory, store)
        db.expire_all()
    return job_id


async def test_documents_and_determinism(db_session, session_factory, file_store, queued):
    e = await make_engagement(db_session, file_store)
    eng = {"firm": e.firm_id, "id": e.id}
    await run_stages(db_session, session_factory, e, ["m11.form3cd", "m6.scrutiny"])
    firm, eid = eng["firm"], eng["id"]

    async def artifact(kind, options=None):
        jid = await make_job(db_session, eng, kind, options, session_factory=session_factory, store=file_store)
        job = await export_service.get_job(db_session, firm, jid)
        assert job["status"] == "completed", job["error"]
        (a,) = job["artifacts"]
        path, _ = await export_service.artifact_file(db_session, firm, __import__("uuid").UUID(a["id"]), file_store)
        return a, path.read_bytes()

    a1, wp = await artifact("workpapers_xlsx")
    wb = load_workbook(io.BytesIO(wp))
    names = wb.sheetnames
    assert names[:2] == ["Cover", "Index"] and {"Stage m11.form3cd", "Stage m6.scrutiny", "Findings", "Evidence", "Mapping schedule", "Audit adjustments", "Review notes"} <= set(names)
    findings = wb["Findings"]
    assert [c.value for c in findings[1]][:4] == ["Stage", "Rule", "Rule version", "Severity"] and findings.max_row > 10
    evidence = wb["Evidence"]
    assert evidence.max_row > 5 and [c.value for c in evidence[1]][-1] == "Source record id" and any(evidence.cell(row=r, column=15).value for r in range(2, evidence.max_row + 1))
    assert any(n.startswith("m11 ") or n.startswith("m4 ") for n in names)  # stage output tables
    assert a1["manifest"]["pins"]["stages"]["m11.form3cd"] and a1["manifest"]["template_version"] and len(a1["content_checksum"]) == 64

    a2, _ = await artifact("workpapers_xlsx")  # same pins, same edits, same template: the same content
    assert a2["content_checksum"] == a1["content_checksum"] and a2["id"] != a1["id"]
    jobs = await export_service.list_jobs(db_session, firm, eid)
    arts = [x for j in jobs for x in j["artifacts"] if x["filename"].endswith("workpapers.xlsx")]
    assert sorted(x["superseded"] for x in arts) == [False, True]  # a newer artefact of the same file supersedes the older one

    fs, fsb = await artifact("fs_xlsx")
    ws = load_workbook(io.BytesIO(fsb))
    assert ws.sheetnames[:3] == ["Cover", "Notice", "Balance Sheet"] and "Profit and Loss" in ws.sheetnames and ws["Notice"]["B2"].value == "PROVISIONAL"
    assert ws["Balance Sheet"].max_row > 10

    _, f3 = await artifact("form3cd_xlsx")
    w3 = load_workbook(io.BytesIO(f3))
    assert w3.sheetnames == ["Cover", "Report", "Observations", "Form 3CD", "Clause tables"] and w3["Form 3CD"].max_row == 84 and w3["Cover"]["B2"].value == "Form 3CB and Form 3CD"

    _, fnd = await artifact("findings_xlsx", {"severity": ["info"]})
    wf = load_workbook(io.BytesIO(fnd))["Findings"]
    assert wf.max_row >= 2 and {wf.cell(row=r, column=4).value for r in range(2, wf.max_row + 1)} == {"info"}


async def test_stale_heads_drafts_and_the_pdf_fallback(db_session, session_factory, file_store, queued, monkeypatch):
    e = await make_engagement(db_session, file_store)
    eng = {"firm": e.firm_id, "id": e.id}
    await run_stages(db_session, session_factory, e, ["m11.form3cd"])
    await input_service.put_input(db_session, e.firm_id, e.id, "fs.entity_level", value="III")  # changes an input of m8.statements: its head is now stale
    with pytest.raises(GateFailedError) as exc:
        await export_service.start_export(db_session, eng["firm"], eng["id"], None, "fs_xlsx", None, enqueue=False)
    assert exc.value.errors[0]["code"] == "EXPORT_STAGE_STALE"
    jid = await make_job(db_session, eng, "fs_pdf", {"allow_stale": True, "html_only": True}, session_factory=session_factory, store=file_store)
    job = await export_service.get_job(db_session, eng["firm"], jid)
    assert job["status"] == "completed" and job["draft"] is True and job["pins"]["stale"]
    (a,) = job["artifacts"]
    path, _ = await export_service.artifact_file(db_session, eng["firm"], __import__("uuid").UUID(a["id"]), file_store)
    html = path.read_text(encoding="utf-8")
    assert a["media_type"] == "text/html" and "DRAFT - stale data" in html and "Balance Sheet" in html and "Generated by ArthAI" in html

    # a real PDF: WeasyPrint when installed, the pure-Python xhtml2pdf otherwise
    jid = await make_job(db_session, eng, "fs_pdf", {"allow_stale": True}, session_factory=session_factory, store=file_store)
    job = await export_service.get_job(db_session, eng["firm"], jid)
    (a,) = job["artifacts"]
    path, _ = await export_service.artifact_file(db_session, eng["firm"], __import__("uuid").UUID(a["id"]), file_store)
    assert job["status"] == "completed" and a["media_type"] == "application/pdf" and a["filename"].endswith(".pdf") and path.read_bytes()[:5] == b"%PDF-"

    def no_engine(_html):
        raise render.PdfUnavailable("No PDF engine is available here")

    monkeypatch.setattr(render, "_xhtml2pdf", no_engine)
    monkeypatch.setitem(__import__("sys").modules, "weasyprint", None)  # import fails as if not installed
    jid = await make_job(db_session, eng, "fs_pdf", {"allow_stale": True}, session_factory=session_factory, store=file_store)
    job = await export_service.get_job(db_session, eng["firm"], jid)
    assert job["status"] == "failed" and "PDF engine" in job["error"] and job["artifacts"] == []  # nothing half-made


async def test_efiling_json_is_validated_and_never_produced_partially(db_session, session_factory, file_store, queued):
    e = await make_engagement(db_session, file_store)
    eng = {"firm": e.firm_id, "id": e.id}
    await run_stages(db_session, session_factory, e, ["m11.form3cd"])
    jid = await make_job(db_session, eng, "form3cd_json", session_factory=session_factory, store=file_store)
    job = await export_service.get_job(db_session, eng["firm"], jid)
    assert job["status"] == "failed" and job["artifacts"] == [] and "e-filing JSON was not written" in job["error"]
    r = job["validation_report"]
    assert r["valid"] is False and r["form"] == "3CB" and r["schema_version"] == "Ver2.5"
    paths = {(x["section"], x["message"].split("'")[1] if "'" in x["message"] else "") for x in r["schema_errors"]}
    assert ("Declaration", "") in {(s, "") for s, _ in paths} or any(s == "F3CB" or s is None for s, _ in paths)  # the sections that are not mapped are reported as missing
    assert not any("'PAN'" in x["message"] or "'Status'" in x["message"] or "'PartAEndDate'" in x["message"] for x in r["schema_errors"])  # the identity part is mapped and accepted
    assert any(u["clause"] == "18" for u in r["unresolved_clauses"]) and not any(u["clause"] == "3" for u in r["unresolved_clauses"]) and r["complete"] is False
    assert r["valid"] is False and "row_problems" in r



def test_utility_state_codes_are_found_by_name_not_by_number():
    from types import SimpleNamespace

    assert [efiling.utility_state_code("3CB", c) for c in ("27", "29", "07", "36", "38")] == ["19", "15", "09", "36", "37"]  # the GST and utility lists differ
    assert efiling.utility_state_code("3CB", "26") is None and efiling.utility_state_code("3CB", "99") is None and efiling.utility_state_code("3CA", None) is None
    full = SimpleNamespace(address={"line1": "12 MG Road", "city": "Pune", "state_code": "27", "pincode": "411001"})
    assert efiling.address_detail("3CB", full) == {"AddrDetail1": "12 MG Road", "CityOrTownOrDistrict": "Pune", "StateCode": "19", "CountryCode": "91", "PinCode": "411001"}
    assert efiling.address_detail("3CB", SimpleNamespace(address={"line1": "x", "state_code": "27"})) is None  # an incomplete address is never padded
    from jsonschema import Draft4Validator

    schema = {"$ref": "#/definitions/AddressDetail", "definitions": efiling.load_schema("3CB")["definitions"]}
    assert not list(Draft4Validator(schema).iter_errors(efiling.address_detail("3CB", full)))


def _facts(style=None, **over):
    from types import SimpleNamespace

    from app.m12 import report_text

    client = SimpleNamespace(name="Sharma Traders", pan="AAAFS1234B", constitution="partnership_firm", address={"line1": "12 MG Road", "city": "Pune", "state_code": "27", "pincode": "411001"})
    eng = SimpleNamespace(fy_start=date(2025, 4, 1), fy_end=date(2026, 3, 31))
    part = {"report_date": "2026-09-20", "place": "Pune", "udin": "26100001ABCDEF1234", "observations": [{"text": "TDS returns could not be verified"}], "other_law": None,
            "report_options": {"head_office": "Pune", "branches": 2, **({"style": style} if style else {})}}
    return report_text.make_facts("3CB", client, eng, part, SimpleNamespace(name="A. Menon", membership_no="100001"), 2, D("125000.50")), client


def test_3cb_declaration_follows_the_form_and_validates_against_the_utility_schema():
    from jsonschema import Draft4Validator

    f, client = _facts()
    assert f.style == "We" and f.style_defaulted and f.result == "Profit" and f.account_type == "profit_and_loss" and f.missing == []
    decl = efiling.declaration_3cb(f, efiling.address_detail("3CB", client))
    schema = {"$ref": "#/definitions/Declaration", "definitions": efiling.load_schema("3CB")["definitions"]}
    assert not list(Draft4Validator(schema).iter_errors(decl)), list(Draft4Validator(schema).iter_errors(decl))[:2]
    assert decl["Point1"]["Year"] == 2026 and decl["Point2"]["NumberOfBrances"] == 2 and decl["Point3"]["PointB_C"]["PointSecond"]["PLSD"] == "Profit"
    assert decl["Point5"]["Observations"] == [{"ObservationsCode": "17", "ObservationsVal": "TDS returns could not be verified"}]
    one, _ = _facts("I")  # the CA's choice wins over the pre-fill
    assert efiling.declaration_3cb(one, None)["Point1"]["I_We"] == "I" and one.style_defaulted is False
    loss = _facts()[0]
    loss.result = "Loss"
    assert efiling.declaration_3cb(loss, None)["Point3"]["PointB_C"]["PointSecond"]["PLSD"] == "Loss"


def test_report_wording_fills_only_the_placeholders_and_names_what_is_missing():
    from app.m12 import report_text

    f, _ = _facts("I")
    text = dict(report_text.paragraphs(f))
    assert text["2"].startswith("I certify") and "head office at Pune and 2 branches" in text["2"] and "31st March, 2026" in text["3(b)(C)"] and "profit of the assessee" in text["3(b)(C)"]
    assert text["Place"] == "Pune" and text["Date"] == "20-09-2026" and text["UDIN"] == "26100001ABCDEF1234"
    f.head_office, f.place = None, None
    f.missing = []
    blank = dict(report_text.paragraphs(f))
    assert report_text.BLANK in blank["2"] and blank["Place"] == report_text.BLANK
    trust, _ = _facts()
    trust.account_type = "income_and_expenditure"
    assert "income and expenditure account" in dict(report_text.paragraphs(trust))["1"]


def test_3ca_declaration_signatory_envelope_and_part_a_follow_the_utility_schema():
    from types import SimpleNamespace

    from jsonschema import Draft4Validator

    f, client = _facts("I")
    f.form = "3CA"
    f.other_law = {"act_code": "14", "audit_report_date": "2026-08-30"}
    f.firm_name, f.frn = "Menon and Associates", "123456W"
    f.firm_address = {"line1": "5 FC Road", "city": "Pune", "state_code": "27", "pincode": "411004"}
    addr = efiling.address_detail("3CA", client)
    schema = efiling.load_schema("3CA")["definitions"]
    for name, doc in (("Declaration", efiling.declaration_3ca(f, addr)), ("OtherInformation1", efiling.other_information_1("3CA", f))):
        errs = list(Draft4Validator({"$ref": f"#/definitions/{name}", "definitions": schema}).iter_errors(doc))
        assert not errs, (name, [e.message for e in errs][:3])
    d = efiling.declaration_3ca(f, addr)["Point1"]
    assert d["Me_Us_Ms"] == "Me" and d["My_Our_Their"] == "My" and d["CA_FirmName"] == "Menon and Associates" and d["Act"] == "14" and d["AuditYearDate"] == "2026-03-31"
    f.other_auditor = {"firm_name": "Rao and Co"}  # another auditor did the statutory audit
    d = efiling.declaration_3ca(f, addr)["Point1"]
    assert d["Me_Us_Ms"] == "M/s" and d["My_Our_Their"] == "Their" and d["CA_FirmName"] == "Rao and Co"
    info = efiling.other_information_1("3CA", f)
    assert info["MembershipNo"] == "100001" and info["FirstName"] == "A." and info["LastName"] == "Menon" and info["StateCode"] == "19" and info["FirmRegNum"] == "123456W" and info["Date"] == "2026-09-20"
    f.membership_no, f.firm_address = None, {}
    assert "MembershipNo" not in efiling.other_information_1("3CA", f) and "AddrDetail1" not in efiling.other_information_1("3CA", f)  # nothing is invented
    assert efiling.act_name("67") == "Other" and efiling.act_codes()["14"] == "Companies Act, 2013" and len(efiling.act_codes()) == 67
    env = efiling.envelope("3CB", SimpleNamespace(assessment_year="2026-27"), {"FORM3CB": {}})
    assert env == {"metadata": {"filingType": "O", "refYearType": "AY", "financialQtr": 0, "refYear": 2026, "formName": "F3CB-3CD"}, "data": {"FORM3CB": {}}}  # the shape of a file the utility itself writes

    clause8 = {"clauses": ["44AB(a)", "44AB(e)"], "figures": {"business_limit": "10000000", "business_limit_when_cash_within": "100000000", "business_limit_used": "10000000"}}
    assert efiling.part_a_clauses(clause8) == [{"ClauseNo": "44ABa"}, {"ClauseNo": "44ABe"}]
    clause8["figures"]["business_limit_used"] = "100000000"  # the higher limit applied: the proviso
    assert efiling.part_a_clauses(clause8)[0] == {"ClauseNo": "44ABAA"} and efiling.part_a_clauses(None) == []
    tax = efiling.indirect_tax("3CB", {"liable": True, "registrations": [{"type": "GST", "number": "27ABCPS1234F1Z5", "state_code": "27"}, {"type": "XYZ", "number": "1"}]})
    assert tax == [{"IndirectTaxType": "GST", "RegNo": "27ABCPS1234F1Z5", "StateCode": "19"}]


# ----------------------------------------------------------------------------------------------- clause sections and flags
SAMPLE = {"entity_id": "ABCD12345E.AB123", "assessment_year": "2023-24", "text": "x", "amount": "1234.5", "number": "50", "date": "2025-06-30", "yn": "yes", "pan": "ABCPS1234F", "aadhaar": "123412341234",
          "address": {"line1": "5 FC Road", "city": "Pune", "state": "19", "pincode": "411004"}}


def _sample_row(spec, form="3CB"):
    from app.m12 import efiling_sections as es

    row = {}
    for f in spec.fields:
        if f.kind == "enum":
            row[f.key] = es.options_of(es.prop_def(form, spec.section, f.prop, spec.wrap, spec.holder))[0]["code"]
        else:
            row[f.key] = SAMPLE.get(f.key) or SAMPLE[f.kind]
    return row


@pytest.mark.parametrize("form", ["3CA", "3CB"])
def test_every_mapped_section_produces_schema_valid_json(form):
    from jsonschema import Draft4Validator

    from app.m12 import efiling_sections as es

    defs = efiling.load_schema(form)["definitions"]
    body = "F3CA" if form == "3CA" else "F3CB"
    for clause, spec in es.SPECS.items():
        problems: list = []
        rows = es.build_rows(form, spec, [_sample_row(spec, form)], problems)
        assert not problems, (clause, problems)
        errs = list(Draft4Validator({"$ref": f"#/definitions/{body}/properties/{spec.section}", "definitions": defs}).iter_errors(rows))
        assert not errs, (clause, [e.message for e in errs][:2])
    for clause, (section, flag, detail, kind, x_ok) in es.OBJECTS.items():
        for value in ({"answer": "Yes", "amount": "1500.5", "details": "see annexure"}, "No", "Nil"):
            problems = []
            obj = es.object_section(clause, value, "reviewed", problems)
            assert not problems and not list(Draft4Validator({"$ref": f"#/definitions/{body}/properties/{section}", "definitions": defs}).iter_errors(obj)), (clause, value, obj)
        assert es.object_section(clause, "No", "needs_input", []) is None  # an unconfirmed clause writes nothing


def test_rows_are_checked_not_invented():
    from app.m12 import efiling_sections as es

    spec = es.SPECS["12"]
    problems: list = []
    out = es.build_rows("3CB", spec, [{"section": "44AD", "amount": "99999.5"}, {"section": "NOPE", "amount": "x"}, {"amount": "5"}, "not a row"], problems)
    assert out[0] == {"SectionNo": "44AD", "Amount": 100000}  # whole rupees, half up
    fields = {(p["row"], p["field"]) for p in problems}
    assert {(2, "section"), (2, "amount"), (3, "section"), (4, "")} <= fields and es.to_amount("0.5") == 1 and es.to_amount("-0.5") == -1
    f = es.row_fields("9(b)")
    assert [x["key"] for x in f][:3] == ["date", "name", "change"] and next(x for x in f if x["key"] == "change")["options"] == [{"code": c, "label": c} for c in ("ADD", "DEL", "CHANGE")]
    assert es.clause_entry("12")["type"] == "rows" and es.clause_entry("37")["answers"] == ["Yes", "No", "Not applicable"] and es.clause_entry("18") is None


def test_flags_follow_the_confirmed_clause_table_and_stay_unset_until_the_clause_is_resolved():
    from app.m12 import efiling_sections as es

    clauses = {"13(b)": {"value": "No", "status": "reviewed"}, "9(b)": {"value": {"rows": [{"name": "A"}]}, "status": "edited"}, "10(b)": {"value": "Nil", "status": "needs_input"},
               "32(b)": {"value": None, "status": "not_applicable"}, "34(c)": {"value": None, "status": "not_applicable"}, "43": {"value": "Not applicable", "status": "reviewed"},
               "21(d)": {"value": {"findings": [{"title": "x"}]}, "status": "auto"}, "12": {"value": "Nil", "status": "auto"}, "29A": {"value": "Yes", "status": "reviewed"}}
    flags = es.derive_flags(clauses)
    assert flags == {"ChngMethodOfAcc": "N", "ChangeInPartner": "Y", "ChngShareSec79": "X", "Sec201_1A_206_C7": "X", "SubSec2Sec286": "N", "Sec40A3": "Y", "Sec40A3A": "Y", "PrftLoassAcnt": "N",
                     "IncomeCluaseixofsubsection2": "Y"}  # ChangeNaturBuisnes is unset (needs input); X only where the flag has it; the legacy and unknown flags are never written
    assert "SharesOfMem" not in es.FLAGS and "SubClauseeofClause22" not in es.FLAGS and "SalesTax" not in es.FLAGS


def test_computed_clauses_map_and_validate():
    from jsonschema import Draft4Validator

    from app.m12 import efiling_sections as es

    defs = efiling.load_schema("3CB")["definitions"]
    problems: list = []
    deposits = {"rows": [{"fund": "pf", "month": "2025-06", "amount_deducted": "5000.00", "due_date": "2025-07-15", "deposited_on": "2025-07-20"}, {"fund": "esi", "month": "2025-07", "amount_deducted": "800.00", "due_date": "2025-08-15", "deposited_on": None}]}
    got = es.computed_rows("20(b)", deposits, "partnership_firm", problems)
    assert not problems and got["Form3cdEmpPfSuperann"][0] == {"NatureOfFund": "PROVIDENT", "Amount": 5000, "DueDate": "2025-07-15", "ActualAmount": 5000, "ActualDate": "2025-07-20"} and got["Form3cdEmpPfSuperann"][1]["ActualAmount"] == 0
    assert not list(Draft4Validator({"$ref": "#/definitions/F3CB/properties/Form3cdEmpPfSuperann", "definitions": defs}).iter_errors(got["Form3cdEmpPfSuperann"]))
    c21 = {"rows": [{"partner": "A", "interest_booked": "100000.00", "inadmissible_interest": "10000.00", "remuneration_booked": "500000.00", "inadmissible_remuneration": "0.00"},
                    {"partner": "B", "interest_booked": "50000.00", "inadmissible_interest": "0.00", "remuneration_booked": "0.00", "inadmissible_remuneration": "0.00"}]}
    got = es.computed_rows("21(c)", c21, "partnership_firm", problems)["Form3cdAmtInadm40AAmtDebit"]
    assert got[0] == {"Particulars": "Interest", "Section": "40b", "AmountDebitPl": 150000, "AmountAdmisible": 140000, "AmountInAdmisible": 10000, "Remarks": "As computed in the working papers"} and got[1]["AmountInAdmisible"] == 0
    assert es.computed_rows("21(c)", c21, "aop", [])["Form3cdAmtInadm40AAmtDebit"][0]["Section"] == "40ba"
    assert not list(Draft4Validator({"$ref": "#/definitions/F3CB/properties/Form3cdAmtInadm40AAmtDebit", "definitions": defs}).iter_errors(got))
    nine = es.computed_rows("9(a)", {"partners": [{"name": "Partner A", "profit_share_pct": "60.0000"}, {"name": "Partner B", "profit_share_pct": "40"}]}, None, [])
    assert nine == {"Form3cdFirmAopDetailNew": {"Form3cdFirmAopDetailPK": [{"ChangeType": "CURR_PROF_SHARE", "FirmAopDesc": "Partner A", "FirmAopPerc": 60.0}, {"ChangeType": "CURR_PROF_SHARE", "FirmAopDesc": "Partner B", "FirmAopPerc": 40.0}]}}
    assert not list(Draft4Validator({"$ref": "#/definitions/F3CB/properties/Form3cdFirmAopDetailNew", "definitions": defs}).iter_errors(nine["Form3cdFirmAopDetailNew"]))
