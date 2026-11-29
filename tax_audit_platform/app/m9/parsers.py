"""``PortalSource`` adapters (M9 section 5.2): turn an uploaded portal file into ``portal_document`` rows.

Supported in this version (``PARSER_VERSION``):
  * GSTR-2B, GSTR-2A, GSTR-1 - the Excel workbooks (layouts taken from the sample workbooks supplied by the CA, ``[VERIFY]`` against a real
    portal download); the portal JSON of these returns is NOT supported yet.
  * GSTR-3B - the return JSON (keys per the portal / GSP API: ``sup_details``, ``itc_elg`` ...), also when wrapped in ``data.data``.
Anything else, or a file that does not carry what the adapter needs, is returned as a FAILURE with a reason; a file is never used in part.
Amended sections (B2BA, CDNRA ...) are out of scope for this version and are reported in ``row_counts['ignored']``.
"""
from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.m9.normalize import ZERO, money, normalise_doc_no, parse_date, parse_period

PARSER_VERSION = "1.0.0"
COMPONENTS = ("igst", "cgst", "sgst", "cess")


class ParseFailure(Exception):
    """The file cannot be used; the message is shown to the auditor."""


@dataclass
class Parsed:
    format: str
    gstin: str | None
    period: str | None
    documents: list[dict[str, Any]] = field(default_factory=list)
    row_counts: dict[str, Any] = field(default_factory=dict)


def sniff(content: bytes) -> str:
    """``xlsx`` (a zip container), ``json`` (also UTF-16 with a byte-order mark, as Tally writes it) or ``unknown``."""
    head = content[:4]
    if head[:2] == b"PK" and zipfile.is_zipfile(io.BytesIO(content)):
        return "xlsx"
    if head[:2] in (b"\xff\xfe", b"\xfe\xff") or content.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] in (b"{", b"["):
        return "json"
    return "unknown"


def parse(kind: str, content: bytes, *, gstin: str | None = None, period: str | None = None) -> Parsed:
    fmt = sniff(content)
    if kind == "gstr3b":
        if fmt != "json":
            raise ParseFailure("GSTR-3B must be uploaded as the return JSON; for a PDF enter the figures in the input m9.gstr3b_manual")
        return parse_gstr3b(content)
    if fmt == "json":
        raise ParseFailure(f"The portal JSON of {kind.upper().replace('GSTR', 'GSTR-')} is not supported yet; upload the Excel download")
    if fmt != "xlsx":
        raise ParseFailure("The file is not an Excel workbook or a JSON file")
    import openpyxl  # noqa: PLC0415

    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ParseFailure(f"The workbook cannot be read ({type(exc).__name__})") from exc
    return {"gstr2b": parse_gstr2b, "gstr2a": parse_gstr2a, "gstr1": parse_gstr1}[kind](wb, gstin, period)


# ----------------------------------------------------------------------------------- workbook helpers
def _summary(wb, expect: str) -> dict[str, Any]:
    """The key/value block at the top of the Summary sheet (``Return``, ``GSTIN ...``, ``Return period``)."""
    if "Summary" not in wb.sheetnames:
        raise ParseFailure("The workbook has no Summary sheet")
    out: dict[str, Any] = {}
    for row in wb["Summary"].iter_rows(min_row=1, max_row=8, values_only=True):
        if row and row[0] is not None and len(row) > 1 and row[1] is not None:
            out[str(row[0]).strip().lower()] = row[1]
    ret = str(out.get("return", "")).strip().upper()
    if ret != expect:
        raise ParseFailure(f"The workbook says it is '{ret or 'unknown'}', expected {expect}")
    return out


def _own_gstin_period(summary: dict[str, Any], gstin: str | None, period: str | None) -> tuple[str, str]:
    in_file = next((str(v).strip() for k, v in summary.items() if k.startswith("gstin")), None)
    file_period = parse_period(summary.get("return period"))
    g, p = in_file or gstin, file_period or period
    if not g:
        raise ParseFailure("The GSTIN of the return is not in the file; enter it with the upload")
    if not p:
        raise ParseFailure("The return period is not in the file; enter it with the upload")
    if in_file and gstin and in_file != gstin:
        raise ParseFailure(f"The file is for GSTIN {in_file} but the upload says {gstin}")
    if file_period and period and file_period != period:
        raise ParseFailure(f"The file is for period {file_period} but the upload says {period}")
    return g, p


def _rows(wb, sheet: str, required: tuple[str, ...]) -> list[dict[str, Any]]:
    """Rows of a sheet as dicts keyed by the header text (lower-case). A missing sheet gives []; a sheet lacking a required header fails."""
    if sheet not in wb.sheetnames:
        return []
    it = wb[sheet].iter_rows(values_only=True)
    header = [str(h).strip().lower() if h is not None else "" for h in next(it, [])]
    missing = [r for r in required if r not in header]
    if missing:
        raise ParseFailure(f"Sheet '{sheet}' lacks the column(s): {', '.join(missing)}")
    out = []
    for values in it:
        if values is None or all(v is None or str(v).strip() == "" for v in values):
            continue
        out.append({h: v for h, v in zip(header, values, strict=False) if h})
    return out


def _amount(row: dict[str, Any], *names: str) -> Decimal:
    for n in names:
        if n in row and row[n] is not None:
            return money(row[n])
    return ZERO


def _flag(value) -> bool | None:
    text = str(value or "").strip().upper()
    return True if text in ("Y", "YES") else False if text in ("N", "NO") else None


def _doc_type(note_type) -> str:
    t = str(note_type or "").strip().upper()
    return "credit_note" if t.startswith("C") else "debit_note" if t.startswith("D") else "invoice"


def _group(rows: list[dict[str, Any]], key_fields: tuple[str, ...]) -> list[list[dict[str, Any]]]:
    """Item rows of one document together, in file order."""
    order: list[tuple] = []
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for r in rows:
        k = tuple(str(r.get(f, "")).strip() for f in key_fields)
        if k not in groups:
            order.append(k)
            groups[k] = []
        groups[k].append(r)
    return [groups[k] for k in order]


def _totals(items: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Document tax: the 'Invoice total' columns when the file has them (one value per document), else the sum of the item rows."""
    first = items[0]
    if any(f"invoice total: {c}" in first for c in ("taxable value", "igst", "cgst", "sgst", "cess")):
        return {"taxable_value": _amount(first, "invoice total: taxable value"), **{c: _amount(first, f"invoice total: {c}") for c in COMPONENTS}}
    return {"taxable_value": sum((_amount(i, "taxable value") for i in items), ZERO), **{c: sum((_amount(i, c) for i in items), ZERO) for c in COMPONENTS}}


def _doc(file_gstin: str, period: str, kind: str, section: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"kind": kind, "gstin": file_gstin, "period": period, "section": section, "counterparty_gstin": None, "counterparty_name": None,
                            "doc_type": "invoice", "doc_no": None, "doc_no_norm": None, "doc_date": None, "value": None, "taxable_value": ZERO, "igst": ZERO,
                            "cgst": ZERO, "sgst": ZERO, "cess": ZERO, "place_of_supply": None, "reverse_charge": None, "itc_available": None,
                            "itc_unavailable_reason": None, "supplier_filing_period": None, "amended_from": None, "raw": {}}
    base.update(kw)
    base["doc_no_norm"] = normalise_doc_no(base["doc_no"])
    return base


def _jsonable(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: (v.isoformat() if isinstance(v, date) else str(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in items]


def _counts(docs: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    by: dict[str, int] = {}
    for d in docs:
        by[d["section"]] = by.get(d["section"], 0) + 1
    return {"documents": len(docs), "by_section": by, **extra}


def _guard_dates(label: str, fn, value):
    try:
        return fn(value)
    except ValueError as exc:
        raise ParseFailure(f"{label}: {exc}") from exc


# ----------------------------------------------------------------------------------- GSTR-2B / 2A
def parse_gstr2b(wb, gstin: str | None, period: str | None) -> Parsed:
    g, p = _own_gstin_period(_summary(wb, "GSTR-2B"), gstin, period)
    docs: list[dict[str, Any]] = []
    for items in _group(_rows(wb, "B2B", ("supplier gstin", "invoice no", "invoice date")), ("supplier gstin", "invoice no", "invoice date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr2b", "B2B", counterparty_gstin=str(r["supplier gstin"]).strip(), counterparty_name=r.get("supplier trade/legal name"),
                         doc_no=str(r["invoice no"]).strip(), doc_date=_guard_dates("B2B invoice date", parse_date, r["invoice date"]), value=_amount(r, "invoice value"),
                         place_of_supply=r.get("place of supply"), reverse_charge=_flag(r.get("reverse charge")), itc_available=_flag(r.get("itc available")),
                         itc_unavailable_reason=r.get("reason itc unavailable") or None,
                         supplier_filing_period=parse_period(r.get("supplier's gstr-1/5 filing period")), raw={"items": _jsonable(items)}, **_totals(items)))
    for items in _group(_rows(wb, "CDNR", ("supplier gstin", "note no", "note date")), ("supplier gstin", "note no", "note date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr2b", "CDNR", counterparty_gstin=str(r["supplier gstin"]).strip(), counterparty_name=r.get("supplier trade/legal name"),
                         doc_type=_doc_type(r.get("note type")), doc_no=str(r["note no"]).strip(), doc_date=_guard_dates("CDNR note date", parse_date, r["note date"]),
                         value=_amount(r, "note value"), place_of_supply=r.get("place of supply"), reverse_charge=_flag(r.get("reverse charge")),
                         itc_available=_flag(r.get("itc available")), itc_unavailable_reason=r.get("reason itc unavailable") or None,
                         supplier_filing_period=parse_period(r.get("supplier's gstr-1/5 filing period")), raw={"items": _jsonable(items)}, **_totals(items)))
    for r in _rows(wb, "ISD", ("isd gstin", "isd document no", "isd document date")):
        docs.append(_doc(g, p, "gstr2b", "ISD", counterparty_gstin=str(r["isd gstin"]).strip(), counterparty_name=r.get("isd trade/legal name"),
                         doc_type="credit_note" if str(r.get("isd document type", "")).upper().endswith("C") else "invoice", doc_no=str(r["isd document no"]).strip(),
                         doc_date=_guard_dates("ISD document date", parse_date, r["isd document date"]), itc_available=_flag(r.get("eligible for itc")),
                         supplier_filing_period=parse_period(r.get("isd's gstr-6 filing period")), raw=_jsonable([r])[0],
                         **{c: _amount(r, c) for c in COMPONENTS}))
    for r in _rows(wb, "IMPG", ("bill of entry no", "bill of entry date")):
        docs.append(_doc(g, p, "gstr2b", "IMPG", doc_no=str(r["bill of entry no"]).strip(), doc_date=_guard_dates("IMPG bill of entry date", parse_date, r["bill of entry date"]),
                         taxable_value=_amount(r, "taxable value"), igst=_amount(r, "igst"), cess=_amount(r, "cess"), itc_available=True, raw=_jsonable([r])[0]))
    known = {"Summary", "B2B", "CDNR", "ISD", "IMPG"}
    return Parsed("xlsx", g, p, docs, _counts(docs, ignored=sorted(set(wb.sheetnames) - known)))


def parse_gstr2a(wb, gstin: str | None, period: str | None) -> Parsed:
    summary = _summary(wb, "GSTR-2A")
    g, p = _own_gstin_period(summary, gstin, period)
    docs: list[dict[str, Any]] = []
    for items in _group(_rows(wb, "B2B", ("supplier gstin", "invoice no", "invoice date")), ("supplier gstin", "invoice no", "invoice date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr2a", "B2B", counterparty_gstin=str(r["supplier gstin"]).strip(), doc_no=str(r["invoice no"]).strip(),
                         doc_date=_guard_dates("B2B invoice date", parse_date, r["invoice date"]), value=_amount(r, "invoice value"), place_of_supply=r.get("place of supply"),
                         reverse_charge=_flag(r.get("reverse charge")), supplier_filing_period=parse_period(r.get("supplier's gstr-1/5 filing period")),
                         raw={"items": _jsonable(items), "supplier_gstr1_filed": r.get("supplier's gstr-1/5 filing status"), "supplier_gstr3b_filed": r.get("supplier's gstr-3b filing status")},
                         **_totals(items)))
    for items in _group(_rows(wb, "CDN", ("supplier gstin", "note no", "note date")), ("supplier gstin", "note no", "note date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr2a", "CDN", counterparty_gstin=str(r["supplier gstin"]).strip(), doc_type=_doc_type(r.get("note type")), doc_no=str(r["note no"]).strip(),
                         doc_date=_guard_dates("CDN note date", parse_date, r["note date"]), value=_amount(r, "note value"), place_of_supply=r.get("place of supply"),
                         reverse_charge=_flag(r.get("reverse charge")), supplier_filing_period=parse_period(r.get("supplier's gstr-1/5 filing period")),
                         raw={"items": _jsonable(items)}, **_totals(items)))
    return Parsed("xlsx", g, p, docs, _counts(docs, ignored=sorted(set(wb.sheetnames) - {"Summary", "B2B", "CDN"})))


# ----------------------------------------------------------------------------------- GSTR-1
def parse_gstr1(wb, gstin: str | None, period: str | None) -> Parsed:
    g, p = _own_gstin_period(_summary(wb, "GSTR-1"), gstin, period)
    docs: list[dict[str, Any]] = []
    for items in _group(_rows(wb, "B2B", ("recipient gstin/uin", "invoice no", "invoice date")), ("recipient gstin/uin", "invoice no", "invoice date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr1", "B2B", counterparty_gstin=str(r["recipient gstin/uin"]).strip(), doc_no=str(r["invoice no"]).strip(),
                         doc_date=_guard_dates("B2B invoice date", parse_date, r["invoice date"]), value=_amount(r, "invoice value"), place_of_supply=r.get("place of supply"),
                         reverse_charge=_flag(r.get("reverse charge")), raw={"items": _jsonable(items)}, **_totals(items)))
    for items in _group(_rows(wb, "B2CL", ("invoice no", "invoice date")), ("invoice no", "invoice date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr1", "B2CL", doc_no=str(r["invoice no"]).strip(), doc_date=_guard_dates("B2CL invoice date", parse_date, r["invoice date"]),
                         value=_amount(r, "invoice value"), place_of_supply=r.get("place of supply"), raw={"items": _jsonable(items)}, **_totals(items)))
    for r in _rows(wb, "B2CS", ("place of supply", "taxable value")):
        docs.append(_doc(g, p, "gstr1", "B2CS", place_of_supply=r.get("place of supply"), taxable_value=_amount(r, "taxable value"), raw=_jsonable([r])[0],
                         **{c: _amount(r, c) for c in COMPONENTS}))
    for items in _group(_rows(wb, "CDNR", ("recipient gstin/uin", "note no", "note date")), ("recipient gstin/uin", "note no", "note date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr1", "CDNR", counterparty_gstin=str(r["recipient gstin/uin"]).strip(), doc_type=_doc_type(r.get("note type")), doc_no=str(r["note no"]).strip(),
                         doc_date=_guard_dates("CDNR note date", parse_date, r["note date"]), value=_amount(r, "note value"), place_of_supply=r.get("place of supply"),
                         reverse_charge=_flag(r.get("reverse charge")), raw={"items": _jsonable(items)}, **_totals(items)))
    for items in _group(_rows(wb, "EXP", ("invoice no", "invoice date")), ("invoice no", "invoice date")):
        r = items[0]
        docs.append(_doc(g, p, "gstr1", "EXP", doc_no=str(r["invoice no"]).strip(), doc_date=_guard_dates("EXP invoice date", parse_date, r["invoice date"]),
                         value=_amount(r, "invoice value"), raw={"items": _jsonable(items), "export_type": r.get("export type")}, **_totals(items)))
    for r in _rows(wb, "NIL", ("supply type",)):
        docs.append(_doc(g, p, "gstr1", "NIL", taxable_value=_amount(r, "nil rated") + _amount(r, "exempted") + _amount(r, "non-gst"), raw=_jsonable([r])[0]))
    return Parsed("xlsx", g, p, docs, _counts(docs, ignored=sorted(set(wb.sheetnames) - {"Summary", "B2B", "B2CL", "B2CS", "CDNR", "EXP", "NIL"})))


# ----------------------------------------------------------------------------------- GSTR-3B (JSON)
_SECTION_3_1 = {"osup_det": "3.1(a)", "osup_zero": "3.1(b)", "osup_nil_exmp": "3.1(c)", "isup_rev": "3.1(d)", "osup_nongst": "3.1(e)"}
_ITC_LISTS = {"itc_avl": "4A", "itc_rev": "4B", "itc_inelg": "4D"}
_KEYS = {"iamt": "igst", "camt": "cgst", "samt": "sgst", "csamt": "cess"}


def decode_json(content: bytes) -> Any:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return json.loads(content.decode(enc))
        except (UnicodeDecodeError, ValueError):
            continue
    raise ParseFailure("The file is not valid JSON")


def _tax_row(section: str, g: str, p: str, node: dict[str, Any], label: str | None = None) -> dict[str, Any]:
    kw = {c: money(node.get(k)) for k, c in _KEYS.items()}
    return _doc(g, p, "gstr3b", section if label is None else f"{section}({label})", taxable_value=money(node.get("txval")), raw=node, **kw)


def parse_gstr3b(content: bytes) -> Parsed:
    data = decode_json(content)
    if isinstance(data, dict) and isinstance(data.get("data"), dict):  # the API wrapper: data.data
        data = data["data"].get("data", data["data"])
    if not isinstance(data, dict):
        raise ParseFailure("GSTR-3B JSON must be an object")
    missing = [k for k in ("gstin", "ret_period") if not data.get(k)]
    if missing:
        raise ParseFailure("The GSTR-3B JSON lacks " + " and ".join(missing) + (" - it looks like a report layout, not the return data" if "sup_details" not in data else ""))
    g = str(data["gstin"]).strip()
    ret = str(data["ret_period"]).strip()
    p = parse_period(ret)
    if p is None:
        raise ParseFailure(f"ret_period '{ret}' is not MMYYYY")
    if "sup_details" not in data and "itc_elg" not in data:
        raise ParseFailure("The GSTR-3B JSON has no sup_details or itc_elg tables")
    docs: list[dict[str, Any]] = []
    for key, section in _SECTION_3_1.items():
        node = (data.get("sup_details") or {}).get(key)
        if isinstance(node, dict):
            docs.append(_tax_row(section, g, p, node))
    itc = data.get("itc_elg") or {}
    for key, table in _ITC_LISTS.items():
        for node in itc.get(key) or []:
            docs.append(_tax_row(table, g, p, node, str(node.get("ty", "")).upper()))
    if isinstance(itc.get("itc_net"), dict):
        docs.append(_tax_row("4C", g, p, itc["itc_net"]))
    return Parsed("json", g, p, docs, _counts(docs))
