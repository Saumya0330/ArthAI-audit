"""M3 tables. Must stay identical to migration ``0003_m3_audit_framework`` (tests use create_all).

Do not confuse with ``app/models/audit.py`` (M1's ``AuditEvent``). Rule packs, parameters, law
references and input definitions are GLOBAL reference data (no ``firm_id``); everything else is
firm-scoped.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.audit import enums
from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, tstz, uuid_pk


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


TEXT_ARRAY = ARRAY(Text)


# ------------------------------------------------------------------ global reference data
class RulePack(Base):
    __tablename__ = "rule_pack"
    __table_args__ = (
        UniqueConstraint("pack_id", "version"),
        CheckConstraint(in_list("review_status", enums.REVIEW_STATUSES), name="review_status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    pack_id: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    supported_fy_from: Mapped[date] = mapped_column(Date, nullable=False)
    supported_fy_to: Mapped[date] = mapped_column(Date, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    review_status: Mapped[str] = mapped_column(Text, nullable=False, default="draft", server_default="draft")
    release_notes: Mapped[list | None] = mapped_column(JSON)
    loaded_at: Mapped[datetime] = created_ts()


class RuleParam(Base):
    __tablename__ = "rule_param"
    __table_args__ = (
        Index("ix_rule_param_pack_key", "rule_pack_id", "key"),
        CheckConstraint(in_list("type", enums.PARAM_TYPES), name="type"),
        CheckConstraint(in_list("scope", enums.PARAM_SCOPES), name="scope"),
        CheckConstraint(in_list("verify_status", enums.VERIFY_STATUSES), name="verify_status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[object] = mapped_column(JSON, nullable=False)  # typed; decimals as strings
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    citations: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False, default=list, server_default=text("'{}'"))
    verify_status: Mapped[str] = mapped_column(Text, nullable=False, default="unverified", server_default="unverified")
    description: Mapped[str | None] = mapped_column(Text)


class LawReference(Base):
    __tablename__ = "law_reference"
    __table_args__ = (
        UniqueConstraint("ref_id", "version"),
        Index("ix_law_reference_search", "search_tsv", postgresql_using="gin"),
        CheckConstraint(in_list("source_type", enums.LAW_SOURCE_TYPES), name="source_type"),
        CheckConstraint("authority_level BETWEEN 1 AND 4", name="authority_level"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    ref_id: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    authority_level: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    citation_text: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    version: Mapped[str] = mapped_column(Text, nullable=False, default="1", server_default="1")
    search_tsv: Mapped[object | None] = mapped_column(TSVECTOR)


class InputDefinition(Base):
    __tablename__ = "input_definition"
    __table_args__ = (
        UniqueConstraint("rule_pack_id", "key"),
        CheckConstraint(in_list("type", enums.INPUT_TYPES), name="type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list | None] = mapped_column(JSON)
    table_columns: Mapped[list | None] = mapped_column(JSON)
    default: Mapped[object | None] = mapped_column(JSON)
    applies_to_constitutions: Mapped[list[str] | None] = mapped_column(TEXT_ARRAY)
    required_for_stages: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False, default=list, server_default=text("'{}'"))
    help: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False, default=list, server_default=text("'{}'"))


# ------------------------------------------------------------------ engagement inputs
class EngagementInputValue(Base):
    __tablename__ = "engagement_input_value"
    __table_args__ = (
        Index(
            "uq_engagement_input_current", "engagement_id", "key", unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[object | None] = mapped_column(JSON)
    file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_file.id"))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    note: Mapped[str | None] = mapped_column(Text)
    entered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    entered_at: Mapped[datetime] = created_ts()


# ------------------------------------------------------------------ runs
class AuditRun(Base):
    __tablename__ = "audit_run"
    __table_args__ = (
        Index("ix_audit_run_engagement_queued", "engagement_id", text("queued_at DESC")),
        # one active run per engagement
        Index(
            "uq_audit_run_one_active", "engagement_id", unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        CheckConstraint(in_list("status", enums.RUN_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)  # RESTRICT
    mapping_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mapping_version.id"))  # FK added by M5
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    params_resolved: Mapped[dict] = mapped_column(JSON, nullable=False)
    params_digest: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_frozen: Mapped[dict] = mapped_column(JSON, nullable=False)
    inputs_digest: Mapped[str] = mapped_column(Text, nullable=False)
    code_version: Mapped[str] = mapped_column(Text, nullable=False)
    stages_requested: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False)
    stages_planned: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued", server_default="queued")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    checksum: Mapped[str | None] = mapped_column(Text)
    reproduces_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audit_run.id"))
    reproducible: Mapped[bool | None] = mapped_column(Boolean)
    triggered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    queued_at: Mapped[datetime] = created_ts()
    started_at: Mapped[datetime | None] = tstz()
    finished_at: Mapped[datetime | None] = tstz()
    error_summary: Mapped[str | None] = mapped_column(Text)


class AuditRunStage(Base):
    __tablename__ = "audit_run_stage"
    __table_args__ = (
        UniqueConstraint("audit_run_id", "stage_key"),
        CheckConstraint(in_list("status", enums.STAGE_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    stage_key: Mapped[str] = mapped_column(Text, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", server_default="pending")
    skipped_reason: Mapped[str | None] = mapped_column(Text)
    rules_executed: Mapped[list | None] = mapped_column(JSON)
    finding_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    checksum: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = tstz()
    finished_at: Mapped[datetime | None] = tstz()
    error: Mapped[str | None] = mapped_column(Text)


# ------------------------------------------------------------------ findings
class Finding(Base):
    __tablename__ = "finding"
    __table_args__ = (
        Index("ix_finding_run_stage", "audit_run_id", "stage_key"),
        Index("ix_finding_engagement_fingerprint", "engagement_id", "fingerprint"),
        Index("ix_finding_engagement_status", "engagement_id", "status"),
        CheckConstraint(in_list("severity", enums.SEVERITIES), name="severity"),
        CheckConstraint(in_list("status", enums.FINDING_STATUSES), name="status"),
        CheckConstraint("conclusion IS NULL OR " + in_list("conclusion", enums.CONCLUSIONS), name="conclusion"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    stage_key: Mapped[str] = mapped_column(Text, nullable=False)
    module: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    rule_version: Mapped[str] = mapped_column(Text, nullable=False)
    rule_review_status: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    population: Mapped[dict | None] = mapped_column(JSON)
    parameters: Mapped[dict | None] = mapped_column(JSON)
    citations: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False, default=list, server_default=text("'{}'"))
    extra: Mapped[dict | None] = mapped_column(JSON)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    evidence_truncated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="open", server_default="open")
    conclusion: Mapped[str | None] = mapped_column(Text)
    needs_reconfirmation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    carried_from_finding_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("finding.id"))
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = created_ts()
    last_event_at: Mapped[datetime | None] = tstz()


class FindingEvidence(Base):
    __tablename__ = "finding_evidence"
    __table_args__ = (
        Index("ix_finding_evidence_finding_seq", "finding_id", "seq"),
        CheckConstraint(in_list("evidence_type", enums.EVIDENCE_TYPES), name="evidence_type"),
        CheckConstraint(in_list("role", enums.EVIDENCE_ROLES), name="role"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    finding_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("finding.id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_type: Mapped[str] = mapped_column(Text, nullable=False)
    ref_id: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True))
    natural_key: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="primary", server_default="primary")
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    display: Mapped[dict | None] = mapped_column(JSON)


class FindingEvent(Base):
    __tablename__ = "finding_event"
    __table_args__ = (
        Index("ix_finding_event_finding_at", "finding_id", "at"),
        CheckConstraint(in_list("event_type", enums.FINDING_EVENT_TYPES), name="event_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    finding_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("finding.id"), nullable=False)
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str | None] = mapped_column(Text)
    conclusion: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = created_ts()


# ------------------------------------------------------------------ suggestions (M13 writes, M3 stores)
class Suggestion(Base):
    __tablename__ = "suggestion"
    __table_args__ = (
        Index("ix_suggestion_engagement_kind_status", "engagement_id", "kind", "status"),
        CheckConstraint(in_list("kind", enums.SUGGESTION_KINDS), name="kind"),
        CheckConstraint(in_list("status", enums.SUGGESTION_STATUSES), name="status"),
        CheckConstraint(in_list("verifier_status", enums.VERIFIER_STATUSES), name="verifier_status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audit_run.id"))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_ref: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text)
    cited_evidence: Mapped[list | None] = mapped_column(JSON)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    provider: Mapped[str | None] = mapped_column(Text)
    model_id: Mapped[str | None] = mapped_column(Text)
    task_alias: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    inputs_digest: Mapped[str | None] = mapped_column(Text)
    verifier_status: Mapped[str] = mapped_column(Text, nullable=False, default="not_required", server_default="not_required")
    verifier_report: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending", server_default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = tstz()
    decision_note: Mapped[str | None] = mapped_column(Text)
    applied_ref: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_ts()


__all__ = [
    "AuditRun", "AuditRunStage", "EngagementInputValue", "Finding", "FindingEvent", "FindingEvidence",
    "InputDefinition", "LawReference", "RuleParam", "RulePack", "Suggestion",
]
