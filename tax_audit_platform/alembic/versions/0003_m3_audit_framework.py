"""M3 audit run framework: rule packs, params, law refs, inputs, runs, findings, suggestions.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


# Frozen copies of the enumerations (a migration must not change when app code does).
RUN_STATUSES = ("queued", "running", "completed", "partial", "failed", "cancelled")
STAGE_STATUSES = ("pending", "running", "completed", "failed", "skipped")
SEVERITIES = ("high", "medium", "low", "info")
FINDING_STATUSES = ("open", "investigating", "escalated", "closed")
CONCLUSIONS = ("no_exception", "exception_reportable", "exception_not_reportable")
EVENT_TYPES = ("created", "carried_forward", "status_changed", "comment", "assigned", "reconfirmation_required")
EVIDENCE_TYPES = ("voucher", "voucher_line", "ledger", "ledger_group", "source_record", "portal_record",
                  "engagement_input", "fs_line", "stage_output")
PARAM_TYPES = ("money", "integer", "percent", "days", "date", "boolean", "text", "enum", "list", "table")
INPUT_TYPES = ("text", "enum", "boolean", "money", "date", "table", "file")
SOURCE_TYPES = ("act", "rule", "notification", "circular", "icai_gn", "sa", "as", "secondary")
SUGGESTION_KINDS = ("ledger_mapping", "tax_tag", "finding_lead", "query_plan", "draft_text", "triage_rank")
SUGGESTION_STATUSES = ("pending", "accepted", "rejected", "superseded", "expired")
VERIFIER_STATUSES = ("not_required", "passed", "failed")

_TABLES = [
    "suggestion", "finding_event", "finding_evidence", "finding", "audit_run_stage", "audit_run",
    "engagement_input_value", "input_definition", "law_reference", "rule_param", "rule_pack",
]  # drop order (children first)


def upgrade() -> None:
    op.execute("ALTER TABLE engagement ADD COLUMN status_changed_at TIMESTAMPTZ")

    op.execute(f"""
    CREATE TABLE rule_pack (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        pack_id           TEXT NOT NULL,
        version           TEXT NOT NULL,
        title             TEXT NOT NULL,
        supported_fy_from DATE NOT NULL,
        supported_fy_to   DATE NOT NULL,
        checksum          TEXT NOT NULL,
        review_status     TEXT NOT NULL DEFAULT 'draft',
        release_notes     JSONB,
        loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_rule_pack_pack_id UNIQUE (pack_id, version),
        CONSTRAINT ck_rule_pack_review_status CHECK ({_in('review_status', ('draft', 'ca_reviewed'))})
    )""")
    op.execute(f"""
    CREATE TABLE rule_param (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        rule_pack_id  UUID NOT NULL REFERENCES rule_pack(id),
        key           TEXT NOT NULL,
        type          TEXT NOT NULL,
        scope         TEXT NOT NULL,
        value         JSONB NOT NULL,
        effective_from DATE NOT NULL,
        effective_to  DATE,
        citations     TEXT[] NOT NULL DEFAULT '{{}}',
        verify_status TEXT NOT NULL DEFAULT 'unverified',
        description   TEXT,
        CONSTRAINT ck_rule_param_type CHECK ({_in('type', PARAM_TYPES)}),
        CONSTRAINT ck_rule_param_scope CHECK ({_in('scope', ('fy', 'transaction_date'))}),
        CONSTRAINT ck_rule_param_verify_status CHECK ({_in('verify_status', ('unverified', 'ca_reviewed'))})
    )""")
    op.execute("CREATE INDEX ix_rule_param_pack_key ON rule_param(rule_pack_id, key)")
    op.execute(f"""
    CREATE TABLE law_reference (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        ref_id         TEXT NOT NULL,
        source_type    TEXT NOT NULL,
        authority_level INTEGER NOT NULL,
        title          TEXT NOT NULL,
        citation_text  TEXT NOT NULL,
        summary        TEXT,
        url            TEXT,
        effective_from DATE,
        effective_to   DATE,
        version        TEXT NOT NULL DEFAULT '1',
        search_tsv     TSVECTOR,
        CONSTRAINT uq_law_reference_ref_id UNIQUE (ref_id, version),
        CONSTRAINT ck_law_reference_source_type CHECK ({_in('source_type', SOURCE_TYPES)}),
        CONSTRAINT ck_law_reference_authority_level CHECK (authority_level BETWEEN 1 AND 4)
    )""")
    op.execute("CREATE INDEX ix_law_reference_search ON law_reference USING gin (search_tsv)")
    op.execute(f"""
    CREATE TABLE input_definition (
        id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        rule_pack_id            UUID NOT NULL REFERENCES rule_pack(id),
        key                     TEXT NOT NULL,
        label                   TEXT NOT NULL,
        type                    TEXT NOT NULL,
        options                 JSONB,
        table_columns           JSONB,
        "default"               JSONB,
        applies_to_constitutions TEXT[],
        required_for_stages     TEXT[] NOT NULL DEFAULT '{{}}',
        help                    TEXT,
        citations               TEXT[] NOT NULL DEFAULT '{{}}',
        CONSTRAINT uq_input_definition_rule_pack_id UNIQUE (rule_pack_id, key),
        CONSTRAINT ck_input_definition_type CHECK ({_in('type', INPUT_TYPES)})
    )""")
    op.execute("""
    CREATE TABLE engagement_input_value (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        engagement_id UUID NOT NULL REFERENCES engagement(id),
        key           TEXT NOT NULL,
        value         JSONB,
        file_id       UUID REFERENCES source_file(id),
        version       INTEGER NOT NULL,
        is_current    BOOLEAN NOT NULL DEFAULT true,
        note          TEXT,
        entered_by    UUID REFERENCES app_user(id),
        entered_at    TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("CREATE UNIQUE INDEX uq_engagement_input_current ON engagement_input_value(engagement_id, key) WHERE is_current")

    op.execute(f"""
    CREATE TABLE audit_run (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id            UUID NOT NULL REFERENCES firm(id),
        engagement_id      UUID NOT NULL REFERENCES engagement(id),
        snapshot_id        UUID NOT NULL REFERENCES data_snapshot(id),
        mapping_version_id UUID,
        rule_pack_id       UUID NOT NULL REFERENCES rule_pack(id),
        params_resolved    JSONB NOT NULL,
        params_digest      TEXT NOT NULL,
        inputs_frozen      JSONB NOT NULL,
        inputs_digest      TEXT NOT NULL,
        code_version       TEXT NOT NULL,
        stages_requested   TEXT[] NOT NULL,
        stages_planned     TEXT[] NOT NULL,
        status             TEXT NOT NULL DEFAULT 'queued',
        cancel_requested   BOOLEAN NOT NULL DEFAULT false,
        checksum           TEXT,
        reproduces_run_id  UUID REFERENCES audit_run(id),
        reproducible       BOOLEAN,
        triggered_by       UUID REFERENCES app_user(id),
        queued_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        started_at         TIMESTAMPTZ,
        finished_at        TIMESTAMPTZ,
        error_summary      TEXT,
        CONSTRAINT ck_audit_run_status CHECK ({_in('status', RUN_STATUSES)})
    )""")
    op.execute("CREATE INDEX ix_audit_run_engagement_queued ON audit_run(engagement_id, queued_at DESC)")
    op.execute("CREATE UNIQUE INDEX uq_audit_run_one_active ON audit_run(engagement_id) WHERE status IN ('queued', 'running')")
    op.execute(f"""
    CREATE TABLE audit_run_stage (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id        UUID NOT NULL REFERENCES firm(id),
        audit_run_id   UUID NOT NULL REFERENCES audit_run(id),
        stage_key      TEXT NOT NULL,
        seq            INTEGER NOT NULL,
        status         TEXT NOT NULL DEFAULT 'pending',
        skipped_reason TEXT,
        rules_executed JSONB,
        finding_count  INTEGER NOT NULL DEFAULT 0,
        checksum       TEXT,
        started_at     TIMESTAMPTZ,
        finished_at    TIMESTAMPTZ,
        error          TEXT,
        CONSTRAINT uq_audit_run_stage_audit_run_id UNIQUE (audit_run_id, stage_key),
        CONSTRAINT ck_audit_run_stage_status CHECK ({_in('status', STAGE_STATUSES)})
    )""")

    op.execute(f"""
    CREATE TABLE finding (
        id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id                 UUID NOT NULL REFERENCES firm(id),
        engagement_id           UUID NOT NULL REFERENCES engagement(id),
        audit_run_id            UUID NOT NULL REFERENCES audit_run(id),
        stage_key               TEXT NOT NULL,
        module                  TEXT NOT NULL,
        rule_id                 TEXT NOT NULL,
        rule_version            TEXT NOT NULL,
        rule_review_status      TEXT NOT NULL,
        fingerprint             TEXT NOT NULL,
        category                TEXT,
        severity                TEXT NOT NULL,
        title                   TEXT NOT NULL,
        detail                  TEXT NOT NULL,
        amount                  NUMERIC(18,2),
        population              JSONB,
        parameters              JSONB,
        citations               TEXT[] NOT NULL DEFAULT '{{}}',
        extra                   JSONB,
        evidence_count          INTEGER NOT NULL DEFAULT 0,
        evidence_truncated      INTEGER NOT NULL DEFAULT 0,
        status                  TEXT NOT NULL DEFAULT 'open',
        conclusion              TEXT,
        needs_reconfirmation    BOOLEAN NOT NULL DEFAULT false,
        carried_from_finding_id UUID REFERENCES finding(id),
        assigned_to             UUID REFERENCES app_user(id),
        created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_event_at           TIMESTAMPTZ,
        CONSTRAINT ck_finding_severity CHECK ({_in('severity', SEVERITIES)}),
        CONSTRAINT ck_finding_status CHECK ({_in('status', FINDING_STATUSES)}),
        CONSTRAINT ck_finding_conclusion CHECK (conclusion IS NULL OR {_in('conclusion', CONCLUSIONS)})
    )""")
    op.execute("CREATE INDEX ix_finding_run_stage ON finding(audit_run_id, stage_key)")
    op.execute("CREATE INDEX ix_finding_engagement_fingerprint ON finding(engagement_id, fingerprint)")
    op.execute("CREATE INDEX ix_finding_engagement_status ON finding(engagement_id, status)")
    op.execute(f"""
    CREATE TABLE finding_evidence (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        finding_id    UUID NOT NULL REFERENCES finding(id),
        seq           INTEGER NOT NULL,
        evidence_type TEXT NOT NULL,
        ref_id        UUID,
        natural_key   TEXT,
        role          TEXT NOT NULL DEFAULT 'primary',
        amount        NUMERIC(18,2),
        display       JSONB,
        CONSTRAINT ck_finding_evidence_evidence_type CHECK ({_in('evidence_type', EVIDENCE_TYPES)}),
        CONSTRAINT ck_finding_evidence_role CHECK ({_in('role', ('primary', 'related'))})
    )""")
    op.execute("CREATE INDEX ix_finding_evidence_finding_seq ON finding_evidence(finding_id, seq)")
    op.execute(f"""
    CREATE TABLE finding_event (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id     UUID NOT NULL REFERENCES firm(id),
        finding_id  UUID NOT NULL REFERENCES finding(id),
        event_type  TEXT NOT NULL,
        from_status TEXT,
        to_status   TEXT,
        conclusion  TEXT,
        note        TEXT,
        actor_id    UUID REFERENCES app_user(id),
        at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_finding_event_event_type CHECK ({_in('event_type', EVENT_TYPES)})
    )""")
    op.execute("CREATE INDEX ix_finding_event_finding_at ON finding_event(finding_id, at)")

    op.execute(f"""
    CREATE TABLE suggestion (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id         UUID NOT NULL REFERENCES firm(id),
        engagement_id   UUID NOT NULL REFERENCES engagement(id),
        audit_run_id    UUID REFERENCES audit_run(id),
        kind            TEXT NOT NULL,
        target_type     TEXT,
        target_ref      TEXT,
        payload         JSONB NOT NULL,
        rationale       TEXT,
        cited_evidence  JSONB,
        confidence      NUMERIC(5,4),
        provider        TEXT,
        model_id        TEXT,
        task_alias      TEXT,
        prompt_version  TEXT,
        inputs_digest   TEXT,
        verifier_status TEXT NOT NULL DEFAULT 'not_required',
        verifier_report JSONB,
        status          TEXT NOT NULL DEFAULT 'pending',
        decided_by      UUID REFERENCES app_user(id),
        decided_at      TIMESTAMPTZ,
        decision_note   TEXT,
        applied_ref     TEXT,
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_suggestion_kind CHECK ({_in('kind', SUGGESTION_KINDS)}),
        CONSTRAINT ck_suggestion_status CHECK ({_in('status', SUGGESTION_STATUSES)}),
        CONSTRAINT ck_suggestion_verifier_status CHECK ({_in('verifier_status', VERIFIER_STATUSES)})
    )""")
    op.execute("CREATE INDEX ix_suggestion_engagement_kind_status ON suggestion(engagement_id, kind, status)")


def downgrade() -> None:
    for table in _TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("ALTER TABLE engagement DROP COLUMN IF EXISTS status_changed_at")
