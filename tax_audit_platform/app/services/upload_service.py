"""File receipt: stream to temp while hashing, de-duplicate per engagement, store by SHA256."""
from __future__ import annotations

import hashlib
import os
import tempfile
import uuid
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.source import SourceFile
from app.services import scope
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, InvalidRequestError, PayloadTooLargeError
from app.storage.base import FileStore

CHUNK = 64 * 1024


class _AsyncReadable(Protocol):
    filename: str | None
    size: int | None

    async def read(self, size: int = -1) -> bytes: ...


async def receive_upload(
    db: AsyncSession,
    file_store: FileStore,
    firm_id: uuid.UUID,
    engagement_id: uuid.UUID,
    upload: _AsyncReadable,
    uploaded_by: uuid.UUID | None = None,
    *,
    kind: str = "tally_export",
) -> SourceFile:
    """
    1. Validate: engagement exists, declared size under the limit
    2. Stream to a temp file while computing SHA256 (and enforcing the limit while streaming)
    3. Reject an identical file already uploaded for this engagement (409)
    4. Move into permanent SHA256-addressed storage
    5. Create the ``source_file`` row
    """
    engagement = await scope.get_engagement(db, engagement_id, firm_id)

    limit = settings.max_upload_size_bytes
    if upload.size and upload.size > limit:
        raise PayloadTooLargeError("File exceeds maximum upload size")

    hasher = hashlib.sha256()
    size = 0
    fd, tmp_name = tempfile.mkstemp(prefix="upload_", suffix=".part")
    temp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            while chunk := await upload.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    raise PayloadTooLargeError("File exceeds maximum upload size")
                hasher.update(chunk)
                f.write(chunk)
        if size == 0:
            raise InvalidRequestError("Uploaded file is empty")
        sha256 = hasher.hexdigest()

        duplicate = (
            await db.execute(
                select(SourceFile.id).where(
                    SourceFile.engagement_id == engagement_id, SourceFile.sha256 == sha256
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ConflictError("Identical file already uploaded for this engagement")

        if file_store.exists(sha256):
            storage_uri = f"{sha256[:2]}/{sha256[2:4]}/{sha256}"  # content-addressed: same bytes
        else:
            with open(temp_path, "rb") as f:
                storage_uri = file_store.store(sha256, f)
    finally:
        temp_path.unlink(missing_ok=True)

    source_file = SourceFile(
        engagement_id=engagement_id,
        firm_id=engagement.firm_id,
        filename=Path(upload.filename or "upload").name,
        sha256=sha256,
        size_bytes=size,
        storage_uri=storage_uri,
        uploaded_by=uploaded_by,
        kind=kind,
        status="uploaded",
    )
    db.add(source_file)
    try:
        await db.flush()
    except IntegrityError:  # lost a race with a concurrent identical upload
        await db.rollback()
        raise ConflictError("Identical file already uploaded for this engagement") from None
    record_audit(
        db, firm_id=engagement.firm_id, actor_id=uploaded_by, action="file.uploaded",
        object_type="source_file", object_id=source_file.id,
        detail={"size_bytes": size, "sha256": sha256},
    )
    await db.commit()
    await db.refresh(source_file)
    return source_file
