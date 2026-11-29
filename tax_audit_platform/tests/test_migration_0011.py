"""Migration 0011 (M11 tables): up, down, constraints."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings
from app.models.m11 import WORK_TABLES

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0011"
FIRM = "00000000-0000-0000-0000-0000000000fb"
TABLES = {"form3cd_clause_value", "form3cd_document", "form3cd_clause_edit", "report_particulars", "firm_member", "firm_profile", *WORK_TABLES}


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
    assert alembic("upgrade", "0010").returncode == 0
    assert not (TABLES & tables(mig_db))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert TABLES <= tables(mig_db)

    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    edit = ("INSERT INTO form3cd_clause_edit(firm_id, engagement_id, clause, version, status, is_current) SELECT firm_id, id, '9(b)', {v}, '{status}', {cur} FROM engagement")
    mig_db.execute(edit.format(v=1, status="edited", cur="false"))
    mig_db.execute(edit.format(v=2, status="reviewed", cur="true"))
    with pytest.raises(psycopg.errors.UniqueViolation):  # one current edit per clause
        mig_db.execute(edit.format(v=3, status="edited", cur="true"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(edit.format(v=4, status="done", cur="false"))
    rp = "INSERT INTO report_particulars(firm_id, engagement_id, version, form, observations, is_current) SELECT firm_id, id, {v}, {form}, '[]', {cur} FROM engagement"
    mig_db.execute(rp.format(v=1, form="'3CB'", cur="true"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(rp.format(v=2, form="'3CX'", cur="false"))
    with pytest.raises(psycopg.errors.UniqueViolation):
        mig_db.execute(rp.format(v=3, form="NULL", cur="true"))

    assert alembic("downgrade", "0010").returncode == 0
    assert not (TABLES & tables(mig_db))
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0
