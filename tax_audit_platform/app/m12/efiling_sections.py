"""Clause sections and flags of the e-filing JSON (Form 3CD, utility schema Ver2.5).

Each clause that is mapped has a ``Spec``: the section of the schema, its shape and its row fields (our key -> the schema property, with a kind). The same definition gives the front end its entry form
(``row_fields``) and builds the JSON, so the two cannot drift apart. Enumerations (code lists) are read from the schema, never retyped. Amounts are whole rupees (the schema is integer): a value is rounded
half up. A row that lacks a required field or has a value outside its code list is reported (``problems``); nothing is invented.

Not mapped (see docs/KNOWN_LIMITATIONS.md section A): clauses whose rows are derived from findings (21(a), 21(b), 21(d), 31(ba)-(e)) because the clause value holds only the finding titles; 18, 22, 25, 26, 34, 35,
40, 44 (their mapping to the utility's code lists and aggregation rules is not settled); 10(a), 11(a)-(c), 13, 14, 16, 19, 24, 27(a)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from app.m12.efiling import INDIA, load_schema

FORMS = ("3CA", "3CB")
YES = {"yes", "y", "true", "1"}
NO = {"no", "n", "false", "0", "nil", "none"}
NOT_APPLICABLE = {"not applicable", "na", "n/a", "x"}
DATA_STATUSES = ("auto", "edited", "reviewed")


# ----------------------------------------------------------------------------------------------- schema access
def _resolve(form: str, node: dict[str, Any]) -> dict[str, Any]:
    d = load_schema(form)["definitions"]
    while "$ref" in node:
        node = d[node["$ref"].split("/")[-1]]
    return node


def section_node(form: str, section: str, wrap: str | None = None, holder: str | None = None) -> dict[str, Any]:
    """The object definition that holds a section's row properties (array item, optional holder array, optional wrapper)."""
    d = load_schema(form)["definitions"]
    node = _resolve(form, d["F3CB" if form == "3CB" else "F3CA"]["properties"][section])
    if holder:
        node = _resolve(form, node["properties"][holder])
    if node.get("type") == "array":
        node = _resolve(form, node["items"])
    if wrap:
        node = _resolve(form, node["properties"][wrap])
    return node


def prop_def(form: str, section: str, prop: str, wrap: str | None = None, holder: str | None = None) -> dict[str, Any]:
    return _resolve(form, section_node(form, section, wrap, holder)["properties"][prop])


def options_of(p: dict[str, Any]) -> list[dict[str, str]]:
    """The code list of a property: an ``enum``, or a ``pattern`` of alternatives (``A|B|C``), with the labels of its description when it has them."""
    labels: dict[str, str] = {}
    for part in re.split(r"[;\n]", p.get("description") or ""):
        m = re.match(r"\s*([A-Za-z0-9_.]+)\s*[-:]\s*(.+)$", part.strip())
        if m:
            labels[m[1]] = m[2].strip()
    codes = [str(x) for x in p["enum"]] if "enum" in p else [x for x in (p.get("pattern") or "").split("|") if x and re.fullmatch(r"[A-Za-z0-9_() ]+", x)]
    return [{"code": c, "label": labels.get(c, c)} for c in codes]


# ----------------------------------------------------------------------------------------------- specs
@dataclass(frozen=True)
class F:
    key: str  # our row key
    prop: str  # the schema property
    kind: str  # text | amount | number | date | yn | enum | pan | aadhaar | address | int
    required: bool = False
    label: str = ""


@dataclass(frozen=True)
class Spec:
    clause: str
    section: str
    shape: str  # array | holder (an object whose ``holder`` property is the array) | object
    fields: tuple[F, ...]
    wrap: str | None = None  # each row is {wrap: {...}}
    holder: str | None = None
    const: tuple[tuple[str, Any], ...] = ()  # constant properties of every row (a type code)
    label: str = ""


def S(clause: str, section: str, shape: str, fields: list[F], **kw: Any) -> Spec:
    return Spec(clause, section, shape, tuple(fields), **kw)


ADDR = "address"
SPECS: dict[str, Spec] = {s.clause: s for s in [
    S("9(b)", "Form3cdChangeInPartners", "array", [F("date", "DateOfChange", "date", True, "Date of change"), F("name", "NameOfPartner", "text", True, "Name of the partner or member"),
                                                  F("change", "TypeOfChange", "enum", True, "Type of change"), F("old_ratio", "OldProfShareRatio", "number", False, "Old profit share (%)"),
                                                  F("new_ratio", "NewProfShareRatio", "number", False, "New profit share (%)"), F("remarks", "Remarks", "text", True, "Remarks")]),
    S("12", "Form3cdProfGainsPresum", "array", [F("section", "SectionNo", "enum", True, "Section"), F("other_section", "OtherSection", "text", False, "Other section (when OTHER)"), F("amount", "Amount", "amount", True, "Amount")]),
    S("15", "Form3cdCapAsstSit", "array", [F("description", "DescCapAsst", "text", True, "Description of the capital asset"), F("date_of_acquisition", "DateOfAcq", "date", True, "Date of acquisition"),
                                          F("cost", "CostOfAcq", "amount", True, "Cost of acquisition"), F("converted_amount", "AmtConvSit", "amount", True, "Amount at which converted into stock-in-trade")]),
    S("17", "Form3cdLandBuildProperty", "array", [F("details", "Details", "text", True, "Details of the property"), F("address", "AddressDetail", ADDR, True, "Address of the property"),
                                                 F("consideration", "ConsiderAmt", "amount", True, "Consideration received or accrued"), F("proviso_applicable", "Valueadoptedassessed", "yn", False, "Second proviso to section 43CA(1) or fourth proviso to 56(2)(x) applicable"),
                                                 F("value_adopted", "AssessedAmt", "amount", True, "Value adopted or assessed or assessable")]),
    S("20(a)", "Form3cdEmpBonusComm", "array", [F("details", "DetailsUs36", "text", True, "Details"), F("amount", "Amount", "amount", True, "Amount")]),
    S("21(e)", "Form3cdExpOth", "array", [F("details", "Details", "text", False, "Details"), F("amount", "Amount", "amount", True, "Amount")], wrap="Form3cdExpOthPK", const=(("ExpenditureType", "GRATSEC40A7"),)),
    S("21(f)", "Form3cdExpOth", "array", [F("details", "Details", "text", False, "Details"), F("amount", "Amount", "amount", True, "Amount")], wrap="Form3cdExpOthPK", const=(("ExpenditureType", "SUMSEC409"),)),
    S("21(g)", "Form3cdExpOth", "array", [F("details", "Details", "text", False, "Details"), F("amount", "Amount", "amount", True, "Amount")], wrap="Form3cdExpOthPK", const=(("ExpenditureType", "CONTGNTNAT"),)),
    S("21(h)", "Form3cdExpOth", "array", [F("details", "Details", "text", False, "Details"), F("amount", "Amount", "amount", True, "Amount")], wrap="Form3cdExpOthPK", const=(("ExpenditureType", "DEDUCSEC14A"),)),
    S("21(i)", "Form3cdExpOth", "array", [F("details", "Details", "text", False, "Details"), F("amount", "Amount", "amount", True, "Amount")], wrap="Form3cdExpOthPK", const=(("ExpenditureType", "AMTINADMSEC36I"),)),
    S("27(b)", "Form3cdIncExpPriorPlAcc", "array", [F("type", "Type", "enum", True, "Type"), F("particulars", "Particulars", "text", True, "Particulars"), F("amount", "Amount", "amount", True, "Amount"),
                                                   F("prior_year", "PriorYear", "enum", True, "Prior year")]),
    S("29A", "Form3cdSec29IncOtherSourcesAb", "array", [F("nature", "NatureOfIncome", "text", True, "Nature of income"), F("amount", "NatureAmount", "amount", True, "Amount")]),
    S("29B", "Form3cdSec29IncOtherSourcesBb", "array", [F("nature", "NatureOfIncome", "text", True, "Nature of income"), F("amount", "NatureAmount", "amount", True, "Amount")]),
    S("30", "Form3cdSec69d", "array", [F("name", "NameOfPerson", "text", True, "Name of the lender"), F("pan", "PANOfPerson", "pan", False, "PAN"), F("aadhaar", "AadhaarCardNo", "aadhaar", False, "Aadhaar"),
                                      F("address", "AddressDetail", ADDR, True, "Address"), F("amount_borrowed", "AmountBarrowed", "amount", True, "Amount borrowed on hundi"), F("date_borrowed", "DateOfBarrow", "date", False, "Date of borrowing"),
                                      F("amount_due_interest", "AmountDueIntrst", "amount", True, "Amount due thereon including interest"), F("amount_repaid", "AmountRepaid", "amount", True, "Amount repaid otherwise than by account payee cheque"),
                                      F("date_repaid", "DateOfRepayment", "date", False, "Date of repayment")]),
    S("30A", "Form3cdSec92CE", "array", [F("under_section", "UnderSec92CE", "enum", True, "Primary adjustment made under"), F("amount", "PrimaryAdjAmt", "amount", True, "Amount of primary adjustment"),
                                        F("repatriation_required", "ExcessRepatriatedAmt", "yn", True, "Excess money to be repatriated to India"), F("repatriated_in_time", "ImputedRepatriatedAmt", "enum", False, "Repatriated within the prescribed time (Y/N/D)"),
                                        F("imputed_interest", "ImputedInterestIncome", "amount", False, "Imputed interest income not repatriated"), F("expected_date", "ExpectedDate", "date", False, "Date by which to be repatriated")]),
    S("30B", "Form3cdIncurredExpenditure", "array", [F("expenditure", "NatureIncurredAmt", "amount", False, "Interest or similar expenditure incurred"), F("ebitda", "EBITDAAmt", "amount", False, "EBITDA"),
                                                    F("excess_over_30pct", "Amt30PerEBITDA", "amount", False, "Expenditure exceeding 30% of EBITDA"), F("bf_year", "Sec94BAssmntYearBfwd", "enum", False, "Brought forward: assessment year"),
                                                    F("bf_amount", "Sec94BAmtBFwd", "amount", False, "Brought forward: amount"), F("cf_year", "Sec94BAssmntYearCfwd", "enum", False, "Carried forward: assessment year"),
                                                    F("cf_amount", "Sec94BAmtCFwd", "amount", False, "Carried forward: amount")]),
    S("30C", "Form3cdImpermissibleSec96", "array", [F("nature", "NatureImpermissible", "enum", True, "Nature of the arrangement"), F("tax_benefit", "InterestExp94BAmt", "amount", True, "Tax benefit in the previous year"),
                                                   F("others", "Others", "text", False, "Others (describe)")]),
    S("32(a)", "Form3cdBflDa", "array", [F("assessment_year", "AssessmentYear", "text", True, "Assessment year (YYYY-YY)"), F("nature", "NatureOfLossAllw", "enum", True, "Nature of loss or allowance"),
                                        F("amount_returned", "AmtReturned", "amount", True, "Amount as returned"), F("amount_assessed", "AmtAssessed", "amount", True, "Amount as assessed"),
                                        F("not_allowed_115baa", "allnotSection115baa", "amount", False, "Losses or allowances not allowed under section 115BAA/115BAC/115BAD/115BAE"),
                                        F("adjusted_additional_depreciation", "amtAdjusted", "amount", False, "Adjusted by withdrawal of additional depreciation"), F("order_no", "OrderNo", "text", True, "Order reference"),
                                        F("order_date", "DateOfOrder", "date", True, "Date of order"), F("remarks", "Remarks", "text", True, "Remarks")]),
    S("33", "Form3cdChapVIaChapIII", "array", [F("section", "Section", "enum", True, "Section"), F("amount", "Amt", "amount", True, "Amount admissible")]),
    S("36A", "Form3cdNatureOfDividend", "array", [F("amount", "AmountRecieved", "amount", True, "Amount received"), F("date", "ReceiptDate", "date", True, "Date of receipt")]),
    S("36B", "Form3cd36BRecievedAmt", "array", [F("amount", "AmountRecieved1", "amount", True, "Amount received"), F("cost_of_acquisition", "AmountRecieved2", "amount", True, "Cost of acquisition of the shares bought back")]),
    S("41", "Form3cdRefundDmdPrevYr", "array", [F("financial_year", "FinYear", "enum", True, "Financial year"), F("tax_law", "NameOfTaxLaw", "enum", True, "Tax law"), F("type", "TypeOfAmount", "enum", True, "Demand or refund"),
                                                F("date", "DateOfDemand", "date", True, "Date"), F("amount", "Amount", "amount", True, "Amount"), F("remarks", "Remarks", "text", True, "Details of the proceedings"),
                                                F("state", "StateCode", "enum", False, "State (State GST)"), F("other_law", "OtherTaxLaw", "text", False, "Other tax law")]),
    S("42", "Form3cdFurnishStatemnt", "array", [F("entity_id", "EntityIdNumber", "text", True, "Reporting entity identification number (ABCD12345E.AB123)"), F("form", "FormType", "enum", True, "Form"), F("due_date", "DueDateOfFurnish", "date", True, "Due date"),
                                               F("date_furnished", "DateOfFurnish", "date", False, "Date of furnishing"), F("complete", "UnderSubSec286", "yn", True, "Contains all the required information"),
                                               F("not_reported", "ListOrTransactions", "text", False, "Details not reported")]),
    S("23", "Form3cdPymtSec40a2bDetail", "array", [F("name", "RelatedParyName", "text", True, "Name of the related person"), F("relationship", "RelatedParyType", "text", True, "Relationship"), F("amount", "Amount", "amount", True, "Amount"),
                                                  F("pan", "RelatedPAN", "pan", False, "PAN"), F("aadhaar", "AadhaarCardNo", "aadhaar", False, "Aadhaar"), F("nature", "NatureOfTrnsc", "text", True, "Nature of the transaction")]),
]}
# flat yes/no objects (answer Y/N/X and a detail)
OBJECTS: dict[str, tuple[str, str, str, str, bool]] = {  # clause: (section, flag property, detail property, detail kind, X allowed)
    "32(c)": ("Form3cdSpecloss73", "Form3cdSpec73Flag", "Form3cdSpec73Detail", "amount", False),
    "32(d)": ("Form3cdSpec73A", "Form3cdSpec73AFlag", "Form3cdSpec73ADetail", "amount", False),
    "32(e)": ("Form3cdSpecdeemdBus73", "Form3cdSpecdeemdBusFlag", "Form3cdSpecdeemdBusDetail", "amount", True),
    "37": ("CostAudit", "CostAuditFlag", "CostAuditDetail", "text", True),
    "38": ("AuditExcise", "AuditExciseFlag", "AuditExciseDetail", "text", True),
    "39": ("AuditSec72", "AuditSec72Flag", "AuditSec72Detail", "text", True),
}

# flag -> (clause, allowed values of the flag). The CA confirmed this table; SharesOfMem, SubClauseeofClause22, SalesTax and the legacy Form3cdSec562viia/viib flags are left unset.
FLAGS: dict[str, tuple[str, str]] = {
    "ChngMethodOfAcc": ("13(b)", "YN"), "ChangeInPartner": ("9(b)", "YN"), "ChangeNaturBuisnes": ("10(b)", "YN"), "ChngShareSec79": ("32(b)", "YNX"), "BookOfAcnt": ("11(a)", "YN"), "PrftLoassAcnt": ("12", "YN"),
    "Sec145": ("13(d)", "YN"), "Sec145A": ("14(b)", "YN"), "IncomeCluaseixofsubsection2": ("29A", "YN"), "IncomeCluasexofsubsection2": ("29B", "YN"), "Sec40A3": ("21(d)", "YN"), "Sec40A3A": ("21(d)", "YN"),
    "VATAcnt": ("27(a)", "YN"), "VATPY": ("27(b)", "YN"), "Section69D": ("30", "YN"), "SectionDed": ("33", "YN"), "ChapXVIIFlag": ("34(a)", "YN"), "TaxPrescTime": ("34(b)", "YN"), "Sec201_1A_206_C7": ("34(c)", "YNX"),
    "TransferPriceSection92CE": ("30A", "YN"), "IncurredExpenditure": ("30B", "YN"), "ImpermissibleSec96": ("30C", "YN"), "Section36BFlag": ("36B", "YN"), "FurnishStatement": ("42", "YN"), "SubSec2Sec286": ("43", "YN"),
}


# ----------------------------------------------------------------------------------------------- converters
class Bad(ValueError):
    """A value that cannot be put in the schema (reported with the row and the field)."""


def to_amount(v: Any) -> int:
    if isinstance(v, bool) or v in (None, ""):
        raise Bad("a number is needed")
    try:
        return int(Decimal(str(v).replace(",", "")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        raise Bad("a number is needed") from None


def to_number(v: Any) -> float:
    try:
        return float(Decimal(str(v).replace(",", "").replace("%", "")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        raise Bad("a number is needed") from None


def to_date(v: Any) -> str:
    try:
        return date.fromisoformat(str(v)[:10]).isoformat()
    except ValueError:
        raise Bad("a date as YYYY-MM-DD is needed") from None


def to_yn(v: Any) -> str:
    s = str(v).strip().lower()
    if s in YES or s == "y":
        return "Y"
    if s in NO or s == "n":
        return "N"
    raise Bad("yes or no is needed")


def to_address(v: Any, form: str) -> dict[str, Any]:
    """An address object of the utility: ``{line1, line2, city, state (the utility state code), pincode}``; the country is India (91)."""
    if not isinstance(v, dict) or not str(v.get("line1") or "").strip() or not str(v.get("state") or "").strip() or not str(v.get("pincode") or "").strip():
        raise Bad("an address needs line1, state (utility code) and pincode")
    out = {"AddrDetail1": str(v["line1"]).strip()[:100], "StateCode": str(v["state"]).strip(), "CountryCode": INDIA, "PinCode": str(v["pincode"]).strip()}
    if str(v.get("line2") or "").strip():
        out["AddrDetail2"] = str(v["line2"]).strip()[:100]
    if str(v.get("city") or "").strip():
        out["CityOrTownOrDistrict"] = str(v["city"]).strip()[:50]
    return out


def convert(f: F, v: Any, pdef: dict[str, Any], form: str) -> Any:
    k = f.kind
    if k == "amount":
        return to_amount(v)
    if k == "number":
        return to_number(v)
    if k == "date":
        return to_date(v)
    if k == "yn":
        return to_yn(v)
    if k == ADDR:
        return to_address(v, form)
    if k == "pan":
        s = str(v).strip().upper()
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", s):
            raise Bad("a PAN such as AAAAA9999A is needed")
        return s
    if k == "aadhaar":
        s = re.sub(r"\s", "", str(v))
        if not re.fullmatch(r"[0-9]{12}", s):
            raise Bad("12 digits are needed")
        return s
    if k == "enum":
        codes = {o["code"] for o in options_of(pdef)}
        s = str(v).strip()
        if s not in codes:
            raise Bad(f"a code from the list is needed ({', '.join(sorted(codes))[:120]})")
        return s
    s = str(v).strip()
    mx = pdef.get("maxLength")
    return s[:mx] if mx else s


def is_empty(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


# ----------------------------------------------------------------------------------------------- answers
def answer_of(value: Any, status: str) -> tuple[str | None, list[Any]]:
    """The clause answer as ``Y`` / ``N`` / ``X`` and its rows. ``None`` when the clause is not yet resolved (needs input, source missing or stale): nothing is guessed."""
    if status == "not_applicable":
        return "X", []
    if status not in DATA_STATUSES:
        return None, []
    if isinstance(value, str):
        s = value.strip().lower()
        if s in YES:
            return "Y", []
        if s in NOT_APPLICABLE:
            return "X", []
        return ("N", []) if s in NO or s == "" else (None, [])
    if isinstance(value, list):
        return ("Y", value) if value else ("N", [])
    if isinstance(value, dict):
        rows = value.get("rows")
        if rows is None:
            rows = value.get("findings") if isinstance(value.get("findings"), list) else None
        ans = value.get("answer")
        if ans is not None:
            a = str(ans).strip().lower()
            return ("Y" if a in YES else "X" if a in NOT_APPLICABLE else "N" if a in NO else None), list(rows or [])
        if rows is not None:
            return ("Y", list(rows)) if rows else ("N", [])
        return "Y", []  # a structured value (for example a computed object)
    return None, []


def flag_value(code: str | None, allowed: str) -> str | None:
    """A clause answer as the flag value: X only where the flag has it (the CA confirms every X); a flag without X takes N for 'not applicable'."""
    if code is None:
        return None
    if code == "X":
        return "X" if "X" in allowed else "N"
    return code


def derive_flags(clauses: dict[str, dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for flag, (clause, allowed) in FLAGS.items():
        c = clauses.get(clause)
        if c is None:
            continue
        code, _ = answer_of(c.get("value"), c.get("status", ""))
        v = flag_value(code, allowed)
        if v is not None:
            out[flag] = v
    return out


# ----------------------------------------------------------------------------------------------- rows -> JSON
def build_rows(form: str, spec: Spec, rows: list[Any], problems: list[dict[str, str]]) -> list[dict[str, Any]]:
    out = []
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            problems.append({"clause": spec.clause, "row": i, "field": "", "message": "a row must be an object"})
            continue
        obj: dict[str, Any] = dict(spec.const)
        for f in spec.fields:
            raw = row.get(f.key)
            if is_empty(raw):
                if f.required:
                    problems.append({"clause": spec.clause, "row": i, "field": f.key, "message": f"{f.label or f.key} is required"})
                continue
            try:
                obj[f.prop] = convert(f, raw, prop_def(form, spec.section, f.prop, spec.wrap, spec.holder) if f.kind in ("enum", "text") else {}, form)
            except Bad as exc:
                problems.append({"clause": spec.clause, "row": i, "field": f.key, "message": f"{f.label or f.key}: {exc}"})
        out.append({spec.wrap: obj} if spec.wrap else obj)
    return out


def object_section(clause: str, value: Any, status: str, problems: list[dict[str, str]]) -> dict[str, Any] | None:
    section, flag_prop, detail_prop, detail_kind, x_ok = OBJECTS[clause]
    code, _ = answer_of(value, status)
    if code is None:
        return None
    if code == "X" and not x_ok:
        code = "N"
    out: dict[str, Any] = {flag_prop: code}
    detail = value.get("amount" if detail_kind == "amount" else "details") if isinstance(value, dict) else None
    if code == "Y" and not is_empty(detail):
        try:
            out[detail_prop] = to_amount(detail) if detail_kind == "amount" else str(detail).strip()
        except Bad as exc:
            problems.append({"clause": clause, "row": 0, "field": detail_prop, "message": str(exc)})
    elif code == "Y":
        problems.append({"clause": clause, "row": 0, "field": detail_prop, "message": "the details are required when the answer is yes"})
    elif detail_kind == "amount":
        out[detail_prop] = 0  # the utility writes 0 for a nil answer (baseline file)
    return out


# computed clauses -----------------------------------------------------------------------------------------------
FUND_CODES = {"pf": "PROVIDENT", "esi": "PROV1948", "other": "OTHERWELFARE"}  # `[VERIFY]`: PROV1948 read as the Employees' State Insurance Act, 1948


def computed_rows(clause: str, value: Any, constitution: str | None, problems: list[dict[str, str]]) -> dict[str, Any] | None:
    """Sections of the clauses whose rows the system computes: 9(a) partners, 20(b) deposits, 21(c) Sec 40(b) amounts."""
    rows = value.get("rows") if isinstance(value, dict) else None
    if clause == "9(a)" and isinstance(value, dict) and value.get("partners"):
        return {"Form3cdFirmAopDetailNew": {"Form3cdFirmAopDetailPK": [{"ChangeType": "CURR_PROF_SHARE", "FirmAopDesc": str(p["name"])[:100], "FirmAopPerc": to_number(p["profit_share_pct"])}
                                                                      for p in value["partners"] if p.get("name") and p.get("profit_share_pct") is not None]}}
    if clause == "20(b)" and rows:
        out = []
        for i, r in enumerate(rows, start=1):
            fund = FUND_CODES.get(r.get("fund") or "")
            if fund is None or not r.get("due_date"):
                problems.append({"clause": clause, "row": i, "field": "fund", "message": "the fund and the due date are needed"})
                continue
            amount = to_amount(r.get("amount_deducted"))
            row = {"NatureOfFund": fund, "Amount": amount, "DueDate": to_date(r["due_date"]), "ActualAmount": amount if r.get("deposited_on") else 0}
            if r.get("deposited_on"):
                row["ActualDate"] = to_date(r["deposited_on"])
            out.append(row)
        return {"Form3cdEmpPfSuperann": out}
    if clause == "21(c)" and rows:
        section = "40ba" if constitution in ("aop", "boi") else "40b"
        sums = {"Interest": [Decimal(0), Decimal(0), Decimal(0)], "Remuneration": [Decimal(0), Decimal(0), Decimal(0)]}
        for r in rows:
            for part, booked, inadm in (("Interest", "interest_booked", "inadmissible_interest"), ("Remuneration", "remuneration_booked", "inadmissible_remuneration")):
                b, x = Decimal(str(r.get(booked) or 0)), Decimal(str(r.get(inadm) or 0))
                sums[part][0] += b
                sums[part][1] += x
        out = []
        for part, (debited, inadmissible, _unused) in sums.items():
            if debited or inadmissible:
                out.append({"Particulars": part, "Section": section, "AmountDebitPl": to_amount(debited), "AmountAdmisible": to_amount(debited - inadmissible), "AmountInAdmisible": to_amount(inadmissible),
                            "Remarks": "As computed in the working papers"})
        return {"Form3cdAmtInadm40AAmtDebit": out}
    return None


COMPUTED = ("9(a)", "20(b)", "21(c)")


def handled_clauses() -> set[str]:
    return set(SPECS) | set(OBJECTS) | set(COMPUTED)


# ----------------------------------------------------------------------------------------------- the whole form
def build_sections(form: str, view_clauses: dict[str, dict[str, Any]], constitution: str | None) -> tuple[dict[str, Any], dict[str, str], list[dict[str, str]]]:
    """``(sections, flags, problems)``: the section properties of the form body, the Form3cdFlags and the row problems. A section is written only when its clause is resolved with rows."""
    sections: dict[str, Any] = {}
    problems: list[dict[str, str]] = []
    for clause, spec in SPECS.items():
        c = view_clauses.get(clause)
        if c is None:
            continue
        code, rows = answer_of(c.get("value"), c.get("status", ""))
        if code != "Y":
            continue
        built = build_rows(form, spec, rows, problems)
        if not built:
            continue
        if spec.shape == "array":
            sections.setdefault(spec.section, []).extend(built)
    for clause in OBJECTS:
        c = view_clauses.get(clause)
        if c is not None:
            obj = object_section(clause, c.get("value"), c.get("status", ""), problems)
            if obj is not None:
                sections[OBJECTS[clause][0]] = obj
    for clause in COMPUTED:
        c = view_clauses.get(clause)
        if c is not None and c.get("status") in DATA_STATUSES:
            try:
                got = computed_rows(clause, c.get("value"), constitution, problems)
            except Bad as exc:
                problems.append({"clause": clause, "row": 0, "field": "", "message": str(exc)})
                got = None
            for k, v in (got or {}).items():
                if isinstance(v, list):
                    sections.setdefault(k, []).extend(v)
                else:
                    sections.setdefault(k, v)
    return sections, derive_flags(view_clauses), problems


def row_fields(clause: str, form: str = "3CB") -> list[dict[str, Any]]:
    """The entry form of a clause for the front end: our field keys, labels, kinds, whether required and the code lists."""
    spec = SPECS.get(clause)
    if spec is None:
        return []
    out = []
    for f in spec.fields:
        item: dict[str, Any] = {"key": f.key, "label": f.label or f.key, "kind": f.kind, "required": f.required}
        if f.kind == "enum":
            item["options"] = options_of(prop_def(form, spec.section, f.prop, spec.wrap, spec.holder))
        out.append(item)
    return out


def clause_entry(clause: str) -> dict[str, Any] | None:
    """How a clause value is entered: a table (``{rows: [...]}``) or a yes/no answer with a detail."""
    if clause in SPECS:
        return {"type": "rows", "fields": row_fields(clause)}
    if clause in OBJECTS:
        return {"type": "answer", "detail": "amount" if OBJECTS[clause][3] == "amount" else "details", "answers": ["Yes", "No"] + (["Not applicable"] if OBJECTS[clause][4] else [])}
    return None
