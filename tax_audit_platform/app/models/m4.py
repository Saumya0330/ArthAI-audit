"""M4 run-output tables (M4 section 6). Every row belongs to one ``audit_run`` and is never updated
after the stage completes (a new run creates new rows). Registered as stage ``output_tables`` so M3's
partial-output cleanup removes them when a stage fails. NOT part of M1's ``_PURGE_SQL``.

Must stay identical to migration ``0004_m4_tb_and_extraction``.
"""
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import MONEY, QTY, uuid_pk


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


PY_SOURCES = ("prior_engagement", "uploaded_tb")
LINK_METHODS = ("exact", "normalized", "manual", "none")
OPENING_STATUSES = ("matched", "differs", "py_only", "cy_only", "pl_ledger_with_opening")
PARTY_SIDES = ("receivable", "payable")
BILL_SIDES = ("dr", "cr")
BILL_ORIGINS = ("new_ref", "opening", "fifo")


def _fk_run() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("audit_run.id"), nullable=False)


def _fk_firm() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("firm.id"), nullable=False)


class M4TbLine(Base):
    __tablename__ = "m4_tb_line"
    __table_args__ = (Index("ix_m4_tb_line_run_key", "audit_run_id", "ledger_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    ledger_name: Mapped[str] = mapped_column(Text, nullable=False)
    ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    group_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger_group.id"), nullable=False)
    group_path: Mapped[str] = mapped_column(Text, nullable=False)
    nature: Mapped[str | None] = mapped_column(Text)
    opening_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opening_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    period_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    period_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    lpb_closing_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    optional_effect_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    voucher_count: Mapped[int] = mapped_column(Integer, nullable=False)
    last_voucher_date: Mapped[date | None] = mapped_column(Date)


class M4TbSummary(Base):
    __tablename__ = "m4_tb_summary"
    __table_args__ = (Index("uq_m4_tb_summary_run", "audit_run_id", unique=True),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    opening_debit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opening_credit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    period_debit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    period_credit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_debit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_credit_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opening_difference_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    ledger_count: Mapped[int] = mapped_column(Integer, nullable=False)
    zero_activity_ledger_count: Mapped[int] = mapped_column(Integer, nullable=False)
    optional_voucher_count: Mapped[int] = mapped_column(Integer, nullable=False)
    optional_effect_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # gross debit value of optional vouchers


class M4CashDayBalance(Base):
    __tablename__ = "m4_cash_day_balance"
    __table_args__ = (Index("ix_m4_cash_day_run_ledger_day", "audit_run_id", "ledger_key", "day"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    opening_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class M4PyBalance(Base):
    __tablename__ = "m4_py_balance"
    __table_args__ = (
        Index("ix_m4_py_balance_run_key", "audit_run_id", "py_ledger_key"),
        CheckConstraint(in_list("source", PY_SOURCES), name="source"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    py_ledger_name: Mapped[str] = mapped_column(Text, nullable=False)
    py_ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    py_group_name: Mapped[str | None] = mapped_column(Text)
    # Not in the plan's column list but required by M4.OB.TOTAL_CAPITAL_RECON (capital subtree and PY P&L):
    py_group_path: Mapped[str | None] = mapped_column(Text)
    py_nature: Mapped[str | None] = mapped_column(Text)
    closing_debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(Text)


class M4OpeningComparison(Base):
    __tablename__ = "m4_opening_comparison"
    __table_args__ = (
        Index("ix_m4_opening_comparison_run", "audit_run_id", "status"),
        CheckConstraint(in_list("link_method", LINK_METHODS), name="link_method"),
        CheckConstraint(in_list("status", OPENING_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    cy_ledger_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger.id"))
    cy_ledger_key: Mapped[str | None] = mapped_column(Text)
    py_ledger_key: Mapped[str | None] = mapped_column(Text)
    link_method: Mapped[str] = mapped_column(Text, nullable=False)
    cy_opening_net: Mapped[Decimal | None] = mapped_column(MONEY)
    py_closing_net: Mapped[Decimal | None] = mapped_column(MONEY)
    difference_net: Mapped[Decimal | None] = mapped_column(MONEY)
    nature: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)


class M4StockSummary(Base):
    __tablename__ = "m4_stock_summary"
    __table_args__ = (Index("ix_m4_stock_summary_run", "audit_run_id", "item_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    stock_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("stock_item.id"), nullable=False)
    item_key: Mapped[str] = mapped_column(Text, nullable=False)
    item_name: Mapped[str] = mapped_column(Text, nullable=False)
    unit: Mapped[str | None] = mapped_column(Text)
    opening_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    opening_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    inward_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    inward_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    outward_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    outward_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    computed_closing_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    export_closing_qty: Mapped[Decimal | None] = mapped_column(QTY)
    export_closing_value: Mapped[Decimal | None] = mapped_column(MONEY)


class M4StockTotals(Base):
    __tablename__ = "m4_stock_totals"
    __table_args__ = (Index("uq_m4_stock_totals_run", "audit_run_id", unique=True),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    opening_per_items: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opening_per_ledgers: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    opening_difference: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    closing_per_input: Mapped[Decimal | None] = mapped_column(MONEY)
    closing_per_export: Mapped[Decimal | None] = mapped_column(MONEY)
    closing_difference: Mapped[Decimal | None] = mapped_column(MONEY)


class M4PartyBalance(Base):
    __tablename__ = "m4_party_balance"
    __table_args__ = (
        Index("ix_m4_party_balance_run", "audit_run_id", "party_side", "ledger_key"),
        CheckConstraint(in_list("party_side", PARTY_SIDES), name="party_side"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    ledger_name: Mapped[str] = mapped_column(Text, nullable=False)  # display convenience (not in the plan's list)
    party_side: Mapped[str] = mapped_column(Text, nullable=False)
    is_bill_wise: Mapped[bool] = mapped_column(Boolean, nullable=False)
    closing_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    billwise_outstanding_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    unallocated_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    advance_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    on_account_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class M4OpenBill(Base):
    __tablename__ = "m4_open_bill"
    __table_args__ = (
        Index("ix_m4_open_bill_run_ledger", "audit_run_id", "ledger_id"),
        CheckConstraint(in_list("side", BILL_SIDES), name="side"),
        CheckConstraint(in_list("origin", BILL_ORIGINS), name="origin"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = _fk_firm()
    audit_run_id: Mapped[uuid.UUID] = _fk_run()
    ledger_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ledger.id"), nullable=False)
    bill_name: Mapped[str] = mapped_column(Text, nullable=False)
    bill_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)
    credit_period_days: Mapped[int | None] = mapped_column(Integer)
    original_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    settled_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    outstanding_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    side: Mapped[str] = mapped_column(Text, nullable=False)
    age_days: Mapped[int | None] = mapped_column(Integer)
    age_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(Text, nullable=False)


OUTPUT_TABLES = (
    "m4_tb_line", "m4_tb_summary", "m4_cash_day_balance", "m4_py_balance", "m4_opening_comparison",
    "m4_stock_summary", "m4_stock_totals", "m4_party_balance", "m4_open_bill",
)
