"""M9 tables (M9 section 8). ``portal_file``, ``portal_document`` and ``m9_match_decision`` belong to the ENGAGEMENT (not a snapshot, not purged
with one); the ``m9_*`` outputs belong to a run. Must stay identical to migration ``0009_m9_gst``."""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, uuid_pk

PORTAL_KINDS = ("gstr2b", "gstr2a", "gstr1", "gstr3b")
PORTAL_STATUSES = ("parsed", "failed", "superseded")
DOC_TYPES = ("invoice", "credit_note", "debit_note")
MATCH_KINDS = ("itc", "outward")
TIERS = ("exact", "normalized", "amount_differs", "probable")
BUCKETS = ("matched", "matched_with_differences", "probable", "only_in_books", "only_in_portal")
DECISIONS = ("accept", "reject")


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class PortalFile(Base):
    __tablename__ = "portal_file"
    __table_args__ = (
        Index("ix_portal_file_engagement", "engagement_id", "kind", "period"),
        CheckConstraint(in_list("kind", PORTAL_KINDS), name="kind"),
        CheckConstraint(in_list("status", PORTAL_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    source_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_file.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(Text)  # YYYY-MM
    format: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    parser_version: Mapped[str] = mapped_column(Text, nullable=False)
    row_counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = created_ts()


class PortalDocument(Base):
    __tablename__ = "portal_document"
    __table_args__ = (
        Index("ix_portal_document_file", "portal_file_id", "section"),
        Index("ix_portal_document_match", "engagement_id", "kind", "gstin", "counterparty_gstin"),
        CheckConstraint(in_list("doc_type", DOC_TYPES), name="doc_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    portal_file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("portal_file.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(Text)  # the own GSTIN of the return
    period: Mapped[str | None] = mapped_column(Text)  # return period YYYY-MM
    section: Mapped[str] = mapped_column(Text, nullable=False)
    counterparty_gstin: Mapped[str | None] = mapped_column(Text)
    counterparty_name: Mapped[str | None] = mapped_column(Text)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    doc_no: Mapped[str | None] = mapped_column(Text)
    doc_no_norm: Mapped[str | None] = mapped_column(Text)
    doc_date: Mapped[date | None] = mapped_column()
    value: Mapped[Decimal | None] = mapped_column(MONEY)
    taxable_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cess: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    place_of_supply: Mapped[str | None] = mapped_column(Text)
    reverse_charge: Mapped[bool | None] = mapped_column(Boolean)
    itc_available: Mapped[bool | None] = mapped_column(Boolean)
    itc_unavailable_reason: Mapped[str | None] = mapped_column(Text)
    supplier_filing_period: Mapped[str | None] = mapped_column(Text)
    amended_from: Mapped[str | None] = mapped_column(Text)
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("portal_document.id"))
    raw: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class M9MatchDecision(Base):
    __tablename__ = "m9_match_decision"
    __table_args__ = (
        Index("uq_m9_match_decision_current", "engagement_id", "kind", "books_key", "portal_key", unique=True, postgresql_where=text("is_current")),
        CheckConstraint(in_list("kind", MATCH_KINDS), name="kind"),
        CheckConstraint(in_list("decision", DECISIONS), name="decision"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    books_key: Mapped[str] = mapped_column(Text, nullable=False)
    portal_key: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = created_ts()
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))


class M9BooksGstDoc(Base):
    __tablename__ = "m9_books_gst_doc"
    __table_args__ = (
        Index("ix_m9_books_gst_doc_run", "audit_run_id", "direction", "party_gstin"),
        CheckConstraint(in_list("direction", ("inward", "outward")), name="direction"),
        CheckConstraint(in_list("doc_type", DOC_TYPES), name="doc_type"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    voucher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher.id"), nullable=False)
    voucher_key: Mapped[str] = mapped_column(Text, nullable=False)
    direction: Mapped[str] = mapped_column(Text, nullable=False)
    party_ledger_key: Mapped[str | None] = mapped_column(Text)
    party_name: Mapped[str | None] = mapped_column(Text)
    party_gstin: Mapped[str | None] = mapped_column(Text)
    party_registration_type: Mapped[str | None] = mapped_column(Text)
    doc_type: Mapped[str] = mapped_column(Text, nullable=False)
    doc_no: Mapped[str | None] = mapped_column(Text)
    doc_no_norm: Mapped[str | None] = mapped_column(Text)
    doc_no_is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False)
    doc_date: Mapped[date] = mapped_column(nullable=False)
    voucher_date: Mapped[date] = mapped_column(nullable=False)
    taxable_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cess: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    rcm_tax: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    expense_ledgers: Mapped[list] = mapped_column(JSON, nullable=False)  # [{ledger_key, name, subhead, amount}]
    narration: Mapped[str | None] = mapped_column(Text)


class M9Match(Base):
    __tablename__ = "m9_match"
    __table_args__ = (
        Index("ix_m9_match_run", "audit_run_id", "kind", "bucket"),
        CheckConstraint(in_list("kind", MATCH_KINDS), name="kind"),
        CheckConstraint(in_list("bucket", BUCKETS), name="bucket"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    gstin: Mapped[str | None] = mapped_column(Text)
    books_doc_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("m9_books_gst_doc.id"))
    portal_document_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("portal_document.id"))
    books_key: Mapped[str | None] = mapped_column(Text)
    portal_key: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[str | None] = mapped_column(Text)
    bucket: Mapped[str] = mapped_column(Text, nullable=False)
    differences: Mapped[dict] = mapped_column(JSON, nullable=False)  # per tax component: books, portal, difference
    decision_applied: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)  # display fields of both sides (party, number, dates, totals)


class M9Summary(Base):
    __tablename__ = "m9_summary"
    __table_args__ = (Index("ix_m9_summary_run", "audit_run_id", "scope", "period"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)  # monthly | annual
    period: Mapped[str] = mapped_column(Text, nullable=False)  # YYYY-MM, or FY for annual
    gstin: Mapped[str | None] = mapped_column(Text)
    rows: Mapped[dict] = mapped_column(JSON, nullable=False)  # {measure: {books, gstr1, gstr3b, gstr2b, ...}} amounts as strings
    sources: Mapped[dict] = mapped_column(JSON, nullable=False)  # which sources were present or manual


class M9Clause44(Base):
    __tablename__ = "m9_clause44"
    __table_args__ = (Index("ix_m9_clause44_run", "audit_run_id", "row_type"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    row_type: Mapped[str] = mapped_column(Text, nullable=False)  # table | party | excluded
    key: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)


OUTPUT_TABLES = ("m9_books_gst_doc", "m9_match", "m9_summary", "m9_clause44")
