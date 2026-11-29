"""Local filesystem implementation of FileStore."""
import os
import shutil
from pathlib import Path
from typing import BinaryIO


class LocalFileStore:
    """
    SHA256-addressed local filesystem store.
    Layout: {base_dir}/{sha256[:2]}/{sha256[2:4]}/{sha256}
    """

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, sha256: str) -> Path:
        return self.base_dir / sha256[:2] / sha256[2:4] / sha256

    def store(self, sha256: str, stream: BinaryIO) -> str:
        dest = self._path_for(sha256)
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling temp file then rename: a crash never leaves a half-written
        # file under its final (content-addressed) name.
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as f:
            shutil.copyfileobj(stream, f)
        os.replace(tmp, dest)
        return dest.relative_to(self.base_dir).as_posix()

    def resolve(self, storage_uri: str) -> Path:
        return self.base_dir / storage_uri

    def exists(self, sha256: str) -> bool:
        return self._path_for(sha256).exists()

    def delete(self, storage_uri: str) -> None:
        path = self.base_dir / storage_uri
        if path.exists():
            path.unlink()
