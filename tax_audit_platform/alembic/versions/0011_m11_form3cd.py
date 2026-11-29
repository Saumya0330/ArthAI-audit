"""M11 Form 3CD: clause values and the assembled document (run), clause edits and report particulars (engagement), firm profile and members (firm), work tables (run).

Revision ID: 0011
Revises: 0010
"""
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

WORK = ("m11_depreciation_block", "m11_partner_40b", "m11_43b_item", "m11_43bh_item", "m11_36_1_va_item", "m11_related_party_txn", "m11_loan_listing", "m11_ratio")
TABLES = ("form3cd_clause_value", "form3cd_document", "form3cd_clause_edit", "report_particulars", "firm_member", "firm_profile", *WORK)


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE form3cd_clause_value (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        clause       TEXT NOT NULL,
        sort         INTEGER NOT NULL,
        value        JSONB,
        status       TEXT NOT NULL,
        note         TEXT,
        lineage      JSONB NOT NULL,
        used_heads   JSONB NOT NULL,
        CONSTRAINT uq_form3cd_clause_value_audit_run_id UNIQUE (audit_run_id, clause),
        CONSTRAINT ck_form3cd_clause_value_status CHECK ({_in('status', ('auto', 'needs_input', 'source_missing', 'source_stale', 'not_applicable'))})
    )""")
    op.execute("""
    CREATE TABLE form3cd_document (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        form_version TEXT NOT NULL,
        form         TEXT NOT NULL,
        document     JSONB NOT NULL,
        checksum     TEXT NOT NULL,
        CONSTRAINT uq_form3cd_document_audit_run_id UNIQUE (audit_run_id)
    )""")
    op.execute(f"""
    CREATE TABLE form3cd_clause_edit (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id           UUID NOT NULL REFERENCES firm(id),
        engagement_id     UUID NOT NULL REFERENCES engagement(id),
        clause            TEXT NOT NULL,
        version           INTEGER NOT NULL,
        is_current        BOOLEAN NOT NULL DEFAULT true,
        override_value    JSONB,
        remarks           TEXT,
        status            TEXT NOT NULL,
        reason            TEXT,
        source            TEXT NOT NULL DEFAULT 'manual',
        based_on_run_id   UUID REFERENCES audit_run(id),
        based_on_baseline TEXT,
        actor_id          UUID REFERENCES app_user(id),
        at                TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_form3cd_clause_edit_engagement_id UNIQUE (engagement_id, clause, version),
        CONSTRAINT ck_form3cd_clause_edit_status CHECK ({_in('status', ('edited', 'reviewed', 'not_applicable'))})
    )""")
    op.execute("CREATE UNIQUE INDEX uq_form3cd_clause_edit_current ON form3cd_clause_edit(engagement_id, clause) WHERE is_current")
    op.execute("""
    CREATE TABLE firm_profile (
        firm_id    UUID PRIMARY KEY REFERENCES firm(id),
        firm_name  TEXT NOT NULL,
        frn        TEXT,
        address    JSONB,
        updated_at TIMESTAMPTZ
    )""")
    op.execute("""
    CREATE TABLE firm_member (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        name          TEXT NOT NULL,
        membership_no TEXT,
        is_partner    BOOLEAN NOT NULL DEFAULT false,
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE INDEX ix_firm_member_firm ON firm_member(firm_id)")
    op.execute("""
    CREATE TABLE report_particulars (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id           UUID NOT NULL REFERENCES firm(id),
        engagement_id     UUID NOT NULL REFERENCES engagement(id),
        version           INTEGER NOT NULL,
        is_current        BOOLEAN NOT NULL DEFAULT true,
        form              TEXT,
        signing_member_id UUID REFERENCES firm_member(id),
        place             TEXT,
        report_date       DATE,
        udin              TEXT,
        observations      JSONB NOT NULL,
        other_law         JSONB,
        other_auditor     JSONB,
        actor_id          UUID REFERENCES app_user(id),
        at                TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_report_particulars_engagement_id UNIQUE (engagement_id, version),
        CONSTRAINT ck_report_particulars_form CHECK (form IS NULL OR form IN ('3CA', '3CB'))
    )""")
    op.execute("CREATE UNIQUE INDEX uq_report_particulars_current ON report_particulars(engagement_id) WHERE is_current")
    for name in WORK:
        op.execute(f"""
        CREATE TABLE {name} (
            id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            firm_id      UUID NOT NULL REFERENCES firm(id),
            audit_run_id UUID NOT NULL REFERENCES audit_run(id),
            key          TEXT NOT NULL,
            data         JSONB NOT NULL
        )""")
        op.execute(f"CREATE INDEX ix_{name}_run ON {name}(audit_run_id, key)")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
