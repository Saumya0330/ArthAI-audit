"""Pure validators for onboarding (M2 §6). No DB, no I/O.

Every validator returns a ``ValidationResult`` and reports ALL problems at once, using stable
error codes the frontend maps to messages.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.onboarding import reference_data as ref

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
# [VERIFY] normal-taxpayer GSTIN shape: state(2) + PAN(10) + entity(1-9,A-Z) + 'Z' + check
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_LOOSE_RE = re.compile(r"^[0-9A-Z]{15}$")
LLPIN_RE = re.compile(r"^[A-Z]{3}-[0-9]{4}$")  # [VERIFY]
GSTIN_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

PAN_COMPANY_MESSAGE = "Companies are not supported; this product covers non-corporate entities only."


@dataclass(frozen=True)
class Problem:
    code: str
    message: str
    field: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d = {"code": self.code, "message": self.message}
        if self.field:
            d["field"] = self.field
        return d


@dataclass
class ValidationResult:
    normalized: str = ""
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    derived: dict[str, Any] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return not self.errors


def normalize_id(value: str | None) -> str:
    """Strip all whitespace and upper-case (used for PAN / GSTIN / LLPIN)."""
    return "".join((value or "").split()).upper()


# ------------------------------------------------------------------------------- PAN
def validate_pan(
    pan: str | None,
    constitution: str | None = None,
    *,
    is_registered_12ab: bool | None = None,
    field_name: str = "pan",
) -> ValidationResult:
    """§6.1. The 5th and 10th characters are deliberately NOT checked."""
    res = ValidationResult(normalized=normalize_id(pan))
    p = res.normalized
    if not PAN_RE.match(p):
        res.errors.append(Problem("PAN_FORMAT", "PAN must be 5 letters, 4 digits, 1 letter (e.g. ABCPX1234F).", field_name))
        return res

    holder = p[3]
    res.derived["holder_type"] = holder
    if holder == ref.PAN_COMPANY_CHAR:
        res.errors.append(Problem("PAN_COMPANY_NOT_SUPPORTED", PAN_COMPANY_MESSAGE, field_name))
        res.derived["allowed_constitutions"] = []
        return res
    allowed = ref.PAN_HOLDER_TYPES.get(holder)
    if allowed is None:
        res.errors.append(Problem("PAN_FORMAT", f"'{holder}' is not a recognised PAN holder type.", field_name))
        res.derived["allowed_constitutions"] = []
        return res

    res.derived["allowed_constitutions"] = list(allowed)
    if constitution is not None and constitution not in allowed:
        res.errors.append(Problem(
            "CONSTITUTION_PAN_MISMATCH",
            f"PAN holder type '{holder}' allows: {', '.join(allowed)}; got '{constitution}'.",
            "constitution",
        ))
    if constitution == "trust" and is_registered_12ab:
        res.warnings.append(Problem(
            "TRUST_12AB_OUT_OF_SCOPE",
            "Trusts registered u/s 12AB are audited in Form 10B, which is not supported.",
            "is_registered_12ab",
        ))
    return res


def validate_pan_format(pan: str | None, field_name: str = "pan") -> ValidationResult:
    """Format-only check for member PANs: any holder type (even a company) is allowed (§5.5)."""
    res = ValidationResult(normalized=normalize_id(pan))
    if not PAN_RE.match(res.normalized):
        res.errors.append(Problem("PAN_FORMAT", "PAN must be 5 letters, 4 digits, 1 letter.", field_name))
    else:
        res.derived["holder_type"] = res.normalized[3]
    return res


# ------------------------------------------------------------------------------- GSTIN
def gstin_check_char(first14: str) -> str:
    """Mod-36 check character over the first 14 characters (§6.2 step 4). [VERIFY] with real GSTINs."""
    total = 0
    for i, ch in enumerate(first14):
        value = GSTIN_ALPHABET.index(ch)
        product = value * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return GSTIN_ALPHABET[(36 - (total % 36)) % 36]


def validate_gstin(gstin: str | None, pan: str | None = None, field_name: str = "gstin") -> ValidationResult:
    res = ValidationResult(normalized=normalize_id(gstin))
    g = res.normalized

    if not GSTIN_RE.match(g):
        if GSTIN_LOOSE_RE.match(g):
            res.errors.append(Problem(
                "GSTIN_NON_STANDARD",
                "This GSTIN/UIN format (e.g. UIN, non-resident, TDS/TCS deductor) is not supported.",
                field_name,
            ))
        else:
            res.errors.append(Problem("GSTIN_FORMAT", "GSTIN must be 15 characters, e.g. 27ABCPX1234F1Z5.", field_name))
        return res

    state = g[:2]
    res.derived.update(state_code=state, pan_segment=g[2:12])
    if state not in ref.GST_STATES:
        res.errors.append(Problem("GSTIN_STATE_CODE", f"'{state}' is not a valid GST state code.", field_name))
    else:
        name, legacy = ref.GST_STATES[state]
        res.derived["state_name"] = name
        if legacy:
            res.warnings.append(Problem("GSTIN_LEGACY_STATE", f"State code {state} ({name}) is valid only for old registrations.", field_name))

    if gstin_check_char(g[:14]) != g[14]:
        res.errors.append(Problem("GSTIN_CHECKSUM", "GSTIN check character does not match; please re-check the number.", field_name))

    if pan:
        if normalize_id(pan) != g[2:12]:
            res.errors.append(Problem("GSTIN_PAN_MISMATCH", "The PAN inside the GSTIN does not match the client's PAN.", field_name))
    return res


# ------------------------------------------------------------------------------- LLPIN
def validate_llpin(llpin: str | None, field_name: str = "llpin") -> ValidationResult:
    res = ValidationResult(normalized=normalize_id(llpin))
    if not LLPIN_RE.match(res.normalized):
        res.errors.append(Problem("LLPIN_FORMAT", "LLPIN must look like AAA-1234.", field_name))
    return res


# ------------------------------------------------------------------------------- FY / AY
@dataclass
class FyResult:
    errors: list[Problem] = field(default_factory=list)
    fy_start: date | None = None
    fy_end: date | None = None
    fy_label: str | None = None
    assessment_year: str | None = None
    rule_pack: str | None = None

    @property
    def valid(self) -> bool:
        return not self.errors


_FY_LABEL_RE = re.compile(r"^(\d{4})-(\d{2})$")


def ay_for_fy_start_year(year: int) -> str:
    """FY starting in ``year`` -> AY ``year+1``-``(year+2)%100`` (IT Act Sec 2(9))."""
    return f"{year + 1}-{(year + 2) % 100:02d}"


def rule_pack_for(fy_start: date) -> str:
    return ref.RULE_PACK_IT1961 if fy_start < ref.IT2025_FIRST_FY_START else ref.RULE_PACK_IT2025


def derive_fy(
    *,
    fy_label: str | None = None,
    fy_start: date | None = None,
    fy_end: date | None = None,
    assessment_year: str | None = None,
    commencement_date: date | None = None,
) -> FyResult:
    """§6.4 steps 1-5. (Duplicate-engagement detection is a DB concern, done by the service.)"""
    res = FyResult()
    bad = lambda msg, fld="fy_label": res.errors.append(Problem("FY_INVALID", msg, fld))  # noqa: E731

    start_year: int | None = None
    if fy_label:
        m = _FY_LABEL_RE.match(fy_label.strip())
        if not m:
            bad("fy_label must look like '2025-26'.")
            return res
        start_year = int(m.group(1))
        if int(m.group(2)) != (start_year + 1) % 100:
            bad(f"'{fy_label}' is not a valid financial year (expected {start_year}-{(start_year + 1) % 100:02d}).")
            return res
        fy_start = fy_start or date(start_year, 4, 1)
        fy_end = fy_end or date(start_year + 1, 3, 31)
    if fy_start is None or fy_end is None:
        bad("Provide fy_label or both fy_start and fy_end.")
        return res

    if (fy_end.month, fy_end.day) != (3, 31):
        bad("fy_end must be 31 March.", "fy_end")
        return res
    if start_year is None:
        start_year = fy_end.year - 1
    year_start = date(start_year, 4, 1)
    if fy_end != date(start_year + 1, 3, 31):
        bad("fy_end does not belong to the stated financial year.", "fy_end")
        return res
    if not (year_start <= fy_start <= fy_end):
        bad("fy_start must fall between 1 April and 31 March of the financial year.", "fy_start")
        return res
    # A later start = business set up during the year; must not precede commencement (Sec 3).
    if fy_start > year_start and commencement_date is not None and fy_start < commencement_date:
        bad("fy_start is before the client's commencement date.", "fy_start")
        return res

    ay = ay_for_fy_start_year(start_year)
    if assessment_year and assessment_year.strip() != ay:
        res.errors.append(Problem("AY_MISMATCH", f"Assessment year for FY {start_year}-{(start_year + 1) % 100:02d} is {ay}.", "assessment_year"))
        return res

    res.fy_start, res.fy_end = fy_start, fy_end
    res.fy_label = f"{start_year}-{(start_year + 1) % 100:02d}"
    res.assessment_year = ay
    res.rule_pack = rule_pack_for(fy_start)
    return res


# ------------------------------------------------------------------------------- masking
def mask_id(value: str | None) -> str | None:
    """``ABCPX1234F`` -> ``ABCPX****F`` (master C10: never log / audit-store raw PAN/GSTIN)."""
    if not value:
        return value
    if len(value) <= 6:
        return "*" * len(value)
    return value[:5] + "*" * (len(value) - 6) + value[-1]
