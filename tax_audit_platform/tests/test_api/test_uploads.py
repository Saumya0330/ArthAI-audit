import hashlib
import uuid

import pytest

from app.config import settings
from tests import factories as f

pytestmark = pytest.mark.db


async def _engagement(db):
    eng = await f.make_engagement(db)
    return str(eng.id)


async def test_upload_computes_sha256_and_stores_file(api_client, db_session, file_store):
    eid = await _engagement(db_session)
    content = b"<ENVELOPE><TALLYMESSAGE/></ENVELOPE>"
    r = await api_client.post(f"/api/v1/engagements/{eid}/uploads", files={"file": ("tally.xml", content)})
    assert r.status_code == 201
    body = r.json()
    sha = hashlib.sha256(content).hexdigest()
    assert body["sha256"] == sha and body["size_bytes"] == len(content)
    assert file_store.exists(sha)
    assert file_store.resolve(f"{sha[:2]}/{sha[2:4]}/{sha}").read_bytes() == content


async def test_duplicate_upload_rejected_with_409(api_client, db_session):
    eid = await _engagement(db_session)
    for expected in (201, 409):
        r = await api_client.post(f"/api/v1/engagements/{eid}/uploads", files={"file": ("a.xml", b"same bytes")})
        assert r.status_code == expected
    assert "already uploaded" in r.json()["detail"]


async def test_same_file_allowed_in_another_engagement(api_client, db_session):
    e1, e2 = await _engagement(db_session), await _engagement(db_session)
    for eid in (e1, e2):
        r = await api_client.post(f"/api/v1/engagements/{eid}/uploads", files={"file": ("a.xml", b"same bytes")})
        assert r.status_code == 201


async def test_upload_unknown_engagement_404(api_client):
    r = await api_client.post(f"/api/v1/engagements/{uuid.uuid4()}/uploads", files={"file": ("a.xml", b"x")})
    assert r.status_code == 404


async def test_empty_file_rejected(api_client, db_session):
    eid = await _engagement(db_session)
    r = await api_client.post(f"/api/v1/engagements/{eid}/uploads", files={"file": ("a.xml", b"")})
    assert r.status_code == 422


async def test_oversize_file_rejected_413_and_nothing_left_behind(api_client, db_session, file_store, monkeypatch):
    eid = await _engagement(db_session)
    monkeypatch.setattr(settings, "max_upload_size_bytes", 10)
    r = await api_client.post(f"/api/v1/engagements/{eid}/uploads", files={"file": ("a.xml", b"x" * 100)})
    assert r.status_code == 413
    assert not any(p.is_file() for p in file_store.base_dir.rglob("*"))
