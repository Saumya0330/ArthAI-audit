"""Staging: SourceRecord (raw parsed payloads) and IngestionIssue (DQ findings)."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, tstz, uuid_pk
from sqlalchemy.dialects.postgresql import JSONB


class SourceRecord(Base):
    __tablename__ = "source_record"
    __table_args__ = (
        UniqueConstraint("job_id", "record_type", "source_key"),
        # Keyset pagination when loaders re-read staging (not in the v1 DDL).
        Index("idx_source_record_job_type_seq", "job_id", "record_type", "source_seq"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingestion_job.id"), nullable=False)
    record_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_key: Mapped[str] = mapped_column(Text, nullable=False)
    source_seq: Mapped[int | None] = mapped_column(Integer)
    byte_offset: Mapped[int | None] = mapped_column(BigInteger)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    payload_sha256: Mapped[str] = mapped_column(Text, nullable=False)


class IngestionIssue(Base):
    __tablename__ = "ingestion_issue"

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingestion_job.id"), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_record.id"))
    context: Mapped[dict | None] = mapped_column(JSON)
    disposition: Mapped[str | None] = mapped_column(Text)
    disposition_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    disposition_at: Mapped[datetime | None] = tstz()
    disposition_note: Mapped[str | None] = mapped_column(Text)
