"""Migration 0012 (M12 tables): up, down, constraints."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0012"
FIRM = "00000000-0000-0000-0000-0000000000fc"
TABLES = {"review_signoff", "review_note", "export_job", "export_artifact"}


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
    assert alembic("upgrade", "0011").returncode == 0
    assert not (TABLES & tables(mig_db))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert TABLES <= tables(mig_db)
    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    so = "INSERT INTO review_signoff(firm_id, engagement_id, scope, stage_key, status, is_current) SELECT firm_id, id, '{scope}', {stage}, '{status}', {cur} FROM engagement"
    mig_db.execute(so.format(scope="stage", stage="'m8.statements'", status="prepared", cur="true"))
    with pytest.raises(psycopg.errors.UniqueViolation):  # one current sign-off per stage
        mig_db.execute(so.format(scope="stage", stage="'m8.statements'", status="prepared", cur="true"))
    mig_db.execute(so.format(scope="stage", stage="'m8.statements'", status="invalidated", cur="false"))  # history is kept
    mig_db.execute(so.format(scope="engagement", stage="NULL", status="signed", cur="true"))
    with pytest.raises(psycopg.errors.UniqueViolation):  # one current engagement sign-off
        mig_db.execute(so.format(scope="engagement", stage="NULL", status="signed", cur="true"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(so.format(scope="project", stage="NULL", status="signed", cur="false"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(so.format(scope="stage", stage="'x'", status="done", cur="false"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute("INSERT INTO export_job(firm_id, engagement_id, type, status) SELECT firm_id, id, 'x', 'weird' FROM engagement")
    assert alembic("downgrade", "0011").returncode == 0
    assert not (TABLES & tables(mig_db))
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0
