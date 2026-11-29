"""Migration 0010 (M10 tables): up, down, constraints."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0010"
FIRM = "00000000-0000-0000-0000-0000000000fa"
TABLES = {"tds_portal_file", "tds_portal_entry", "m10_deduction_event", "m10_payee_section", "m10_deposit", "m10_clause34", "m10_credit_recon"}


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


def test_up_down_and_constraints(mig_db):
    assert alembic("upgrade", "0009").returncode == 0
    assert not (TABLES & tables(mig_db))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert TABLES <= tables(mig_db)

    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    mig_db.execute("INSERT INTO source_file(firm_id, engagement_id, kind, filename, sha256, size_bytes, storage_uri) SELECT firm_id, id, 'tds_portal', 'f', 'abc', 1, 'u' FROM engagement")
    pf = ("INSERT INTO tds_portal_file(firm_id, engagement_id, source_file_id, kind, status, parser_version, row_counts) "
          "SELECT e.firm_id, e.id, s.id, '{kind}', '{status}', '1.0.0', '{{}}' FROM engagement e JOIN source_file s ON s.engagement_id = e.id")
    mig_db.execute(pf.format(kind="26as", status="parsed"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(pf.format(kind="form16", status="parsed"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(pf.format(kind="ais", status="pending"))

    assert alembic("downgrade", "0009").returncode == 0
    assert not (TABLES & tables(mig_db))
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0
