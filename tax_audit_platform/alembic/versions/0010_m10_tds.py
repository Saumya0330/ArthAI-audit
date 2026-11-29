"""M10 TDS: engagement-level 26AS / AIS files and entries, and the run outputs of stages m10.tds and m10.credits.

Revision ID: 0010
Revises: 0009
"""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

TABLES = ("m10_credit_recon", "m10_clause34", "m10_deposit", "m10_payee_section", "m10_deduction_event", "tds_portal_entry", "tds_portal_file")


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE tds_portal_file (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        engagement_id   UUID NOT NULL REFERENCES engagement(id),
        source_file_id  UUID NOT NULL REFERENCES source_file(id),
        kind            TEXT NOT NULL,
        pan             TEXT,
        assessment_year TEXT,
        format          TEXT,
        status          TEXT NOT NULL,
        is_current      BOOLEAN NOT NULL DEFAULT true,
        parser_version  TEXT NOT NULL,
        row_counts      JSONB NOT NULL,
        error           TEXT,
        uploaded_by     UUID REFERENCES app_user(id),
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_tds_portal_file_kind CHECK ({_in('kind', ('26as', 'ais'))}),
        CONSTRAINT ck_tds_portal_file_status CHECK ({_in('status', ('parsed', 'failed', 'superseded'))})
    )""")
    op.execute("CREATE INDEX ix_tds_portal_file_engagement ON tds_portal_file(engagement_id, kind)")
    op.execute("""
    CREATE TABLE tds_portal_entry (
        id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id              UUID NOT NULL REFERENCES firm(id),
        engagement_id        UUID NOT NULL REFERENCES engagement(id),
        tds_portal_file_id   UUID NOT NULL REFERENCES tds_portal_file(id),
        kind                 TEXT NOT NULL,
        deductor_tan         TEXT,
        deductor_name        TEXT,
        section              TEXT,
        transaction_date     DATE,
        amount_paid_credited NUMERIC(18,2) NOT NULL,
        tds_deposited        NUMERIC(18,2) NOT NULL,
        status               TEXT,
        quarter              TEXT,
        raw                  JSONB NOT NULL
    )""")
    op.execute("CREATE INDEX ix_tds_portal_entry_file ON tds_portal_entry(tds_portal_file_id)")
    op.execute("CREATE INDEX ix_tds_portal_entry_deductor ON tds_portal_entry(engagement_id, deductor_tan)")
    op.execute(f"""
    CREATE TABLE m10_deduction_event (
        id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id              UUID NOT NULL REFERENCES firm(id),
        audit_run_id         UUID NOT NULL REFERENCES audit_run(id),
        payee_key            TEXT NOT NULL,
        payee_name           TEXT NOT NULL,
        section              TEXT NOT NULL,
        event_type           TEXT NOT NULL,
        voucher_id           UUID NOT NULL REFERENCES voucher(id),
        voucher_key          TEXT NOT NULL,
        event_date           DATE NOT NULL,
        base_amount          NUMERIC(18,2) NOT NULL,
        deductible_base      NUMERIC(18,2) NOT NULL,
        rate_pct             NUMERIC(18,2),
        expected_tds         NUMERIC(18,2) NOT NULL,
        tds_deducted         NUMERIC(18,2) NOT NULL,
        deducted_on          DATE,
        allocation_estimated BOOLEAN NOT NULL,
        detail               JSONB NOT NULL,
        CONSTRAINT ck_m10_deduction_event_event_type CHECK ({_in('event_type', ('credit', 'payment'))})
    )""")
    op.execute("CREATE INDEX ix_m10_event_run ON m10_deduction_event(audit_run_id, payee_key, section)")
    op.execute(f"""
    CREATE TABLE m10_payee_section (
        id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id                UUID NOT NULL REFERENCES firm(id),
        audit_run_id           UUID NOT NULL REFERENCES audit_run(id),
        payee_key              TEXT NOT NULL,
        payee_name             TEXT NOT NULL,
        pan                    TEXT,
        deductee_type          TEXT NOT NULL,
        section                TEXT NOT NULL,
        applicability          TEXT NOT NULL,
        base_total             NUMERIC(18,2) NOT NULL,
        deductible_base        NUMERIC(18,2) NOT NULL,
        threshold_basis        TEXT,
        expected_tds           NUMERIC(18,2) NOT NULL,
        deducted_tds           NUMERIC(18,2) NOT NULL,
        short_tds              NUMERIC(18,2) NOT NULL,
        not_deducted_tds       NUMERIC(18,2) NOT NULL,
        excess_tds             NUMERIC(18,2) NOT NULL,
        deposited_tds          NUMERIC(18,2) NOT NULL,
        max_deposit_delay_days INTEGER NOT NULL,
        interest_estimate      NUMERIC(18,2) NOT NULL,
        lead_base_40a          NUMERIC(18,2) NOT NULL,
        lead_amount_40a        NUMERIC(18,2) NOT NULL,
        flags                  JSONB NOT NULL,
        CONSTRAINT ck_m10_payee_section_applicability CHECK ({_in('applicability', ('applicable', 'below_threshold', 'not_applicable_entity', 'nil_declared', 'overseas_review'))})
    )""")
    op.execute("CREATE INDEX ix_m10_payee_section_run ON m10_payee_section(audit_run_id, section, payee_key)")
    op.execute(f"""
    CREATE TABLE m10_deposit (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        month        TEXT NOT NULL,
        section      TEXT,
        amount       NUMERIC(18,2) NOT NULL,
        paid_on      DATE NOT NULL,
        source       TEXT NOT NULL,
        challan_no   TEXT,
        detail       JSONB NOT NULL,
        CONSTRAINT ck_m10_deposit_source CHECK ({_in('source', ('books', 'input'))})
    )""")
    op.execute("CREATE INDEX ix_m10_deposit_run ON m10_deposit(audit_run_id, month)")
    op.execute(f"""
    CREATE TABLE m10_clause34 (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        row_type     TEXT NOT NULL,
        key          TEXT NOT NULL,
        data         JSONB NOT NULL,
        CONSTRAINT ck_m10_clause34_row_type CHECK ({_in('row_type', ('34a', '34b', '34c'))})
    )""")
    op.execute("CREATE INDEX ix_m10_clause34_run ON m10_clause34(audit_run_id, row_type)")
    op.execute(f"""
    CREATE TABLE m10_credit_recon (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        audit_run_id  UUID NOT NULL REFERENCES audit_run(id),
        deductor_key  TEXT NOT NULL,
        deductor_name TEXT,
        bucket        TEXT NOT NULL,
        books         JSONB NOT NULL,
        portal        JSONB NOT NULL,
        differences   JSONB NOT NULL,
        CONSTRAINT ck_m10_credit_recon_bucket CHECK ({_in('bucket', ('matched', 'variance', 'books_only', '26as_only'))})
    )""")
    op.execute("CREATE INDEX ix_m10_credit_recon_run ON m10_credit_recon(audit_run_id, bucket)")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
