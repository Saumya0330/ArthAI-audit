"""Ingestion job schemas."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class IngestionJobStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_file_id: uuid.UUID
    adapter_profile: str
    parser_version: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    counts: dict | None
    gate_result: str | None


class IngestionReportResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    gate_result: str
    counts: dict
    control_totals: dict
    issue_summary: dict  # {blocking: int, warning: int, info: int}
    duration_seconds: float | None
