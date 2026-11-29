"""M6 run-output table (M6 section 7). Rows belong to one ``audit_run`` and are never updated; registered as
stage ``output_tables`` so M3's partial-output cleanup removes them when the stage fails.

Must stay identical to migration ``0006_m6_scrutiny``.
"""
import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import MONEY, uuid_pk

CONTRA_HEAD = "CONTRA"  # head_code of the cash <-> bank rows
UNMAPPED_HEAD = "UNMAPPED"  # head_code when the counter ledger has no head


class M6CashSummary(Base):
    __tablename__ = "m6_cash_summary"
    __table_args__ = (Index("ix_m6_cash_summary_run", "audit_run_id", "month", "head_code"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    month: Mapped[str] = mapped_column(Text, nullable=False)  # 'YYYY-MM'
    head_code: Mapped[str] = mapped_column(Text, nullable=False)
    cash_payments: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cash_receipts: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    bank_to_cash: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # withdrawals
    cash_to_bank: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # deposits
    voucher_count: Mapped[int] = mapped_column(Integer, nullable=False)


OUTPUT_TABLES = ("m6_cash_summary",)
