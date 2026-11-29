"""FileStore protocol — swap in S3/GCS later without touching callers."""
from pathlib import Path
from typing import BinaryIO, Protocol


class FileStore(Protocol):
    def store(self, sha256: str, stream: BinaryIO) -> str:
        """Store file content. Returns storage_uri (relative path)."""
        ...

    def resolve(self, storage_uri: str) -> Path:
        """Return absolute path for a stored file."""
        ...

    def exists(self, sha256: str) -> bool: ...

    def delete(self, storage_uri: str) -> None: ...
