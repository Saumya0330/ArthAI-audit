"""Dependency injection: DB session, file store, current user."""
from __future__ import annotations

import uuid
from functools import lru_cache

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import get_async_session
from app.models.tenancy import AppUser, Firm
from app.services.errors import UnauthorizedError
from app.storage.base import FileStore
from app.storage.local import LocalFileStore

__all__ = ["get_async_session", "get_file_store", "get_current_user_id", "get_current_firm_id"]


@lru_cache
def get_file_store() -> FileStore:
    return LocalFileStore(settings.file_storage_base)


async def get_current_user_id(x_user_id: str | None = Header(default=None)) -> uuid.UUID | None:
    """
    PLACEHOLDER for authentication. M1 has no auth layer yet: callers may pass an
    ``X-User-Id`` header which is recorded on uploads / dispositions / audit events.
    Replace this single dependency when real auth (and tenancy checks) arrive.
    """
    if x_user_id is None:
        return None
    try:
        return uuid.UUID(x_user_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="X-User-Id must be a UUID") from None


def _parse_uuid(value: str, header: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{header} must be a UUID") from None


async def get_current_firm_id(
    x_user_id: str | None = Header(default=None),
    x_firm_id: str | None = Header(default=None),
    db: AsyncSession = Depends(get_async_session),
) -> uuid.UUID:
    """
    Firm context (M2 §6.8). Order:
      1. ``X-User-Id`` resolving to an ``app_user`` -> that user's firm
      2. ``X-Firm-Id`` naming an existing firm, only if ``AUDIT_ALLOW_FIRM_HEADER`` is true
      3. otherwise 401
    Real authentication later replaces only the internals of this function.
    """
    if x_user_id:
        user = await db.get(AppUser, _parse_uuid(x_user_id, "X-User-Id"))
        if user is not None:
            return user.firm_id
    if x_firm_id and settings.allow_firm_header:
        firm_id = _parse_uuid(x_firm_id, "X-Firm-Id")
        if await db.get(Firm, firm_id) is not None:
            return firm_id
    raise UnauthorizedError("No firm context: send X-User-Id (or X-Firm-Id in development).")
