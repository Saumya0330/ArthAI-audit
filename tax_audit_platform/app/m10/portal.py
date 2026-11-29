"""26AS and AIS / TIS parsers (M10 section 6). They read the TEXT layouts of the downloads; the layouts were taken from the sample files supplied by the CA
(``sample-26as-layout.txt`` for Form 26AS, ``sample-tis-layout.txt`` for the AIS / TIS annexure) and are ``[VERIFY]`` against a real download.

* Form 26AS: Part I (tax deducted) and Part VI (tax collected): a deductor line (name, TAN, totals) followed by its transaction lines (section, transaction date,
  status of booking, date of booking, remarks, amount, tax deducted, tax deposited). The deductor totals must equal the sum of its transactions or the file is refused.
* AIS / TIS annexure: the rows of "TDS/TCS" (source name and TAN, section) and "SFT" (source name, SFT code) parts, read by column position from the table header.
  The capital-gains table (SFT-17) of the AIS is for the taxpayer's own securities and is not read here.
Any other file, a PAN other than the client's, or a year other than the engagement's is refused with a reason; a file is never used in part."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.m9.normalize import money

PARSER_VERSION = "1.0.0"
ZERO = Decimal("0")
PAN_RE = re.compile(r"[A-Z]{5}\d{4}[A-Z]")
TAN_RE = re.compile(r"[A-Z]{4}\d{5}[A-Z]")
NUM = r"-?[\d,]+(?:\.\d+)?"
DEDUCTOR = re.compile(rf"^\s*(\d+)\s+(.+?)\s{{2,}}({TAN_RE.pattern})\s+({NUM})\s+({NUM})\s+({NUM})\s*$")
TRANSACTION = re.compile(rf"^\s*(\d+)\s+(\S+)\s+(\d{{2}}-[A-Za-z]{{3}}-\d{{4}})\s+(\S)\s+(\d{{2}}-[A-Za-z]{{3}}-\d{{4}})\s+(\S+)\s+({NUM})\s+({NUM})\s+({NUM})\s*$")


class ParseFailure(Exception):
    """The file cannot be used; the message is shown to the auditor."""


@dataclass
class ParsedTds:
    kind: str
    pan: str | None
    financial_year: str | None
    entries: list[dict[str, Any]] = field(default_factory=list)
    row_counts: dict[str, Any] = field(default_factory=dict)
    format: str = "text"


def decode(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ParseFailure("The file is not text")


def _date(text: str) -> date:
    return datetime.strptime(text, "%d-%b-%Y").date()


def quarter_of(day: date) -> str:
    return f"Q{((day.month - 4) % 12) // 3 + 1}"  # financial year from April


def sniff_kind(text: str) -> str | None:
    if "Annual Tax Statement" in text and "Details of Tax Deducted at Source" in text:
        return "26as"
    if "Taxpayer Information Summary" in text or "Annual Information Statement" in text:
        return "ais"
    return None


def parse(kind: str, content: bytes) -> ParsedTds:
    if content[:4] == b"%PDF":
        raise ParseFailure("A PDF is not read; upload the text download (a PDF of the form is only the blank rule 114-I form or a picture)")
    text = decode(content)
    found = sniff_kind(text)
    if found != kind:
        raise ParseFailure(f"The file looks like {'a ' + found.upper() if found else 'an unrecognised layout'}, expected {kind.upper()}")
    return parse_26as(text) if kind == "26as" else parse_ais(text)


# ----------------------------------------------------------------------------------- Form 26AS
def parse_26as(text: str) -> ParsedTds:
    pan = (m.group(1) if (m := re.search(rf"Permanent Account Number \(PAN\)\s+({PAN_RE.pattern})", text)) else None)
    fy = (m.group(1) if (m := re.search(r"Financial Year\s+(\d{4}-\d{2})", text)) else None)
    if not pan or not fy:
        raise ParseFailure("The PAN or the financial year is missing from the Form 26AS header")
    entries: list[dict[str, Any]] = []
    part = None
    deductor: dict[str, Any] | None = None
    totals: dict[str, dict[str, Decimal]] = {}
    ignored: list[str] = []
    for line in text.splitlines():
        if (pm := re.match(r"\s*PART-([IVX]+)", line)):
            part = pm.group(1)
            deductor = None
            if part not in ("I", "VI"):
                ignored.append(f"PART-{part}")
            continue
        if part not in ("I", "VI"):
            continue
        d = DEDUCTOR.match(line)
        if d:
            deductor = {"name": d.group(2).strip(), "tan": d.group(3), "sum_paid": money(d.group(4)), "sum_tax": money(d.group(5)), "sum_dep": money(d.group(6))}
            totals[deductor["tan"]] = {"paid": ZERO, "tax": ZERO, "dep": ZERO, "expected_paid": deductor["sum_paid"], "expected_tax": deductor["sum_tax"], "expected_dep": deductor["sum_dep"]}
            continue
        t = TRANSACTION.match(line)
        if t and deductor:
            day, booking = _date(t.group(3)), _date(t.group(5))
            amount, tax, dep = money(t.group(7)), money(t.group(8)), money(t.group(9))
            tt = totals[deductor["tan"]]
            tt["paid"] += amount
            tt["tax"] += tax
            tt["dep"] += dep
            entries.append({"deductor_tan": deductor["tan"], "deductor_name": deductor["name"], "section": t.group(2), "transaction_date": day, "amount_paid_credited": amount, "tds_deposited": dep,
                            "status": t.group(4), "quarter": quarter_of(day), "raw": {"part": part, "tax_deducted": str(tax), "date_of_booking": booking.isoformat(), "remarks": None if t.group(6) == "-" else t.group(6),
                                                                                  "kind": "tcs" if part == "VI" else "tds"}})
    if not entries and "No Transactions Present" not in text:
        raise ParseFailure("No deductor or transaction lines were recognised in the Form 26AS text")
    for tan, tt in totals.items():
        if (tt["paid"], tt["tax"], tt["dep"]) != (tt["expected_paid"], tt["expected_tax"], tt["expected_dep"]):
            raise ParseFailure(f"The transactions of {tan} do not add up to the deductor total (amount {tt['paid']} against {tt['expected_paid']}, tax {tt['tax']} against {tt['expected_tax']}, "
                               f"deposited {tt['dep']} against {tt['expected_dep']})")
    return ParsedTds("26as", pan, fy, entries, {"entries": len(entries), "deductors": len(totals), "ignored_parts": ignored})


# ----------------------------------------------------------------------------------- AIS / TIS annexure
SEGMENT = re.compile(r"\S+(?: \S+)*")  # runs of text separated by a single space; columns are separated by two or more
BLOCK_START = re.compile(r"^\s*\d+\s+(SFT|TDS/|TDS|TCS)\b")


def _amount(text: str) -> Decimal | None:
    t = text.strip()
    return None if not t or t == "-" else money(t)


def _blocks(text: str) -> list[list[str]]:
    """Detail rows of the annexure: a row starts with its serial number and part (SFT, TDS/ TCS) and runs over the lines that follow; a line that starts with a
    serial number but no part is the next information category and ends the row."""
    blocks: list[list[str]] = []
    open_block = False
    in_table = False
    for line in text.splitlines():
        if "INFORMATION SOURCE" in line and "SR. NO." in line:
            in_table, open_block = True, False
            continue
        if not in_table:
            continue
        if BLOCK_START.match(line):
            blocks.append([line])
            open_block = True
        elif re.match(r"^\s*\d+\s", line) or re.match(r"^\s*(SR\. NO\.|Download ID|Generation Date|Page |PAN\s|-{5,})", line) or not line.strip():
            open_block = False
        elif open_block:
            blocks[-1].append(line)
    return blocks


def parse_ais(text: str) -> ParsedTds:
    pan_m = re.search(rf"^\s*({PAN_RE.pattern})\s{{3,}}", text, re.M)
    pan = pan_m.group(1) if pan_m else (m.group(1) if (m := re.search(rf"\b({PAN_RE.pattern})\b", text)) else None)
    fy = (m.group(1) if (m := re.search(r"Financial Year\s+(\d{4}-\d{2})", text)) else None) or (m.group(1) if (m := re.search(r"\b(20\d{2}-\d{2})\b", text)) else None)
    if not pan or not fy:
        raise ParseFailure("The PAN or the financial year is missing from the AIS / TIS header")
    entries: list[dict[str, Any]] = []
    unread = 0
    for block in _blocks(text):
        segs = [(m.start(), m.group()) for m in SEGMENT.finditer(block[0])]
        if len(segs) < 7:
            unread += 1
            continue
        # columns of THIS row: serial, part, description, source, amount description, then the three amounts (reported, processed, accepted)
        desc_at, src_at, amt_at = segs[2][0], segs[3][0], segs[4][0]
        part = segs[1][1]
        reported = _amount(segs[-3][1])
        if reported is None and segs[-3][1] != "-":
            unread += 1
            continue
        desc = " ".join(b[desc_at:src_at].strip() for b in block)
        source = " ".join(b[src_at:amt_at].strip() for b in block)
        tan = (m.group(1) if (m := re.search(rf"\(({TAN_RE.pattern})\)", source)) else None)
        name = re.sub(r"\s*\([^)]*\)\s*", " ", source).strip()
        is_tds = part.startswith(("TDS", "TCS"))
        section = (m.group(1) if (m := re.search(r"Section\s+(\w+)", desc)) else None) if is_tds else (m.group(1) if (m := re.search(r"\((SFT-\d+)\)", desc)) else None)
        entries.append({"deductor_tan": tan if is_tds else None, "deductor_name": name or None, "section": section, "transaction_date": None, "amount_paid_credited": reported or ZERO,
                        "tds_deposited": ZERO, "status": None, "quarter": None,
                        "raw": {"part": part, "description": re.sub(r"\s+", " ", desc).strip(), "source": re.sub(r"\s+", " ", source).strip(), "kind": "tds" if is_tds else "other"}})
    if not entries:
        raise ParseFailure("No TDS/TCS or SFT rows were recognised; the capital-gains table of the AIS is not read in this version")
    return ParsedTds("ais", pan, fy, entries, {"entries": len(entries), "tds_rows": sum(1 for e in entries if e["raw"]["kind"] == "tds"), "other_rows": sum(1 for e in entries if e["raw"]["kind"] == "other"),
                                              "unread_rows": unread})
