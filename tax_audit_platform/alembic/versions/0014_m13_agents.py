"""M13 agent layer: firm_ai_settings, llm_call, llm_result_cache, agent_run, query_plan.

The plan names this migration 0013; 0013 was taken by the report options column, so it is 0014.

Revision ID: 0014
Revises: 0013
"""
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TABLES = ("query_plan", "agent_run", "llm_result_cache", "llm_call", "firm_ai_settings")


def upgrade() -> None:
    op.execute("""
    CREATE TABLE firm_ai_settings (
        firm_id            UUID PRIMARY KEY REFERENCES firm(id),
        enabled            BOOLEAN NOT NULL DEFAULT false,
        use_firm_history   BOOLEAN NOT NULL DEFAULT false,
        allow_party_names  BOOLEAN NOT NULL DEFAULT true,
        debug_capture      BOOLEAN NOT NULL DEFAULT false,
        monthly_budget_usd NUMERIC(12,2),
        style_guide        TEXT,
        alias_flags        JSONB NOT NULL DEFAULT '{}'::jsonb,
        updated_at         TIMESTAMPTZ
    )""")
    op.execute("""
    CREATE TABLE llm_call (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id        UUID NOT NULL REFERENCES firm(id),
        engagement_id  UUID REFERENCES engagement(id),
        alias          TEXT NOT NULL,
        provider       TEXT NOT NULL,
        model_id       TEXT NOT NULL,
        prompt_version TEXT,
        inputs_digest  TEXT,
        input_tokens   INTEGER NOT NULL DEFAULT 0,
        output_tokens  INTEGER NOT NULL DEFAULT 0,
        cache_tokens   INTEGER NOT NULL DEFAULT 0,
        cost_usd       NUMERIC(12,6) NOT NULL DEFAULT 0,
        latency_ms     INTEGER NOT NULL DEFAULT 0,
        stop_reason    TEXT,
        request_id     TEXT,
        fallback_used  BOOLEAN NOT NULL DEFAULT false,
        outcome        TEXT NOT NULL DEFAULT 'ok',
        purpose        TEXT,
        created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE INDEX ix_llm_call_firm_created ON llm_call (firm_id, created_at)")
    op.execute("""
    CREATE TABLE llm_result_cache (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id        UUID NOT NULL REFERENCES firm(id),
        task           TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        inputs_digest  TEXT NOT NULL,
        result         JSONB NOT NULL,
        created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_llm_result_cache_key UNIQUE (firm_id, task, prompt_version, inputs_digest)
    )""")
    op.execute("""
    CREATE TABLE agent_run (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id          UUID NOT NULL REFERENCES firm(id),
        engagement_id    UUID NOT NULL REFERENCES engagement(id),
        alias            TEXT NOT NULL,
        trigger          TEXT NOT NULL DEFAULT 'manual',
        scope            JSONB NOT NULL DEFAULT '{}'::jsonb,
        status           TEXT NOT NULL DEFAULT 'queued' CONSTRAINT ck_agent_run_status CHECK (status IN ('queued', 'running', 'completed', 'failed')),
        suggestion_count INTEGER NOT NULL DEFAULT 0,
        llm_call_ids     JSONB NOT NULL DEFAULT '[]'::jsonb,
        notes            JSONB NOT NULL DEFAULT '[]'::jsonb,
        error            TEXT,
        actor_id         UUID REFERENCES app_user(id),
        created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
        finished_at      TIMESTAMPTZ
    )""")
    op.execute("CREATE INDEX ix_agent_run_engagement ON agent_run (engagement_id, created_at)")
    op.execute("""
    CREATE TABLE query_plan (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        engagement_id UUID NOT NULL REFERENCES engagement(id),
        question      TEXT NOT NULL,
        plan          JSONB NOT NULL,
        validation    JSONB NOT NULL,
        stats         JSONB,
        result_digest TEXT,
        saved_name    TEXT,
        snapshot_id   UUID REFERENCES data_snapshot(id),
        actor_id      UUID REFERENCES app_user(id),
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE INDEX ix_query_plan_engagement ON query_plan (engagement_id, created_at)")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
