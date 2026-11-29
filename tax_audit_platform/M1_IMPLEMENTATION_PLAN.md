# Module M1: Tally Ingestion & DB Storage Pipeline — Detailed Implementation Plan

**Version**: 1.0  
**Status**: Ready for implementation  
**Stack**: Python 3.12, FastAPI, SQLAlchemy 2 + Alembic, PostgreSQL 16, Dramatiq + Redis  
**Source Document**: `tax_audit_platform_implementation_plan_v0_1.md` §4  

> **IMPORTANT**: This document is the **single source of truth** for coding agents implementing M1.
> Every file, class, function, schema, endpoint, and test is specified here.
> When in doubt, this document wins over the v0.1 outline.

---

## Table of Contents

1. [Project Structure](#1-project-structure)
2. [Environment & Configuration](#2-environment--configuration)
3. [Database Schema (PostgreSQL)](#3-database-schema-postgresql)
4. [Domain Models & Pydantic Schemas](#4-domain-models--pydantic-schemas)
5. [Tally Adapter Layer](#5-tally-adapter-layer)
6. [Ingestion Pipeline (Worker)](#6-ingestion-pipeline-worker)
7. [Data Quality Engine](#7-data-quality-engine)
8. [File Storage Layer](#8-file-storage-layer)
9. [API Endpoints (FastAPI)](#9-api-endpoints-fastapi)
10. [CLI Interface](#10-cli-interface)
11. [Testing Strategy](#11-testing-strategy)
12. [Implementation Order & Task Breakdown](#12-implementation-order--task-breakdown)
13. [Appendix: Tally Field Reference](#13-appendix-tally-field-reference)

---

## 1. Project Structure

```
tax_audit_platform/
├── alembic/                          # DB migrations
│   ├── versions/
│   └── env.py
├── alembic.ini
├── pyproject.toml                    # Project metadata, dependencies
├── docker-compose.yml                # PostgreSQL 16, Redis
├── Dockerfile
├── .env.example
├── README.md
│
├── app/
│   ├── __init__.py
│   ├── main.py                       # FastAPI app factory, lifespan events
│   ├── config.py                     # Settings via pydantic-settings
│   ├── dependencies.py               # Dependency injection (db session, current user, etc.)
│   │
│   ├── db/
│   │   ├── __init__.py
│   │   ├── engine.py                 # async engine + sessionmaker
│   │   ├── base.py                   # DeclarativeBase, naming conventions
│   │   └── session.py               # get_async_session dependency
│   │
│   ├── models/                       # SQLAlchemy ORM models (1:1 with DB tables)
│   │   ├── __init__.py
│   │   ├── tenancy.py               # Firm, AppUser, Client, Engagement
│   │   ├── source.py                # SourceFile, IngestionJob, IngestionChunk, DataSnapshot
│   │   ├── staging.py               # SourceRecord, IngestionIssue
│   │   ├── canonical.py             # LedgerGroup, Ledger, VoucherType, Voucher,
│   │   │                            #   VoucherLine, BillAllocation, StockItem,
│   │   │                            #   VoucherInventoryLine, CostCentre
│   │   ├── aggregates.py            # LedgerPeriodBalance
│   │   └── audit.py                 # AuditEvent
│   │
│   ├── schemas/                      # Pydantic request/response schemas
│   │   ├── __init__.py
│   │   ├── engagement.py
│   │   ├── upload.py
│   │   ├── ingestion.py
│   │   ├── snapshot.py
│   │   └── issue.py
│   │
│   ├── api/                          # FastAPI routers
│   │   ├── __init__.py
│   │   ├── router.py                # top-level include
│   │   ├── engagements.py
│   │   ├── uploads.py
│   │   ├── ingestion_jobs.py
│   │   ├── snapshots.py
│   │   └── issues.py
│   │
│   ├── services/                     # Business logic layer
│   │   ├── __init__.py
│   │   ├── upload_service.py         # file receipt, SHA256, store
│   │   ├── ingestion_service.py      # orchestrates the pipeline
│   │   ├── snapshot_service.py       # activation, diff
│   │   └── issue_service.py          # disposition
│   │
│   ├── ingestion/                    # The core ingestion pipeline
│   │   ├── __init__.py
│   │   ├── adapters/                 # Format-specific parsers
│   │   │   ├── __init__.py
│   │   │   ├── base.py              # TallyAdapter protocol, RawRecord
│   │   │   ├── xml_adapter.py       # Tally XML streaming parser
│   │   │   └── json_adapter.py      # Tally JSON streaming parser
│   │   ├── normalizers.py            # Date, money/sign, name normalization
│   │   ├── reference_resolver.py     # Link voucher lines → ledgers, groups → parents
│   │   ├── canonical_loader.py       # Write canonical tables under snapshot_id
│   │   ├── aggregate_builder.py      # Compute ledger_period_balance
│   │   ├── control_totals.py         # Compute and verify control totals
│   │   └── pipeline.py              # Top-level pipeline orchestrator (called by worker)
│   │
│   ├── quality/                      # Data quality checks
│   │   ├── __init__.py
│   │   ├── engine.py                 # DQ check runner + gate logic
│   │   ├── checks.py                 # Individual DQ001–DQ016 implementations
│   │   └── codes.py                  # DQ code enum + severity enum
│   │
│   ├── storage/                      # Raw file storage abstraction
│   │   ├── __init__.py
│   │   ├── base.py                   # FileStore protocol
│   │   └── local.py                  # Local filesystem implementation
│   │
│   ├── worker/                       # Background job infrastructure
│   │   ├── __init__.py
│   │   ├── broker.py                 # Dramatiq broker config
│   │   └── tasks.py                  # ingest_file task
│   │
│   └── cli/                          # CLI commands
│       ├── __init__.py
│       └── commands.py               # typer-based CLI
│
├── tests/
│   ├── conftest.py                   # Fixtures: test DB, async session, test client
│   ├── factories.py                  # Factory functions for test data
│   ├── golden_files/                 # Hand-crafted Tally exports with known expected values
│   │   ├── minimal_valid.xml
│   │   ├── minimal_valid.json
│   │   ├── edge_cases.xml
│   │   └── expected/                 # Expected outputs for golden files
│   ├── test_adapters/
│   │   ├── test_xml_adapter.py
│   │   └── test_json_adapter.py
│   ├── test_normalizers.py
│   ├── test_reference_resolver.py
│   ├── test_quality_checks.py
│   ├── test_pipeline_integration.py
│   ├── test_api/
│   │   ├── test_engagements.py
│   │   ├── test_uploads.py
│   │   └── test_ingestion.py
│   └── test_idempotency.py
│
└── scripts/
    ├── seed_dev.py                   # Seed a dev firm + engagement
    └── benchmark.py                  # Performance benchmark harness
```

**Separation of concerns**: `models/` = ORM, `schemas/` = Pydantic, `services/` = business logic,
`ingestion/` = pipeline internals, `api/` = HTTP layer. Coding agents must never put business logic
in routers or ORM logic in services.

---

## 2. Environment & Configuration

### 2.1 `pyproject.toml` Dependencies

```toml
[project]
name = "tax-audit-platform"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    # Web framework
    "fastapi>=0.115,<1.0",
    "uvicorn[standard]>=0.30",
    "pydantic>=2.9",
    "pydantic-settings>=2.5",

    # Database
    "sqlalchemy[asyncio]>=2.0.35",
    "asyncpg>=0.30",
    "alembic>=1.14",
    "psycopg[binary]>=3.2",

    # Streaming parsers
    "ijson>=3.3",
    "lxml>=5.3",

    # Background jobs
    "dramatiq[redis]>=1.17",

    # File hashing & utils
    "python-multipart>=0.0.9",

    # CLI
    "typer>=0.12",
    "rich>=13.9",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3",
    "pytest-asyncio>=0.24",
    "httpx>=0.27",
    "factory-boy>=3.3",
    "hypothesis>=6.112",
    "coverage>=7.6",
    "ruff>=0.7",
    "mypy>=1.11",
]
```

### 2.2 `app/config.py`

```python
from pydantic_settings import BaseSettings
from pathlib import Path

class Settings(BaseSettings):
    # Database
    database_url: str = "postgresql+asyncpg://audit:audit@localhost:5432/tax_audit"
    database_url_sync: str = "postgresql+psycopg://audit:audit@localhost:5432/tax_audit"

    # Redis (for Dramatiq)
    redis_url: str = "redis://localhost:6379/0"

    # File storage
    file_storage_base: Path = Path("./storage/raw_files")
    max_upload_size_bytes: int = 500 * 1024 * 1024  # 500 MB

    # Ingestion
    ingestion_chunk_size: int = 5000
    ingestion_balance_tolerance: str = "0.00"

    # Security
    log_client_data: bool = False

    model_config = {"env_prefix": "AUDIT_", "env_file": ".env"}

settings = Settings()
```

### 2.3 `docker-compose.yml`

```yaml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: audit
      POSTGRES_PASSWORD: audit
      POSTGRES_DB: tax_audit
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"

volumes:
  pgdata:
```

---

## 3. Database Schema (PostgreSQL)

> **CRITICAL RULES — enforced everywhere:**
> - All money columns: `NUMERIC(18,2)`. Never FLOAT, REAL, or DOUBLE PRECISION.
> - All quantity columns: `NUMERIC(18,4)`.
> - All primary keys: `UUID` via `gen_random_uuid()`.
> - All timestamps: `TIMESTAMPTZ`.
> - In Python: always `decimal.Decimal` for money. Never `float`.

### 3.1 Complete Migration SQL

The Alembic migration creates tables in this order (FK dependencies respected):

```sql
-- ============================================================
-- TENANCY & ENGAGEMENT
-- ============================================================

CREATE TABLE firm (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app_user (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES firm(id),
    email           TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'auditor',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (firm_id, email)
);

CREATE TABLE client (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES firm(id),
    name            TEXT NOT NULL,
    pan             TEXT,
    constitution    TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE engagement (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES firm(id),
    client_id       UUID NOT NULL REFERENCES client(id),
    fy_start        DATE NOT NULL,
    fy_end          DATE NOT NULL,
    assessment_year TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ============================================================
-- SOURCE & INGESTION TRACKING
-- ============================================================

CREATE TABLE source_file (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES firm(id),
    engagement_id   UUID NOT NULL REFERENCES engagement(id),
    kind            TEXT NOT NULL DEFAULT 'tally_export',
    filename        TEXT NOT NULL,
    sha256          TEXT NOT NULL,
    size_bytes      BIGINT NOT NULL,
    storage_uri     TEXT NOT NULL,
    uploaded_by     UUID REFERENCES app_user(id),
    uploaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    status          TEXT NOT NULL DEFAULT 'uploaded',
    UNIQUE (engagement_id, sha256)
);

CREATE TABLE ingestion_job (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_file_id    UUID NOT NULL REFERENCES source_file(id),
    adapter_profile   TEXT NOT NULL,
    parser_version    TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'queued',
    started_at        TIMESTAMPTZ,
    finished_at       TIMESTAMPTZ,
    counts            JSONB,
    control_totals    JSONB,
    gate_result       TEXT
);

CREATE TABLE ingestion_chunk (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id          UUID NOT NULL REFERENCES ingestion_job(id),
    seq             INTEGER NOT NULL,
    record_type     TEXT NOT NULL,
    first_offset    BIGINT,
    last_offset     BIGINT,
    record_count    INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'pending',
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT
);

CREATE TABLE data_snapshot (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    engagement_id   UUID NOT NULL REFERENCES engagement(id),
    job_id          UUID NOT NULL REFERENCES ingestion_job(id),
    snapshot_no     INTEGER NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT false,
    status          TEXT NOT NULL DEFAULT 'building',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (engagement_id, snapshot_no)
);

CREATE TABLE source_record (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id          UUID NOT NULL REFERENCES ingestion_job(id),
    record_type     TEXT NOT NULL,
    source_key      TEXT NOT NULL,
    source_seq      INTEGER,
    byte_offset     BIGINT,
    payload         JSONB NOT NULL,
    payload_sha256  TEXT NOT NULL,
    UNIQUE (job_id, record_type, source_key)
);

CREATE TABLE ingestion_issue (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id          UUID NOT NULL REFERENCES ingestion_job(id),
    severity        TEXT NOT NULL,
    code            TEXT NOT NULL,
    message         TEXT NOT NULL,
    source_record_id UUID REFERENCES source_record(id),
    context         JSONB,
    disposition     TEXT,
    disposition_by  UUID REFERENCES app_user(id),
    disposition_at  TIMESTAMPTZ,
    disposition_note TEXT
);

-- ============================================================
-- CANONICAL DOMAIN TABLES (all carry snapshot_id)
-- ============================================================

CREATE TABLE ledger_group (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    source_record_id  UUID REFERENCES source_record(id),
    name              TEXT NOT NULL,
    name_key          TEXT NOT NULL,
    parent_id         UUID REFERENCES ledger_group(id),
    nature            TEXT,
    is_revenue        BOOLEAN,
    attrs             JSONB
);
CREATE INDEX idx_lg_snapshot_namekey ON ledger_group(snapshot_id, name_key);

CREATE TABLE ledger (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    source_record_id  UUID REFERENCES source_record(id),
    name              TEXT NOT NULL,
    name_key          TEXT NOT NULL,
    group_id          UUID NOT NULL REFERENCES ledger_group(id),
    opening_debit     NUMERIC(18,2) NOT NULL DEFAULT 0,
    opening_credit    NUMERIC(18,2) NOT NULL DEFAULT 0,
    pan               TEXT,
    gstin             TEXT,
    state             TEXT,
    is_bill_wise      BOOLEAN DEFAULT false,
    credit_period_days INTEGER,
    attrs             JSONB
);
CREATE INDEX idx_ledger_snapshot_namekey ON ledger(snapshot_id, name_key);

CREATE TABLE cost_centre (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    name              TEXT NOT NULL,
    parent_id         UUID REFERENCES cost_centre(id)
);

CREATE TABLE voucher_type (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    name              TEXT NOT NULL,
    base_type         TEXT NOT NULL
);

CREATE TABLE voucher (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    source_record_id  UUID REFERENCES source_record(id),
    tally_guid        TEXT,
    tally_master_id   TEXT,
    tally_alter_id    BIGINT,
    voucher_type_id   UUID NOT NULL REFERENCES voucher_type(id),
    voucher_number    TEXT,
    voucher_date      DATE NOT NULL,
    effective_date    DATE,
    reference         TEXT,
    reference_date    DATE,
    narration         TEXT,
    party_ledger_id   UUID REFERENCES ledger(id),
    is_cancelled      BOOLEAN NOT NULL DEFAULT false,
    is_optional       BOOLEAN NOT NULL DEFAULT false,
    is_post_dated     BOOLEAN NOT NULL DEFAULT false,
    in_period         BOOLEAN NOT NULL DEFAULT true,
    exclusion_reason  TEXT,
    entered_by        TEXT,
    altered_by        TEXT,
    attrs             JSONB
);
CREATE INDEX idx_voucher_snapshot_date ON voucher(snapshot_id, voucher_date);
CREATE INDEX idx_voucher_snapshot_type_number ON voucher(snapshot_id, voucher_type_id, voucher_number);

CREATE TABLE voucher_line (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    voucher_id      UUID NOT NULL REFERENCES voucher(id),
    line_no         INTEGER NOT NULL,
    ledger_id       UUID NOT NULL REFERENCES ledger(id),
    debit           NUMERIC(18,2) NOT NULL DEFAULT 0,
    credit          NUMERIC(18,2) NOT NULL DEFAULT 0,
    is_party_line   BOOLEAN DEFAULT false,
    cost_centre_id  UUID REFERENCES cost_centre(id),
    attrs           JSONB
);
CREATE INDEX idx_vl_voucher ON voucher_line(voucher_id);
CREATE INDEX idx_vl_ledger ON voucher_line(ledger_id);

CREATE TABLE bill_allocation (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    voucher_line_id     UUID NOT NULL REFERENCES voucher_line(id),
    bill_name           TEXT NOT NULL,
    bill_type           TEXT NOT NULL,
    amount              NUMERIC(18,2) NOT NULL,
    credit_period_days  INTEGER
);

CREATE TABLE stock_item (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
    source_record_id  UUID REFERENCES source_record(id),
    name              TEXT NOT NULL,
    unit              TEXT,
    opening_qty       NUMERIC(18,4) DEFAULT 0,
    opening_value     NUMERIC(18,2) DEFAULT 0,
    hsn               TEXT,
    gst_rate_text     TEXT,
    attrs             JSONB
);

CREATE TABLE voucher_inventory_line (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    voucher_id      UUID NOT NULL REFERENCES voucher(id),
    line_no         INTEGER NOT NULL,
    stock_item_id   UUID REFERENCES stock_item(id),
    qty             NUMERIC(18,4),
    rate            NUMERIC(18,4),
    amount          NUMERIC(18,2),
    godown          TEXT,
    batch           TEXT,
    attrs           JSONB
);

-- ============================================================
-- AGGREGATES (rebuildable from canonical)
-- ============================================================

CREATE TABLE ledger_period_balance (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id     UUID NOT NULL REFERENCES data_snapshot(id),
    ledger_id       UUID NOT NULL REFERENCES ledger(id),
    period_key      TEXT NOT NULL,
    opening_debit   NUMERIC(18,2) NOT NULL DEFAULT 0,
    opening_credit  NUMERIC(18,2) NOT NULL DEFAULT 0,
    debit_total     NUMERIC(18,2) NOT NULL DEFAULT 0,
    credit_total    NUMERIC(18,2) NOT NULL DEFAULT 0,
    closing_debit   NUMERIC(18,2) NOT NULL DEFAULT 0,
    closing_credit  NUMERIC(18,2) NOT NULL DEFAULT 0,
    UNIQUE (snapshot_id, ledger_id, period_key)
);

-- ============================================================
-- AUDIT TRAIL
-- ============================================================

CREATE TABLE audit_event (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id         UUID NOT NULL REFERENCES firm(id),
    actor_id        UUID REFERENCES app_user(id),
    action          TEXT NOT NULL,
    object_type     TEXT NOT NULL,
    object_id       UUID,
    at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    detail          JSONB
);
```

### 3.2 Key Schema Decision Reference

| Decision | Rule |
|---|---|
| **Money** | Always `NUMERIC(18,2)`. In Python always `decimal.Decimal`. |
| **Debit/Credit split** | Separate `debit` and `credit` columns. Exactly one is non-zero per line. Never a signed single column. |
| **`name` vs `name_key`** | `name` = exact original Tally string, immutable. `name_key` = `unicodedata.normalize('NFC', name.strip().lower())` for comparison/joins. |
| **`attrs` JSONB** | Catch-all for Tally fields we don't yet model explicitly. Never put core accounting data here. |
| **`snapshot_id`** | Every canonical row belongs to exactly one snapshot. Queries always filter by snapshot. |
| **Soft-state vouchers** | Cancelled, optional, post-dated vouchers are **stored** with flags. Never deleted. Reports filter by policy. |

---

## 4. Domain Models & Pydantic Schemas

### 4.1 SQLAlchemy Model Pattern

Every model follows this exact pattern. Example for Voucher (`models/canonical.py`):

```python
"""app/models/canonical.py"""
import uuid
from datetime import date
from decimal import Decimal
from sqlalchemy import (
    Boolean, Date, ForeignKey, Integer, Numeric, Text, text
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base


class Voucher(Base):
    __tablename__ = "voucher"

    id: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), primary_key=True,
        server_default=text("gen_random_uuid()")
    )
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_snapshot.id"), nullable=False, index=True
    )
    source_record_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_record.id")
    )
    tally_guid: Mapped[str | None] = mapped_column(Text)
    tally_master_id: Mapped[str | None] = mapped_column(Text)
    tally_alter_id: Mapped[int | None] = mapped_column()
    voucher_type_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("voucher_type.id"), nullable=False
    )
    voucher_number: Mapped[str | None] = mapped_column(Text)
    voucher_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(Text)
    reference_date: Mapped[date | None] = mapped_column(Date)
    narration: Mapped[str | None] = mapped_column(Text)
    party_ledger_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("ledger.id")
    )
    is_cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    is_optional: Mapped[bool] = mapped_column(Boolean, default=False)
    is_post_dated: Mapped[bool] = mapped_column(Boolean, default=False)
    in_period: Mapped[bool] = mapped_column(Boolean, default=True)
    exclusion_reason: Mapped[str | None] = mapped_column(Text)
    entered_by: Mapped[str | None] = mapped_column(Text)
    altered_by: Mapped[str | None] = mapped_column(Text)
    attrs: Mapped[dict | None] = mapped_column(JSONB)

    # Relationships
    lines: Mapped[list["VoucherLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan"
    )
    inventory_lines: Mapped[list["VoucherInventoryLine"]] = relationship(
        back_populates="voucher", cascade="all, delete-orphan"
    )
```

**Rule for coding agents**: Follow this pattern for ALL models. Use `Mapped[]` type annotations,
`mapped_column()`, and `relationship()`. Never use legacy `Column()` syntax.

### 4.2 `app/db/base.py`

```python
"""Declarative base with naming conventions for consistent constraint names."""
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import MetaData

convention = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=convention)
```

### 4.3 Pydantic Response Schema Pattern

```python
"""app/schemas/ingestion.py"""
import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class IngestionJobStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_file_id: uuid.UUID
    adapter_profile: str
    parser_version: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    counts: dict | None
    gate_result: str | None


class IngestionReportResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    gate_result: str
    counts: dict
    control_totals: dict
    issue_summary: dict       # {blocking: int, warning: int, info: int}
    duration_seconds: float | None
```

---

## 5. Tally Adapter Layer

### 5.1 Protocol & Data Types

```python
"""app/ingestion/adapters/base.py"""
from __future__ import annotations
from dataclasses import dataclass
from enum import StrEnum
from typing import Iterator, Protocol, BinaryIO


class RecordType(StrEnum):
    COMPANY = "company"
    GROUP = "group"
    LEDGER = "ledger"
    VOUCHER_TYPE = "voucher_type"
    VOUCHER = "voucher"
    STOCK_ITEM = "stock_item"
    UNIT = "unit"
    GODOWN = "godown"
    COST_CENTRE = "cost_centre"


@dataclass(frozen=True, slots=True)
class RawRecord:
    """One parsed entity from a Tally export file."""
    record_type: RecordType
    source_key: str             # Tally GUID or compound identifier
    source_seq: int             # position in file (0-based)
    payload: dict               # the full parsed fields as a dict
    byte_offset: int            # byte position in file for lineage


class TallyAdapter(Protocol):
    """Adapter interface. Each format implements this."""

    @property
    def profile(self) -> str:
        """e.g. 'tally_xml_v1', 'tally_json_v1'"""
        ...

    def sniff(self, head: bytes) -> bool:
        """Return True if the first N bytes match this format."""
        ...

    def iter_records(self, stream: BinaryIO) -> Iterator[RawRecord]:
        """Yield RawRecords in file order. Must be streaming (constant memory)."""
        ...
```

### 5.2 Single-Element Normalizer (Critical Utility)

```python
def as_list(value) -> list:
    """
    Normalize XML/JSON single-element-vs-list ambiguity.

    Tally exports list-valued fields as a bare object when there is
    exactly one item (typical of XML-to-JSON converters). This function
    must be called at the adapter boundary for EVERY field that can
    contain a list of sub-elements.

    Examples:
        as_list(None)           → []
        as_list({"NAME": "X"})  → [{"NAME": "X"}]
        as_list([{"NAME": "X"}, {"NAME": "Y"}]) → [{"NAME": "X"}, {"NAME": "Y"}]
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]
```

### 5.3 XML Adapter Implementation Guide

```python
"""app/ingestion/adapters/xml_adapter.py — Implementation specification"""

# PARSER LIBRARY: lxml.etree.iterparse
# EVENTS: ("end",) only
# MEMORY MANAGEMENT: After processing each top-level element:
#   elem.clear()
#   while elem.getprevious() is not None:
#       del elem.getparent()[0]

# ENTITY DETECTION by XML tag name:
#   <LEDGER>      inside <TALLYMESSAGE> → RecordType.LEDGER
#   <GROUP>       → RecordType.GROUP
#   <VOUCHER>     → RecordType.VOUCHER
#   <STOCKITEM>   → RecordType.STOCK_ITEM
#   <COSTCENTRE>  → RecordType.COST_CENTRE
#   <VOUCHERTYPE> → RecordType.VOUCHER_TYPE
#   <COMPANY>     → RecordType.COMPANY

# SOURCE KEY EXTRACTION (priority order):
#   1. GUID attribute on the element
#   2. <GUID> child element text
#   3. REMOTEID attribute
#   4. NAME attribute or <NAME> child text (fallback)

# NESTED STRUCTURE EXTRACTION for vouchers:
#   Each <VOUCHER> element contains:
#     <ALLLEDGERENTRIES.LIST>  → list of ledger entry dicts (use as_list)
#       Each entry: <LEDGERNAME>, <AMOUNT>, <ISDEEMEDPOSITIVE>
#       Nested: <BILLALLOCATIONS.LIST>, <BANKALLOCATIONS.LIST>,
#               <CATEGORYALLOCATIONS.LIST>
#     <ALLINVENTORYENTRIES.LIST> → list of inventory entry dicts (use as_list)
#   ALSO handle alternative tag: <LEDGERENTRIES.LIST> (older Tally versions)

# TEXT ENCODING:
#   Detect UTF-8 vs UTF-16 BOM in the first 4 bytes.
#   If UTF-16, wrap stream in codecs.getreader('utf-16') before parsing.

# BYTE OFFSET TRACKING:
#   Wrap the input stream in a CountingStream that tracks bytes read.
#   Record byte_offset at the START of each top-level element.

# ELEMENT-TO-DICT CONVERSION:
#   Recursive function that converts an lxml Element to a dict:
#   - Text-only elements → {"TAG": text_content}
#   - Elements with children → {"TAG": {child_dict...}}
#   - Repeated child tags → {"TAG.LIST": [child_dict, ...]}
#   This creates the payload dict for RawRecord.
```

### 5.4 JSON Adapter Implementation Guide

```python
"""app/ingestion/adapters/json_adapter.py — Implementation specification"""

# PARSER LIBRARY: ijson (with yajl2_cffi or yajl2 backend for performance)
# STREAMING: ijson.items(stream, path) — never loads full file into memory

# JSON STRUCTURE (Tally native JSON export):
#   {
#     "ENVELOPE": {
#       "BODY": {
#         "DATA": {
#           "TALLYMESSAGE": [
#             { "LEDGER": { ... } },
#             { "VOUCHER": { ... } },
#             ...
#           ]
#         }
#       }
#     }
#   }

# ENTITY DETECTION: Check which top-level key exists in each TALLYMESSAGE item.
# SINGLE-ELEMENT QUIRK: Use as_list() for all .LIST fields in the payload.

# FORMAT SNIFFING:
#   Return True if head bytes contain b'"ENVELOPE"' or b'"TALLYMESSAGE"'
#   (after stripping BOM and leading whitespace).
```

### 5.5 Format Detection

```python
"""app/ingestion/adapters/__init__.py"""

ADAPTERS: list[type] = [TallyXmlAdapter, TallyJsonAdapter]

def detect_adapter(head: bytes) -> TallyAdapter:
    """Detect format from first 8KB of file content."""
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls()
        if adapter.sniff(head):
            return adapter
    raise UnsupportedFormatError(
        "Could not detect Tally export format from file content. "
        "Expected Tally XML (ENVELOPE/TALLYMESSAGE tags) or Tally JSON."
    )
```

---

## 6. Ingestion Pipeline (Worker)

### 6.1 Pipeline Orchestrator — Complete Flow

```python
"""app/ingestion/pipeline.py — Pseudocode specification.
Coding agent implements this exact flow."""

async def run_ingestion_pipeline(job_id: UUID, db: AsyncSession) -> None:
    """
    Main pipeline entry point. Called by the Dramatiq worker.

    Steps:
    1. Load job and source file metadata
    2. Validate file (size, format detection)
    3. Stream-parse via adapter → RawRecord chunks
    4. Write chunks to source_record (staging) with idempotency
    5. Create new data_snapshot
    6. Resolve references (ledger names → IDs, groups → parent IDs)
    7. Normalize values (dates, money/sign, names)
    8. Write canonical tables under new snapshot_id
    9. Build aggregates (ledger_period_balance)
    10. Run data quality checks (DQ001–DQ016)
    11. Compute control totals → build ingestion report
    12. Set final snapshot status and job gate_result
    """
    job = await load_job(job_id, db)
    update_job_status(job, "parsing")

    # --- STAGE 1: Validate & Detect Format ---
    file_path = file_store.resolve(job.source_file.storage_uri)
    head = read_file_head(file_path, 8192)
    adapter = detect_adapter(head)
    job.adapter_profile = adapter.profile

    # --- STAGE 2: Stream Parse → Staging ---
    update_job_status(job, "staging")
    chunk_buffer: list[RawRecord] = []
    chunk_seq = 0
    record_counts: dict[str, int] = defaultdict(int)

    with open(file_path, "rb") as stream:
        for record in adapter.iter_records(stream):
            chunk_buffer.append(record)
            record_counts[record.record_type] += 1

            if len(chunk_buffer) >= settings.ingestion_chunk_size:
                await write_staging_chunk(job.id, chunk_seq, chunk_buffer, db)
                chunk_buffer.clear()
                chunk_seq += 1

        if chunk_buffer:
            await write_staging_chunk(job.id, chunk_seq, chunk_buffer, db)

    # --- STAGE 3: Create Snapshot ---
    snapshot = await create_snapshot(job, db)

    # --- STAGE 4: Resolve, Normalize, Load Canonical ---
    update_job_status(job, "resolving")

    # 4a. Load groups (must be first — ledgers reference groups)
    group_map = await load_groups(job.id, snapshot.id, db)
    #   Returns: dict[name_key, group_uuid]

    # 4b. Load ledgers (reference groups via group_map)
    ledger_map = await load_ledgers(job.id, snapshot.id, group_map, db)
    #   Returns: dict[name_key, ledger_uuid]

    # 4c. Load voucher types
    vtype_map = await load_voucher_types(job.id, snapshot.id, db)
    #   Returns: dict[name_key, vtype_uuid]

    # 4d. Load cost centres
    cc_map = await load_cost_centres(job.id, snapshot.id, db)
    #   Returns: dict[name_key, cc_uuid]

    # 4e. Load stock items
    stock_map = await load_stock_items(job.id, snapshot.id, db)
    #   Returns: dict[name_key, stock_uuid]

    # 4f. Load vouchers + lines + allocations
    update_job_status(job, "loading")
    await load_vouchers(
        job.id, snapshot.id, ledger_map, vtype_map, cc_map, stock_map, db
    )

    # --- STAGE 5: Build Aggregates ---
    update_job_status(job, "aggregating")
    await build_ledger_period_balances(snapshot.id, db)

    # --- STAGE 6: Data Quality Checks ---
    update_job_status(job, "checking")
    issues = await run_all_checks(job.id, snapshot.id, db)

    # --- STAGE 7: Control Totals & Report ---
    control_totals = await compute_control_totals(snapshot.id, db)
    gate_result = determine_gate(issues)

    # --- STAGE 8: Finalize ---
    snapshot.status = {
        "pass": "ready",
        "pass_with_warnings": "ready_with_warnings",
        "fail": "failed",
    }[gate_result]
    job.status = "completed"
    job.gate_result = gate_result
    job.counts = dict(record_counts)
    job.control_totals = asdict(control_totals)
    job.finished_at = datetime.now(timezone.utc)
    await db.commit()
```

### 6.2 Staging Writer (Idempotent)

```python
async def write_staging_chunk(
    job_id: UUID, chunk_seq: int,
    records: list[RawRecord], db: AsyncSession,
) -> None:
    """
    Write a batch of RawRecords to source_record with idempotency.
    Uses INSERT ... ON CONFLICT (job_id, record_type, source_key) DO NOTHING.
    Retried chunks cannot create duplicates.
    """
    chunk = IngestionChunk(
        job_id=job_id, seq=chunk_seq,
        record_type=records[0].record_type if records else "mixed",
        first_offset=records[0].byte_offset if records else 0,
        last_offset=records[-1].byte_offset if records else 0,
        record_count=len(records), status="processing",
    )
    db.add(chunk)

    stmt = insert(SourceRecord).values([
        {
            "job_id": job_id,
            "record_type": r.record_type.value,
            "source_key": r.source_key,
            "source_seq": r.source_seq,
            "byte_offset": r.byte_offset,
            "payload": r.payload,
            "payload_sha256": sha256_dict(r.payload),
        }
        for r in records
    ]).on_conflict_do_nothing(
        index_elements=["job_id", "record_type", "source_key"]
    )
    await db.execute(stmt)
    chunk.status = "done"
    await db.commit()
```

### 6.3 Normalizer Functions (Full Specification)

```python
"""app/ingestion/normalizers.py"""
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation


def normalize_name_key(name: str) -> str:
    """
    Create a comparison key from a Tally name.
    Unicode NFC → strip whitespace → lowercase.
    The original name is NEVER modified.
    """
    return unicodedata.normalize("NFC", name.strip()).lower()


def parse_tally_date(value: str | None) -> date | None:
    """
    Parse Tally YYYYMMDD date format.
    Returns None for unparseable values (caller must create an issue).
    """
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    if len(value) != 8 or not value.isdigit():
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:8]))
    except ValueError:
        return None


def convert_tally_amount(
    amount_str: str | None,
    is_deemed_positive: str | bool | None = None,
) -> tuple[Decimal, Decimal]:
    """
    Convert Tally amount + deemed-positive flag to explicit (debit, credit).

    Tally conventions:
    - ISDEEMEDPOSITIVE=Yes means the entry is on the natural debit side.
      In Tally, the amount is stored NEGATIVE for debit entries.
      Negate it to get the actual debit value.
    - ISDEEMEDPOSITIVE=No means the entry is on the credit side.
      The amount is stored POSITIVE.

    Returns: (debit: Decimal, credit: Decimal) — exactly one is non-zero.

    >>> convert_tally_amount("-1180.00", "Yes")
    (Decimal('1180.00'), Decimal('0'))
    >>> convert_tally_amount("1000.00", "No")
    (Decimal('0'), Decimal('1000.00'))
    """
    if not amount_str:
        return Decimal("0"), Decimal("0")

    try:
        raw = Decimal(str(amount_str).strip())
    except (InvalidOperation, ValueError):
        return Decimal("0"), Decimal("0")

    deemed = str(is_deemed_positive or "").strip().lower() in (
        "yes", "true", "1"
    )

    if deemed:
        effective = -raw      # negate: Tally stores debit as negative
    else:
        effective = raw

    if effective > 0:
        return effective, Decimal("0")
    elif effective < 0:
        return Decimal("0"), abs(effective)
    else:
        return Decimal("0"), Decimal("0")


def parse_tally_boolean(value: str | bool | None) -> bool:
    """Parse Tally Yes/No boolean fields."""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("yes", "true", "1")
```

> **WARNING — HIGHEST-RISK FUNCTION**: `convert_tally_amount` is the single most critical
> function in the entire pipeline. If it is wrong, every number in the system is wrong.
> It MUST be tested exhaustively. See §11.2 for the required 14-case test matrix.

### 6.4 Reference Resolution Order

```
RESOLUTION ORDER (strict — cannot be reordered):

1. Groups:    resolve parent_id by parent name → group already loaded
              (topological sort: load root groups first, then children)
2. Ledgers:   resolve group_id by group name_key → group_map
3. Voucher types: standalone (just base_type, no FK to resolve)
4. Cost centres: resolve parent_id by parent name → cc already loaded
5. Stock items:  standalone
6. Vouchers:
   a. voucher_type_id  by voucher type name   → vtype_map
   b. party_ledger_id  by party ledger name   → ledger_map
7. Voucher lines:
   a. ledger_id        by ledger name         → ledger_map
   b. cost_centre_id   by cost centre name    → cc_map (optional)
8. Voucher inventory lines:
   a. stock_item_id    by stock item name     → stock_map

UNRESOLVED REFERENCES:
- Create IngestionIssue with appropriate DQ code (DQ004 for ledger, DQ005 for group)
- severity = "blocking"
- Store the unresolved name in issue.context = {"unresolved_name": "...", "field": "..."}
- Do NOT create the canonical record if a mandatory FK is unresolved
- The pipeline continues processing other records, but the snapshot fails at the gate
```

### 6.5 Canonical Loader Pattern

```python
"""app/ingestion/canonical_loader.py — Pattern for each entity"""

async def load_ledgers(
    job_id: UUID, snapshot_id: UUID,
    group_map: dict[str, UUID], db: AsyncSession,
) -> dict[str, UUID]:
    """
    Load ledger records from staging into the canonical ledger table.
    Returns a name_key → ledger_uuid mapping for downstream resolution.
    """
    ledger_map: dict[str, UUID] = {}
    issues: list[IngestionIssue] = []

    # Fetch all ledger source_records for this job
    result = await db.execute(
        select(SourceRecord).where(
            SourceRecord.job_id == job_id,
            SourceRecord.record_type == "ledger",
        )
    )
    source_records = result.scalars().all()

    batch: list[Ledger] = []
    for sr in source_records:
        payload = sr.payload
        name = payload.get("NAME", "")
        name_key = normalize_name_key(name)
        parent_group = payload.get("PARENT", "")
        parent_key = normalize_name_key(parent_group)

        # Resolve group
        group_id = group_map.get(parent_key)
        if group_id is None:
            issues.append(IngestionIssue(
                job_id=job_id, severity="blocking", code="DQ005",
                message=f"Ledger '{name}' references unknown group '{parent_group}'",
                source_record_id=sr.id,
                context={"unresolved_name": parent_group, "field": "PARENT"},
            ))
            continue

        # Parse opening balance
        opening_debit, opening_credit = convert_tally_amount(
            payload.get("OPENINGBALANCE"),
            payload.get("ISDEEMEDPOSITIVE"),
        )

        ledger = Ledger(
            snapshot_id=snapshot_id,
            source_record_id=sr.id,
            name=name,
            name_key=name_key,
            group_id=group_id,
            opening_debit=opening_debit,
            opening_credit=opening_credit,
            pan=payload.get("INCOMETAXNUMBER"),
            gstin=payload.get("PARTYGSTIN") or payload.get("GSTIN"),
            state=payload.get("LEDSTATENAME"),
            is_bill_wise=parse_tally_boolean(payload.get("ISBILLWISEON")),
            credit_period_days=safe_int(payload.get("CREDITPERIOD")),
            attrs=extract_extra_attrs(payload, LEDGER_KNOWN_FIELDS),
        )
        batch.append(ledger)
        ledger_map[name_key] = ledger.id

        if len(batch) >= settings.ingestion_chunk_size:
            db.add_all(batch)
            await db.flush()
            batch.clear()

    if batch:
        db.add_all(batch)
        await db.flush()

    db.add_all(issues)
    await db.flush()
    return ledger_map
```

### 6.6 Aggregate Builder

```python
"""app/ingestion/aggregate_builder.py"""

async def build_ledger_period_balances(
    snapshot_id: UUID, db: AsyncSession
) -> None:
    """
    Compute monthly and annual balances for every ledger in this snapshot.

    Approach (SQL-based for performance):

    Step 1: Monthly movement aggregation
      SELECT vl.ledger_id, to_char(v.voucher_date, 'YYYY-MM') as period_key,
             COALESCE(SUM(vl.debit), 0) as debit_total,
             COALESCE(SUM(vl.credit), 0) as credit_total
      FROM voucher_line vl
      JOIN voucher v ON v.id = vl.voucher_id
      WHERE v.snapshot_id = :snapshot_id
        AND v.in_period = true AND v.is_cancelled = false
      GROUP BY vl.ledger_id, to_char(v.voucher_date, 'YYYY-MM')

    Step 2: For each ledger, compute running opening/closing:
      month_1 opening = ledger.opening_debit / opening_credit
      month_1 closing = opening + debit_total - credit_total  (by nature)
      month_2 opening = month_1 closing
      ... and so on

    Step 3: Annual row = ledger opening + SUM(all monthly movements)

    Step 4: Insert all rows into ledger_period_balance with
            ON CONFLICT (snapshot_id, ledger_id, period_key) DO UPDATE
    """
```

### 6.7 Control Totals (Ingestion Report Contents)

```python
"""app/ingestion/control_totals.py"""
from dataclasses import dataclass, asdict
from decimal import Decimal
from datetime import date


@dataclass
class ControlTotals:
    # Record counts
    record_counts: dict[str, int]
    parsed_vs_stored: dict[str, tuple[int, int]]

    # Voucher splits
    voucher_by_type: dict[str, int]
    voucher_normal: int
    voucher_cancelled: int
    voucher_optional: int
    voucher_post_dated: int
    voucher_out_of_period: int

    # Amount totals
    total_debit: Decimal
    total_credit: Decimal
    debit_by_type: dict[str, Decimal]
    credit_by_type: dict[str, Decimal]

    # Balance totals
    opening_debit_total: Decimal
    opening_credit_total: Decimal
    closing_debit_total: Decimal
    closing_credit_total: Decimal

    # Trial balance
    tb_debit: Decimal
    tb_credit: Decimal
    tb_net: Decimal                     # must be zero

    # Metadata
    min_voucher_date: date | None
    max_voucher_date: date | None
    distinct_ledgers_used: int
    canonical_content_hash: str         # SHA256 for reproducibility
```

---

## 7. Data Quality Engine

### 7.1 Check Interface & Gate Logic

```python
"""app/quality/engine.py"""
from abc import ABC, abstractmethod

class DQCheck(ABC):
    code: str
    description: str
    severity: str       # "blocking", "warning", "info"

    @abstractmethod
    async def run(
        self, job_id: UUID, snapshot_id: UUID, db: AsyncSession
    ) -> list[IngestionIssue]:
        ...


REGISTERED_CHECKS: list[type[DQCheck]] = []

def register_check(cls: type[DQCheck]) -> type[DQCheck]:
    REGISTERED_CHECKS.append(cls)
    return cls


async def run_all_checks(
    job_id: UUID, snapshot_id: UUID, db: AsyncSession
) -> list[IngestionIssue]:
    all_issues = []
    for check_cls in REGISTERED_CHECKS:
        check = check_cls()
        issues = await check.run(job_id, snapshot_id, db)
        for issue in issues:
            db.add(issue)
            all_issues.append(issue)
    await db.flush()
    return all_issues


def determine_gate(issues: list[IngestionIssue]) -> str:
    has_blocking = any(i.severity == "blocking" for i in issues)
    has_warning = any(i.severity == "warning" for i in issues)
    if has_blocking:
        return "fail"
    if has_warning:
        return "pass_with_warnings"
    return "pass"
```

### 7.2 Check Implementations (All 16)

| Code | Description | Severity | SQL / Logic |
|---|---|---|---|
| **DQ001** | File parses; profile recognised | blocking | Pre-check during adapter detection. If adapter raises → blocking issue. |
| **DQ002** | Company period covers engagement FY | blocking | Compare company record dates vs `engagement.fy_start`/`fy_end`. |
| **DQ003** | Every voucher balances (debit = credit) | blocking (above tolerance) | `SELECT v.id, ABS(SUM(vl.debit) - SUM(vl.credit)) as diff FROM voucher v JOIN voucher_line vl ON vl.voucher_id = v.id WHERE v.snapshot_id = :sid GROUP BY v.id HAVING ABS(SUM(vl.debit) - SUM(vl.credit)) > :tolerance` |
| **DQ004** | Every voucher line references an existing ledger | blocking | Caught during reference resolution (unresolved → issue). |
| **DQ005** | Every ledger references an existing group; no group cycles | blocking | Unresolved group → issue. Cycle: recursive CTE on `ledger_group.parent_id` checking for loops. |
| **DQ006** | Duplicate source keys (GUID) within file | blocking | `SELECT source_key, COUNT(*) FROM source_record WHERE job_id = :jid AND record_type = 'voucher' GROUP BY source_key HAVING COUNT(*) > 1` |
| **DQ007** | Voucher date within engagement period | warning | Already flagged as `in_period=false`. This check reports the count of out-of-period vouchers. |
| **DQ008** | Duplicate voucher number within type+period | warning | `SELECT voucher_type_id, voucher_number, COUNT(*) FROM voucher WHERE snapshot_id = :sid AND in_period = true AND voucher_number IS NOT NULL GROUP BY 1, 2 HAVING COUNT(*) > 1` |
| **DQ009** | Cancelled/optional/post-dated counts reported | info | Simple count queries: `SELECT COUNT(*) FROM voucher WHERE snapshot_id = :sid AND is_cancelled = true`, etc. |
| **DQ010** | Opening + movement = closing (if Tally provides closing) | blocking on mismatch | Compare computed closing vs any explicit closing from the export. Skip if export does not provide closing balances. |
| **DQ011** | Trial balance nets to zero | blocking | `SELECT SUM(closing_debit) - SUM(closing_credit) FROM ledger_period_balance WHERE snapshot_id = :sid AND period_key = :annual_key`. Must be exactly `0.00`. |
| **DQ012** | Unusual sign for ledger nature | warning | Cash/Bank ledger with credit closing; Expense with credit closing; Income with debit closing. Join `ledger` → `ledger_group` by nature. |
| **DQ013** | Unparseable date/number retained as raw text | warning | Tracked during normalization. Each unparseable value creates an issue with raw string in `context`. |
| **DQ014** | Party ledger missing PAN/GSTIN | info | `SELECT l.id, l.name FROM ledger l JOIN ledger_group lg ON lg.id = l.group_id WHERE l.snapshot_id = :sid AND lg.name_key IN ('sundry debtors', 'sundry creditors') AND l.pan IS NULL AND l.gstin IS NULL` |
| **DQ015** | Name near-duplicates | info | `SELECT name_key, array_agg(DISTINCT name) FROM ledger WHERE snapshot_id = :sid GROUP BY name_key HAVING COUNT(DISTINCT name) > 1` |
| **DQ016** | Parsed count equals stored count | blocking | Compare `record_counts` dict from streaming vs `SELECT record_type, COUNT(*) FROM source_record WHERE job_id = :jid GROUP BY record_type`. |

**Gate rule**: Any blocking issue → snapshot `failed`, previous active snapshot untouched.
Warnings only → `ready_with_warnings` (auditor must acknowledge before reports run).

---

## 8. File Storage Layer

```python
"""app/storage/base.py"""
from pathlib import Path
from typing import Protocol, BinaryIO

class FileStore(Protocol):
    def store(self, sha256: str, stream: BinaryIO) -> str:
        """Store file content. Returns storage_uri (relative path)."""
        ...
    def resolve(self, storage_uri: str) -> Path:
        """Return absolute path for a stored file."""
        ...
    def exists(self, sha256: str) -> bool: ...
    def delete(self, storage_uri: str) -> None: ...
```

```python
"""app/storage/local.py"""
import shutil
from pathlib import Path
from typing import BinaryIO

class LocalFileStore:
    """
    SHA256-addressed local filesystem store.
    Layout: {base_dir}/{sha256[:2]}/{sha256[2:4]}/{sha256}
    """
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, sha256: str) -> Path:
        return self.base_dir / sha256[:2] / sha256[2:4] / sha256

    def store(self, sha256: str, stream: BinaryIO) -> str:
        dest = self._path_for(sha256)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            shutil.copyfileobj(stream, f)
        return str(dest.relative_to(self.base_dir))

    def resolve(self, storage_uri: str) -> Path:
        return self.base_dir / storage_uri

    def exists(self, sha256: str) -> bool:
        return self._path_for(sha256).exists()

    def delete(self, storage_uri: str) -> None:
        path = self.base_dir / storage_uri
        if path.exists():
            path.unlink()
```

---

## 9. API Endpoints (FastAPI)

### 9.1 Router Registration

```python
"""app/api/router.py"""
from fastapi import APIRouter
from app.api import engagements, uploads, ingestion_jobs, snapshots, issues

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(engagements.router, prefix="/engagements", tags=["engagements"])
api_router.include_router(uploads.router, prefix="/uploads", tags=["uploads"])
api_router.include_router(ingestion_jobs.router, prefix="/ingestion-jobs", tags=["ingestion"])
api_router.include_router(snapshots.router, prefix="/snapshots", tags=["snapshots"])
api_router.include_router(issues.router, prefix="/ingestion-issues", tags=["issues"])
```

### 9.2 Endpoint Specifications

| Method | Path | Request | Response | HTTP Status |
|---|---|---|---|---|
| `POST` | `/api/v1/engagements` | `{client_id, fy_start, fy_end, assessment_year}` | `EngagementResponse` | 201 |
| `GET` | `/api/v1/engagements/{id}` | — | `EngagementResponse` | 200 |
| `POST` | `/api/v1/engagements/{id}/uploads` | Multipart file | `{file_id, sha256, size_bytes}` | 201 |
| `POST` | `/api/v1/uploads/{file_id}/ingest` | `{force?: bool}` | `{job_id}` | 202 |
| `GET` | `/api/v1/ingestion-jobs/{job_id}` | — | `IngestionJobStatus` | 200 |
| `GET` | `/api/v1/ingestion-jobs/{job_id}/report` | — | `IngestionReportResponse` | 200 |
| `GET` | `/api/v1/ingestion-jobs/{job_id}/issues` | Query: `severity`, `code` | `list[IssueResponse]` | 200 |
| `POST` | `/api/v1/ingestion-issues/{id}/disposition` | `{disposition, note}` | `IssueResponse` | 200 |
| `GET` | `/api/v1/engagements/{id}/snapshots` | — | `list[SnapshotResponse]` | 200 |
| `POST` | `/api/v1/snapshots/{id}/activate` | — | `SnapshotResponse` | 200 |
| `GET` | `/api/v1/snapshots/{a}/diff/{b}` | — | `SnapshotDiffResponse` | 200 |

### 9.3 Upload Endpoint (Detailed Implementation)

```python
"""app/api/uploads.py"""

@router.post("/{engagement_id}/uploads", status_code=201)
async def upload_file(
    engagement_id: UUID,
    file: UploadFile,
    db: AsyncSession = Depends(get_async_session),
    file_store: FileStore = Depends(get_file_store),
):
    """
    Receive a Tally export file.
    1. Validate: file size under limit, engagement exists
    2. Stream file to temp location, computing SHA256 as we go
    3. Check for duplicate SHA256 within this engagement
    4. Move to permanent storage (SHA256-addressed)
    5. Create source_file record
    """
    # Size guard
    if file.size and file.size > settings.max_upload_size_bytes:
        raise HTTPException(413, "File exceeds maximum upload size")

    # Stream to temp + hash
    hasher = hashlib.sha256()
    temp_path = Path(tempfile.mktemp())
    size = 0
    with open(temp_path, "wb") as f:
        while chunk := await file.read(65536):
            hasher.update(chunk)
            f.write(chunk)
            size += len(chunk)
    sha256 = hasher.hexdigest()

    # Duplicate check
    existing = await db.execute(
        select(SourceFile).where(
            SourceFile.engagement_id == engagement_id,
            SourceFile.sha256 == sha256,
        )
    )
    if existing.scalar_one_or_none():
        temp_path.unlink()
        raise HTTPException(
            409, f"Identical file already uploaded for this engagement"
        )

    # Store permanently
    with open(temp_path, "rb") as f:
        storage_uri = file_store.store(sha256, f)
    temp_path.unlink()

    # Create DB record
    engagement = await db.get(Engagement, engagement_id)
    source_file = SourceFile(
        engagement_id=engagement_id,
        firm_id=engagement.firm_id,
        filename=file.filename,
        sha256=sha256,
        size_bytes=size,
        storage_uri=storage_uri,
        status="uploaded",
    )
    db.add(source_file)
    await db.commit()
    await db.refresh(source_file)

    return {"file_id": source_file.id, "sha256": sha256, "size_bytes": size}
```

---

## 10. CLI Interface

```python
"""app/cli/commands.py"""
import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(name="audit", help="Tax Audit Platform CLI")
console = Console()

@app.command()
def ingest(
    file: Path = typer.Argument(..., help="Path to Tally export file"),
    engagement_id: str = typer.Option(..., "--engagement", "-e"),
    force: bool = typer.Option(False, "--force", "-f"),
):
    """Ingest a Tally export file for an engagement."""
    # 1. Upload file via HTTP to /engagements/{id}/uploads
    # 2. POST /uploads/{id}/ingest
    # 3. Poll GET /ingestion-jobs/{id} with rich spinner
    # 4. On completion, print report summary table

@app.command()
def report(job_id: str = typer.Argument(...)):
    """Display the ingestion report for a completed job."""
    # GET /ingestion-jobs/{id}/report → render as rich table

@app.command()
def issues(
    job_id: str = typer.Argument(...),
    severity: str = typer.Option(None, "--severity", "-s"),
):
    """List ingestion issues for a job."""
    # GET /ingestion-jobs/{id}/issues?severity=... → render table
```

---

## 11. Testing Strategy

### 11.1 Test Categories

| Category | Location | Framework | What |
|---|---|---|---|
| **Unit** | `tests/test_normalizers.py` | pytest | `convert_tally_amount`, `parse_tally_date`, `normalize_name_key`, `as_list`, `parse_tally_boolean` |
| **Adapter** | `tests/test_adapters/` | pytest | XML and JSON adapters against golden files |
| **Quality** | `tests/test_quality_checks.py` | pytest + test DB | Each DQ check with injected defects |
| **Integration** | `tests/test_pipeline_integration.py` | pytest + test DB | Full pipeline: upload → ingest → verify report |
| **Idempotency** | `tests/test_idempotency.py` | pytest + test DB | Ingest twice → same content hash; kill-and-resume |
| **Property** | `tests/test_normalizers.py` | Hypothesis | Generated vouchers always balance after normalization |
| **Golden file** | `tests/golden_files/` | pytest | Known-answer tests with manually verified expected outputs |

### 11.2 Required Sign Conversion Test Cases (MANDATORY)

```python
"""tests/test_normalizers.py"""

@pytest.mark.parametrize("amount, deemed, expected_debit, expected_credit", [
    # Normal sales: party debit (amount negative, deemed=Yes → debit)
    ("-1180.00", "Yes",   Decimal("1180.00"), Decimal("0")),
    # Normal sales: sales credit (amount positive, deemed=No → credit)
    ("1000.00",  "No",    Decimal("0"),       Decimal("1000.00")),
    # Normal purchase: purchase debit
    ("-5000.00", "Yes",   Decimal("5000.00"), Decimal("0")),
    # Normal purchase: party credit
    ("5000.00",  "No",    Decimal("0"),       Decimal("5000.00")),
    # Payment: bank credit
    ("10000.00", "No",    Decimal("0"),       Decimal("10000.00")),
    # Payment: expense debit
    ("-10000.00","Yes",   Decimal("10000.00"),Decimal("0")),
    # Zero amount
    ("0",        "Yes",   Decimal("0"),       Decimal("0")),
    ("0",        "No",    Decimal("0"),       Decimal("0")),
    # None / empty
    (None,       None,    Decimal("0"),       Decimal("0")),
    ("",         "",      Decimal("0"),       Decimal("0")),
    # Reversal: credit entry where deemed positive
    ("500.00",   "Yes",   Decimal("0"),       Decimal("500.00")),
    # Reversal: debit entry where not deemed positive
    ("-500.00",  "No",    Decimal("500.00"),  Decimal("0")),
    # Whitespace
    ("  1234.56  ", "No", Decimal("0"),       Decimal("1234.56")),
    # Invalid amount string
    ("abc",      "Yes",   Decimal("0"),       Decimal("0")),
])
def test_convert_tally_amount(amount, deemed, expected_debit, expected_credit):
    debit, credit = convert_tally_amount(amount, deemed)
    assert debit == expected_debit
    assert credit == expected_credit
```

### 11.3 Golden File Structure

```
tests/golden_files/
├── minimal_valid.xml          # 3 groups, 5 ledgers, 8 vouchers, all valid
├── minimal_valid.json         # Same logical data as XML, in JSON format
├── unbalanced_voucher.xml     # 1 voucher doesn't balance → DQ003 blocking
├── missing_ledger_ref.xml     # Voucher references non-existent ledger → DQ004
├── duplicate_guid.xml         # 2 vouchers with same GUID → DQ006
├── out_of_period.xml          # Voucher date outside FY → DQ007 warning
├── single_element_lists.xml   # All .LIST tags with single elements (edge case)
└── expected/
    ├── minimal_valid_counts.json
    ├── minimal_valid_control_totals.json
    └── minimal_valid_issues.json         # empty list
```

### 11.4 Test Database Fixture

```python
"""tests/conftest.py"""
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.db.base import Base
from app.config import settings

TEST_DB_URL = settings.database_url.replace("/tax_audit", "/tax_audit_test")

@pytest_asyncio.fixture
async def db_engine():
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest_asyncio.fixture
async def db_session(db_engine):
    factory = async_sessionmaker(db_engine, expire_on_commit=False)
    async with factory() as session:
        yield session
        await session.rollback()
```

---

## 12. Implementation Order & Task Breakdown

> **RULE**: Tasks MUST be executed in this order. Each task has a clear exit criterion.
> A coding agent completes one task fully (including tests) before starting the next.

| # | Task | Input | Exit Criterion | Complexity |
|---|---|---|---|---|
| **T1** | Project scaffold + Docker Compose | This plan §1–2 | `pyproject.toml`, `docker-compose.yml`, `app/main.py` starts, `docker compose up` works, FastAPI returns `{"status": "ok"}` on `/health` | Low |
| **T2** | Database schema migration | §3 SQL | Alembic migration creates all 20 tables. `alembic upgrade head` and `alembic downgrade base` both succeed. | Medium |
| **T3** | SQLAlchemy ORM models | §3 + §4.1 | All models in `app/models/`. Smoke test: create Firm → User → Client → Engagement → SourceFile via ORM and read them back. | Medium |
| **T4** | Pydantic schemas | §4.3 | All request/response schemas in `app/schemas/`. | Low |
| **T5** | File storage layer | §8 | `LocalFileStore` with 4 tests: store, resolve, exists, delete. SHA256-addressed paths. | Low |
| **T6** | Config & dependency injection | §2.2 | `app/config.py`, `app/dependencies.py`. Settings load from `.env`. `get_async_session` and `get_file_store` dependencies work. | Low |
| **T7** | Engagement + upload API endpoints | §9.2–9.3 | POST/GET engagement, POST upload. SHA256 computed, duplicate rejected with 409. API tests with httpx pass. | Medium |
| **T8** | Normalizer functions + full test suite | §6.3 + §11.2 | `normalizers.py` with ALL 14 parametrized sign-conversion tests passing. Date and name normalizer tests. Hypothesis property tests. | Medium |
| **T9** | Adapter protocol + XML adapter | §5.1–5.3 | `TallyAdapter` protocol. `TallyXmlAdapter` streams a golden XML file. All records yielded match expected counts and field values. | High |
| **T10** | JSON adapter | §5.4 | `TallyJsonAdapter` streams a golden JSON file. Same expected output as XML adapter for equivalent data. | Medium |
| **T11** | Format detection | §5.5 | `detect_adapter()` correctly identifies XML vs JSON from first 8KB. Unknown format raises `UnsupportedFormatError`. | Low |
| **T12** | Staging writer with idempotency | §6.2 | `write_staging_chunk` with ON CONFLICT DO NOTHING. Test: insert same chunk twice → count stays same. Chunk tracking rows created. | Medium |
| **T13** | Reference resolver | §6.4 | Resolves groups → parents, ledgers → groups, vouchers → types/ledgers. Issues created for unresolved refs. Test with golden file. | High |
| **T14** | Canonical loader | §6.5 | All canonical tables populated from source_records under a snapshot_id. Counts match. Opening balances parsed correctly. | High |
| **T15** | Aggregate builder | §6.6 | `ledger_period_balance` populated for each month + annual. Opening + movement = closing verified per ledger. | Medium |
| **T16** | Data quality checks (DQ001–DQ016) | §7.2 | Each check implemented and tested. Injected defects (unbalanced voucher, missing ref, duplicate GUID) detected correctly. Gate logic returns correct result. | High |
| **T17** | Control totals + ingestion report | §6.7 | Report computed and matches expected golden file output. `canonical_content_hash` is deterministic. | Medium |
| **T18** | Pipeline orchestrator | §6.1 | Full `run_ingestion_pipeline()` works end-to-end with golden file. Job status progresses through all stages. Snapshot created with correct status. | High |
| **T19** | Dramatiq worker + ingest endpoint | §6.1 | POST `/uploads/{id}/ingest` queues a Dramatiq job. Worker runs pipeline. Job status queryable via API. | Medium |
| **T20** | Remaining API endpoints | §9.2 | Job status, report, issues list, issue disposition, snapshot list. All tested. | Medium |
| **T21** | Snapshot activation + diff | Plan §4.7 | `POST /snapshots/{id}/activate` deactivates previous, activates new. `GET /snapshots/{a}/diff/{b}` compares by tally_guid + alter_id. | Medium |
| **T22** | CLI commands | §10 | `audit ingest`, `audit report`, `audit issues` work against running API server. | Low |
| **T23** | Full integration test suite | §11 | Upload real Tally file → ingest → verify counts, control totals, issues, TB nets to zero. XML and JSON produce identical canonical hash. | High |
| **T24** | Benchmark harness | Plan §4.8 | Synthetic generator for 10k/100k vouchers. Benchmark: parse time, load time, peak memory, DB size recorded. | Medium |
| **T25** | Documentation + hardening | Plan §4.12 | README with setup instructions, data dictionary, ER diagram, error messages reviewed, no client data in logs. | Low |

---

## 13. Appendix: Tally Field Reference

> **NOTE**: These are the expected field names from TallyPrime XML/JSON exports.
> **VERIFY** each against the real export file before coding the adapter.
> Fields marked with `?` may not be present in all export versions.

### Company

| Tally Field | Maps To | Notes |
|---|---|---|
| `NAME` / `SMPCOMPANYNAME` | company name | |
| `GUID` | source_key | |
| `BOOKSFROM` | books_from date | YYYYMMDD |
| `STARTINGFROM` / `FROMDATE` | fy_start | YYYYMMDD |
| `ENDINGAT` / `TODATE` | fy_end | YYYYMMDD |
| `BASECURRENCYNAME` | base_currency | |
| `STATENAME` | state | |
| `INCOMETAXNUMBER` | PAN | ? |
| `GSTREGISTRATIONNUMBER` | GSTIN | ? |

### Ledger Group

| Tally Field | Maps To |
|---|---|
| `NAME` | name |
| `PARENT` | parent (name → FK) |
| `BASICGROUPISCALCULABLE` | nature hint |
| `ISREVENUE` | is_revenue |

### Ledger

| Tally Field | Maps To |
|---|---|
| `NAME` | name |
| `GUID` | source_key |
| `PARENT` | group (name → FK) |
| `OPENINGBALANCE` | parse → opening_debit/credit |
| `ISDEEMEDPOSITIVE` | input to sign conversion for opening balance |
| `INCOMETAXNUMBER` | pan |
| `PARTYGSTIN` / `GSTIN` | gstin |
| `LEDSTATENAME` | state |
| `ISBILLWISEON` | is_bill_wise |
| `CREDITPERIOD` | credit_period_days |
| `BANKDETAILS.LIST` | attrs.bank_details |
| `TAXTYPE` | attrs.tax_type |
| `DEDUCTEETYPE` | attrs.deductee_type |

### Voucher

| Tally Field | Maps To |
|---|---|
| `GUID` / `REMOTEID` | tally_guid |
| `MASTERID` | tally_master_id |
| `ALTERID` | tally_alter_id |
| `VOUCHERTYPENAME` | voucher_type (name → FK) |
| `VOUCHERNUMBER` | voucher_number |
| `DATE` | voucher_date (YYYYMMDD) |
| `EFFECTIVEDATE` | effective_date |
| `REFERENCE` | reference |
| `REFERENCEDATE` | reference_date |
| `NARRATION` | narration |
| `PARTYLEDGERNAME` | party_ledger (name → FK) |
| `ISCANCELLED` | is_cancelled |
| `ISOPTIONAL` | is_optional |
| `ISPOSTDATED` | is_post_dated |
| `ENTEREDBY` | entered_by ? |
| `ALTEREDBY` | altered_by ? |

### Voucher Ledger Entry (inside `ALLLEDGERENTRIES.LIST`)

| Tally Field | Maps To |
|---|---|
| `LEDGERNAME` | ledger (name → FK) |
| `AMOUNT` | → `convert_tally_amount()` → debit/credit |
| `ISDEEMEDPOSITIVE` | input to sign conversion |
| `BILLALLOCATIONS.LIST` | → bill_allocation rows |
| `BANKALLOCATIONS.LIST` | attrs |
| `CATEGORYALLOCATIONS.LIST` | cost_centre mapping |

### Bill Allocation (inside `BILLALLOCATIONS.LIST`)

| Tally Field | Maps To |
|---|---|
| `NAME` | bill_name |
| `BILLTYPE` | bill_type (`New Ref` → `new_ref`, `Agst Ref` → `against_ref`, `Advance` → `advance`, `On Account` → `on_account`) |
| `AMOUNT` | amount (use `convert_tally_amount` with deemed-positive from parent entry) |
| `BILLCREDITPERIOD` | credit_period_days |

### Voucher Inventory Entry (inside `ALLINVENTORYENTRIES.LIST`)

| Tally Field | Maps To |
|---|---|
| `STOCKITEMNAME` | stock_item (name → FK) |
| `ACTUALQTY` / `BILLEDQTY` | qty |
| `RATE` | rate |
| `AMOUNT` | amount |
| `GODOWNNAME` | godown |
| `BATCHNAME` | batch |

### Stock Item

| Tally Field | Maps To |
|---|---|
| `NAME` | name |
| `BASEUNITS` | unit |
| `OPENINGBALANCE` → quantity portion | opening_qty |
| `OPENINGVALUE` | opening_value |
| `HSNCODE` | hsn |
| `GSTRATE` | gst_rate_text |

---

**END OF M1 IMPLEMENTATION PLAN**

Coding agents: start at Task T1, proceed sequentially, and ensure each task's tests pass
before moving to the next. When in doubt, refer back to this document.
