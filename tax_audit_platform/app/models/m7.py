"""M7 run-output tables (M7 section 7). Rows belong to one ``audit_run`` and are never updated; registered as stage
``output_tables`` so M3's partial-output cleanup removes them when the stage fails.

Must stay identical to migration ``0007_m7_jet``.
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, uuid_pk


class M7EntryScore(Base):
    __tablename__ = "m7_entry_score"
    __table_args__ = (Index("ix_m7_entry_score_run_score", "audit_run_id", text("score DESC"), "voucher_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    voucher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher.id"), nullable=False)
    voucher_key: Mapped[str] = mapped_column(Text, nullable=False)
    day: Mapped[date] = mapped_column(nullable=False)
    voucher_type: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # the largest line
    attributes: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    entered_by: Mapped[str | None] = mapped_column(Text)


class M7Profile(Base):
    __tablename__ = "m7_profile"
    __table_args__ = (Index("uq_m7_profile_run", "audit_run_id", unique=True),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    reconciled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reconciliation: Mapped[dict] = mapped_column(JSON, nullable=False)
    population: Mapped[dict] = mapped_column(JSON, nullable=False)
    attribute_counts: Mapped[dict] = mapped_column(JSON, nullable=False)
    notes: Mapped[list] = mapped_column(JSON, nullable=False)
    benford: Mapped[dict] = mapped_column(JSON, nullable=False)


OUTPUT_TABLES = ("m7_entry_score", "m7_profile")
