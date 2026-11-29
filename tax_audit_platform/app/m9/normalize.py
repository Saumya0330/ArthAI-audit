"""Pure helpers of M9: document-number normalisation (M9 section 6), dates, periods, state codes and GSTIN pieces."""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

ZERO = Decimal("0")
_FY_TOKENS = (
    re.compile(r"(?<!\d)20(\d{2})\s*[-/]\s*(?:20)?(\d{2})(?!\d)"),  # 2025-26, 2025/2026
    re.compile(r"(?<!\d)(\d{2})\s*[-/]\s*(\d{2})(?!\d)"),  # 25-26 (only when the second year follows the first)
    re.compile(r"FY\s*\d{2,4}"),  # FY25, FY2025
)
_SEPARATORS = re.compile(r"[\s/\\\-.]+")
_TRAILING_NUMBER = re.compile(r"(\d+)$")
_MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}


def _drop_fy_tokens(upper: str) -> str:
    out = upper
    for rx in _FY_TOKENS:
        def repl(m: re.Match) -> str:
            groups = m.groups()
            if len(groups) == 2 and int(groups[1]) != (int(groups[0]) + 1) % 100:
                return m.group(0)  # not two consecutive years: keep it (for example 12-34)
            return " "
        candidate = rx.sub(repl, out)
        if _SEPARATORS.sub("", candidate):  # remove the token only when something is left
            out = candidate
    return out


def normalise_doc_no(raw: str | None) -> str | None:
    """Upper-case; drop FY tokens, spaces, ``/ \\ - .``; strip leading zeros of the numeric tail. ``INV/001/25-26`` -> ``INV1``."""
    if raw is None or not str(raw).strip():
        return None
    out = _SEPARATORS.sub("", _drop_fy_tokens(str(raw).strip().upper()))
    m = _TRAILING_NUMBER.search(out)
    if m:
        tail = m.group(1).lstrip("0") or "0"
        out = out[: m.start()] + tail
    return out or None


def money(value) -> Decimal:
    """A spreadsheet or JSON amount as a 2-decimal Decimal; blanks and dashes are zero."""
    if value is None or (isinstance(value, str) and value.strip() in ("", "-", "--")):
        return ZERO
    try:
        return Decimal(str(value).replace(",", "").strip()).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise ValueError(f"'{value}' is not an amount") from exc


def parse_date(value) -> date | None:
    """``dd-mm-yyyy``, ``dd/mm/yyyy``, ``dd-Mon-yy``, ``dd-Mon-yyyy``, ISO dates and spreadsheet date cells."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"'{value}' is not a date")


def parse_period(value) -> str | None:
    """A return period as ``YYYY-MM`` from ``082026``, ``August 2026 (082026)``, ``Aug-26``, ``2026-08`` or a date."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, (date, datetime)):
        return f"{value.year:04d}-{value.month:02d}"
    text = str(value).strip()
    if m := re.search(r"\((\d{2})(\d{4})\)", text) or re.fullmatch(r"(\d{2})(\d{4})", text):
        return f"{m.group(2)}-{m.group(1)}"
    if m := re.fullmatch(r"(\d{4})-(\d{2})", text):
        return text if 1 <= int(m.group(2)) <= 12 else None
    if m := re.fullmatch(r"([A-Za-z]{3})[a-z]*[- ](\d{2}|\d{4})", text):
        month, year = _MONTHS.get(m.group(1).upper()), int(m.group(2))
        if month:
            return f"{(2000 + year) if year < 100 else year:04d}-{month:02d}"
    return None


def state_code(gstin: str | None) -> str | None:
    return gstin[:2] if gstin and len(gstin) >= 2 and gstin[:2].isdigit() else None


def pos_code(place_of_supply: str | None) -> str | None:
    """``27-Maharashtra`` -> ``27``."""
    m = re.match(r"\s*(\d{2})", place_of_supply or "")
    return m.group(1) if m else None


def fy_months(fy_start: date, extra_after: int = 0) -> list[str]:
    """``YYYY-MM`` of the twelve months of the year (and ``extra_after`` months after it)."""
    out = []
    y, m = fy_start.year, fy_start.month
    for _ in range(12 + extra_after):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out
