"""M12 review, sign-off and exports: review_signoff, review_note, export_job, export_artifact.

Revision ID: 0012
Revises: 0011
"""
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

TABLES = ("export_artifact", "export_job", "review_note", "review_signoff")


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def upgrade() -> None:
    op.execute(f"""
    CREATE TABLE review_signoff (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id            UUID NOT NULL REFERENCES firm(id),
        engagement_id      UUID NOT NULL REFERENCES engagement(id),
        scope              TEXT NOT NULL,
        stage_key          TEXT,
        audit_run_id       UUID REFERENCES audit_run(id),
        prepared_by        UUID REFERENCES app_user(id),
        prepared_at        TIMESTAMPTZ,
        reviewed_by        UUID REFERENCES app_user(id),
        reviewed_at        TIMESTAMPTZ,
        partner_signed_by  UUID REFERENCES app_user(id),
        partner_signed_at  TIMESTAMPTZ,
        pins               JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        status             TEXT NOT NULL,
        invalidated_reason TEXT,
        note               TEXT,
        is_current         BOOLEAN NOT NULL DEFAULT true,
        created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_review_signoff_scope CHECK ({_in('scope', ('stage', 'engagement'))}),
        CONSTRAINT ck_review_signoff_status CHECK ({_in('status', ('prepared', 'reviewed', 'signed', 'invalidated'))})
    )""")
    op.execute("CREATE UNIQUE INDEX uq_review_signoff_current ON review_signoff (engagement_id, scope, COALESCE(stage_key, '')) WHERE is_current")
    op.execute("""
    CREATE TABLE review_note (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        engagement_id UUID NOT NULL REFERENCES engagement(id),
        object_type   TEXT NOT NULL,
        object_id     TEXT NOT NULL,
        thread_id     UUID NOT NULL,
        text          TEXT NOT NULL,
        author_id     UUID REFERENCES app_user(id),
        assignee_id   UUID REFERENCES app_user(id),
        status        TEXT NOT NULL DEFAULT 'open',
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_review_note_status CHECK (status IN ('open', 'answered', 'cleared'))
    )""")
    op.execute("CREATE INDEX ix_review_note_engagement ON review_note (engagement_id, thread_id)")
    op.execute(f"""
    CREATE TABLE export_job (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id           UUID NOT NULL REFERENCES firm(id),
        engagement_id     UUID NOT NULL REFERENCES engagement(id),
        type              TEXT NOT NULL,
        options           JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        pins              JSONB NOT NULL DEFAULT '{{}}'::jsonb,
        is_draft          BOOLEAN NOT NULL DEFAULT false,
        status            TEXT NOT NULL DEFAULT 'queued',
        error             TEXT,
        validation_report JSONB,
        requested_by      UUID REFERENCES app_user(id),
        queued_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
        started_at        TIMESTAMPTZ,
        finished_at       TIMESTAMPTZ,
        CONSTRAINT ck_export_job_status CHECK ({_in('status', ('queued', 'running', 'completed', 'failed'))})
    )""")
    op.execute("CREATE INDEX ix_export_job_engagement ON export_job (engagement_id, queued_at)")
    op.execute("""
    CREATE TABLE export_artifact (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id          UUID NOT NULL REFERENCES firm(id),
        export_job_id    UUID NOT NULL REFERENCES export_job(id),
        source_file_id   UUID NOT NULL REFERENCES source_file(id),
        filename         TEXT NOT NULL,
        media_type       TEXT NOT NULL,
        content_checksum TEXT NOT NULL,
        size_bytes       BIGINT NOT NULL,
        manifest         JSONB NOT NULL,
        superseded       BOOLEAN NOT NULL DEFAULT false,
        created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE INDEX ix_export_artifact_job ON export_artifact (export_job_id)")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
