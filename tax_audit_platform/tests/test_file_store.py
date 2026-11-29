"""LocalFileStore tests (T5: store, resolve, exists, delete)."""
import hashlib
import io

from app.storage.local import LocalFileStore


def test_store_resolve_exists_delete(tmp_path):
    store = LocalFileStore(tmp_path / "raw")
    content = b"<ENVELOPE/>"
    sha = hashlib.sha256(content).hexdigest()

    assert not store.exists(sha)
    uri = store.store(sha, io.BytesIO(content))

    assert uri == f"{sha[:2]}/{sha[2:4]}/{sha}"  # SHA256-addressed, forward slashes
    assert store.exists(sha)
    assert store.resolve(uri).read_bytes() == content
    assert not list((tmp_path / "raw").rglob("*.part"))  # temp file renamed away

    store.delete(uri)
    assert not store.exists(sha)
    store.delete(uri)  # deleting twice is harmless


def test_store_same_hash_twice_is_idempotent(tmp_path):
    store = LocalFileStore(tmp_path)
    sha = hashlib.sha256(b"x").hexdigest()
    assert store.store(sha, io.BytesIO(b"x")) == store.store(sha, io.BytesIO(b"x"))
