"""Engagement request/response schemas."""
import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, model_validator


class EngagementCreate(BaseModel):
    client_id: uuid.UUID
    fy_start: date
    fy_end: date
    assessment_year: str

    @model_validator(mode="after")
    def _check_period(self) -> "EngagementCreate":
        if self.fy_end < self.fy_start:
            raise ValueError("fy_end must not be before fy_start")
        return self


class EngagementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    firm_id: uuid.UUID
    client_id: uuid.UUID
    fy_start: date
    fy_end: date
    assessment_year: str
    status: str
    created_at: datetime
    fy_label: str | None = None
    rule_pack: str = "it1961"
    updated_at: datetime | None = None
