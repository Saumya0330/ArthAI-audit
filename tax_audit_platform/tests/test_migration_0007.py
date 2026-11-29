"""Migration 0007 (M7 tables, percent input type) on a database that already holds M1-M5 data."""
import os
import subprocess
import sys

import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.config import settings

pytestmark = pytest.mark.db

_url = make_url(settings.database_url.replace("+asyncpg", "+psycopg"))
DB = "tax_audit_mig0007"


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


def test_up_down_and_input_type(mig_db):
    assert alembic("upgrade", "0006").returncode == 0
    mig_db.execute("INSERT INTO rule_pack(pack_id, version, title, supported_fy_from, supported_fy_to, checksum) VALUES ('p', 'v1', 't', '2025-04-01', '2026-03-31', 'c')")
    definition = "INSERT INTO input_definition(rule_pack_id, key, label, type) SELECT id, '{key}', 'L', '{type}' FROM rule_pack"
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(definition.format(key="k1", type="percent"))
    r = alembic("upgrade", "head")
    assert r.returncode == 0, r.stderr[-500:]
    for table in ("m7_entry_score", "m7_profile"):
        assert mig_db.execute(f"SELECT to_regclass('{table}')").fetchone()[0] == table
    mig_db.execute(definition.format(key="k1", type="percent"))
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(definition.format(key="k2", type="nonsense"))

    assert alembic("downgrade", "0006").returncode == 0
    assert mig_db.execute("SELECT to_regclass('m7_profile')").fetchone()[0] is None
    assert mig_db.execute("SELECT count(*) FROM input_definition WHERE type = 'percent'").fetchone() == (0,)
    with pytest.raises(psycopg.errors.CheckViolation):
        mig_db.execute(definition.format(key="k3", type="percent"))
    assert alembic("upgrade", "head").returncode == 0
    assert alembic("downgrade", "base").returncode == 0
