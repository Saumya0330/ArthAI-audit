"""M9 GST: portal files and documents (engagement level), match decisions, and the run outputs of stage m9.gst.

Revision ID: 0009
Revises: 0008
"""
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

TABLES = ("m9_clause44", "m9_summary", "m9_match", "m9_books_gst_doc", "m9_match_decision", "portal_document", "portal_file")


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE portal_file (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id        UUID NOT NULL REFERENCES firm(id),
        engagement_id  UUID NOT NULL REFERENCES engagement(id),
        source_file_id UUID NOT NULL REFERENCES source_file(id),
        kind           TEXT NOT NULL,
        gstin          TEXT,
        period         TEXT,
        format         TEXT,
        status         TEXT NOT NULL,
        is_current     BOOLEAN NOT NULL DEFAULT true,
        parser_version TEXT NOT NULL,
        row_counts     JSONB NOT NULL,
        error          TEXT,
        uploaded_by    UUID REFERENCES app_user(id),
        created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_portal_file_kind CHECK ({_in('kind', ('gstr2b', 'gstr2a', 'gstr1', 'gstr3b'))}),
        CONSTRAINT ck_portal_file_status CHECK ({_in('status', ('parsed', 'failed', 'superseded'))})
    )""")
    op.execute("CREATE INDEX ix_portal_file_engagement ON portal_file(engagement_id, kind, period)")
    op.execute(f"""
    CREATE TABLE portal_document (
        id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id                 UUID NOT NULL REFERENCES firm(id),
        engagement_id           UUID NOT NULL REFERENCES engagement(id),
        portal_file_id          UUID NOT NULL REFERENCES portal_file(id),
        kind                    TEXT NOT NULL,
        gstin                   TEXT,
        period                  TEXT,
        section                 TEXT NOT NULL,
        counterparty_gstin      TEXT,
        counterparty_name       TEXT,
        doc_type                TEXT NOT NULL,
        doc_no                  TEXT,
        doc_no_norm             TEXT,
        doc_date                DATE,
        value                   NUMERIC(18,2),
        taxable_value           NUMERIC(18,2) NOT NULL,
        igst                    NUMERIC(18,2) NOT NULL,
        cgst                    NUMERIC(18,2) NOT NULL,
        sgst                    NUMERIC(18,2) NOT NULL,
        cess                    NUMERIC(18,2) NOT NULL,
        place_of_supply         TEXT,
        reverse_charge          BOOLEAN,
        itc_available           BOOLEAN,
        itc_unavailable_reason  TEXT,
        supplier_filing_period  TEXT,
        amended_from            TEXT,
        superseded_by           UUID REFERENCES portal_document(id),
        raw                     JSONB NOT NULL,
        CONSTRAINT ck_portal_document_doc_type CHECK ({_in('doc_type', ('invoice', 'credit_note', 'debit_note'))})
    )""")
    op.execute("CREATE INDEX ix_portal_document_file ON portal_document(portal_file_id, section)")
    op.execute("CREATE INDEX ix_portal_document_match ON portal_document(engagement_id, kind, gstin, counterparty_gstin)")
    op.execute(f"""
    CREATE TABLE m9_match_decision (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        engagement_id UUID NOT NULL REFERENCES engagement(id),
        kind          TEXT NOT NULL,
        books_key     TEXT NOT NULL,
        portal_key    TEXT NOT NULL,
        decision      TEXT NOT NULL,
        note          TEXT,
        actor_id      UUID REFERENCES app_user(id),
        at            TIMESTAMPTZ NOT NULL DEFAULT now(),
        is_current    BOOLEAN NOT NULL DEFAULT true,
        CONSTRAINT ck_m9_match_decision_kind CHECK ({_in('kind', ('itc', 'outward'))}),
        CONSTRAINT ck_m9_match_decision_decision CHECK ({_in('decision', ('accept', 'reject'))})
    )""")
    op.execute("CREATE UNIQUE INDEX uq_m9_match_decision_current ON m9_match_decision(engagement_id, kind, books_key, portal_key) WHERE is_current")
    op.execute(f"""
    CREATE TABLE m9_books_gst_doc (
        id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id                 UUID NOT NULL REFERENCES firm(id),
        audit_run_id            UUID NOT NULL REFERENCES audit_run(id),
        voucher_id              UUID NOT NULL REFERENCES voucher(id),
        voucher_key             TEXT NOT NULL,
        direction               TEXT NOT NULL,
        party_ledger_key        TEXT,
        party_name              TEXT,
        party_gstin             TEXT,
        party_registration_type TEXT,
        doc_type                TEXT NOT NULL,
        doc_no                  TEXT,
        doc_no_norm             TEXT,
        doc_no_is_fallback      BOOLEAN NOT NULL,
        doc_date                DATE NOT NULL,
        voucher_date            DATE NOT NULL,
        taxable_value           NUMERIC(18,2) NOT NULL,
        igst                    NUMERIC(18,2) NOT NULL,
        cgst                    NUMERIC(18,2) NOT NULL,
        sgst                    NUMERIC(18,2) NOT NULL,
        cess                    NUMERIC(18,2) NOT NULL,
        rcm_tax                 NUMERIC(18,2) NOT NULL,
        expense_ledgers         JSONB NOT NULL,
        narration               TEXT,
        CONSTRAINT ck_m9_books_gst_doc_direction CHECK ({_in('direction', ('inward', 'outward'))}),
        CONSTRAINT ck_m9_books_gst_doc_doc_type CHECK ({_in('doc_type', ('invoice', 'credit_note', 'debit_note'))})
    )""")
    op.execute("CREATE INDEX ix_m9_books_gst_doc_run ON m9_books_gst_doc(audit_run_id, direction, party_gstin)")
    op.execute(f"""
    CREATE TABLE m9_match (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id            UUID NOT NULL REFERENCES firm(id),
        audit_run_id       UUID NOT NULL REFERENCES audit_run(id),
        kind               TEXT NOT NULL,
        gstin              TEXT,
        books_doc_id       UUID REFERENCES m9_books_gst_doc(id),
        portal_document_id UUID REFERENCES portal_document(id),
        books_key          TEXT,
        portal_key         TEXT,
        tier               TEXT,
        bucket             TEXT NOT NULL,
        differences        JSONB NOT NULL,
        decision_applied   TEXT,
        summary            JSONB NOT NULL,
        CONSTRAINT ck_m9_match_kind CHECK ({_in('kind', ('itc', 'outward'))}),
        CONSTRAINT ck_m9_match_bucket CHECK ({_in('bucket', ('matched', 'matched_with_differences', 'probable', 'only_in_books', 'only_in_portal'))})
    )""")
    op.execute("CREATE INDEX ix_m9_match_run ON m9_match(audit_run_id, kind, bucket)")
    op.execute("""
    CREATE TABLE m9_summary (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        scope        TEXT NOT NULL,
        period       TEXT NOT NULL,
        gstin        TEXT,
        rows         JSONB NOT NULL,
        sources      JSONB NOT NULL
    )""")
    op.execute("CREATE INDEX ix_m9_summary_run ON m9_summary(audit_run_id, scope, period)")
    op.execute("""
    CREATE TABLE m9_clause44 (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        row_type     TEXT NOT NULL,
        key          TEXT NOT NULL,
        data         JSONB NOT NULL
    )""")
    op.execute("CREATE INDEX ix_m9_clause44_run ON m9_clause44(audit_run_id, row_type)")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
