"""E-filing JSON of Form 3CD (M12 section 6.3). The structure and the validation are the CBDT utility schema (``rules/form3cd/utility_schema/AY2026-27``, schema version Ver2.5, `[VERIFY]` that it
is the current one). Only fields whose meaning is unambiguous are mapped in this version: Form_Details, CreationInfo and the identity part of PartA including the address (state by name through the schema's own list). Every other section of the schema is reported as
``not mapped`` and the artefact is NOT produced while the schema validation fails: a partial file is never handed over as a filing file. The client holds GST state codes; they are converted by state NAME to the utility list (India is country 91)."""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft4Validator

from app.m11.catalogue import load_catalogue
from app.m12.report_text import ACCOUNT_TEXT, Facts

SCHEMA_DIR = Path(__file__).resolve().parents[2] / "rules" / "form3cd" / "utility_schema" / "AY2026-27"
SCHEMA_VERSION = "Ver2.5"
STATUS_CODES = {"individual": 1, "huf": 2, "partnership_firm": 3, "llp": 4, "company": 5, "trust": 6, "aop": 7, "local_authority": 8, "ajp": 9, "boi": 12}  # the schema description of PartA.Status
ROOT = {"3CA": "FORM3CA", "3CB": "FORM3CB"}
BODY = {"3CA": "F3CA", "3CB": "F3CB"}
MAPPED_CLAUSES = ("1", "2", "3", "4", "5", "6", "7", "8")
INDIA = "91"  # the utility country code list (schema CountryCode: 91:INDIA)
# GST state code (the first two digits of the GSTIN, held on the client) -> the utility state name; the utility code is then looked up by NAME in the schema's own StateCode list, never by number.
# GST 26 (Dadra and Nagar Haveli and Daman and Diu, merged) has two utility codes (07, 08): it is not mapped and the address is reported as missing.
GST_STATE_NAMES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "27": "Maharashtra", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}


def utility_state_code(form: str, gst_code: str | None) -> str | None:
    """The utility StateCode for a GST state code, found by name in the schema's own list (``description`` of StateCode); None when it cannot be found unambiguously."""
    name = GST_STATE_NAMES.get(gst_code or "")
    if not name:
        return None
    desc = load_schema(form)["definitions"]["AddressDetail"]["properties"]["StateCode"]["description"]
    found = [c.strip() for c, n in (item.split("-", 1) for item in desc.split(";") if "-" in item) if n.strip().lower() == name.lower()]
    allowed = load_schema(form)["definitions"]["AddressDetail"]["properties"]["StateCode"]["enum"]
    return found[0] if len(found) == 1 and found[0] in allowed else None


def address_detail(form: str, client: Any) -> dict[str, Any] | None:
    """PartA.AddressDetail from the client address; None (field left out, so the schema reports it) when a required part is missing."""
    a = client.address or {}
    state = utility_state_code(form, a.get("state_code"))
    city = (a.get("city") or a.get("district") or "").strip()
    if not (a.get("line1") or "").strip() or not city or state is None or not (a.get("pincode") or "").strip():
        return None
    out = {"AddrDetail1": a["line1"].strip()[:100], "CityOrTownOrDistrict": city[:50], "StateCode": state, "CountryCode": INDIA, "PinCode": a["pincode"].strip()}
    if (a.get("line2") or "").strip():
        out["AddrDetail2"] = a["line2"].strip()[:100]
    return out


@lru_cache(maxsize=4)
def load_schema(form: str) -> dict[str, Any]:
    return json.loads((SCHEMA_DIR / f"schema_{form}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def act_codes() -> dict[str, str]:
    """The utility's list of other laws for Form 3CA (code -> name), read from the schema description so it is never retyped."""
    desc = load_schema("3CA")["definitions"]["point1"]["properties"]["Act"]["description"]
    out: dict[str, str] = {}
    for item in desc.split(";"):
        m = re.match(r"\s*(\d{2})\s*-\s*(.+)$", item.strip(), re.S)
        if m:
            out[m[1]] = re.sub(r"\s+", " ", m[2]).strip()
    return out


OTHER_ACT_CODE = "67"  # "Others" in the utility's list: the Act is then named in other_law.other_act


def act_name(code: str | None) -> str | None:
    n = act_codes().get(code or "")
    return "Other" if code == OTHER_ACT_CODE else n


CLAUSE_44AB = {"44AB(a)": "44ABa", "44AB(b)": "44ABb", "44AB(d)": "44ABd", "44AB(e)": "44ABe"}


def part_a_clauses(value: Any) -> list[dict[str, str]]:
    """PartA.Clause from the clause 8 value ({clauses: [...], figures}). 44AB(a) becomes 44ABAA (the proviso) when the higher turnover limit applied because cash transactions are within the limit."""
    if not isinstance(value, dict):
        return []
    fig = value.get("figures") or {}
    proviso = fig.get("business_limit_used") is not None and fig.get("business_limit_used") == fig.get("business_limit_when_cash_within") != fig.get("business_limit")
    out = []
    for c in value.get("clauses") or []:
        code = "44ABAA" if (c == "44AB(a)" and proviso) else CLAUSE_44AB.get(c)
        if code:
            out.append({"ClauseNo": code})
    return out


def indirect_tax(form: str, value: Any) -> list[dict[str, str]]:
    """Form3cdIndirectTax from clause 4 (GST registrations held on the client). Another indirect tax is entered by the auditor in the clause value as {type, number, state_code?}."""
    out = []
    regs = (value or {}).get("registrations") or [] if isinstance(value, dict) else []
    for r in regs:
        typ = (r.get("type") or "").upper()
        if typ not in ("CED", "SED", "SET", "SAT", "GST", "CD", "OIT") or not r.get("number"):
            continue
        row = {"IndirectTaxType": typ, "RegNo": str(r["number"])[:25]}
        st = utility_state_code(form, r.get("state_code"))
        if st:
            row["StateCode"] = st
        out.append(row)
    return out


def signatory_name(name: str | None) -> dict[str, str]:
    """The signing member's name in the utility's three parts: the last word is the last name, the first word the first name, the rest the middle name (a one-word name is the last name)."""
    parts = (name or "").replace(".", ". ").split()
    if not parts:
        return {}
    out = {"LastName": parts[-1][:75]}
    if len(parts) > 1:
        out["FirstName"] = parts[0][:25]
    if len(parts) > 2:
        out["MiddleName"] = " ".join(parts[1:-1])[:25]
    return out


def other_information_1(form: str, f: Facts) -> dict[str, Any]:
    """OtherInformation1: the signatory (name, the firm's address, place, date, membership number, firm registration number). A missing fact is left out so the schema reports it."""
    out: dict[str, Any] = dict(signatory_name(f.signer))
    a = f.firm_address or {}
    state = utility_state_code(form, a.get("state_code"))
    city = (a.get("city") or a.get("district") or "").strip()
    if (a.get("line1") or "").strip():
        out["AddrDetail1"] = a["line1"].strip()[:100]
        out["CountryCode"] = INDIA
    if (a.get("line2") or "").strip():
        out["AddrDetail2"] = a["line2"].strip()[:100]
    if city:
        out["CityOrTownOrDistrict"] = city[:50]
    if state:
        out["StateCode"] = state
    if (a.get("pincode") or "").strip():
        out["PinCode"] = a["pincode"].strip()
    if f.place:
        out["Place"] = f.place[:35]
    if f.report_date:
        out["Date"] = f.report_date.isoformat()
    if f.membership_no:
        out["MembershipNo"] = str(f.membership_no).strip()
    if f.frn and re.fullmatch(r"[A-Za-z0-9]{1,8}", f.frn.strip()):
        out["FirmRegNum"] = f.frn.strip()
    return out


def declaration_3ca(f: Facts, address: dict[str, Any] | None) -> dict[str, Any]:
    """The Declaration of Form 3CA-3CD: point1 = paragraph 1 (the statutory audit report that is annexed), point3 = paragraph 3 (observations on Form 3CD). The audit period and the balance sheet date are the
    financial year of the engagement; ``Me_Us_Ms`` is Me/Us when the signing member also conducted the statutory audit and M/s (with the firm) when another auditor did, as the form is worded."""
    p, acct = f.p, ACCOUNT_TEXT[f.account_type]
    other = f.other_law or {}
    external = bool(f.other_auditor.get("firm_name"))
    point1: dict[str, Any] = {"I_We1": p["I_We"], "I_We2": p["I_We"], "My_Our_Their": "Their" if external else p["My_Our"], "Me_Us_Ms": "M/s" if external else p["Me_Us"],
                              "AssesseeName": {"LastName": f.name}, "PointC": acct, "AuditYearDate": f.fy_end.isoformat(),
                              "PointA": {"TypeOfAccount": acct, "AuditStartDate": f.fy_start.isoformat(), "AuditEndDate": f.fy_end.isoformat()}}
    firm = f.other_auditor.get("firm_name") if external else f.firm_name
    if firm:
        point1["CA_FirmName"] = firm[:125]
    if address:
        point1["AddressDetail"] = address
    if f.pan:
        point1["PAN"] = f.pan
    if other.get("act_code"):
        point1["Act"] = other["act_code"]
        if other["act_code"] == OTHER_ACT_CODE and other.get("other_act"):
            point1["Other_Act"] = str(other["other_act"])[:250]
    if other.get("audit_report_date"):
        point1["AuditDated"] = other["audit_report_date"]
    if f.report_date:
        point1["DateofsigningTaxAuditReport"] = f.report_date.isoformat()
    point3 = {"My_Our1": p["My_Our"], "My_Our2": p["My_Our"], "Me_Us": p["Me_Us"], "Observations": [{"ObservationsCode": "17", "ObservationsVal": t[:1000]} for t in f.observations]}
    return {"Point1": point1, "Point3": point3}


def declaration_3cb(f: Facts, address: dict[str, Any] | None) -> dict[str, Any]:
    """The Declaration of Form 3CB-3CD: point1 = paragraph 1, point2 = paragraph 2, point3 = paragraph 3, point5 = paragraph 5 of the form. A part whose facts are not entered is left out, so the schema reports it.
    ``Year`` is the year in which the financial year ends (2026 for AY 2026-27: the Ver2.5 change log added 2026 together with AY 2026-27). The observations go to code 17 (Others): the CA's observation
    text is free text and is not classified."""
    p, acct = f.p, ACCOUNT_TEXT[f.account_type]
    point1: dict[str, Any] = {"I_We": p["I_We"], "Year": f.fy_end.year, "TypeOfAccount": acct, "StartDate": f.fy_start.isoformat(), "EndDate": f.fy_end.isoformat(), "AssesseeName": {"LastName": f.name}}
    if f.report_date:
        point1["DateofsigningTaxAuditReport"] = f.report_date.isoformat()
    if address:
        point1["AddressDetail"] = address
    if f.pan:
        point1["PAN"] = f.pan
    out: dict[str, Any] = {"Point1": point1}
    if f.head_office and f.branches is not None:
        out["Point2"] = {"I_We": p["I_We"], "TypeOfAccount": acct, "HeadOfficeLocation": f.head_office[:150], "NumberOfBrances": f.branches}
    c: dict[str, Any] = {"My_Our1": p["My_Our"], "My_Our2": p["My_Our"], "Me_Us": p["Me_Us"], "PointFirst": str(f.fy_end.year)}
    if f.result:
        c["PointSecond"] = {"typeOfAccount": acct, "PLSD": f.result}
    out["Point3"] = {"PointA": {"I_We": p["I_We"]}, "PointB_A": {"I_We": p["I_We"], "My_Our": p["My_Our"]}, "PointB_B": {"My_Our1": p["My_Our"], "My_Our2": p["My_Our"]}, "PointB_C": c}
    out["Point5"] = {"My_Our1": p["My_Our"], "My_Our2": p["My_Our"], "Me_Us": p["Me_Us"],
                     "Observations": [{"ObservationsCode": "17", "ObservationsVal": t[:1000]} for t in f.observations]}
    return out


def build(form: str, client: Any, engagement: Any, view: dict[str, Any], particulars: dict[str, Any], on: date, facts: Facts | None = None) -> dict[str, Any]:
    by = {c["clause"]: c for c in view["clauses"]}
    status = STATUS_CODES.get(client.constitution or "")
    part_a: dict[str, Any] = {"AssesseeName": {"LastName": client.name}, "PAN": client.pan, "PartAStartDate": engagement.fy_start.isoformat(), "PartAEndDate": engagement.fy_end.isoformat(),
                              "AssessmentYear": engagement.assessment_year}
    if status is not None:
        part_a["Status"] = status
    addr = address_detail(form, client)
    if addr is not None:
        part_a["AddressDetail"] = addr
    liable = (by.get("4", {}).get("value") or {}).get("liable") if isinstance(by.get("4", {}).get("value"), dict) else None
    if liable is not None:
        part_a["IndirectTaxFlag"] = "Y" if liable else "N"
    body: dict[str, Any] = {
        "CreationInfo": {"SWVersionNo": "1.0", "SWCreatedBy": "ArthAI", "JSONCreatedBy": "ArthAI", "JSONCreationDate": on.isoformat(), **({"IntermediaryCity": particulars["place"]} if particulars.get("place") else {})},
        "Form_Details": {"FormName": ROOT[form], "Description": f"Form {form}-3CD", "AssessmentYear": engagement.assessment_year.split("-")[0], "SchemaVer": SCHEMA_VERSION, "FormVer": "1.0"},
        "PartA": part_a,
    }
    clauses = part_a_clauses(by.get("8", {}).get("value"))
    if clauses:
        part_a["Clause"] = clauses
    tax = indirect_tax(form, by.get("4", {}).get("value"))
    if tax:
        part_a["Form3cdIndirectTax"] = tax
    if facts is not None:
        body["Declaration"] = declaration_3cb(facts, addr) if form == "3CB" else declaration_3ca(facts, addr)
        body["OtherInformation1"] = other_information_1(form, facts)
    from app.m12 import efiling_sections as es  # noqa: PLC0415 - the sections module imports this one

    sections, flags, _problems = es.build_sections(form, by, client.constitution)
    body.update(sections)
    if flags:
        body["Form3cdFlags"] = flags
    return {ROOT[form]: {BODY[form]: body}}


def envelope(form: str, engagement: Any, document: dict[str, Any], filing_type: str = "O") -> dict[str, Any]:
    """The file the portal utility writes and reads: ``{metadata, data}`` where ``data`` is the schema document (baseline: a file downloaded from the utility). ``refYear`` is the first year of the
    assessment year, ``filingType`` O = original. The schema checks ``data`` only."""
    return {"metadata": {"filingType": filing_type, "refYearType": "AY", "financialQtr": 0, "refYear": int(engagement.assessment_year.split("-")[0]), "formName": f"F{form}-3CD"}, "data": document}


def section_of(path: list[Any]) -> str | None:
    """The top-level section of the schema that an error path points to (PartA.X -> PartA, F3CB.OtherInformation1 -> OtherInformation1)."""
    names = [p for p in path if isinstance(p, str)]
    names = [n for n in names if n not in ("FORM3CA", "FORM3CB", "F3CA", "F3CB")]
    return names[0] if names else None


UNRESOLVED = ("needs_input", "source_missing", "source_stale")


def validate(form: str, document: dict[str, Any], constitution: str | None, view: dict[str, Any] | None = None) -> dict[str, Any]:
    """Schema validation plus what is still missing. ``valid`` (a complete file) needs: the schema accepts the document, every clause is resolved (no ``needs_input``, ``source_missing`` or ``source_stale``),
    no clause that carries data lacks a mapping, and no row has a problem. ``schema_errors`` alone decide whether a (draft) file can be written at all."""
    from app.m12 import efiling_sections as es  # noqa: PLC0415

    cat = load_catalogue()
    sections: dict[str, list[str]] = {}
    for c in cat.clauses:
        for s in c.utility_sections:
            sections.setdefault(s.split(".")[-1], []).append(c.clause)
    errors = []
    for e in sorted(Draft4Validator(load_schema(form)).iter_errors(document), key=lambda x: [str(p) for p in x.absolute_path]):
        path = list(e.absolute_path)
        missing = (e.validator == "required")
        where = section_of(path + ([e.message.split("'")[1]] if missing and "'" in e.message else []))
        errors.append({"path": "/".join(str(p) for p in path), "message": e.message[:300], "section": where, "clauses": sorted(set(sections.get(where or "", [])))[:10]})
    by = {c["clause"]: c for c in (view or {}).get("clauses", [])}
    handled = set(MAPPED_CLAUSES) | es.handled_clauses()
    unresolved, unmapped = [], []
    for c in cat.clauses:
        if not c.utility_sections or not c.applies(constitution):
            continue
        v = by.get(c.clause)
        status = (v or {}).get("status", "needs_input")
        if status in UNRESOLVED:
            unresolved.append({"clause": c.clause, "title": c.title, "status": status})
        elif c.clause not in handled and es.answer_of((v or {}).get("value"), status)[0] == "Y":
            unmapped.append({"clause": c.clause, "title": c.title, "utility_sections": list(c.utility_sections)})
    problems = es.build_sections(form, by, constitution)[2] if view else []
    return {"form": form, "schema_version": SCHEMA_VERSION, "valid": not errors and not unmapped and not unresolved and not problems, "schema_errors": errors, "unmapped_clauses": unmapped,
            "unresolved_clauses": unresolved, "row_problems": problems, "complete": not unmapped and not unresolved and not problems,
            "note": "A complete file needs every clause resolved and mapped. A file is written only when the schema accepts it and no row has a problem; while clauses are unresolved or unmapped it is written only on request "
                    "(option allow_incomplete) and is named as an incomplete draft."}


def checksum_payload(document: dict[str, Any]) -> str:
    """Canonical text of the document without the creation date (a generation time)."""
    doc = json.loads(json.dumps(document))
    for root in doc.values():
        for body in root.values():
            body.get("CreationInfo", {}).pop("JSONCreationDate", None)
    return json.dumps(doc, sort_keys=True, ensure_ascii=False)
