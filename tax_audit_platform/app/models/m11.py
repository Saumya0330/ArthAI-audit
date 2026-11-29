"""M11 tables (M11 section 9). Run outputs: ``form3cd_clause_value``, ``form3cd_document`` and the work tables. Engagement level: ``form3cd_clause_edit`` (append-only versions) and
``report_particulars`` (versions). Firm level: ``firm_profile``, ``firm_member``. The catalogue itself is a data file (``rules/form3cd``), not a table.
Must stay identical to migration ``0011_m11_form3cd``."""
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, created_ts, tstz, uuid_pk

CLAUSE_STATUSES = ("auto", "needs_input", "source_missing", "source_stale", "not_applicable")
EDIT_STATUSES = ("edited", "reviewed", "not_applicable")
WORK_TABLES = ("m11_depreciation_block", "m11_partner_40b", "m11_43b_item", "m11_43bh_item", "m11_36_1_va_item", "m11_related_party_txn", "m11_loan_listing", "m11_ratio")


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Form3cdClauseValue(Base):
    __tablename__ = "form3cd_clause_value"
    __table_args__ = (UniqueConstraint("audit_run_id", "clause"), CheckConstraint(in_list("status", CLAUSE_STATUSES), name="status"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    clause: Mapped[str] = mapped_column(Text, nullable=False)
    sort: Mapped[int] = mapped_column(Integer, nullable=False)
    value: Mapped[dict | list | str | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    lineage: Mapped[dict] = mapped_column(JSON, nullable=False)
    used_heads: Mapped[dict] = mapped_column(JSON, nullable=False)


class Form3cdDocument(Base):
    __tablename__ = "form3cd_document"
    __table_args__ = (UniqueConstraint("audit_run_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    audit_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("audit_run.id"), nullable=False)
    form_version: Mapped[str] = mapped_column(Text, nullable=False)
    form: Mapped[str] = mapped_column(Text, nullable=False)  # 3CA | 3CB | unknown
    document: Mapped[dict] = mapped_column(JSON, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)


class Form3cdClauseEdit(Base):
    __tablename__ = "form3cd_clause_edit"
    __table_args__ = (
        UniqueConstraint("engagement_id", "clause", "version"),
        Index("uq_form3cd_clause_edit_current", "engagement_id", "clause", unique=True, postgresql_where=text("is_current")),
        CheckConstraint(in_list("status", EDIT_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    clause: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    override_value: Mapped[dict | list | str | None] = mapped_column(JSON)
    remarks: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="manual", server_default="manual")
    based_on_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("audit_run.id"))
    based_on_baseline: Mapped[str | None] = mapped_column(Text)  # checksum of the baseline value the edit was made against
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = created_ts()


class FirmProfile(Base):
    __tablename__ = "firm_profile"

    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), primary_key=True)
    firm_name: Mapped[str] = mapped_column(Text, nullable=False)
    frn: Mapped[str | None] = mapped_column(Text)
    address: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime | None] = tstz()


class FirmMember(Base):
    __tablename__ = "firm_member"
    __table_args__ = (Index("ix_firm_member_firm", "firm_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    membership_no: Mapped[str | None] = mapped_column(Text)
    is_partner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = created_ts()


class ReportParticulars(Base):
    __tablename__ = "report_particulars"
    __table_args__ = (
        UniqueConstraint("engagement_id", "version"),
        Index("uq_report_particulars_current", "engagement_id", unique=True, postgresql_where=text("is_current")),
        CheckConstraint("form IS NULL OR form IN ('3CA', '3CB')", name="form"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    form: Mapped[str | None] = mapped_column(Text)
    signing_member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("firm_member.id"))
    place: Mapped[str | None] = mapped_column(Text)
    report_date: Mapped[date | None] = mapped_column()
    udin: Mapped[str | None] = mapped_column(Text)
    observations: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # ordered [{text, finding_ids}]
    other_law: Mapped[dict | None] = mapped_column(JSON)  # 3CA: the law under which the accounts are audited and the report date
    other_auditor: Mapped[dict | None] = mapped_column(JSON)  # 3CA: books audited by another auditor
    report_options: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))  # style (I|We), head_office, branches, account_type (CA choices)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = created_ts()


def _work_table(name: str, doc: str):
    return type("".join(p.title() for p in name.split("_")), (Base,), {
        "__tablename__": name, "__doc__": doc,
        "__table_args__": (Index(f"ix_{name}_run", "audit_run_id", "key"),),
        "id": uuid_pk(), "firm_id": mapped_column(ForeignKey("firm.id"), nullable=False),
        "audit_run_id": mapped_column(ForeignKey("audit_run.id"), nullable=False), "key": mapped_column(Text, nullable=False), "data": mapped_column(JSON, nullable=False),
        "__annotations__": {"id": Mapped[uuid.UUID], "firm_id": Mapped[uuid.UUID], "audit_run_id": Mapped[uuid.UUID], "key": Mapped[str], "data": Mapped[dict]}})


M11DepreciationBlock = _work_table("m11_depreciation_block", "Clause 18: one row per block of assets.")
M11Partner40b = _work_table("m11_partner_40b", "Clause 21(c): one row per partner plus the book-profit computation.")
M1143bItem = _work_table("m11_43b_item", "Clause 26: one row per Sec 43B liability.")
M1143bhItem = _work_table("m11_43bh_item", "Clause 22 and 26: one row per payable to a micro or small enterprise.")
M11361VaItem = _work_table("m11_36_1_va_item", "Clause 20(b): one row per fund.")
M11RelatedPartyTxn = _work_table("m11_related_party_txn", "Clause 23: one row per related party and nature of payment.")
M11LoanListing = _work_table("m11_loan_listing", "Clause 31: one row per lender or repayment.")
M11Ratio = _work_table("m11_ratio", "Clause 40: one row per ratio.")
