"""Upload & ingest-trigger schemas."""
import uuid
from datetime import datetime

from pydantic import BaseModel


class UploadResponse(BaseModel):
    file_id: uuid.UUID
    sha256: str
    size_bytes: int


class IngestRequest(BaseModel):
    force: bool = False


class IngestResponse(BaseModel):
    job_id: uuid.UUID


class LatestJob(BaseModel):
    id: uuid.UUID
    status: str
    gate_result: str | None = None


class UploadListItem(BaseModel):
    """One uploaded source file with its most recent ingestion job (M2 T12 / gap G2)."""

    file_id: uuid.UUID
    filename: str
    size_bytes: int
    sha256: str
    uploaded_at: datetime
    status: str
    latest_job: LatestJob | None = None
