"""Migration 0014 (M13 tables): up, defaults, constraints, down."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0014"
FIRM = "00000000-0000-0000-0000-0000000000fe"
TABLES = {"firm_ai_settings", "llm_call", "llm_result_cache", "agent_run", "query_plan"}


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


def test_up_defaults_constraints_and_down(mig_db):
    assert alembic("upgrade", "0013").returncode == 0
    assert not (TABLES & tables(mig_db))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    assert TABLES <= tables(mig_db)
    mig_db.execute(f"INSERT INTO firm(id, name) VALUES ('{FIRM}', 'F')")
    mig_db.execute(f"INSERT INTO firm_ai_settings(firm_id) VALUES ('{FIRM}')")
    row = mig_db.execute("SELECT enabled, use_firm_history, allow_party_names, debug_capture, alias_flags FROM firm_ai_settings").fetchone()
    assert row == (False, False, True, False, {})  # AI is off by default
    mig_db.execute(f"INSERT INTO llm_call(firm_id, alias, provider, model_id) VALUES ('{FIRM}', 'triage', 'fake', 'm')")
    assert mig_db.execute("SELECT outcome, cost_usd FROM llm_call").fetchone()[0] == "ok"
    mig_db.execute(f"INSERT INTO llm_result_cache(firm_id, task, prompt_version, inputs_digest, result) VALUES ('{FIRM}', 't', 'v1', 'd', '{{}}')")
    with pytest.raises(psycopg.errors.UniqueViolation):
        mig_db.execute(f"INSERT INTO llm_result_cache(firm_id, task, prompt_version, inputs_digest, result) VALUES ('{FIRM}', 't', 'v1', 'd', '{{}}')")
    mig_db.execute(f"INSERT INTO client(firm_id, name, pan, constitution) VALUES ('{FIRM}', 'C', 'AAAFA1234B', 'partnership_firm')")
    mig_db.execute("INSERT INTO engagement(firm_id, client_id, fy_start, fy_end, assessment_year, status) SELECT firm_id, id, '2025-04-01', '2026-03-31', '2026-27', 'active' FROM client")
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute("INSERT INTO agent_run(firm_id, engagement_id, alias, status) SELECT firm_id, id, 'triage', 'weird' FROM engagement")
    assert alembic("downgrade", "0013").returncode == 0
    assert not (TABLES & tables(mig_db))
    assert alembic("upgrade", "head").returncode == 0 and alembic("downgrade", "base").returncode == 0
