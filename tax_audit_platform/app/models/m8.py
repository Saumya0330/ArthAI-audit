"""M8 tables (M8 section 7): the audit-adjustment register (engagement level, append-only versions) and the run outputs.

The register is NOT keyed on a run: adjustments belong to the engagement and are frozen into a run through a digest provider.
Run-output rows are never updated; they are registered as stage ``output_tables`` for M3's partial-output cleanup.
Must stay identical to migration ``0008_m8_statements``.
"""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, tstz, uuid_pk

ADJUSTMENT_TYPES = ("reclassification", "adjustment")
ADJUSTMENT_STATUSES = ("proposed", "accepted", "rejected")


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class FsAdjustment(Base):
    __tablename__ = "fs_adjustment"
    __table_args__ = (
        UniqueConstraint("engagement_id", "adj_no", "version"),
        Index("uq_fs_adjustment_current", "engagement_id", "adj_no", unique=True, postgresql_where=text("is_current")),
        CheckConstraint(in_list("type", ADJUSTMENT_TYPES), name="type"),
        CheckConstraint(in_list("status", ADJUSTMENT_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    adj_no: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    lines: Mapped[list] = mapped_column(JSON, nullable=False)  # [{ledger_key | head_code, debit, credit}], money as strings
    reason: Mapped[str | None] = mapped_column(Text)
    source_finding_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("finding.id"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="proposed", server_default="proposed")
    client_acknowledged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    decided_at: Mapped[datetime | None] = tstz()
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = created_ts()


class M8StatementLine(Base):
    __tablename__ = "m8_statement_line"
    __table_args__ = (Index("ix_m8_statement_line_run", "audit_run_id", "statement", "sort"), CheckConstraint(in_list("statement", ("BS", "PL")), name="statement"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    line_code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    note_ref: Mapped[str | None] = mapped_column(Text)
    current_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    previous_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    current_rounded: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    previous_rounded: Mapped[Decimal | None] = mapped_column(MONEY)
    sort: Mapped[int] = mapped_column(Integer, nullable=False)
    is_total: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sign: Mapped[int] = mapped_column(Integer, nullable=False)  # +1: the amount is the debit balance; -1: the credit balance (see app/m8/layout.py)
    components: Mapped[list] = mapped_column(JSON, nullable=False)  # ledgers / adjustments behind the line (for the drill-down)


class M8Note(Base):
    __tablename__ = "m8_note"
    __table_args__ = (Index("ix_m8_note_run", "audit_run_id", "sort"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    note_code: Mapped[str] = mapped_column(Text, nullable=False)
    note_no: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[dict] = mapped_column(JSON, nullable=False)  # {columns: [...], rows: [[...]]}, money as strings
    text: Mapped[str | None] = mapped_column(Text)
    suppressed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    suppression_reason: Mapped[str | None] = mapped_column(Text)
    sort: Mapped[int] = mapped_column(Integer, nullable=False)


class M8TieOut(Base):
    __tablename__ = "m8_tie_out"
    __table_args__ = (Index("ix_m8_tie_out_run", "audit_run_id", "check_code"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    check_code: Mapped[str] = mapped_column(Text, nullable=False)
    expected: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    actual: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    difference: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, nullable=False)


OUTPUT_TABLES = ("m8_statement_line", "m8_note", "m8_tie_out")
