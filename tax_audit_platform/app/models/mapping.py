"""M5 tables (M5 section 7): FS taxonomy, tax tags, mapping ruleset, mapping versions/entries/changes.

Taxonomy, tags and ruleset tables are GLOBAL reference data (no ``firm_id``, loaded from ``rules/`` and
immutable by checksum). Mapping versions/entries/changes are firm-scoped through the version. Entries are
keyed by ledger ``name_key`` (snapshot independent), so there is nothing to purge with a snapshot.

Must stay identical to migration ``0005_m5_mapping``.
"""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, MONEY, created_ts, tstz, uuid_pk


def in_list(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


TEXT_ARRAY = ARRAY(Text)

HEAD_STATEMENTS = ("BS", "PL")
HEAD_NATURES = ("equity", "liability", "asset", "income", "expense")
TAG_CATEGORIES = ("nature", "tds", "disallowance", "gst", "party")
TAG_APPLIES_TO = ("expense", "income", "asset", "liability", "any")
VERSION_STATUSES = ("draft", "approved", "superseded", "discarded")
PROVENANCES = ("carry_forward", "member", "name_rule", "group_rule", "party_rule", "manual", "suggestion", "csv")
CLASSIFICATION_BASES = ("all_current", "all_non_current", "split")
CHANGE_SOURCES = ("auto", "manual", "bulk", "csv", "suggestion")


# ------------------------------------------------------------------ global reference data
class FsTaxonomy(Base):
    __tablename__ = "fs_taxonomy"
    __table_args__ = (UniqueConstraint("code", "version"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    review_status: Mapped[str] = mapped_column(Text, nullable=False, default="draft", server_default="draft")
    citations: Mapped[list | None] = mapped_column(JSON)
    loaded_at: Mapped[datetime] = created_ts()


class FsHead(Base):
    __tablename__ = "fs_head"
    __table_args__ = (
        UniqueConstraint("taxonomy_id", "code"),
        CheckConstraint(in_list("statement", HEAD_STATEMENTS), name="statement"),
        CheckConstraint(in_list("nature", HEAD_NATURES), name="nature"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    taxonomy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fs_taxonomy.id"), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    parent_code: Mapped[str | None] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    nature: Mapped[str] = mapped_column(Text, nullable=False)
    mappable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    gn_ref: Mapped[str | None] = mapped_column(Text)
    split_by: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list | None] = mapped_column(JSON)


class TaxTag(Base):
    __tablename__ = "tax_tag"
    __table_args__ = (
        UniqueConstraint("rule_pack_id", "code"),
        CheckConstraint(in_list("category", TAG_CATEGORIES), name="category"),
        CheckConstraint(in_list("applies_to", TAG_APPLIES_TO), name="applies_to"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    applies_to: Mapped[str] = mapped_column(Text, nullable=False)
    exclusive_group: Mapped[str | None] = mapped_column(Text)
    used_by: Mapped[list[str] | None] = mapped_column(TEXT_ARRAY)
    citations: Mapped[list | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)


class MappingRuleset(Base):
    __tablename__ = "mapping_ruleset"
    __table_args__ = (UniqueConstraint("version"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    version: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    taxonomy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fs_taxonomy.id"), nullable=False)
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    loaded_at: Mapped[datetime] = created_ts()


class MappingRule(Base):
    __tablename__ = "mapping_rule"
    __table_args__ = (UniqueConstraint("ruleset_id", "rule_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    ruleset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mapping_ruleset.id"), nullable=False)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)
    match: Mapped[dict] = mapped_column(JSON, nullable=False)
    set_head: Mapped[str | None] = mapped_column(Text)
    set_subhead: Mapped[str | None] = mapped_column(Text)
    add_tags: Mapped[list[str] | None] = mapped_column(TEXT_ARRAY)
    party_rule: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    unmapped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


# ------------------------------------------------------------------ per-engagement data
class MappingVersion(Base):
    __tablename__ = "mapping_version"
    __table_args__ = (
        UniqueConstraint("engagement_id", "version_no"),
        Index("uq_mapping_version_one_draft", "engagement_id", unique=True, postgresql_where=text("status = 'draft'")),
        CheckConstraint(in_list("status", VERSION_STATUSES), name="status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft", server_default="draft")
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_snapshot.id"), nullable=False)  # RESTRICT
    taxonomy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("fs_taxonomy.id"), nullable=False)
    rule_pack_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rule_pack.id"), nullable=False)
    ruleset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mapping_ruleset.id"), nullable=False)
    based_on_version_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mapping_version.id"))
    stats: Mapped[dict | None] = mapped_column(JSON)
    warnings: Mapped[list | None] = mapped_column(JSON)
    checksum: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    approved_at: Mapped[datetime | None] = tstz()
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_ts()


class MappingEntry(Base):
    __tablename__ = "mapping_entry"
    __table_args__ = (
        UniqueConstraint("mapping_version_id", "ledger_key"),
        Index("ix_mapping_entry_tags", "tags", postgresql_using="gin"),
        CheckConstraint(in_list("provenance", PROVENANCES), name="provenance"),
        CheckConstraint(in_list("classification_basis", CLASSIFICATION_BASES), name="classification_basis"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    mapping_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mapping_version.id"), nullable=False)
    ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    ledger_name: Mapped[str] = mapped_column(Text, nullable=False)  # display, from the snapshot
    head_code: Mapped[str | None] = mapped_column(Text)
    subhead_code: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(TEXT_ARRAY, nullable=False, default=list, server_default=text("'{}'"))
    party: Mapped[dict | None] = mapped_column(JSON)
    member_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("engagement_member.id"))
    classification_basis: Mapped[str | None] = mapped_column(Text)
    current_portion_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    provenance: Mapped[str] = mapped_column(Text, nullable=False)
    rule_id: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal("0"), server_default="0")
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    reviewed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    override_note: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    suggestion_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("suggestion.id"))


class MappingChange(Base):
    """Append-only change log of a draft (who changed what, from where)."""

    __tablename__ = "mapping_change"
    __table_args__ = (
        Index("ix_mapping_change_version_at", "mapping_version_id", "at"),
        CheckConstraint(in_list("source", CHANGE_SOURCES), name="source"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    mapping_version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mapping_version.id"), nullable=False)
    ledger_key: Mapped[str] = mapped_column(Text, nullable=False)
    field: Mapped[str] = mapped_column(Text, nullable=False)
    old_value: Mapped[dict | list | str | None] = mapped_column(JSON)
    new_value: Mapped[dict | list | str | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("suggestion.id"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    at: Mapped[datetime] = created_ts()
