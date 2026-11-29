"""Typed values for rule-pack parameters and engagement inputs (M3 §5.3, §9.6).

``canonical(type, raw)`` validates and returns the JSON-storable form (decimals as STRINGS);
``typed(type, stored)`` returns the Python value rules receive (``Decimal``, ``int``, ``date`` ...).
Floats are rejected everywhere (a bare ``0.05`` in YAML/JSON is a float).
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

DECIMAL_TYPES = ("money", "percent")
_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")


class ValueInvalid(ValueError):
    """Validation error carrying a human-readable message."""


def _decimal_string(raw: Any, kind: str) -> str:
    if isinstance(raw, float):
        raise ValueInvalid(f"{kind} must be a quoted decimal string, not a float ({raw!r})")
    if isinstance(raw, bool) or not isinstance(raw, (str, int, Decimal)):
        raise ValueInvalid(f"{kind} must be a decimal string")
    text = str(raw).strip()
    if not _DECIMAL_RE.match(text):
        raise ValueInvalid(f"{kind} '{text}' is not a decimal number")
    try:
        Decimal(text)
    except InvalidOperation:  # pragma: no cover - regex guarantees a number
        raise ValueInvalid(f"{kind} '{text}' is not a decimal number") from None
    return text


def _date_string(raw: Any) -> str:
    if isinstance(raw, date):
        return raw.isoformat()
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip()).isoformat()
        except ValueError:
            pass
    raise ValueInvalid(f"'{raw}' is not a YYYY-MM-DD date")


def _int(raw: Any, kind: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueInvalid(f"{kind} must be a whole number")
    return raw


def canonical(
    type_: str, raw: Any, *, options: list | None = None, columns: list[dict] | None = None
) -> Any:
    """Validate ``raw`` against ``type_`` and return its canonical storable form."""
    if type_ in DECIMAL_TYPES:
        return _decimal_string(raw, type_)
    if type_ in ("integer", "days"):
        return _int(raw, type_)
    if type_ == "date":
        return _date_string(raw)
    if type_ == "boolean":
        if not isinstance(raw, bool):
            raise ValueInvalid("boolean must be true or false")
        return raw
    if type_ == "text":
        if not isinstance(raw, str):
            raise ValueInvalid("text must be a string")
        return raw
    if type_ == "enum":
        if not isinstance(raw, str) or (options is not None and raw not in options):
            raise ValueInvalid(f"'{raw}' is not one of {options}")
        return raw
    if type_ == "list":
        if not isinstance(raw, list):
            raise ValueInvalid("list must be a list")
        for item in raw:
            if isinstance(item, float):
                raise ValueInvalid("list items must not be floats")
            if not isinstance(item, (str, int, bool)):
                raise ValueInvalid("list items must be strings, integers or booleans")
        return list(raw)
    if type_ == "table":
        return _canonical_table(raw, columns)
    raise ValueInvalid(f"unsupported type '{type_}'")


def _canonical_table(raw: Any, columns: list[dict] | None) -> dict[str, Any]:
    if not columns:
        raise ValueInvalid("table type needs table_columns")
    rows = raw.get("rows") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ValueInvalid("table value must be a list of row objects")
    names = [c["name"] for c in columns]
    out_rows = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != set(names):
            raise ValueInvalid(f"table row {i} must have exactly the columns {names}")
        out_rows.append({
            c["name"]: canonical(c["type"], row[c["name"]], options=c.get("options")) for c in columns
        })
    return {"columns": columns, "rows": out_rows}


def typed(type_: str, stored: Any) -> Any:
    """Stored (canonical) value -> Python value for rules."""
    if type_ in DECIMAL_TYPES:
        return Decimal(stored)
    if type_ == "date":
        return date.fromisoformat(stored)
    if type_ == "table":
        cols = {c["name"]: c["type"] for c in stored["columns"]}
        return [{k: typed(cols[k], v) for k, v in row.items()} for row in stored["rows"]]
    return stored
