"""Ingestion-issue schemas."""
import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class Disposition(StrEnum):
    ACKNOWLEDGED = "acknowledged"  # seen, accepted as-is
    WAIVED = "waived"  # explicitly accepted risk (not allowed for blocking issues)
    NEEDS_FIX = "needs_fix"  # client / source data must be corrected


class IssueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_id: uuid.UUID
    severity: str
    code: str
    message: str
    source_record_id: uuid.UUID | None
    context: dict | None
    disposition: str | None
    disposition_by: uuid.UUID | None
    disposition_at: datetime | None
    disposition_note: str | None


class DispositionRequest(BaseModel):
    disposition: Disposition
    note: str | None = None
