"""Onboarding schemas: validation, reference data, profile, members, readiness (M2 §5.4-5.6, §7)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

YNU = Literal["yes", "no", "unknown"]
ActivityType = Literal["business", "profession", "both", "unknown"]
PresumptiveScheme = Literal["none", "44AD", "44ADA", "44AE", "44BB", "44BBB", "unknown"]
TaxRegime = Literal["default_new", "opted_out_old", "not_applicable", "unknown"]
MemberRole = Literal["partner", "designated_partner", "member", "trustee", "karta", "coparcener", "beneficiary"]


class ProblemOut(BaseModel):
    code: str
    message: str
    field: str | None = None


class PanValidateRequest(BaseModel):
    pan: str | None = None
    constitution: str | None = None  # optional: also check the chosen constitution


class PanValidateResponse(BaseModel):
    valid: bool
    normalized: str
    holder_type: str | None
    allowed_constitutions: list[str]
    errors: list[ProblemOut]
    warnings: list[ProblemOut]


class GstinValidateRequest(BaseModel):
    gstin: str | None = None
    pan: str | None = None


class GstinValidateResponse(BaseModel):
    valid: bool
    normalized: str
    state_code: str | None
    state_name: str | None
    pan_segment: str | None
    errors: list[ProblemOut]
    warnings: list[ProblemOut]


class LookupRequest(BaseModel):
    pan: str | None = None
    gstin: str | None = None

    @model_validator(mode="after")
    def _one_of(self) -> "LookupRequest":
        if bool(self.pan) == bool(self.gstin):
            raise ValueError("Provide exactly one of pan or gstin")
        return self


class ConstitutionOut(BaseModel):
    code: str
    label: str
    pan_chars: list[str]
    required_member_roles: dict[str, int]


class GstStateOut(BaseModel):
    code: str
    name: str
    legacy: bool


# ---------------------------------------------------------------- profile
class ProfileBody(BaseModel):
    """Full profile (PUT replaces it)."""

    activity_type: ActivityType = "unknown"
    profession_category: str | None = None
    cash_receipts_within_limit: YNU = "unknown"
    cash_payments_within_limit: YNU = "unknown"
    presumptive_scheme: PresumptiveScheme = "unknown"
    declared_profit_below_presumptive: YNU = "unknown"
    sec_44ad4_applicable: YNU = "unknown"
    income_exceeds_basic_exemption: YNU = "unknown"
    audited_under_other_law: YNU = "unknown"
    other_law_name: str | None = None
    other_audit_report_date: date | None = None
    tax_regime_opted: TaxRegime = "unknown"
    declared_turnover: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    declared_gross_receipts: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=2)
    notes: str | None = None


class ProfileResponse(ProfileBody):
    model_config = ConfigDict(from_attributes=True)

    engagement_id: uuid.UUID
    updated_at: datetime | None = None

    @field_serializer("declared_turnover", "declared_gross_receipts")
    def _money_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else format(v, "f")


# ---------------------------------------------------------------- members
class MemberBase(BaseModel):
    name: str = Field(min_length=1)
    pan: str | None = None
    role: MemberRole
    profit_share_pct: Decimal | None = Field(default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    is_working_partner: bool | None = None
    capital_interest_rate_per_deed: Decimal | None = Field(default=None, ge=0, max_digits=9, decimal_places=4)
    remuneration_terms: str | None = None
    capital_ledger_name: str | None = None
    joined_on: date | None = None
    left_on: date | None = None
    deed_date: date | None = None


class MemberCreate(MemberBase):
    pass


class MemberUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    pan: str | None = None
    role: MemberRole | None = None
    profit_share_pct: Decimal | None = Field(default=None, ge=0, le=100, max_digits=9, decimal_places=4)
    is_working_partner: bool | None = None
    capital_interest_rate_per_deed: Decimal | None = Field(default=None, ge=0, max_digits=9, decimal_places=4)
    remuneration_terms: str | None = None
    capital_ledger_name: str | None = None
    joined_on: date | None = None
    left_on: date | None = None
    deed_date: date | None = None


class MemberResponse(MemberBase):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    engagement_id: uuid.UUID
    created_at: datetime
    updated_at: datetime | None

    @field_serializer("profit_share_pct", "capital_interest_rate_per_deed")
    def _pct_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else format(v, "f")


# ---------------------------------------------------------------- readiness
class ReadinessItem(BaseModel):
    key: str
    status: Literal["ok", "warning", "missing"]
    blocking: bool
    message: str


class ReadinessResponse(BaseModel):
    engagement_id: uuid.UUID
    ready_for_audit: bool
    items: list[ReadinessItem]
