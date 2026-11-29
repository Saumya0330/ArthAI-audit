"""CSV export / import of a mapping version (M5 section 8).

Export: ``ledger_name, group_path, closing, head_code, subhead_code, tags (;-separated), party columns,
classification_basis, current_portion_amount, reviewed, note`` - UTF-8 with BOM so Excel opens it.
Import: the same columns; EVERY row is validated first and the file is applied all-or-nothing.
An empty cell means "leave as is" (a head or party field cannot be cleared by CSV); an empty ``tags``
cell clears the tags. ``group_path`` and ``closing`` are display only and ignored.
"""
from __future__ import annotations

import csv
import io
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.normalizers import normalize_name_key
from app.m4.explorer import side
from app.mapping import facts
from app.mapping.edit import EntryChanges, apply_changes
from app.models.mapping import MappingEntry
from app.services import mapping_service as svc
from app.services import mapping_views
from app.services.audit_service import record_audit
from app.services.errors import InvalidRequestError, ValidationFailedError

PARTY_COLUMNS = ("party_type", "pan", "gstin", "gst_registration_type", "deductee_type", "msme_status", "udyam_number", "msme_activity",
                 "msme_agreed_days", "related_party", "related_relationship", "is_transporter", "lower_deduction_certificate", "payee_category")
COLUMNS = ("ledger_name", "group_path", "closing", "head_code", "subhead_code", "tags", *PARTY_COLUMNS, "classification_basis",
           "current_portion_amount", "reviewed", "override_note", "note")
MAX_ROWS = 50_000
_TRUE, _FALSE = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}


def _yn(value: bool | None) -> str:
    return "" if value is None else ("yes" if value else "no")


async def export_csv(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID) -> bytes:
    version = await svc.get_version(db, firm_id, version_id)
    scope_by_key = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id, only_in_scope=False)}
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    for e in await mapping_views._entries(db, version.id):
        s = scope_by_key.get(e.ledger_key)
        net = s.closing_net if s else Decimal(0)
        p = e.party or {}
        rel = p.get("related_party") or {}
        w.writerow([
            e.ledger_name, s.facts.group_path if s else "", f"{abs(net):.2f} {side(net)}".strip(), e.head_code or "", e.subhead_code or "",
            ";".join(e.tags or []), p.get("party_type") or "", p.get("pan") or "", p.get("gstin") or "", p.get("gst_registration_type") or "",
            p.get("deductee_type") or "", p.get("msme_status") or "", p.get("udyam_number") or "", p.get("msme_activity") or "",
            "" if p.get("msme_agreed_days") is None else p["msme_agreed_days"], _yn(rel.get("is_related")) if p else "", rel.get("relationship") or "",
            _yn(p.get("is_transporter")) if p else "", p.get("lower_deduction_certificate") or "", p.get("payee_category") or "", e.classification_basis or "",
            "" if e.current_portion_amount is None else f"{e.current_portion_amount:.2f}", _yn(e.reviewed), e.override_note or "", e.note or ""])
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


# ----------------------------------------------------------------------------------- import
def _row_problem(row_no: int, column: str, code: str, message: str) -> dict[str, str]:
    return {"code": code, "field": f"row {row_no}: {column}", "message": message}


def _bool(cell: str) -> bool | None:
    c = cell.strip().casefold()
    return True if c in _TRUE else False if c in _FALSE else None


def _amount(cell: str) -> str | None:
    try:
        d = Decimal(cell.replace(",", "").strip())
    except InvalidOperation:
        return None
    return format(d.quantize(Decimal("0.01")), "f") if d == d.quantize(Decimal("0.01")) else None


def _changes_from_row(row: dict[str, str], row_no: int, problems: list[dict[str, str]]) -> EntryChanges:
    c = {k: (v or "").strip() for k, v in row.items() if k}
    data: dict[str, Any] = {}
    for col in ("head_code", "subhead_code", "classification_basis", "override_note", "note"):
        if col in row and c.get(col):
            data[col] = c[col]
    if "tags" in row:
        data["set_tags"] = [t.strip() for t in c.get("tags", "").split(";") if t.strip()]
    if c.get("current_portion_amount"):
        amount = _amount(c["current_portion_amount"])
        if amount is None:
            problems.append(_row_problem(row_no, "current_portion_amount", "FIELD_INVALID", "must be an amount with at most two decimals"))
        else:
            data["current_portion_amount"] = amount
    if c.get("reviewed"):
        flag = _bool(c["reviewed"])
        if flag is None:
            problems.append(_row_problem(row_no, "reviewed", "FIELD_INVALID", "use yes or no"))
        else:
            data["reviewed"] = flag
    party: dict[str, Any] = {}
    for col in PARTY_COLUMNS:
        if not c.get(col):
            continue
        value: Any = c[col]
        if col in ("related_party", "is_transporter"):
            value = _bool(value)
            if value is None:
                problems.append(_row_problem(row_no, col, "FIELD_INVALID", "use yes or no"))
                continue
        elif col == "msme_agreed_days":
            try:
                value = int(Decimal(value))  # Excel may write 45.0
            except (InvalidOperation, ValueError):
                problems.append(_row_problem(row_no, col, "FIELD_INVALID", "must be a whole number of days"))
                continue
        if col == "related_party":
            party.setdefault("related_party", {})["is_related"] = value
        elif col == "related_relationship":
            party.setdefault("related_party", {})["relationship"] = value
        else:
            party[col] = value
    if party:
        data["party"] = party
    return EntryChanges(**data)


async def import_csv(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, data: bytes, actor_id: uuid.UUID | None = None) -> dict[str, Any]:
    version, _eng = await svc.writable(db, firm_id, version_id)
    try:
        text_ = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidRequestError("The CSV must be UTF-8 text") from None
    reader = csv.DictReader(io.StringIO(text_))
    header = [h.strip() for h in (reader.fieldnames or [])]
    if "ledger_name" not in header:
        raise ValidationFailedError("CSV header problem", [{"code": "FIELD_REQUIRED", "field": "header", "message": "The header row must contain ledger_name."}])
    unknown = [h for h in header if h not in COLUMNS]
    if unknown:
        raise ValidationFailedError("CSV header problem", [{"code": "FIELD_INVALID", "field": "header", "message": f"Unknown column(s): {', '.join(unknown)}."}])
    rows = list(reader)
    if len(rows) > MAX_ROWS:
        raise InvalidRequestError(f"At most {MAX_ROWS} rows can be imported at once")

    reference = await facts.reference_of(db, version)
    entries = {e.ledger_key: e for e in await mapping_views._entries(db, version.id)}
    closing = await svc.closing_magnitudes(db, version)
    problems: list[dict[str, str]] = []
    plan: list[tuple[MappingEntry, svc.EntryState, list]] = []
    seen: set[str] = set()
    for i, raw in enumerate(rows, start=2):  # row 1 is the header
        row = {(k or "").strip(): v for k, v in raw.items()}
        name = (row.get("ledger_name") or "").strip()
        if not name:
            problems.append(_row_problem(i, "ledger_name", "FIELD_REQUIRED", "ledger_name is required"))
            continue
        key = normalize_name_key(name)
        entry = entries.get(key)
        if entry is None:
            problems.append(_row_problem(i, "ledger_name", "MAP_UNKNOWN_LEDGER", f"'{name}' is not in this mapping version"))
            continue
        if key in seen:
            problems.append(_row_problem(i, "ledger_name", "FIELD_INVALID", f"'{name}' appears more than once"))
            continue
        seen.add(key)
        before = len(problems)
        changes = _changes_from_row(row, i, problems)
        if len(problems) > before:
            continue
        state = svc.state_of(entry)
        result = apply_changes(state, changes, reference, "csv", closing.get(key))
        if result.problems:
            problems += [{"code": p["code"], "field": f"row {i}: {p['field']}", "message": p["message"]} for p in result.problems]
            continue
        plan.append((entry, state, result.changes))
    if problems:
        raise ValidationFailedError(f"{len(problems)} problem(s) in the CSV; nothing was imported", problems)

    updated = 0
    for entry, state, changes in plan:
        if changes:
            svc.write_state(entry, state)
            entry.reviewed_by = actor_id if state.reviewed else None
            svc._log(db, version, entry.ledger_key, changes, "csv", actor_id)
            updated += 1
    await svc.refresh_stats(db, version)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.csv_imported", object_type="mapping_version", object_id=version.id,
                 detail={"rows": len(rows), "updated": updated})
    await db.commit()
    return {"rows": len(rows), "updated": updated, "unchanged": len(plan) - updated}
