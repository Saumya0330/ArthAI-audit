"""Aggregates — rebuildable from canonical tables at any time."""
import uuid
from decimal import Decimal

from sqlalchemy import ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import MONEY, uuid_pk


class LedgerPeriodBalance(Base):
    __tablename__ = "ledger_period_balance"
    __table_args__ = (UniqueConstraint("snapshot_id", "ledger_id", "period_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    period_key: Mapped[str] = mapped_column(Text, nullable=False)  # 'YYYY-MM' or 'FY'
    opening_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    opening_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    debit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    credit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    closing_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    closing_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
