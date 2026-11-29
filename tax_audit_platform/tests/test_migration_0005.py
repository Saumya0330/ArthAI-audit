"""Migration 0005 (M5 tables, audit_run FK, suggestion kind) on a database that already holds M1-M4 data."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0005"
FIRM = "00000000-0000-0000-0000-000000000001"
M5_TABLES = {"fs_taxonomy", "fs_head", "tax_tag", "mapping_ruleset", "mapping_rule", "mapping_version", "mapping_entry", "mapping_change"}


def _dsn(db: str) -> str:
    return f"host={_url.host} port={_url.port} user={_url.username} password={_url.password or ''} dbname={db}"


@pytest.fixture
def mig_db():
    try:
        admin = psycopg.connect(_dsn("postgres"), autocommit=True, connect_timeout=3)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL not reachable ({type(exc).__name__})")
    admin.execute(f'DROP DATABASE IF EXISTS "{DB}"')
    admin.execute(f'CREATE DATABASE "{DB}"')
    yield psycopg.connect(_dsn(DB), autocommit=True)
    admin.execute(f'DROP DATABASE IF EXISTS "{DB}" WITH (FORCE)')


def alembic(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, AUDIT_DATABASE_URL_SYNC=_url.set(database=DB).render_as_string(hide_password=False))
    return subprocess.run([sys.executable, "-m", "alembic", *args], env=env, capture_output=True, text=True)


def tables(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}


def test_up_down_foreign_key_draft_rule_and_kinds(mig_db):
    assert alembic("upgrade", "0004").returncode == 0
    assert not (M5_TABLES & tables(mig_db))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert M5_TABLES <= tables(mig_db)
    assert mig_db.execute("SELECT 1 FROM pg_constraint WHERE conname = 'fk_audit_run_mapping_version_id'").fetchone()
    assert "UNIQUE" in mig_db.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_mapping_version_one_draft'").fetchone()[0]

    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) "
                   "SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    insert = ("INSERT INTO suggestion(firm_id, engagement_id, kind, payload, status) SELECT firm_id, id, '{kind}', '{{}}', 'pending' FROM engagement")
    mig_db.execute(insert.format(kind="party_attribute"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(insert.format(kind="not_a_kind"))

    assert alembic("downgrade", "0004").returncode == 0
    assert not (M5_TABLES & tables(mig_db)) and "audit_run" in tables(mig_db)
    assert mig_db.execute("SELECT count(*) FROM suggestion WHERE kind = 'party_attribute'").fetchone() == (0,)
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(insert.format(kind="party_attribute"))
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0
