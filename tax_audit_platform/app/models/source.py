"""Source & ingestion tracking: SourceFile, IngestionJob, IngestionChunk, DataSnapshot."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models._common import JSON, created_ts, tstz, uuid_pk


class SourceFile(Base):
    __tablename__ = "source_file"
    __table_args__ = (UniqueConstraint("engagement_id", "sha256"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False, default="tally_export", server_default="tally_export")
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_uri: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    uploaded_at: Mapped[datetime] = created_ts()
    status: Mapped[str] = mapped_column(Text, nullable=False, default="uploaded", server_default="uploaded")


class IngestionJob(Base):
    __tablename__ = "ingestion_job"

    id: Mapped[uuid.UUID] = uuid_pk()
    source_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_file.id"), nullable=False)
    adapter_profile: Mapped[str] = mapped_column(Text, nullable=False)
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued", server_default="queued")
    started_at: Mapped[datetime | None] = tstz()
    finished_at: Mapped[datetime | None] = tstz()
    counts: Mapped[dict | None] = mapped_column(JSON)
    control_totals: Mapped[dict | None] = mapped_column(JSON)
    gate_result: Mapped[str | None] = mapped_column(Text)

    source_file: Mapped[SourceFile] = relationship()


class IngestionChunk(Base):
    __tablename__ = "ingestion_chunk"

    id: Mapped[uuid.UUID] = uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingestion_job.id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    record_type: Mapped[str] = mapped_column(Text, nullable=False)
    first_offset: Mapped[int | None] = mapped_column(BigInteger)
    last_offset: Mapped[int | None] = mapped_column(BigInteger)
    record_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    last_error: Mapped[str | None] = mapped_column(Text)


class DataSnapshot(Base):
    __tablename__ = "data_snapshot"
    __table_args__ = (
        UniqueConstraint("engagement_id", "snapshot_no"),
        # Safety net (not in the v1 DDL): at most one active snapshot per engagement.
        Index(
            "uq_data_snapshot_one_active",
            "engagement_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ingestion_job.id"), nullable=False)
    snapshot_no: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="building", server_default="building")
    created_at: Mapped[datetime] = created_ts()
