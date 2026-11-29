"""M12 tables (M12 section 7): review sign-offs and notes, export jobs and artefacts. Must stay identical to migration ``0012_m12_review_export``."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, created_ts, tstz, uuid_pk

SIGNOFF_SCOPES = ("stage", "engagement")
SIGNOFF_STATUSES = ("prepared", "reviewed", "signed", "invalidated")
NOTE_STATUSES = ("open", "answered", "cleared")
EXPORT_STATUSES = ("queued", "running", "completed", "failed")


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ReviewSignoff(Base):
    __tablename__ = "review_signoff"
    __table_args__ = (
        CheckConstraint(in_list("scope", SIGNOFF_SCOPES), name="scope"), CheckConstraint(in_list("status", SIGNOFF_STATUSES), name="status"),
        Index("uq_review_signoff_current", "engagement_id", "scope", text("COALESCE(stage_key, '')"), unique=True, postgresql_where=text("is_current")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    stage_key: Mapped[str | None] = mapped_column(Text)
    audit_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audit_run.id"))
    prepared_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    prepared_at: Mapped[datetime | None] = tstz()
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    reviewed_at: Mapped[datetime | None] = tstz()
    partner_signed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    partner_signed_at: Mapped[datetime | None] = tstz()
    pins: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False)
    invalidated_reason: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = created_ts()


class ReviewNote(Base):
    __tablename__ = "review_note"
    __table_args__ = (CheckConstraint(in_list("status", NOTE_STATUSES), name="status"), Index("ix_review_note_engagement", "engagement_id", "thread_id"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    object_type: Mapped[str] = mapped_column(Text, nullable=False)
    object_id: Mapped[str] = mapped_column(Text, nullable=False)
    thread_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="open", server_default="open")
    created_at: Mapped[datetime] = created_ts()
    updated_at: Mapped[datetime] = created_ts()


class ExportJob(Base):
    __tablename__ = "export_job"
    __table_args__ = (CheckConstraint(in_list("status", EXPORT_STATUSES), name="status"), Index("ix_export_job_engagement", "engagement_id", "queued_at"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    pins: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    is_draft: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued", server_default="queued")
    error: Mapped[str | None] = mapped_column(Text)
    validation_report: Mapped[dict | None] = mapped_column(JSON)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    queued_at: Mapped[datetime] = created_ts()
    started_at: Mapped[datetime | None] = tstz()
    finished_at: Mapped[datetime | None] = tstz()


class ExportArtifact(Base):
    __tablename__ = "export_artifact"
    __table_args__ = (Index("ix_export_artifact_job", "export_job_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    export_job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("export_job.id"), nullable=False)
    source_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_file.id"), nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(Text, nullable=False)
    content_checksum: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    manifest: Mapped[dict] = mapped_column(JSON, nullable=False)
    superseded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_ts()
