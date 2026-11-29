"""M2 tables: client GST registrations, engagement profile (applicability facts), members.

Must stay identical to migration ``0002_m2_client_onboarding`` (tests build the schema with
``create_all``). CHECK constraint names follow the naming convention
``ck_<table>_<name>`` so both paths produce the same names.
"""
import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, tstz, uuid_pk
from app.onboarding import reference_data as ref
from sqlalchemy import Numeric


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class ClientGstRegistration(Base):
    __tablename__ = "client_gst_registration"
    __table_args__ = (
        UniqueConstraint("client_id", "gstin"),
        CheckConstraint(in_list("registration_type", ref.GST_REGISTRATION_TYPES), name="registration_type"),
        CheckConstraint(in_list("status", ref.GST_REGISTRATION_ACTIVITY), name="status"),
        CheckConstraint("status <> 'cancelled' OR cancelled_from IS NOT NULL", name="cancelled_needs_date"),
        Index(
            "uq_client_gst_one_primary", "client_id", unique=True,
            postgresql_where=text("is_primary"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("client.id"), nullable=False)
    gstin: Mapped[str] = mapped_column(Text, nullable=False)
    state_code: Mapped[str] = mapped_column(Text, nullable=False)
    registration_type: Mapped[str] = mapped_column(Text, nullable=False, default="regular", server_default="regular")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default="active")
    effective_from: Mapped[date | None] = mapped_column(Date)
    cancelled_from: Mapped[date | None] = mapped_column(Date)
    trade_name: Mapped[str | None] = mapped_column(Text)
    principal_place: Mapped[dict | None] = mapped_column(JSON)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    source: Mapped[str] = mapped_column(Text, nullable=False, default="manual", server_default="manual")
    created_at: Mapped[datetime] = created_ts()
    updated_at: Mapped[datetime | None] = tstz()


class EngagementProfile(Base):
    __tablename__ = "engagement_profile"
    __table_args__ = (
        CheckConstraint(in_list("activity_type", ref.ACTIVITY_TYPES), name="activity_type"),
        CheckConstraint(in_list("cash_receipts_within_limit", ref.YES_NO_UNKNOWN), name="cash_receipts"),
        CheckConstraint(in_list("cash_payments_within_limit", ref.YES_NO_UNKNOWN), name="cash_payments"),
        CheckConstraint(in_list("presumptive_scheme", ref.PRESUMPTIVE_SCHEMES), name="presumptive_scheme"),
        CheckConstraint(in_list("declared_profit_below_presumptive", ref.YES_NO_UNKNOWN), name="profit_below"),
        CheckConstraint(in_list("sec_44ad4_applicable", ref.YES_NO_UNKNOWN), name="sec_44ad4"),
        CheckConstraint(in_list("income_exceeds_basic_exemption", ref.YES_NO_UNKNOWN), name="basic_exemption"),
        CheckConstraint(in_list("audited_under_other_law", ref.YES_NO_UNKNOWN), name="other_law"),
        CheckConstraint(in_list("tax_regime_opted", ref.TAX_REGIMES), name="tax_regime"),
    )

    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), primary_key=True)
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    activity_type: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    profession_category: Mapped[str | None] = mapped_column(Text)
    cash_receipts_within_limit: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    cash_payments_within_limit: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    presumptive_scheme: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    declared_profit_below_presumptive: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    sec_44ad4_applicable: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    income_exceeds_basic_exemption: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    audited_under_other_law: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    other_law_name: Mapped[str | None] = mapped_column(Text)
    other_audit_report_date: Mapped[date | None] = mapped_column(Date)
    tax_regime_opted: Mapped[str] = mapped_column(Text, nullable=False, default="unknown", server_default="unknown")
    declared_turnover: Mapped[Decimal | None] = mapped_column(MONEY)
    declared_gross_receipts: Mapped[Decimal | None] = mapped_column(MONEY)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    updated_at: Mapped[datetime | None] = tstz()


class EngagementMember(Base):
    __tablename__ = "engagement_member"
    __table_args__ = (
        CheckConstraint(in_list("role", ref.MEMBER_ROLES), name="role"),
        Index("ix_engagement_member_engagement", "engagement_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    pan: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    profit_share_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    is_working_partner: Mapped[bool | None] = mapped_column(Boolean)
    capital_interest_rate_per_deed: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    remuneration_terms: Mapped[str | None] = mapped_column(Text)
    capital_ledger_name: Mapped[str | None] = mapped_column(Text)
    joined_on: Mapped[date | None] = mapped_column(Date)
    left_on: Mapped[date | None] = mapped_column(Date)
    deed_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = created_ts()
    updated_at: Mapped[datetime | None] = tstz()
