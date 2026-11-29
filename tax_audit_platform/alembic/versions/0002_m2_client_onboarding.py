"""M2 client onboarding: extend client/engagement, add GST registrations, profile, members.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
from sqlalchemy import text

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Enumerations are frozen here on purpose (a migration must not change when reference data does).
_YNU = "('yes', 'no', 'unknown')"


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


def _abort_on_duplicates() -> None:
    bind = op.get_bind()
    dup_clients = bind.execute(text(
        "SELECT count(*) FROM (SELECT 1 FROM client WHERE pan IS NOT NULL "
        "GROUP BY firm_id, pan HAVING count(*) > 1) d")).scalar_one()
    dup_eng = bind.execute(text(
        "SELECT count(*) FROM (SELECT 1 FROM engagement GROUP BY client_id, fy_start HAVING count(*) > 1) d")).scalar_one()
    if dup_clients or dup_eng:
        raise RuntimeError(
            f"Migration 0002 aborted: found {dup_clients} duplicate (firm, PAN) client group(s) and "
            f"{dup_eng} duplicate (client, FY start) engagement group(s). Resolve them (merge or "
            "archive the extras) and re-run."
        )


def upgrade() -> None:
    _abort_on_duplicates()

    # ---- client ----
    for stmt in (
        "ALTER TABLE client ADD COLUMN pan_holder_type TEXT",
        "ALTER TABLE client ADD COLUMN trade_name TEXT",
        "ALTER TABLE client ADD COLUMN llpin TEXT",
        "ALTER TABLE client ADD COLUMN commencement_date DATE",
        "ALTER TABLE client ADD COLUMN address JSONB",
        "ALTER TABLE client ADD COLUMN state_code TEXT",
        "ALTER TABLE client ADD COLUMN nature_of_business TEXT",
        "ALTER TABLE client ADD COLUMN business_codes JSONB",
        "ALTER TABLE client ADD COLUMN gst_registration_status TEXT NOT NULL DEFAULT 'unknown'",
        "ALTER TABLE client ADD COLUMN is_registered_12ab BOOLEAN",
        # existing rows are back-filled as 'legacy'; new rows default to 'draft'
        "ALTER TABLE client ADD COLUMN onboarding_status TEXT NOT NULL DEFAULT 'legacy'",
        "ALTER TABLE client ALTER COLUMN onboarding_status SET DEFAULT 'draft'",
        "ALTER TABLE client ADD COLUMN lookup_source TEXT NOT NULL DEFAULT 'manual'",
        "ALTER TABLE client ADD COLUMN updated_at TIMESTAMPTZ",
        "ALTER TABLE client ADD COLUMN archived_at TIMESTAMPTZ",
        "CREATE UNIQUE INDEX uq_client_firm_pan_live ON client(firm_id, pan) "
        "WHERE pan IS NOT NULL AND onboarding_status <> 'archived'",
        "CREATE INDEX ix_client_firm_name ON client(firm_id, name)",
        # ---- engagement ----
        "ALTER TABLE engagement ADD COLUMN rule_pack TEXT NOT NULL DEFAULT 'it1961'",
        "ALTER TABLE engagement ADD COLUMN fy_label TEXT",
        "ALTER TABLE engagement ADD COLUMN updated_at TIMESTAMPTZ",
        "UPDATE engagement SET rule_pack = CASE WHEN fy_start < DATE '2026-04-01' THEN 'it1961' ELSE 'it2025' END",
        "UPDATE engagement SET fy_label = (EXTRACT(YEAR FROM fy_end)::int - 1)::text || '-' || "
        "lpad((EXTRACT(YEAR FROM fy_end)::int % 100)::text, 2, '0')",
        "CREATE UNIQUE INDEX uq_engagement_client_fy_live ON engagement(client_id, fy_start) "
        "WHERE status <> 'archived'",
    ):
        op.execute(stmt)

    op.execute(f"""
    CREATE TABLE client_gst_registration (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id           UUID NOT NULL REFERENCES firm(id),
        client_id         UUID NOT NULL REFERENCES client(id),
        gstin             TEXT NOT NULL,
        state_code        TEXT NOT NULL,
        registration_type TEXT NOT NULL DEFAULT 'regular',
        status            TEXT NOT NULL DEFAULT 'active',
        effective_from    DATE,
        cancelled_from    DATE,
        trade_name        TEXT,
        principal_place   JSONB,
        is_primary        BOOLEAN NOT NULL DEFAULT false,
        source            TEXT NOT NULL DEFAULT 'manual',
        created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at        TIMESTAMPTZ,
        CONSTRAINT uq_client_gst_registration_client_id UNIQUE (client_id, gstin),
        CONSTRAINT ck_client_gst_registration_registration_type CHECK ({_in('registration_type', ('regular', 'composition', 'casual', 'sez_unit', 'sez_developer', 'isd', 'other'))}),
        CONSTRAINT ck_client_gst_registration_status CHECK ({_in('status', ('active', 'cancelled', 'suspended'))}),
        CONSTRAINT ck_client_gst_registration_cancelled_needs_date CHECK (status <> 'cancelled' OR cancelled_from IS NOT NULL)
    )""")
    op.execute("CREATE UNIQUE INDEX uq_client_gst_one_primary ON client_gst_registration(client_id) WHERE is_primary")

    op.execute(f"""
    CREATE TABLE engagement_profile (
        engagement_id                     UUID PRIMARY KEY REFERENCES engagement(id),
        firm_id                           UUID NOT NULL REFERENCES firm(id),
        activity_type                     TEXT NOT NULL DEFAULT 'unknown',
        profession_category               TEXT,
        cash_receipts_within_limit        TEXT NOT NULL DEFAULT 'unknown',
        cash_payments_within_limit        TEXT NOT NULL DEFAULT 'unknown',
        presumptive_scheme                TEXT NOT NULL DEFAULT 'unknown',
        declared_profit_below_presumptive TEXT NOT NULL DEFAULT 'unknown',
        sec_44ad4_applicable              TEXT NOT NULL DEFAULT 'unknown',
        income_exceeds_basic_exemption    TEXT NOT NULL DEFAULT 'unknown',
        audited_under_other_law           TEXT NOT NULL DEFAULT 'unknown',
        other_law_name                    TEXT,
        other_audit_report_date           DATE,
        tax_regime_opted                  TEXT NOT NULL DEFAULT 'unknown',
        declared_turnover                 NUMERIC(18,2),
        declared_gross_receipts           NUMERIC(18,2),
        notes                             TEXT,
        updated_by                        UUID REFERENCES app_user(id),
        updated_at                        TIMESTAMPTZ,
        CONSTRAINT ck_engagement_profile_activity_type CHECK ({_in('activity_type', ('business', 'profession', 'both', 'unknown'))}),
        CONSTRAINT ck_engagement_profile_cash_receipts CHECK (cash_receipts_within_limit IN {_YNU}),
        CONSTRAINT ck_engagement_profile_cash_payments CHECK (cash_payments_within_limit IN {_YNU}),
        CONSTRAINT ck_engagement_profile_presumptive_scheme CHECK ({_in('presumptive_scheme', ('none', '44AD', '44ADA', '44AE', '44BB', '44BBB', 'unknown'))}),
        CONSTRAINT ck_engagement_profile_profit_below CHECK (declared_profit_below_presumptive IN {_YNU}),
        CONSTRAINT ck_engagement_profile_sec_44ad4 CHECK (sec_44ad4_applicable IN {_YNU}),
        CONSTRAINT ck_engagement_profile_basic_exemption CHECK (income_exceeds_basic_exemption IN {_YNU}),
        CONSTRAINT ck_engagement_profile_other_law CHECK (audited_under_other_law IN {_YNU}),
        CONSTRAINT ck_engagement_profile_tax_regime CHECK ({_in('tax_regime_opted', ('default_new', 'opted_out_old', 'not_applicable', 'unknown'))})
    )""")

    op.execute(f"""
    CREATE TABLE engagement_member (
        id                             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id                        UUID NOT NULL REFERENCES firm(id),
        engagement_id                  UUID NOT NULL REFERENCES engagement(id),
        name                           TEXT NOT NULL,
        pan                            TEXT,
        role                           TEXT NOT NULL,
        profit_share_pct               NUMERIC(9,4),
        is_working_partner             BOOLEAN,
        capital_interest_rate_per_deed NUMERIC(9,4),
        remuneration_terms             TEXT,
        capital_ledger_name            TEXT,
        joined_on                      DATE,
        left_on                        DATE,
        deed_date                      DATE,
        created_at                     TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at                     TIMESTAMPTZ,
        CONSTRAINT ck_engagement_member_role CHECK ({_in('role', ('partner', 'designated_partner', 'member', 'trustee', 'karta', 'coparcener', 'beneficiary'))})
    )""")
    op.execute("CREATE INDEX ix_engagement_member_engagement ON engagement_member(engagement_id)")


def downgrade() -> None:
    for stmt in (
        "DROP TABLE IF EXISTS engagement_member",
        "DROP TABLE IF EXISTS engagement_profile",
        "DROP TABLE IF EXISTS client_gst_registration",
        "DROP INDEX IF EXISTS uq_engagement_client_fy_live",
        "ALTER TABLE engagement DROP COLUMN IF EXISTS updated_at",
        "ALTER TABLE engagement DROP COLUMN IF EXISTS fy_label",
        "ALTER TABLE engagement DROP COLUMN IF EXISTS rule_pack",
        "DROP INDEX IF EXISTS ix_client_firm_name",
        "DROP INDEX IF EXISTS uq_client_firm_pan_live",
    ):
        op.execute(stmt)
    for col in (
        "archived_at", "updated_at", "lookup_source", "onboarding_status", "is_registered_12ab",
        "gst_registration_status", "business_codes", "nature_of_business", "state_code", "address",
        "commencement_date", "llpin", "trade_name", "pan_holder_type",
    ):
        op.execute(f"ALTER TABLE client DROP COLUMN IF EXISTS {col}")
