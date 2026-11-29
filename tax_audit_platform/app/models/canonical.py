"""Canonical domain tables. Every row belongs to exactly one ``data_snapshot``
(directly, or via its parent voucher / voucher_line)."""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models._common import JSON, MONEY, QTY, uuid_pk


class LedgerGroup(Base):
    __tablename__ = "ledger_group"
    __table_args__ = (
        Index("idx_lg_snapshot_namekey", "snapshot_id", "name_key"),
        Index("ix_ledger_group_snapshot_parent", "snapshot_id", "parent_id"),  # M4: subtree CTEs
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_record.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_group.id"))
    nature: Mapped[str | None] = mapped_column(Text)  # asset | liability | income | expense
    is_revenue: Mapped[bool | None] = mapped_column(Boolean)
    attrs: Mapped[dict | None] = mapped_column(JSON)


class Ledger(Base):
    __tablename__ = "ledger"
    __table_args__ = (Index("idx_ledger_snapshot_namekey", "snapshot_id", "name_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_record.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_key: Mapped[str] = mapped_column(Text, nullable=False)
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_group.id"), nullable=False)
    opening_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    opening_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    pan: Mapped[str | None] = mapped_column(Text)
    gstin: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(Text)
    is_bill_wise: Mapped[bool | None] = mapped_column(Boolean, default=False)
    credit_period_days: Mapped[int | None] = mapped_column(Integer)
    attrs: Mapped[dict | None] = mapped_column(JSON)


class CostCentre(Base):
    __tablename__ = "cost_centre"

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cost_centre.id"))


class VoucherType(Base):
    __tablename__ = "voucher_type"

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_type: Mapped[str] = mapped_column(Text, nullable=False)


class Voucher(Base):
    __tablename__ = "voucher"
    __table_args__ = (
        Index("idx_voucher_snapshot_date", "snapshot_id", "voucher_date"),
        Index("idx_voucher_snapshot_type_number", "snapshot_id", "voucher_type_id", "voucher_number"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_record.id"))
    tally_guid: Mapped[str | None] = mapped_column(Text)
    tally_master_id: Mapped[str | None] = mapped_column(Text)
    tally_alter_id: Mapped[int | None] = mapped_column(BigInteger)
    voucher_type_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher_type.id"), nullable=False)
    voucher_number: Mapped[str | None] = mapped_column(Text)
    voucher_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(Text)
    reference_date: Mapped[date | None] = mapped_column(Date)
    narration: Mapped[str | None] = mapped_column(Text)
    party_ledger_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger.id"))
    is_cancelled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_optional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_post_dated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    in_period: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    exclusion_reason: Mapped[str | None] = mapped_column(Text)
    entered_by: Mapped[str | None] = mapped_column(Text)
    altered_by: Mapped[str | None] = mapped_column(Text)
    attrs: Mapped[dict | None] = mapped_column(JSON)

    lines: Mapped[list["VoucherLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan"
    )
    inventory_lines: Mapped[list["VoucherInventoryLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan"
    )


class VoucherLine(Base):
    __tablename__ = "voucher_line"
    __table_args__ = (
        Index("idx_vl_voucher", "voucher_id"),
        Index("idx_vl_ledger", "ledger_id"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    voucher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"), server_default="0")
    is_party_line: Mapped[bool | None] = mapped_column(Boolean, default=False)
    cost_centre_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cost_centre.id"))
    attrs: Mapped[dict | None] = mapped_column(JSON)

    voucher: Mapped[Voucher] = relationship(back_populates="lines")
    bill_allocations: Mapped[list["BillAllocation"]] = relationship(
        back_populates="voucher_line", cascade="all, delete-orphan"
    )


class BillAllocation(Base):
    __tablename__ = "bill_allocation"

    id: Mapped[uuid.UUID] = uuid_pk()
    voucher_line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher_line.id"), nullable=False)
    bill_name: Mapped[str] = mapped_column(Text, nullable=False)
    bill_type: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    credit_period_days: Mapped[int | None] = mapped_column(Integer)

    voucher_line: Mapped[VoucherLine] = relationship(back_populates="bill_allocations")


class StockItem(Base):
    __tablename__ = "stock_item"

    id: Mapped[uuid.UUID] = uuid_pk()
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("source_record.id"))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str | None] = mapped_column(Text)
    opening_qty: Mapped[Decimal | None] = mapped_column(QTY, default=Decimal("0"))
    opening_value: Mapped[Decimal | None] = mapped_column(MONEY, default=Decimal("0"))
    hsn: Mapped[str | None] = mapped_column(Text)
    gst_rate_text: Mapped[str | None] = mapped_column(Text)
    attrs: Mapped[dict | None] = mapped_column(JSON)


class VoucherInventoryLine(Base):
    __tablename__ = "voucher_inventory_line"

    id: Mapped[uuid.UUID] = uuid_pk()
    voucher_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("voucher.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    stock_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stock_item.id"))
    qty: Mapped[Decimal | None] = mapped_column(QTY)
    rate: Mapped[Decimal | None] = mapped_column(QTY)
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    godown: Mapped[str | None] = mapped_column(Text)
    batch: Mapped[str | None] = mapped_column(Text)
    attrs: Mapped[dict | None] = mapped_column(JSON)

    voucher: Mapped[Voucher] = relationship(back_populates="inventory_lines")
