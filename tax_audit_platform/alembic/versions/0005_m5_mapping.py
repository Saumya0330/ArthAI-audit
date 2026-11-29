"""M5 ledger mapping: FS taxonomy, tax tags, mapping ruleset, mapping versions / entries / changes,
the audit_run -> mapping_version foreign key, and the extra suggestion kind.

Revision ID: 0005
Revises: 0004
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_TABLES = ["mapping_change", "mapping_entry", "mapping_version", "mapping_rule", "mapping_ruleset", "tax_tag", "fs_head", "fs_taxonomy"]
_KINDS_BEFORE = ("ledger_mapping", "tax_tag", "finding_lead", "query_plan", "draft_text", "triage_rank", "py_ledger_link")
_KINDS_AFTER = _KINDS_BEFORE + ("party_attribute",)


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _replace_kind_check(kinds) -> None:
    op.execute("ALTER TABLE suggestion DROP CONSTRAINT IF EXISTS ck_suggestion_kind")
    op.execute(f"ALTER TABLE suggestion ADD CONSTRAINT ck_suggestion_kind CHECK ({_in('kind', kinds)})")


def upgrade() -> None:
    _replace_kind_check(_KINDS_AFTER)
    op.execute("""
    CREATE TABLE fs_taxonomy (
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        code          TEXT NOT NULL,
        version       TEXT NOT NULL,
        title         TEXT NOT NULL,
        checksum      TEXT NOT NULL,
        review_status TEXT NOT NULL DEFAULT 'draft',
        citations     JSONB,
        loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_fs_taxonomy_code UNIQUE (code, version)
    )""")
    op.execute(f"""
    CREATE TABLE fs_head (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        taxonomy_id UUID NOT NULL REFERENCES fs_taxonomy(id),
        code        TEXT NOT NULL,
        parent_code TEXT,
        label       TEXT NOT NULL,
        statement   TEXT NOT NULL,
        nature      TEXT NOT NULL,
        mappable    BOOLEAN NOT NULL DEFAULT true,
        sort        INTEGER NOT NULL DEFAULT 0,
        gn_ref      TEXT,
        split_by    TEXT,
        note        TEXT,
        citations   JSONB,
        CONSTRAINT uq_fs_head_taxonomy_id UNIQUE (taxonomy_id, code),
        CONSTRAINT ck_fs_head_statement CHECK ({_in('statement', ('BS', 'PL'))}),
        CONSTRAINT ck_fs_head_nature CHECK ({_in('nature', ('equity', 'liability', 'asset', 'income', 'expense'))})
    )""")
    op.execute(f"""
    CREATE TABLE tax_tag (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        rule_pack_id    UUID NOT NULL REFERENCES rule_pack(id),
        code            TEXT NOT NULL,
        label           TEXT NOT NULL,
        category        TEXT NOT NULL,
        applies_to      TEXT NOT NULL,
        exclusive_group TEXT,
        used_by         TEXT[],
        citations       JSONB,
        description     TEXT,
        CONSTRAINT uq_tax_tag_rule_pack_id UNIQUE (rule_pack_id, code),
        CONSTRAINT ck_tax_tag_category CHECK ({_in('category', ('nature', 'tds', 'disallowance', 'gst', 'party'))}),
        CONSTRAINT ck_tax_tag_applies_to CHECK ({_in('applies_to', ('expense', 'income', 'asset', 'liability', 'any'))})
    )""")
    op.execute("""
    CREATE TABLE mapping_ruleset (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        version      TEXT NOT NULL,
        checksum     TEXT NOT NULL,
        taxonomy_id  UUID NOT NULL REFERENCES fs_taxonomy(id),
        rule_pack_id UUID NOT NULL REFERENCES rule_pack(id),
        description  TEXT,
        loaded_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_mapping_ruleset_version UNIQUE (version)
    )""")
    op.execute("""
    CREATE TABLE mapping_rule (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        ruleset_id  UUID NOT NULL REFERENCES mapping_ruleset(id),
        rule_id     TEXT NOT NULL,
        priority    INTEGER NOT NULL,
        match       JSONB NOT NULL,
        set_head    TEXT,
        set_subhead TEXT,
        add_tags    TEXT[],
        party_rule  BOOLEAN NOT NULL DEFAULT false,
        unmapped    BOOLEAN NOT NULL DEFAULT false,
        confidence  NUMERIC(5,4) NOT NULL,
        needs_review BOOLEAN NOT NULL DEFAULT false,
        CONSTRAINT uq_mapping_rule_ruleset_id UNIQUE (ruleset_id, rule_id)
    )""")
    op.execute(f"""
    CREATE TABLE mapping_version (
        id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id             UUID NOT NULL REFERENCES firm(id),
        engagement_id       UUID NOT NULL REFERENCES engagement(id),
        version_no          INTEGER NOT NULL,
        status              TEXT NOT NULL DEFAULT 'draft',
        snapshot_id         UUID NOT NULL REFERENCES data_snapshot(id),
        taxonomy_id         UUID NOT NULL REFERENCES fs_taxonomy(id),
        rule_pack_id        UUID NOT NULL REFERENCES rule_pack(id),
        ruleset_id          UUID NOT NULL REFERENCES mapping_ruleset(id),
        based_on_version_id UUID REFERENCES mapping_version(id),
        stats               JSONB,
        warnings            JSONB,
        checksum            TEXT,
        created_by          UUID REFERENCES app_user(id),
        approved_by         UUID REFERENCES app_user(id),
        approved_at         TIMESTAMPTZ,
        note                TEXT,
        created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_mapping_version_engagement_id UNIQUE (engagement_id, version_no),
        CONSTRAINT ck_mapping_version_status CHECK ({_in('status', ('draft', 'approved', 'superseded', 'discarded'))})
    )""")
    op.execute("CREATE UNIQUE INDEX uq_mapping_version_one_draft ON mapping_version(engagement_id) WHERE status = 'draft'")
    op.execute(f"""
    CREATE TABLE mapping_entry (
        id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        mapping_version_id     UUID NOT NULL REFERENCES mapping_version(id),
        ledger_key             TEXT NOT NULL,
        ledger_name            TEXT NOT NULL,
        head_code              TEXT,
        subhead_code           TEXT,
        tags                   TEXT[] NOT NULL DEFAULT '{{}}',
        party                  JSONB,
        member_id              UUID REFERENCES engagement_member(id),
        classification_basis   TEXT,
        current_portion_amount NUMERIC(18,2),
        provenance             TEXT NOT NULL,
        rule_id                TEXT,
        confidence             NUMERIC(5,4) NOT NULL DEFAULT 0,
        needs_review           BOOLEAN NOT NULL DEFAULT false,
        reviewed               BOOLEAN NOT NULL DEFAULT false,
        reviewed_by            UUID REFERENCES app_user(id),
        override_note          TEXT,
        note                   TEXT,
        suggestion_id          UUID REFERENCES suggestion(id),
        CONSTRAINT uq_mapping_entry_mapping_version_id UNIQUE (mapping_version_id, ledger_key),
        CONSTRAINT ck_mapping_entry_provenance CHECK ({_in('provenance', ('carry_forward', 'member', 'name_rule', 'group_rule', 'party_rule', 'manual', 'suggestion', 'csv'))}),
        CONSTRAINT ck_mapping_entry_classification_basis CHECK ({_in('classification_basis', ('all_current', 'all_non_current', 'split'))})
    )""")
    op.execute("CREATE INDEX ix_mapping_entry_tags ON mapping_entry USING gin (tags)")
    op.execute(f"""
    CREATE TABLE mapping_change (
        id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        mapping_version_id UUID NOT NULL REFERENCES mapping_version(id),
        ledger_key         TEXT NOT NULL,
        field              TEXT NOT NULL,
        old_value          JSONB,
        new_value          JSONB,
        source             TEXT NOT NULL,
        suggestion_id      UUID REFERENCES suggestion(id),
        actor_id           UUID REFERENCES app_user(id),
        at                 TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT ck_mapping_change_source CHECK ({_in('source', ('auto', 'manual', 'bulk', 'csv', 'suggestion'))})
    )""")
    op.execute("CREATE INDEX ix_mapping_change_version_at ON mapping_change(mapping_version_id, at)")
    op.execute("ALTER TABLE audit_run ADD CONSTRAINT fk_audit_run_mapping_version_id "
               "FOREIGN KEY (mapping_version_id) REFERENCES mapping_version(id)")


def downgrade() -> None:
    op.execute("ALTER TABLE audit_run DROP CONSTRAINT IF EXISTS fk_audit_run_mapping_version_id")
    op.execute("UPDATE audit_run SET mapping_version_id = NULL")
    for table in _TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DELETE FROM suggestion WHERE kind = 'party_attribute'")
    _replace_kind_check(_KINDS_BEFORE)
