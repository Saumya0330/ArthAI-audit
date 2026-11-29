"""M8 financial statements: the audit-adjustment register, the statement / note / tie-out output tables and the suggestion kind 'fs_adjustment'.

Revision ID: 0008
Revises: 0007
"""
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_KINDS_BEFORE = ("ledger_mapping", "tax_tag", "finding_lead", "query_plan", "draft_text", "triage_rank", "py_ledger_link", "party_attribute")
_KINDS_AFTER = _KINDS_BEFORE + ("fs_adjustment",)


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _replace_kind_check(kinds) -> None:
    op.execute("ALTER TABLE suggestion DROP CONSTRAINT IF EXISTS ck_suggestion_kind")
    op.execute(f"ALTER TABLE suggestion ADD CONSTRAINT ck_suggestion_kind CHECK ({_in('kind', kinds)})")


def upgrade() -> None:
    _replace_kind_check(_KINDS_AFTER)
    op.execute(f"""
    CREATE TABLE fs_adjustment (
        id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id             UUID NOT NULL REFERENCES firm(id),
        engagement_id       UUID NOT NULL REFERENCES engagement(id),
        adj_no              INTEGER NOT NULL,
        type                TEXT NOT NULL,
        description         TEXT NOT NULL,
        lines               JSONB NOT NULL,
        reason              TEXT,
        source_finding_id   UUID REFERENCES finding(id),
        status              TEXT NOT NULL DEFAULT 'proposed',
        client_acknowledged BOOLEAN NOT NULL DEFAULT false,
        decision_note       TEXT,
        created_by          UUID REFERENCES app_user(id),
        decided_by          UUID REFERENCES app_user(id),
        decided_at          TIMESTAMPTZ,
        version             INTEGER NOT NULL DEFAULT 1,
        is_current          BOOLEAN NOT NULL DEFAULT true,
        created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_fs_adjustment_engagement_id UNIQUE (engagement_id, adj_no, version),
        CONSTRAINT ck_fs_adjustment_type CHECK ({_in('type', ('reclassification', 'adjustment'))}),
        CONSTRAINT ck_fs_adjustment_status CHECK ({_in('status', ('proposed', 'accepted', 'rejected'))})
    )""")
    op.execute("CREATE UNIQUE INDEX uq_fs_adjustment_current ON fs_adjustment(engagement_id, adj_no) WHERE is_current")
    op.execute(f"""
    CREATE TABLE m8_statement_line (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id          UUID NOT NULL REFERENCES firm(id),
        audit_run_id     UUID NOT NULL REFERENCES audit_run(id),
        statement        TEXT NOT NULL,
        line_code        TEXT NOT NULL,
        label            TEXT NOT NULL,
        level            INTEGER NOT NULL,
        note_ref         TEXT,
        current_amount   NUMERIC(18,2) NOT NULL,
        previous_amount  NUMERIC(18,2),
        current_rounded  NUMERIC(18,2) NOT NULL,
        previous_rounded NUMERIC(18,2),
        sort             INTEGER NOT NULL,
        is_total         BOOLEAN NOT NULL,
        sign             INTEGER NOT NULL,
        components       JSONB NOT NULL,
        CONSTRAINT ck_m8_statement_line_statement CHECK ({_in('statement', ('BS', 'PL'))})
    )""")
    op.execute("CREATE INDEX ix_m8_statement_line_run ON m8_statement_line(audit_run_id, statement, sort)")
    op.execute("""
    CREATE TABLE m8_note (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id            UUID NOT NULL REFERENCES firm(id),
        audit_run_id       UUID NOT NULL REFERENCES audit_run(id),
        note_code          TEXT NOT NULL,
        note_no            INTEGER,
        title              TEXT NOT NULL,
        content            JSONB NOT NULL,
        text               TEXT,
        suppressed         BOOLEAN NOT NULL,
        suppression_reason TEXT,
        sort               INTEGER NOT NULL
    )""")
    op.execute("CREATE INDEX ix_m8_note_run ON m8_note(audit_run_id, sort)")
    op.execute("""
    CREATE TABLE m8_tie_out (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id      UUID NOT NULL REFERENCES firm(id),
        audit_run_id UUID NOT NULL REFERENCES audit_run(id),
        check_code   TEXT NOT NULL,
        expected     NUMERIC(18,2) NOT NULL,
        actual       NUMERIC(18,2) NOT NULL,
        difference   NUMERIC(18,2) NOT NULL,
        ok           BOOLEAN NOT NULL,
        detail       JSONB NOT NULL
    )""")
    op.execute("CREATE INDEX ix_m8_tie_out_run ON m8_tie_out(audit_run_id, check_code)")


def downgrade() -> None:
    for table in ("m8_tie_out", "m8_note", "m8_statement_line", "fs_adjustment"):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DELETE FROM suggestion WHERE kind = 'fs_adjustment'")
    _replace_kind_check(_KINDS_BEFORE)
