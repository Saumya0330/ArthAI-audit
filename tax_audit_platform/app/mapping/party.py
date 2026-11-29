"""Party attributes of a mapping entry (M5 section 6.3): the validated model and the auto-fill. Pure.

The auto-fill only SUGGESTS facts the auditor must confirm. MSME status is never inferred: it stays
``unknown`` (the Tally field names for MSME/GST registration type are ``[VERIFY]``; they are read if
present but MSME status itself is never taken from them).
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.mapping import text
from app.onboarding.validators import validate_gstin, validate_pan_format

PartyType = Literal["customer", "supplier", "both", "employee", "partner", "bank", "government", "other"]
GstRegistrationType = Literal["regular", "composition", "unregistered", "sez", "overseas", "unknown"]
DeducteeType = Literal["individual", "huf", "firm", "company", "aop_boi", "trust", "government", "other", "unknown"]
MsmeStatus = Literal["micro", "small", "medium", "not_msme", "unknown"]
PayeeCategory = Literal["bank_post_office", "senior_citizen", "other", "unknown"]  # Sec 194A thresholds differ by recipient (M10)
MsmeActivity = Literal["manufacturing", "services", "trading", "unknown"]


class RelatedParty(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_related: bool = False
    relationship: str | None = None


class PartyAttributes(BaseModel):
    """Stored in ``mapping_entry.party``. Unknown keys are refused so a typo cannot be saved silently."""

    model_config = ConfigDict(extra="forbid")

    party_type: PartyType | None = None
    pan: str | None = None
    gstin: str | None = None
    gst_registration_type: GstRegistrationType = "unknown"
    deductee_type: DeducteeType = "unknown"
    msme_status: MsmeStatus = "unknown"
    udyam_number: str | None = None
    msme_activity: MsmeActivity = "unknown"
    msme_agreed_days: int | None = Field(default=None, ge=0)
    related_party: RelatedParty = Field(default_factory=RelatedParty)
    is_transporter: bool = False
    lower_deduction_certificate: str | None = None
    payee_category: PayeeCategory = "unknown"
    notes: list[str] = Field(default_factory=list)

    @field_validator("pan")
    @classmethod
    def _pan(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        res = validate_pan_format(v)
        if res.errors:
            raise ValueError(res.errors[0].message)
        return res.normalized

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if v in (None, ""):
            return None
        res = validate_gstin(v)
        if res.errors:
            raise ValueError(res.errors[0].message)
        return res.normalized


# PAN 4th character -> deductee type (M2 holder table; companies are out of scope but can be deductees)
PAN_DEDUCTEE = {"P": "individual", "H": "huf", "F": "firm", "E": "firm", "C": "company", "A": "aop_boi", "B": "aop_boi",
                "T": "trust", "G": "government", "L": "other", "J": "other"}
TRANSPORT_WORDS = ["transport", "transporter", "transporters", "roadways", "logistics", "carrier", "carriers", "cargo"]
_UDYAM_KEYS = ("UDYAMREGISTRATIONNUMBER", "UDYAMNUMBER", "MSMEREGNUMBER")  # [VERIFY] Tally field names
_REG_TYPE_KEYS = ("GSTREGISTRATIONTYPE", "REGISTRATIONTYPE")  # [VERIFY]


def _deductee_from_text(raw: str) -> str | None:
    t = raw.casefold()
    for needle, value in (("huf", "huf"), ("individual", "individual"), ("firm", "firm"), ("company", "company"), ("association", "aop_boi"),
                          ("aop", "aop_boi"), ("boi", "aop_boi"), ("trust", "trust"), ("government", "government")):
        if needle in t:
            return value
    return None


def _registration_type(attrs: dict[str, Any], gstin_valid: bool) -> str:
    for key in _REG_TYPE_KEYS:
        raw = str(attrs.get(key) or "").casefold()
        if raw:
            for needle, value in (("composition", "composition"), ("unregistered", "unregistered"), ("consumer", "unregistered"),
                                  ("sez", "sez"), ("overseas", "overseas"), ("regular", "regular")):
                if needle in raw:
                    return value
    return "regular" if gstin_valid else "unknown"


def autofill_party(
    *, name_key: str, side: str | None, pan: str | None, gstin: str | None, attrs: dict[str, Any] | None,
    member_pans: set[str], member_name_keys: set[str],
) -> tuple[PartyAttributes, bool]:
    """Returns ``(party, needs_review)``; ``needs_review`` is set when a related-party or transporter
    flag was SUGGESTED. ``side`` is ``customer`` / ``supplier`` / ``None`` (from the group subtree)."""
    attrs = attrs or {}
    notes: list[str] = []
    needs_review = False

    pan_ok = None
    if pan:
        res = validate_pan_format(pan)
        if res.errors:
            notes.append("Ledger PAN is not valid and was left empty.")
        else:
            pan_ok = res.normalized
    gstin_ok = None
    if gstin:
        res = validate_gstin(gstin)
        if res.errors:
            notes.append(f"Ledger GSTIN was left empty: {res.errors[0].message}")
        else:
            gstin_ok = res.normalized

    deductee = "unknown"
    raw_deductee = attrs.get("deductee_type")
    if isinstance(raw_deductee, str) and _deductee_from_text(raw_deductee):
        deductee = _deductee_from_text(raw_deductee)  # type: ignore[assignment]
    elif pan_ok:
        deductee = PAN_DEDUCTEE.get(pan_ok[3], "unknown")

    udyam = next((str(attrs[k]) for k in _UDYAM_KEYS if attrs.get(k)), None)

    related = RelatedParty()
    if (pan_ok and pan_ok in member_pans) or text.normalized(name_key) in member_name_keys:
        related = RelatedParty(is_related=True, relationship="Matches a partner / member of the entity (suggested; confirm)")
        needs_review = True
    toks = text.tokens(name_key)
    transporter = text.has_any(toks, TRANSPORT_WORDS)
    if transporter:
        needs_review = True

    return PartyAttributes(
        party_type=side, pan=pan_ok, gstin=gstin_ok, gst_registration_type=_registration_type(attrs, gstin_ok is not None),
        deductee_type=deductee, udyam_number=udyam, related_party=related, is_transporter=transporter, notes=notes,
    ), needs_review
