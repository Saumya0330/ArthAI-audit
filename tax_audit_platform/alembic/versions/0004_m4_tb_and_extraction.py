"""M4 trial balance & extraction: run-output tables + one index for subtree queries.

Revision ID: 0004
Revises: 0003
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_TABLES = [  # drop order (children first; none reference each other)
    "m4_open_bill", "m4_party_balance", "m4_stock_totals", "m4_stock_summary", "m4_opening_comparison",
    "m4_py_balance", "m4_cash_day_balance", "m4_tb_summary", "m4_tb_line",
]


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


_COMMON = """
        id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        firm_id       UUID NOT NULL REFERENCES firm(id),
        audit_run_id  UUID NOT NULL REFERENCES audit_run(id),"""


_OLD_KINDS = ("ledger_mapping", "tax_tag", "finding_lead", "query_plan", "draft_text", "triage_rank")
_NEW_KINDS = _OLD_KINDS + ("py_ledger_link",)  # M4 suggestion kind


def _replace_kind_check(kinds: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE suggestion DROP CONSTRAINT IF EXISTS ck_suggestion_kind")
    op.execute(f"ALTER TABLE suggestion ADD CONSTRAINT ck_suggestion_kind CHECK ({_in('kind', kinds)})")


def upgrade() -> None:
    _replace_kind_check(_NEW_KINDS)
    op.execute("CREATE INDEX ix_ledger_group_snapshot_parent ON ledger_group(snapshot_id, parent_id)")

    op.execute(f"""CREATE TABLE m4_tb_line ({_COMMON}
        ledger_id           UUID NOT NULL REFERENCES ledger(id),
        ledger_name         TEXT NOT NULL,
        ledger_key          TEXT NOT NULL,
        group_id            UUID NOT NULL REFERENCES ledger_group(id),
        group_path          TEXT NOT NULL,
        nature              TEXT,
        opening_debit       NUMERIC(18,2) NOT NULL,
        opening_credit      NUMERIC(18,2) NOT NULL,
        period_debit        NUMERIC(18,2) NOT NULL,
        period_credit       NUMERIC(18,2) NOT NULL,
        closing_debit       NUMERIC(18,2) NOT NULL,
        closing_credit      NUMERIC(18,2) NOT NULL,
        lpb_closing_net     NUMERIC(18,2) NOT NULL,
        optional_effect_net NUMERIC(18,2) NOT NULL,
        voucher_count       INTEGER NOT NULL,
        last_voucher_date   DATE)""")
    op.execute("CREATE INDEX ix_m4_tb_line_run_key ON m4_tb_line(audit_run_id, ledger_key)")

    op.execute(f"""CREATE TABLE m4_tb_summary ({_COMMON}
        opening_debit_total        NUMERIC(18,2) NOT NULL,
        opening_credit_total       NUMERIC(18,2) NOT NULL,
        period_debit_total         NUMERIC(18,2) NOT NULL,
        period_credit_total        NUMERIC(18,2) NOT NULL,
        closing_debit_total        NUMERIC(18,2) NOT NULL,
        closing_credit_total       NUMERIC(18,2) NOT NULL,
        opening_difference_net     NUMERIC(18,2) NOT NULL,
        closing_net                NUMERIC(18,2) NOT NULL,
        ledger_count               INTEGER NOT NULL,
        zero_activity_ledger_count INTEGER NOT NULL,
        optional_voucher_count     INTEGER NOT NULL,
        optional_effect_total      NUMERIC(18,2) NOT NULL)""")
    op.execute("CREATE UNIQUE INDEX uq_m4_tb_summary_run ON m4_tb_summary(audit_run_id)")

    op.execute(f"""CREATE TABLE m4_cash_day_balance ({_COMMON}
        ledger_id    UUID NOT NULL REFERENCES ledger(id),
        ledger_key   TEXT NOT NULL,
        day          DATE NOT NULL,
        opening_net  NUMERIC(18,2) NOT NULL,
        debit        NUMERIC(18,2) NOT NULL,
        credit       NUMERIC(18,2) NOT NULL,
        closing_net  NUMERIC(18,2) NOT NULL)""")
    op.execute("CREATE INDEX ix_m4_cash_day_run_ledger_day ON m4_cash_day_balance(audit_run_id, ledger_key, day)")

    op.execute(f"""CREATE TABLE m4_py_balance ({_COMMON}
        py_ledger_name TEXT NOT NULL,
        py_ledger_key  TEXT NOT NULL,
        py_group_name  TEXT,
        py_group_path  TEXT,
        py_nature      TEXT,
        closing_debit  NUMERIC(18,2) NOT NULL,
        closing_credit NUMERIC(18,2) NOT NULL,
        source         TEXT NOT NULL,
        source_ref     TEXT,
        CONSTRAINT ck_m4_py_balance_source CHECK ({_in('source', ('prior_engagement', 'uploaded_tb'))}))""")
    op.execute("CREATE INDEX ix_m4_py_balance_run_key ON m4_py_balance(audit_run_id, py_ledger_key)")

    op.execute(f"""CREATE TABLE m4_opening_comparison ({_COMMON}
        cy_ledger_id    UUID REFERENCES ledger(id),
        cy_ledger_key   TEXT,
        py_ledger_key   TEXT,
        link_method     TEXT NOT NULL,
        cy_opening_net  NUMERIC(18,2),
        py_closing_net  NUMERIC(18,2),
        difference_net  NUMERIC(18,2),
        nature          TEXT,
        status          TEXT NOT NULL,
        CONSTRAINT ck_m4_opening_comparison_link_method CHECK ({_in('link_method', ('exact', 'normalized', 'manual', 'none'))}),
        CONSTRAINT ck_m4_opening_comparison_status CHECK ({_in('status', ('matched', 'differs', 'py_only', 'cy_only', 'pl_ledger_with_opening'))}))""")
    op.execute("CREATE INDEX ix_m4_opening_comparison_run ON m4_opening_comparison(audit_run_id, status)")

    op.execute(f"""CREATE TABLE m4_stock_summary ({_COMMON}
        stock_item_id        UUID NOT NULL REFERENCES stock_item(id),
        item_key             TEXT NOT NULL,
        item_name            TEXT NOT NULL,
        unit                 TEXT,
        opening_qty          NUMERIC(18,4) NOT NULL,
        opening_value        NUMERIC(18,2) NOT NULL,
        inward_qty           NUMERIC(18,4) NOT NULL,
        inward_value         NUMERIC(18,2) NOT NULL,
        outward_qty          NUMERIC(18,4) NOT NULL,
        outward_value        NUMERIC(18,2) NOT NULL,
        computed_closing_qty NUMERIC(18,4) NOT NULL,
        export_closing_qty   NUMERIC(18,4),
        export_closing_value NUMERIC(18,2))""")
    op.execute("CREATE INDEX ix_m4_stock_summary_run ON m4_stock_summary(audit_run_id, item_key)")

    op.execute(f"""CREATE TABLE m4_stock_totals ({_COMMON}
        opening_per_items   NUMERIC(18,2) NOT NULL,
        opening_per_ledgers NUMERIC(18,2) NOT NULL,
        opening_difference  NUMERIC(18,2) NOT NULL,
        closing_per_input   NUMERIC(18,2),
        closing_per_export  NUMERIC(18,2),
        closing_difference  NUMERIC(18,2))""")
    op.execute("CREATE UNIQUE INDEX uq_m4_stock_totals_run ON m4_stock_totals(audit_run_id)")

    op.execute(f"""CREATE TABLE m4_party_balance ({_COMMON}
        ledger_id                UUID NOT NULL REFERENCES ledger(id),
        ledger_key               TEXT NOT NULL,
        ledger_name              TEXT NOT NULL,
        party_side               TEXT NOT NULL,
        is_bill_wise             BOOLEAN NOT NULL,
        closing_net              NUMERIC(18,2) NOT NULL,
        billwise_outstanding_net NUMERIC(18,2) NOT NULL,
        unallocated_net          NUMERIC(18,2) NOT NULL,
        advance_net              NUMERIC(18,2) NOT NULL,
        on_account_net           NUMERIC(18,2) NOT NULL,
        CONSTRAINT ck_m4_party_balance_party_side CHECK ({_in('party_side', ('receivable', 'payable'))}))""")
    op.execute("CREATE INDEX ix_m4_party_balance_run ON m4_party_balance(audit_run_id, party_side, ledger_key)")

    op.execute(f"""CREATE TABLE m4_open_bill ({_COMMON}
        ledger_id          UUID NOT NULL REFERENCES ledger(id),
        bill_name          TEXT NOT NULL,
        bill_date          DATE,
        due_date           DATE,
        credit_period_days INTEGER,
        original_amount    NUMERIC(18,2) NOT NULL,
        settled_amount     NUMERIC(18,2) NOT NULL,
        outstanding_amount NUMERIC(18,2) NOT NULL,
        side               TEXT NOT NULL,
        age_days           INTEGER,
        age_bucket         TEXT NOT NULL,
        origin             TEXT NOT NULL,
        CONSTRAINT ck_m4_open_bill_side CHECK ({_in('side', ('dr', 'cr'))}),
        CONSTRAINT ck_m4_open_bill_origin CHECK ({_in('origin', ('new_ref', 'opening', 'fifo'))}))""")
    op.execute("CREATE INDEX ix_m4_open_bill_run_ledger ON m4_open_bill(audit_run_id, ledger_id)")


def downgrade() -> None:
    op.execute("DELETE FROM suggestion WHERE kind = 'py_ledger_link'")
    _replace_kind_check(_OLD_KINDS)
    for table in _TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.execute("DROP INDEX IF EXISTS ix_ledger_group_snapshot_parent")
