"""Migration 0002 on a database that already holds M1 data (needs PostgreSQL)."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0002"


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


FIRM = "00000000-0000-0000-0000-000000000001"


def seed_m1(conn):
    conn.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    conn.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C1', 'ABCDE1234F', 'company')")
    conn.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year) "
                 "SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27' FROM client")


def test_upgrade_backfills_legacy_and_downgrade_restores(mig_db):
    assert alembic("upgrade", "0001").returncode == 0
    seed_m1(mig_db)
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]

    assert mig_db.execute("SELECT onboarding_status, gst_registration_status, lookup_source FROM client").fetchall() == [("legacy", "unknown", "manual")]
    assert mig_db.execute("SELECT rule_pack, fy_label FROM engagement").fetchall() == [("it1961", "2025-26")]
    # new rows default to 'draft'
    mig_db.execute(f"INSERT INTO client(firm_id, name) VALUES ('{FIRM}', 'C2')")
    assert mig_db.execute("SELECT onboarding_status FROM client WHERE name = 'C2'").fetchone() == ("draft",)
    tables = {r[0] for r in mig_db.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert {"client_gst_registration", "engagement_profile", "engagement_member"} <= tables

    assert alembic("downgrade", "0001").returncode == 0
    tables = {r[0] for r in mig_db.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")}
    assert not ({"client_gst_registration", "engagement_profile", "engagement_member"} & tables)
    cols = {r[0] for r in mig_db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'client'")}
    assert "onboarding_status" not in cols and "pan" in cols  # M1 columns untouched
    assert alembic("upgrade", "head").returncode == 0  # and it can go up again


def test_duplicate_pan_or_fy_aborts_with_counts_not_values(mig_db):
    assert alembic("upgrade", "0001").returncode == 0
    seed_m1(mig_db)
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C2', 'ABCDE1234F', 'company')")
    r = alembic("upgrade", "head")
    assert r.returncode != 0 and "Migration 0002 aborted" in r.stderr
    assert "1 duplicate (firm, PAN)" in r.stderr and "ABCDE1234F" not in r.stderr
    # nothing was half-applied
    cols = {x[0] for x in mig_db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'client'")}
    assert "onboarding_status" not in cols
