"""M1 initial schema (plan §3.1).

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

# Tables in FK-dependency order. Downgrade drops them in reverse.
_UPGRADE_STATEMENTS = [
    # ---------------- TENANCY & ENGAGEMENT ----------------
    """
    CREATE TABLE firm (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        name            TEXT NOT NULL,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """
    CREATE TABLE app_user (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        email           TEXT NOT NULL,
        role            TEXT NOT NULL DEFAULT 'auditor',
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (firm_id, email)
    )""",
    """
    CREATE TABLE client (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        name            TEXT NOT NULL,
        pan             TEXT,
        constitution    TEXT,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    """
    CREATE TABLE engagement (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        client_id       UUID NOT NULL REFERENCES client(id),
        fy_start        DATE NOT NULL,
        fy_end          DATE NOT NULL,
        assessment_year TEXT NOT NULL,
        status          TEXT NOT NULL DEFAULT 'active',
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
    )""",
    # ---------------- SOURCE & INGESTION TRACKING ----------------
    """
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
    )""",
    """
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
    )""",
    """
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
    )""",
    """
    CREATE TABLE data_snapshot (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        engagement_id   UUID NOT NULL REFERENCES engagement(id),
        job_id          UUID NOT NULL REFERENCES ingestion_job(id),
        snapshot_no     INTEGER NOT NULL,
        is_active       BOOLEAN NOT NULL DEFAULT false,
        status          TEXT NOT NULL DEFAULT 'building',
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (engagement_id, snapshot_no)
    )""",
    # Safety net beyond the v1 DDL: one active snapshot per engagement.
    "CREATE UNIQUE INDEX uq_data_snapshot_one_active ON data_snapshot(engagement_id) WHERE is_active",
    """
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
    )""",
    "CREATE INDEX idx_source_record_job_type_seq ON source_record(job_id, record_type, source_seq)",
    """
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
    )""",
    "CREATE INDEX ix_ingestion_issue_job_id ON ingestion_issue(job_id)",
    # ---------------- CANONICAL DOMAIN TABLES ----------------
    """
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
    )""",
    "CREATE INDEX idx_lg_snapshot_namekey ON ledger_group(snapshot_id, name_key)",
    """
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
    )""",
    "CREATE INDEX idx_ledger_snapshot_namekey ON ledger(snapshot_id, name_key)",
    """
    CREATE TABLE cost_centre (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
        name              TEXT NOT NULL,
        parent_id         UUID REFERENCES cost_centre(id)
    )""",
    """
    CREATE TABLE voucher_type (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        snapshot_id       UUID NOT NULL REFERENCES data_snapshot(id),
        name              TEXT NOT NULL,
        base_type         TEXT NOT NULL
    )""",
    """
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
    )""",
    "CREATE INDEX idx_voucher_snapshot_date ON voucher(snapshot_id, voucher_date)",
    "CREATE INDEX idx_voucher_snapshot_type_number ON voucher(snapshot_id, voucher_type_id, voucher_number)",
    """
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
    )""",
    "CREATE INDEX idx_vl_voucher ON voucher_line(voucher_id)",
    "CREATE INDEX idx_vl_ledger ON voucher_line(ledger_id)",
    """
    CREATE TABLE bill_allocation (
        id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        voucher_line_id     UUID NOT NULL REFERENCES voucher_line(id),
        bill_name           TEXT NOT NULL,
        bill_type           TEXT NOT NULL,
        amount              NUMERIC(18,2) NOT NULL,
        credit_period_days  INTEGER
    )""",
    """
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
    )""",
    """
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
    )""",
    # ---------------- AGGREGATES ----------------
    """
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
    )""",
    # ---------------- AUDIT TRAIL ----------------
    """
    CREATE TABLE audit_event (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        actor_id        UUID REFERENCES app_user(id),
        action          TEXT NOT NULL,
        object_type     TEXT NOT NULL,
        object_id       UUID,
        at              TIMESTAMPTZ NOT NULL DEFAULT now(),
        detail          JSONB
    )""",
]

_TABLES_IN_CREATE_ORDER = [
    "firm", "app_user", "client", "engagement", "source_file", "ingestion_job",
    "ingestion_chunk", "data_snapshot", "source_record", "ingestion_issue",
    "ledger_group", "ledger", "cost_centre", "voucher_type", "voucher",
    "voucher_line", "bill_allocation", "stock_item", "voucher_inventory_line",
    "ledger_period_balance", "audit_event",
]


def upgrade() -> None:
    for stmt in _UPGRADE_STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    for table in reversed(_TABLES_IN_CREATE_ORDER):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
