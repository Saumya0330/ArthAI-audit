"""M10 tables (M10 section 7). ``tds_portal_file`` / ``tds_portal_entry`` (26AS / AIS) belong to the ENGAGEMENT; the ``m10_*`` tables belong to a run.
Must stay identical to migration ``0010_m10_tds``."""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, uuid_pk

TDS_FILE_KINDS = ("26as", "ais")
TDS_FILE_STATUSES = ("parsed", "failed", "superseded")
EVENT_TYPES = ("credit", "payment")
APPLICABILITY = ("applicable", "below_threshold", "not_applicable_entity", "nil_declared", "overseas_review")
DEPOSIT_SOURCES = ("books", "input")
CLAUSE_ROWS = ("34a", "34b", "34c")
CREDIT_BUCKETS = ("matched", "variance", "books_only", "26as_only")


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TdsPortalFile(Base):
    __tablename__ = "tds_portal_file"
    __table_args__ = (
        Index("ix_tds_portal_file_engagement", "engagement_id", "kind"),
        CheckConstraint(in_list("kind", TDS_FILE_KINDS), name="kind"),
        CheckConstraint(in_list("status", TDS_FILE_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    source_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_file.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    pan: Mapped[str | None] = mapped_column(Text)
    assessment_year: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    row_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = created_ts()


class TdsPortalEntry(Base):
    __tablename__ = "tds_portal_entry"
    __table_args__ = (Index("ix_tds_portal_entry_file", "tds_portal_file_id"), Index("ix_tds_portal_entry_deductor", "engagement_id", "deductor_tan"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    tds_portal_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tds_portal_file.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    deductor_tan: Mapped[str | None] = mapped_column(Text)
    deductor_name: Mapped[str | None] = mapped_column(Text)
    section: Mapped[str | None] = mapped_column(Text)
    transaction_date: Mapped[date | None] = mapped_column()
    amount_paid_credited: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    tds_deposited: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    status: Mapped[str | None] = mapped_column(Text)
    quarter: Mapped[str | None] = mapped_column(Text)
    raw: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class M10DeductionEvent(Base):
    __tablename__ = "m10_deduction_event"
    __table_args__ = (
        Index("ix_m10_event_run", "audit_run_id", "payee_key", "section"),
        CheckConstraint(in_list("event_type", EVENT_TYPES), name="event_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    payee_key: Mapped[str] = mapped_column(Text, nullable=False)
    payee_name: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[str] = mapped_column(Text, nullable=False)  # the tag code: 194C, 194J_a, 194I_b ...
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    voucher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher.id"), nullable=False)
    voucher_key: Mapped[str] = mapped_column(Text, nullable=False)
    event_date: Mapped[date] = mapped_column(nullable=False)
    base_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deductible_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    rate_pct: Mapped[Decimal | None] = mapped_column(MONEY)
    expected_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    tds_deducted: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deducted_on: Mapped[date | None] = mapped_column()
    allocation_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False)


class M10PayeeSection(Base):
    __tablename__ = "m10_payee_section"
    __table_args__ = (
        Index("ix_m10_payee_section_run", "audit_run_id", "section", "payee_key"),
        CheckConstraint(in_list("applicability", APPLICABILITY), name="applicability"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    payee_key: Mapped[str] = mapped_column(Text, nullable=False)
    payee_name: Mapped[str] = mapped_column(Text, nullable=False)
    pan: Mapped[str | None] = mapped_column(Text)
    deductee_type: Mapped[str] = mapped_column(Text, nullable=False)
    section: Mapped[str] = mapped_column(Text, nullable=False)
    applicability: Mapped[str] = mapped_column(Text, nullable=False)
    base_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deductible_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    threshold_basis: Mapped[str | None] = mapped_column(Text)
    expected_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deducted_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    short_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    not_deducted_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    excess_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    deposited_tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    max_deposit_delay_days: Mapped[int] = mapped_column(Integer, nullable=False)
    interest_estimate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    lead_base_40a: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    lead_amount_40a: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    flags: Mapped[dict] = mapped_column(JSON, nullable=False)  # pan_missing, lower_certificate, transporter, allocation_estimated, late_deduction ...


class M10Deposit(Base):
    __tablename__ = "m10_deposit"
    __table_args__ = (Index("ix_m10_deposit_run", "audit_run_id", "month"), CheckConstraint(in_list("source", DEPOSIT_SOURCES), name="source"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    month: Mapped[str] = mapped_column(Text, nullable=False)  # YYYY-MM of the DEDUCTION the deposit is set against (FIFO) or the month entered
    section: Mapped[str | None] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_on: Mapped[date] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    challan_no: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False)  # due date, delay days and the deductions covered, per deduction month


class M10Clause34(Base):
    __tablename__ = "m10_clause34"
    __table_args__ = (Index("ix_m10_clause34_run", "audit_run_id", "row_type"), CheckConstraint(in_list("row_type", CLAUSE_ROWS), name="row_type"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    row_type: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


class M10CreditRecon(Base):
    __tablename__ = "m10_credit_recon"
    __table_args__ = (Index("ix_m10_credit_recon_run", "audit_run_id", "bucket"), CheckConstraint(in_list("bucket", CREDIT_BUCKETS), name="bucket"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    deductor_key: Mapped[str] = mapped_column(Text, nullable=False)
    deductor_name: Mapped[str | None] = mapped_column(Text)
    bucket: Mapped[str] = mapped_column(Text, nullable=False)
    books: Mapped[dict] = mapped_column(JSON, nullable=False)
    portal: Mapped[dict] = mapped_column(JSON, nullable=False)
    differences: Mapped[dict] = mapped_column(JSON, nullable=False)


RUN_TABLES = ("m10_deduction_event", "m10_payee_section", "m10_deposit", "m10_clause34")
CREDIT_TABLES = ("m10_credit_recon",)
