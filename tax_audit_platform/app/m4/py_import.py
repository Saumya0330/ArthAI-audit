"""Prior-year trial balance import (M4 section 7.3): CSV or XLSX -> rows.

Template columns: ``ledger_name`` (required), ``group_name`` (optional), ``closing_debit``,
``closing_credit`` (decimal strings; one non-zero, or both zero). Money is NEVER read as a float:
CSV cells are parsed from text; Excel numeric cells are converted through ``str()`` (shortest repr)
into ``Decimal``. Anything malformed raises ``PYImportError`` naming the row.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

TEMPLATE_CSV = "ledger_name,group_name,closing_debit,closing_credit\r\n"
_DECIMAL = re.compile(r"^\d+(\.\d+)?$")
_REQUIRED = "ledger_name"
ZERO = Decimal("0")


class PYImportError(Exception):
    """The prior-year TB file cannot be used; the message names the row and problem (no client data)."""


@dataclass(frozen=True)
class PyRow:
    ledger_name: str
    group_name: str | None
    closing_debit: Decimal
    closing_credit: Decimal

    @property
    def net(self) -> Decimal:
        return self.closing_debit - self.closing_credit


def _amount(cell, row_no: int, column: str) -> Decimal:
    if cell is None or (isinstance(cell, str) and not cell.strip()):
        return ZERO
    if isinstance(cell, bool):
        raise PYImportError(f"row {row_no}: {column} is not a number")
    if isinstance(cell, (int, float, Decimal)):  # Excel numeric cell
        try:
            value = Decimal(str(cell))
        except InvalidOperation:
            raise PYImportError(f"row {row_no}: {column} is not a number") from None
        if not value.is_finite():
            raise PYImportError(f"row {row_no}: {column} is not a finite number")
    else:
        text = str(cell).strip()
        if not _DECIMAL.match(text):
            raise PYImportError(f"row {row_no}: {column} must be a plain non-negative decimal (no commas or signs)")
        value = Decimal(text)
    if value < 0:
        raise PYImportError(f"row {row_no}: {column} must not be negative; use the other column for the other side")
    return value


def _rows_from_records(records: list[dict]) -> list[PyRow]:
    if not records:
        raise PYImportError("the file has no data rows")
    out: list[PyRow] = []
    seen: set[str] = set()
    for i, rec in enumerate(records, start=2):  # row 1 is the header
        name = (rec.get("ledger_name") or "")
        name = str(name).strip()
        if not name:
            if all(v in (None, "") for v in rec.values()):
                continue  # blank line
            raise PYImportError(f"row {i}: ledger_name is required")
        key = name.casefold()
        if key in seen:
            raise PYImportError(f"row {i}: ledger '{name}' appears twice")
        seen.add(key)
        group = rec.get("group_name")
        dr = _amount(rec.get("closing_debit"), i, "closing_debit")
        cr = _amount(rec.get("closing_credit"), i, "closing_credit")
        if dr != 0 and cr != 0:
            raise PYImportError(f"row {i}: only one of closing_debit / closing_credit may be non-zero")
        out.append(PyRow(name, str(group).strip() or None if group is not None else None, dr, cr))
    if not out:
        raise PYImportError("the file has no data rows")
    return out


def _normalise_header(header: list) -> list[str]:
    cols = [str(h or "").strip().lower() for h in header]
    if _REQUIRED not in cols:
        raise PYImportError("the header row must contain 'ledger_name'")
    return cols


def parse_csv(data: bytes) -> list[PyRow]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PYImportError("the CSV is not UTF-8 text") from None
    reader = csv.reader(io.StringIO(text))
    try:
        cols = _normalise_header(next(reader))
    except StopIteration:
        raise PYImportError("the file is empty") from None
    return _rows_from_records([dict(zip(cols, row)) for row in reader])


def parse_xlsx(data: bytes) -> list[PyRow]:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - corrupt/unsupported workbook
        raise PYImportError("the workbook could not be read") from exc
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    if not rows:
        raise PYImportError("the file is empty")
    cols = _normalise_header(list(rows[0]))
    return _rows_from_records([dict(zip(cols, r)) for r in rows[1:]])


def parse_py_tb(data: bytes, filename: str | None = None) -> list[PyRow]:
    """CSV or XLSX (chosen by content: XLSX files are zip archives starting with ``PK``)."""
    if data[:2] == b"PK" or (filename or "").lower().endswith((".xlsx", ".xlsm")):
        return parse_xlsx(data)
    return parse_csv(data)
