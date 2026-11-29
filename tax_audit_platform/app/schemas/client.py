"""Client, GST registration and engagement-under-client schemas (M2 §5, §7)."""
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

GstStatus = Literal["registered", "unregistered", "unknown"]
RegistrationType = Literal["regular", "composition", "casual", "sez_unit", "sez_developer", "isd", "other"]
RegistrationActivity = Literal["active", "cancelled", "suspended"]


class Address(BaseModel):
    line1: str | None = None
    line2: str | None = None
    city: str | None = None
    district: str | None = None
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    pincode: str | None = Field(default=None, pattern=r"^\d{6}$")


class ClientCreate(BaseModel):
    pan: str
    constitution: str
    name: str = Field(min_length=1)
    trade_name: str | None = None
    llpin: str | None = None
    commencement_date: date | None = None
    address: Address | None = None
    state_code: str | None = None
    nature_of_business: str | None = None
    business_codes: list[str] | None = None
    gst_registration_status: GstStatus = "unknown"
    is_registered_12ab: bool | None = None
    lookup_source: str = Field(default="manual", pattern=r"^(manual|provider:[A-Za-z0-9_.-]+)$")


class ClientUpdate(BaseModel):
    """PATCH body: only fields present in the request are changed."""

    pan: str | None = None
    constitution: str | None = None
    name: str | None = Field(default=None, min_length=1)
    trade_name: str | None = None
    llpin: str | None = None
    commencement_date: date | None = None
    address: Address | None = None
    state_code: str | None = None
    nature_of_business: str | None = None
    business_codes: list[str] | None = None
    gst_registration_status: GstStatus | None = None
    is_registered_12ab: bool | None = None


class ClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    firm_id: uuid.UUID
    pan: str | None
    pan_holder_type: str | None
    constitution: str | None
    name: str
    trade_name: str | None
    llpin: str | None
    commencement_date: date | None
    address: dict | None
    state_code: str | None
    nature_of_business: str | None
    business_codes: list | None
    gst_registration_status: str
    is_registered_12ab: bool | None
    onboarding_status: str
    lookup_source: str
    created_at: datetime
    updated_at: datetime | None
    archived_at: datetime | None
    needs_revalidation: bool = False  # legacy clients created before M2 validation existed


class GstRegistrationCreate(BaseModel):
    gstin: str
    registration_type: RegistrationType = "regular"
    status: RegistrationActivity = "active"
    effective_from: date | None = None
    cancelled_from: date | None = None
    trade_name: str | None = None
    principal_place: Address | None = None
    is_primary: bool = False

    @model_validator(mode="after")
    def _cancelled_needs_date(self) -> "GstRegistrationCreate":
        if self.status == "cancelled" and self.cancelled_from is None:
            raise ValueError("cancelled_from is required when status is 'cancelled'")
        return self


class GstRegistrationUpdate(BaseModel):
    registration_type: RegistrationType | None = None
    status: RegistrationActivity | None = None
    effective_from: date | None = None
    cancelled_from: date | None = None
    trade_name: str | None = None
    principal_place: Address | None = None
    is_primary: bool | None = None


class GstRegistrationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    client_id: uuid.UUID
    gstin: str
    state_code: str
    registration_type: str
    status: str
    effective_from: date | None
    cancelled_from: date | None
    trade_name: str | None
    principal_place: dict | None
    is_primary: bool
    source: str
    created_at: datetime
    updated_at: datetime | None


class EngagementSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    fy_label: str | None
    assessment_year: str
    status: str


class ClientDetailResponse(ClientResponse):
    gst_registrations: list[GstRegistrationResponse]
    engagements: list[EngagementSummary]


class ClientEngagementCreate(BaseModel):
    """``fy_label`` OR (``fy_start`` + ``fy_end``); ``assessment_year`` optional (must match)."""

    fy_label: str | None = None
    fy_start: date | None = None
    fy_end: date | None = None
    assessment_year: str | None = None
