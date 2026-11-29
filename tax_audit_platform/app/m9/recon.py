"""Outward, ITC and GSTR-3B comparisons (M9 section 7.2) and the Clause 44 classification (section 7.4). PURE."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.m9.normalize import ZERO

COMPONENTS = ("igst", "cgst", "sgst", "cess")
MANUAL_FIELDS = {"taxable": "taxable_value", "igst": "igst", "cgst": "cgst", "sgst": "sgst", "cess": "cess"}


def zero_vec() -> dict[str, Decimal]:
    return {"taxable": ZERO, **{c: ZERO for c in COMPONENTS}}


def add(vec: dict[str, Decimal], taxable: Decimal, tax: dict[str, Decimal] | tuple, sign: int = 1) -> None:
    comps = tax if isinstance(tax, dict) else dict(zip(COMPONENTS, tax, strict=True))
    vec["taxable"] += sign * taxable
    for c in COMPONENTS:
        vec[c] += sign * comps.get(c, ZERO)


def as_strings(vec: dict[str, Decimal] | None) -> dict[str, str] | None:
    return None if vec is None else {k: str(v) for k, v in vec.items()}


def sign_of(doc_type: str) -> int:
    return -1 if doc_type == "credit_note" else 1


# ----------------------------------------------------------------------------------- GSTR-3B
def gstr3b_by_period(rows: list[dict[str, Any]], manual: list[dict[str, Any]], gstin: str | None) -> tuple[dict[str, dict[str, dict[str, Decimal]]], dict[str, str]]:
    """``{period: {table: vector}}`` and ``{period: 'file' | 'manual'}``. Tables: 3.1(a)-(e), 4A (all types), 4B, 4C, 4D. A parsed file wins over a manual row.

    ``rows`` are the parsed ``portal_document`` rows of the current GSTR-3B files (``section``, ``period``, taxable_value, igst...)."""
    out: dict[str, dict[str, dict[str, Decimal]]] = defaultdict(dict)
    source: dict[str, str] = {}
    for r in rows:
        table = r["section"].split("(")[0] if r["section"][0] in "4" else r["section"]
        vec = out[r["period"]].setdefault(table, zero_vec())
        add(vec, r["taxable_value"], {c: r[c] for c in COMPONENTS})
        source[r["period"]] = "file"
    for m in manual:
        if m.get("gstin") and gstin and m["gstin"] != gstin:
            continue
        period = str(m.get("period") or "")
        if period in source and source[period] == "file":
            continue
        vec = out[period].setdefault(str(m["table"]), zero_vec())
        vec[m["field"] if m["field"] != "taxable" else "taxable"] += Decimal(str(m["amount"]))
        source[period] = "manual"
    return out, source


def tax_total(vec: dict[str, Decimal] | None) -> Decimal:
    return sum((vec[c] for c in COMPONENTS), ZERO) if vec else ZERO


# ----------------------------------------------------------------------------------- monthly / annual summary
@dataclass
class SummaryInputs:
    periods: list[str]
    books_outward: list[tuple[str, int, Decimal, dict[str, Decimal]]] = field(default_factory=list)  # (period, sign, taxable, tax)
    books_inward: list[tuple[str, Decimal, dict[str, Decimal], Decimal]] = field(default_factory=list)  # (period, sign*taxable, tax, rcm)
    gstr1: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # period -> portal rows
    gstr2b: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    gstr3b: dict[str, dict[str, dict[str, Decimal]]] = field(default_factory=dict)
    sources_3b: dict[str, str] = field(default_factory=dict)


def _gstr1_net(rows: list[dict[str, Any]]) -> dict[str, Decimal]:
    v = zero_vec()
    for r in rows:
        if r["section"] in ("NIL",):
            continue
        add(v, r["taxable_value"], {c: r[c] for c in COMPONENTS}, sign_of(r["doc_type"]))
    return v


def _gstr2b_itc(rows: list[dict[str, Any]]) -> dict[str, Decimal]:
    v = zero_vec()
    for r in rows:
        if r.get("itc_available") is False:
            continue
        add(v, r["taxable_value"], {c: r[c] for c in COMPONENTS}, sign_of(r["doc_type"]))
    return v


def build_summary(inp: SummaryInputs) -> list[dict[str, Any]]:
    """Rows ``{scope, period, rows: {measure: {source: vector|None}}, sources}`` for each month and the year."""
    out = []
    groups = [(p, [p]) for p in inp.periods] + [("FY", list(inp.periods))]
    for label, months in groups:
        mset = set(months)
        books_out, books_in, rcm = zero_vec(), zero_vec(), ZERO
        for period, sign, taxable, tax in inp.books_outward:
            if period in mset:
                add(books_out, taxable, tax, sign)
        for period, taxable, tax, r in inp.books_inward:
            if period in mset:
                add(books_in, taxable, tax)
                rcm += r
        g1, g2b, g3b_out, g3b_itc, g3b_rcm = zero_vec(), zero_vec(), zero_vec(), zero_vec(), zero_vec()
        has1 = any(m in inp.gstr1 for m in months)
        has2 = any(m in inp.gstr2b for m in months)
        has3 = any(m in inp.gstr3b for m in months)
        for m in months:
            for k, vec in _gstr1_net(inp.gstr1.get(m, [])).items():
                g1[k] += vec
            for k, vec in _gstr2b_itc(inp.gstr2b.get(m, [])).items():
                g2b[k] += vec
            t = inp.gstr3b.get(m, {})
            for table in ("3.1(a)", "3.1(b)"):
                for k, vec in (t.get(table) or zero_vec()).items():
                    g3b_out[k] += vec
            for k in g3b_itc:
                g3b_itc[k] += (t.get("4A") or zero_vec())[k] - (t.get("4B") or zero_vec())[k]
            for k, vec in (t.get("3.1(d)") or zero_vec()).items():
                g3b_rcm[k] += vec
        rows = {
            "outward": {"books": as_strings(books_out), "gstr1": as_strings(g1) if has1 else None, "gstr3b": as_strings(g3b_out) if has3 else None},
            "itc": {"books": as_strings(books_in), "gstr2b": as_strings(g2b) if has2 else None, "gstr3b": as_strings(g3b_itc) if has3 else None},
            "rcm": {"books": {"tax": str(rcm)}, "gstr3b": {"tax": str(tax_total(g3b_rcm))} if has3 else None},
        }
        out.append({"scope": "annual" if label == "FY" else "monthly", "period": label, "rows": rows,
                    "sources": {"gstr1": has1, "gstr2b": has2, "gstr3b": has3, "gstr3b_source": sorted({inp.sources_3b[m] for m in months if m in inp.sources_3b})}})
    return out


# ----------------------------------------------------------------------------------- clause 44
REGISTERED, COMPOSITION, UNREGISTERED = "registered", "composition", "unregistered"


def classify_party(registration_type: str | None, exempt: bool) -> tuple[str, str | None]:
    """Clause 44 column of an expenditure line: (column, sub-column).

    regular / sez -> registered; 'exempt_nil' ONLY when the expense ledger is listed by the auditor as an exempt / nil-rated / non-GST supply
    (the voucher cannot tell: a registered supplier's voucher without GST may be exempt, a composition dealer, a reverse-charge supply or an item
    missing its tax split), otherwise 'other'; composition; unregistered / overseas -> unregistered; unknown (or no party at all) -> unregistered
    AND reported ``REGISTRATION_UNKNOWN``. ``[VERIFY GN method]``"""
    t = (registration_type or "unknown").casefold()
    if t in ("regular", "sez"):
        return REGISTERED, "exempt_nil" if exempt else "other"
    if t == "composition":
        return COMPOSITION, None
    if t in ("unregistered", "overseas"):
        return UNREGISTERED, None
    return UNREGISTERED, "unknown"


def clause44_table(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """``lines``: {party_key, party_name, registration_type, has_gst_lines, exempt, amount}. Returns the clause table and the per-party detail.

    ``registered_no_gst_unclassified`` is a MEMO inside ``other_registered``: registered suppliers whose voucher has no GST and whose ledger was not listed as exempt."""
    table = {"total": ZERO, "exempt_nil": ZERO, "composition": ZERO, "other_registered": ZERO, "total_registered": ZERO, "unregistered": ZERO, "unregistered_unknown": ZERO,
             "registered_no_gst_unclassified": ZERO}
    by_party: dict[str, dict[str, Any]] = {}
    for ln in lines:
        col, sub = classify_party(ln["registration_type"], ln.get("exempt", False))
        a: Decimal = ln["amount"]
        table["total"] += a
        if col == REGISTERED:
            table["total_registered"] += a
            table["exempt_nil" if sub == "exempt_nil" else "other_registered"] += a
            if sub != "exempt_nil" and not ln["has_gst_lines"]:
                table["registered_no_gst_unclassified"] += a
        elif col == COMPOSITION:
            table["composition"] += a
        else:
            table["unregistered"] += a
            if sub == "unknown":
                table["unregistered_unknown"] += a
        p = by_party.setdefault(ln["party_key"], {"party_key": ln["party_key"], "party_name": ln["party_name"], "registration_type": ln["registration_type"] or "unknown",
                                                  "column": col, "amount": ZERO, "vouchers": 0, "no_gst_unclassified": ZERO})
        p["amount"] += a
        if col == REGISTERED and sub != "exempt_nil" and not ln["has_gst_lines"]:
            p["no_gst_unclassified"] += a
        p["vouchers"] += 1
    return {"table": table, "parties": sorted(by_party.values(), key=lambda p: (-p["amount"], p["party_key"]))}


def month_of(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"
