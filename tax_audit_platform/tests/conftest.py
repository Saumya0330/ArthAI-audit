"""Fixtures: test DB, async session, API client, file store.

DB-backed tests need PostgreSQL 13+ (``docker compose up -d postgres``). They create/drop the
schema in a separate ``tax_audit_test`` database and are SKIPPED automatically if the server
is unreachable, so the pure unit tests always run.
"""
import os

# Must be set before app modules read settings / create the dramatiq broker.
os.environ.setdefault("AUDIT_USE_STUB_BROKER", "true")
os.environ.setdefault("AUDIT_ENABLE_SELFTEST", "true")  # M3: framework.selftest stage + pack

import asyncpg  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

import app.models  # noqa: E402,F401
from app.config import settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.storage.local import LocalFileStore  # noqa: E402

_url = make_url(settings.database_url)
TEST_DB_NAME = (_url.database or "tax_audit") + "_test"
TEST_DB_URL = _url.set(database=TEST_DB_NAME).render_as_string(hide_password=False)


async def _ensure_test_database() -> str | None:
    """Create the test database if needed. Returns a skip reason if PostgreSQL is unreachable."""
    try:
        conn = await asyncpg.connect(
            host=_url.host, port=_url.port, user=_url.username, password=_url.password,
            database="postgres", timeout=3,
        )
    except Exception as exc:  # noqa: BLE001
        return f"PostgreSQL not reachable ({type(exc).__name__}); start it with `docker compose up -d postgres`"
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB_NAME)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await conn.close()
    return None


@pytest_asyncio.fixture
async def db_engine():
    reason = await _ensure_test_database()
    if reason:
        pytest.skip(reason)
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory(db_engine):
    return async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)


@pytest_asyncio.fixture
async def db_session(session_factory):
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest.fixture
def file_store(tmp_path):
    return LocalFileStore(tmp_path / "raw_files")


@pytest_asyncio.fixture
async def api_client(session_factory, file_store, monkeypatch):
    """httpx client wired to the FastAPI app with the test DB + temp file store.
    Ingestion enqueueing is replaced by a recorder so no broker is needed."""
    import httpx

    from app.dependencies import get_async_session, get_file_store
    from app.main import create_app
    from app.services import ingestion_service

    app = create_app()

    async def _session():
        async with session_factory() as s:
            yield s

    app.dependency_overrides[get_async_session] = _session
    app.dependency_overrides[get_file_store] = lambda: file_store

    queued: list = []
    monkeypatch.setattr(ingestion_service, "enqueue_ingestion", lambda job_id: queued.append(job_id))

    # M2 T12: every route is firm-scoped. The client acts as the default test firm unless a test
    # overrides the header (factories.make_engagement uses the same firm).
    from tests import factories

    async with session_factory() as s:
        firm = await factories.default_firm(s)
    monkeypatch.setattr(settings, "allow_firm_header", True)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", headers={"X-Firm-Id": str(firm.id)}
    ) as client:
        client.queued_jobs = queued  # type: ignore[attr-defined]
        client.default_firm_id = firm.id  # type: ignore[attr-defined]
        yield client
