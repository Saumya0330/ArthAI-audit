"""Value normalizers: names, dates, money/sign, booleans, quantities.

Everything here is a pure function (no DB, no I/O) so it can be tested exhaustively.
Money is ALWAYS ``decimal.Decimal`` — never ``float``.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.ingestion.adapters.base import as_list  # re-exported: single-element normalizer

__all__ = [
    "as_list", "normalize_name_key", "parse_tally_date", "convert_tally_amount",
    "parse_tally_boolean", "is_valid_amount", "parse_quantity",
    "safe_int", "clean_text", "extract_extra_attrs", "sha256_dict", "ZERO",
]

ZERO = Decimal("0")
_TRUE_VALUES = ("yes", "true", "1")
_LEADING_NUMBER = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)")


def normalize_name_key(name: str) -> str:
    """
    Create a comparison key from a Tally name.
    Unicode NFC → strip whitespace → lowercase.
    The original name is NEVER modified.
    """
    return unicodedata.normalize("NFC", name.strip()).lower()


def parse_tally_date(value: str | None) -> date | None:
    """
    Parse Tally YYYYMMDD date format.
    Returns None for unparseable values (caller must create an issue).
    """
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) != 8 or not value.isdigit():
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
    except ValueError:
        return None


def _to_decimal(amount_str: Any) -> Decimal | None:
    try:
        raw = Decimal(str(amount_str).strip())
    except (InvalidOperation, ValueError):
        return None
    return raw if raw.is_finite() else None  # reject NaN / Infinity


def is_valid_amount(amount_str: Any) -> bool:
    """True if the (non-blank) string is a finite number. Blank counts as valid (= zero)."""
    if amount_str is None or str(amount_str).strip() == "":
        return True
    return _to_decimal(amount_str) is not None


def convert_tally_amount(
    amount_str: str | None,
    is_deemed_positive: str | bool | None = None,
) -> tuple[Decimal, Decimal]:
    """
    Convert Tally amount + deemed-positive flag to explicit (debit, credit).

    Tally convention: a DEBIT is exported as a NEGATIVE amount, a CREDIT as a POSITIVE amount.
    ISDEEMEDPOSITIVE=Yes marks the natural-debit side (those entries carry the negative debit
    amount); =No marks the credit side (positive amount). The sign alone therefore decides
    the side: ``debit = -amount`` for both flag values, which is exactly what the 14-case
    matrix in plan §11.2 requires (e.g. ``("500.00","Yes")`` is a *credit* — a reversal — and
    ``("-500.00","No")`` is a *debit*).

    NOTE: the pseudo-code in plan §6.3 maps ``("1000.00","No")`` to a debit, contradicting
    its own §11.2 matrix; this implementation follows the matrix. The flag is accepted for
    interface fidelity (and future per-flag handling) but does not alter the result.

    Returns: (debit: Decimal, credit: Decimal) — at most one is non-zero.

    >>> convert_tally_amount("-1180.00", "Yes")
    (Decimal('1180.00'), Decimal('0'))
    >>> convert_tally_amount("1000.00", "No")
    (Decimal('0'), Decimal('1000.00'))
    """
    if not amount_str:
        return ZERO, ZERO

    raw = _to_decimal(amount_str)
    if raw is None:
        return ZERO, ZERO

    net_debit = -raw  # negative export amount == debit

    if net_debit > 0:
        return net_debit, ZERO
    if net_debit < 0:
        return ZERO, -net_debit
    return ZERO, ZERO


def parse_tally_boolean(value: str | bool | None) -> bool:
    """Parse Tally Yes/No boolean fields."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in _TRUE_VALUES


def parse_quantity(value: Any) -> Decimal | None:
    """
    Pull the leading number out of a Tally quantity/rate string.
    "10 Nos" → 10, "-5.500 Kgs" → -5.500, "100.00/Nos" → 100.00, "" → None.
    """
    if value is None:
        return None
    m = _LEADING_NUMBER.match(str(value))
    if not m:
        return None
    try:
        return Decimal(m.group(1))
    except InvalidOperation:  # pragma: no cover - regex guarantees a number
        return None


def safe_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value).strip())
    except (ValueError, TypeError):
        return None


def clean_text(value: Any) -> str | None:
    """Strip a text field; blank → None. Non-string values are not coerced silently
    (dict/list → None) because they indicate an unexpected payload shape."""
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def extract_extra_attrs(payload: dict, known_fields: set[str] | frozenset[str]) -> dict | None:
    """Everything in the payload we do not model explicitly → ``attrs`` JSONB."""
    extra = {k: v for k, v in payload.items() if k not in known_fields}
    return extra or None


def sha256_dict(payload: dict) -> str:
    """Deterministic SHA256 of a JSON-serialisable dict (sorted keys, UTF-8)."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()
