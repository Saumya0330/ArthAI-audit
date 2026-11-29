"""Migration 0003 on a database that already holds M1 + M2 data (needs PostgreSQL)."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0003"
FIRM = "00000000-0000-0000-0000-000000000001"
M3_TABLES = {"rule_pack", "rule_param", "law_reference", "input_definition", "engagement_input_value",
             "audit_run", "audit_run_stage", "finding", "finding_evidence", "finding_event", "suggestion"}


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


def test_upgrade_keeps_existing_data_and_downgrade_removes_only_m3(mig_db):
    assert alembic("upgrade", "0002").returncode == 0
    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) "
                   "SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    assert not (M3_TABLES & tables(mig_db))

    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert M3_TABLES <= tables(mig_db)
    assert mig_db.execute("SELECT status, status_changed_at FROM engagement").fetchone() == ("active", None)
    # the one-active-run guarantee exists at DB level
    idx = mig_db.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'uq_audit_run_one_active'").fetchone()[0]
    assert "UNIQUE" in idx and "queued" in idx

    assert alembic("downgrade", "0002").returncode == 0
    assert not (M3_TABLES & tables(mig_db)) and {"client", "engagement", "engagement_member"} <= tables(mig_db)
    cols = {r[0] for r in mig_db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'engagement'")}
    assert "status_changed_at" not in cols and "rule_pack" in cols  # M2 columns untouched
    assert mig_db.execute("SELECT count(*) FROM engagement").fetchone() == (1,)
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0  # the whole chain unwinds
