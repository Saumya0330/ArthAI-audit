"""Tenancy & engagement: Firm, AppUser, Client, Engagement."""
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, created_ts, tstz, uuid_pk


class Firm(Base):
    __tablename__ = "firm"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_ts()


class AppUser(Base):
    __tablename__ = "app_user"
    __table_args__ = (UniqueConstraint("firm_id", "email"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False, default="auditor", server_default="auditor")
    created_at: Mapped[datetime] = created_ts()


class Client(Base):
    __tablename__ = "client"
    __table_args__ = (
        # M2: one live client per PAN per firm. No CHECK on pan/constitution (M1 factories).
        Index(
            "uq_client_firm_pan_live", "firm_id", "pan", unique=True,
            postgresql_where=text("pan IS NOT NULL AND onboarding_status <> 'archived'"),
        ),
        Index("ix_client_firm_name", "firm_id", "name"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    pan: Mapped[str | None] = mapped_column(Text)
    constitution: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_ts()
    # ---- M2 additions (migration 0002) ----
    pan_holder_type: Mapped[str | None] = mapped_column(Text)
    trade_name: Mapped[str | None] = mapped_column(Text)
    llpin: Mapped[str | None] = mapped_column(Text)
    commencement_date: Mapped[date | None] = mapped_column(Date)
    address: Mapped[dict | None] = mapped_column(JSON)
    state_code: Mapped[str | None] = mapped_column(Text)
    nature_of_business: Mapped[str | None] = mapped_column(Text)
    business_codes: Mapped[list | None] = mapped_column(JSON)
    gst_registration_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="unknown", server_default="unknown"
    )
    is_registered_12ab: Mapped[bool | None] = mapped_column(Boolean)
    onboarding_status: Mapped[str] = mapped_column(
        Text, nullable=False, default="draft", server_default="draft"
    )
    lookup_source: Mapped[str] = mapped_column(Text, nullable=False, default="manual", server_default="manual")
    updated_at: Mapped[datetime | None] = tstz()
    archived_at: Mapped[datetime | None] = tstz()


class Engagement(Base):
    __tablename__ = "engagement"
    __table_args__ = (
        Index(
            "uq_engagement_client_fy_live", "client_id", "fy_start", unique=True,
            postgresql_where=text("status <> 'archived'"),
        ),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("client.id"), nullable=False)
    fy_start: Mapped[date] = mapped_column(Date, nullable=False)
    fy_end: Mapped[date] = mapped_column(Date, nullable=False)
    assessment_year: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = created_ts()
    # ---- M2 additions (migration 0002) ----
    rule_pack: Mapped[str] = mapped_column(Text, nullable=False, default="it1961", server_default="it1961")
    fy_label: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime | None] = tstz()
    status_changed_at: Mapped[datetime | None] = tstz()  # M3 lifecycle
