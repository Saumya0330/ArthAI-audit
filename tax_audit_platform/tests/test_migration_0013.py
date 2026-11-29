"""Migration 0013 (report options column): up, default, down."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0013"
FIRM = "00000000-0000-0000-0000-0000000000fd"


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


def columns(conn) -> set[str]:
    return {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'report_particulars'")}


def test_up_default_and_down(mig_db):
    assert alembic("upgrade", "0012").returncode == 0
    assert "report_options" not in columns(mig_db)
    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    mig_db.execute("INSERT INTO report_particulars(firm_id, engagement_id, version, is_current, observations) SELECT firm_id, id, 1, true, '[]'::jsonb FROM engagement")  # a row written before the migration
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert mig_db.execute("SELECT report_options FROM report_particulars").fetchone()[0] == {}
    assert alembic("downgrade", "0012").returncode == 0 and "report_options" not in columns(mig_db)
    assert alembic("upgrade", "head").returncode == 0 and alembic("downgrade", "base").returncode == 0
