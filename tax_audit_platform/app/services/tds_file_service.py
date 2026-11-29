"""26AS / AIS files (M10 section 6): upload, parse, list. Engagement-level, like the GST portal files: stored as a ``source_file`` (kind ``tds_portal``, sha256, a duplicate is a 409),
parsed at once and recorded as one ``tds_portal_file``. A file that cannot be used is kept with ``status = failed`` and the reason. A newer upload of the same kind supersedes the older."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.m10 import portal
from app.models.m10 import TDS_FILE_KINDS, TdsPortalEntry, TdsPortalFile
from app.models.source import SourceFile
from app.models.tenancy import Client
from app.services import scope, upload_service
from app.services.audit_service import record_audit
from app.services.errors import InvalidRequestError, NotFoundError
from app.storage.base import FileStore

SOURCE_KIND = "tds_portal"


def fy_label(engagement) -> str:
    return f"{engagement.fy_start.year}-{str(engagement.fy_end.year)[2:]}"


def view(f: TdsPortalFile, filename: str | None = None) -> dict[str, Any]:
    return {"tds_file_id": str(f.id), "kind": f.kind, "pan": f.pan, "financial_year": f.assessment_year, "format": f.format, "status": f.status, "is_current": f.is_current,
            "parser_version": f.parser_version, "row_counts": f.row_counts, "error": f.error, "filename": filename, "uploaded_at": f.created_at.isoformat()}


async def upload(db: AsyncSession, store: FileStore, firm_id: uuid.UUID, engagement_id: uuid.UUID, upload_file, actor_id: uuid.UUID | None, *, kind: str) -> dict[str, Any]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    if kind not in TDS_FILE_KINDS:
        raise InvalidRequestError(f"kind must be one of {', '.join(TDS_FILE_KINDS)}")
    client = await db.get(Client, engagement.client_id)
    sf = await upload_service.receive_upload(db, store, firm_id, engagement_id, upload_file, actor_id, kind=SOURCE_KIND)
    content = store.resolve(sf.storage_uri).read_bytes()
    parsed, error = None, None
    try:
        parsed = portal.parse(kind, content)
        if client is not None and client.pan and parsed.pan != client.pan:
            raise portal.ParseFailure(f"The file is for PAN {parsed.pan}, not the client's PAN")
        if parsed.financial_year != fy_label(engagement):
            raise portal.ParseFailure(f"The file is for the financial year {parsed.financial_year}, not {fy_label(engagement)}")
    except portal.ParseFailure as exc:
        error, parsed = str(exc), None
    f = TdsPortalFile(firm_id=firm_id, engagement_id=engagement_id, source_file_id=sf.id, kind=kind, pan=parsed.pan if parsed else None, assessment_year=parsed.financial_year if parsed else None,
                      format="text", status="parsed" if parsed else "failed", is_current=parsed is not None, parser_version=portal.PARSER_VERSION,
                      row_counts=parsed.row_counts if parsed else {"entries": 0}, error=error, uploaded_by=actor_id)
    if parsed:
        await db.execute(update(TdsPortalFile).where(TdsPortalFile.engagement_id == engagement_id, TdsPortalFile.kind == kind, TdsPortalFile.is_current.is_(True))
                         .values(is_current=False, status="superseded"))
    db.add(f)
    await db.flush()
    if parsed:
        db.add_all([TdsPortalEntry(firm_id=firm_id, engagement_id=engagement_id, tds_portal_file_id=f.id, kind=kind, **e) for e in parsed.entries])
    record_audit(db, firm_id=firm_id, action="tds_file.uploaded", object_type="tds_portal_file", object_id=f.id, actor_id=actor_id, detail={"kind": kind, "status": f.status})
    await db.commit()
    return view(f, sf.filename)


async def list_files(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, kind: str | None = None) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    q = select(TdsPortalFile, SourceFile.filename).join(SourceFile, SourceFile.id == TdsPortalFile.source_file_id).where(TdsPortalFile.engagement_id == engagement_id)
    if kind:
        q = q.where(TdsPortalFile.kind == kind)
    rows = (await db.execute(q.order_by(TdsPortalFile.created_at.desc(), TdsPortalFile.id))).all()
    return {"items": [view(f, name) for f, name in rows]}


async def entries(db: AsyncSession, firm_id: uuid.UUID, file_id: uuid.UUID, limit: int, offset: int) -> dict[str, Any]:
    f = await db.get(TdsPortalFile, file_id)
    if f is None or f.firm_id != firm_id:
        raise NotFoundError("File not found")
    rows = (await db.execute(select(TdsPortalEntry).where(TdsPortalEntry.tds_portal_file_id == f.id)
                             .order_by(TdsPortalEntry.deductor_name, TdsPortalEntry.transaction_date, TdsPortalEntry.id))).scalars().all()
    return {"items": [{"id": str(r.id), "deductor_tan": r.deductor_tan, "deductor_name": r.deductor_name, "section": r.section,
                       "transaction_date": r.transaction_date.isoformat() if r.transaction_date else None, "amount_paid_credited": str(r.amount_paid_credited),
                       "tds_deposited": str(r.tds_deposited), "status": r.status, "quarter": r.quarter, "raw": r.raw} for r in rows[offset: offset + limit]], "total": len(rows), "limit": limit,
            "offset": offset}
