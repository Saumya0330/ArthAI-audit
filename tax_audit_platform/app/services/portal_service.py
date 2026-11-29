"""Portal files and match decisions (M9 sections 5, 7.1, 9). Engagement-level: not tied to a snapshot, not purged with one.

An upload is stored as a ``source_file`` (kind ``gst_portal``, sha256, a duplicate is a 409), parsed at once and recorded as one ``portal_file``;
a file that cannot be used is kept with ``status = failed`` and the reason, and none of its rows are written. A newer upload for the same
(kind, GSTIN, period) supersedes the older one (both kept)."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.m9 import parsers
from app.m9.keys import SOURCE_KIND
from app.m9.normalize import fy_months
from app.models.m9 import DECISIONS, MATCH_KINDS, PORTAL_KINDS, M9MatchDecision, PortalDocument, PortalFile
from app.models.onboarding import ClientGstRegistration
from app.models.source import SourceFile
from app.models.tenancy import Engagement
from app.services import scope, upload_service
from app.services.audit_service import record_audit
from app.services.errors import InvalidRequestError, NotFoundError
from app.storage.base import FileStore

ZERO_COUNTS: dict[str, Any] = {"documents": 0}


def allowed_periods(engagement: Engagement, after_months: int) -> list[str]:
    return fy_months(engagement.fy_start, after_months)


async def after_months(db: AsyncSession, engagement: Engagement) -> int:
    """Months after the year end that a portal period may fall in: the entered input, else the derived default (up to the Sec 16(4) cut-off month)."""
    from app.audit import inputs as inputs_mod  # noqa: PLC0415
    from app.m9.defaults import after_fy_months_default  # noqa: PLC0415

    entered = (await inputs_mod.current_values(db, engagement.id)).get("m9.include_2b_periods_after_fy")
    if entered is not None and entered.value not in (None, ""):
        return int(entered.value)
    return int(await after_fy_months_default(db, engagement))


def file_view(f: PortalFile, filename: str | None = None) -> dict[str, Any]:
    return {"portal_file_id": str(f.id), "kind": f.kind, "gstin": f.gstin, "period": f.period, "format": f.format, "status": f.status, "is_current": f.is_current,
            "parser_version": f.parser_version, "row_counts": f.row_counts, "error": f.error, "filename": filename, "uploaded_at": f.created_at.isoformat()}


async def _registrations(db: AsyncSession, engagement: Engagement) -> set[str]:
    return set((await db.execute(select(ClientGstRegistration.gstin).where(ClientGstRegistration.client_id == engagement.client_id))).scalars())


async def upload(db: AsyncSession, store: FileStore, firm_id: uuid.UUID, engagement_id: uuid.UUID, upload_file, actor_id: uuid.UUID | None, *, kind: str,
                 gstin: str | None = None, period: str | None = None) -> dict[str, Any]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    if kind not in PORTAL_KINDS:
        raise InvalidRequestError(f"kind must be one of {', '.join(PORTAL_KINDS)}")
    from app.m9.normalize import parse_period  # noqa: PLC0415

    period_norm = parse_period(period) if period else None
    if period and period_norm is None:
        raise InvalidRequestError("period must look like 2026-08 or 082026")
    sf = await upload_service.receive_upload(db, store, firm_id, engagement_id, upload_file, actor_id, kind=SOURCE_KIND)
    content = store.resolve(sf.storage_uri).read_bytes()
    error: str | None = None
    parsed: parsers.Parsed | None = None
    try:
        parsed = parsers.parse(kind, content, gstin=(gstin or "").strip().upper() or None, period=period_norm)
        registered = await _registrations(db, engagement)
        if parsed.gstin not in registered:
            raise parsers.ParseFailure(f"GSTIN {parsed.gstin} is not a registration of this client")
        if parsed.period not in allowed_periods(engagement, await after_months(db, engagement)):
            raise parsers.ParseFailure(f"Period {parsed.period} is outside the financial year and the allowed months after it")
    except parsers.ParseFailure as exc:
        error, parsed = str(exc), None
    pf = PortalFile(firm_id=firm_id, engagement_id=engagement_id, source_file_id=sf.id, kind=kind, gstin=parsed.gstin if parsed else (gstin or None),
                    period=parsed.period if parsed else period_norm, format=parsed.format if parsed else parsers.sniff(content), status="parsed" if parsed else "failed",
                    is_current=parsed is not None, parser_version=parsers.PARSER_VERSION, row_counts=parsed.row_counts if parsed else dict(ZERO_COUNTS), error=error,
                    uploaded_by=actor_id)
    if parsed:
        await db.execute(update(PortalFile).where(PortalFile.engagement_id == engagement_id, PortalFile.kind == kind, PortalFile.gstin == parsed.gstin,
                                                  PortalFile.period == parsed.period, PortalFile.is_current.is_(True)).values(is_current=False, status="superseded"))
    db.add(pf)
    await db.flush()
    if parsed:
        db.add_all([PortalDocument(firm_id=firm_id, engagement_id=engagement_id, portal_file_id=pf.id, **d) for d in parsed.documents])
    record_audit(db, firm_id=firm_id, action="portal_file.uploaded", object_type="portal_file", object_id=pf.id, actor_id=actor_id,
                 detail={"kind": kind, "status": pf.status})
    await db.commit()
    return file_view(pf, sf.filename)


async def list_files(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, kind: str | None = None) -> dict[str, Any]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    q = select(PortalFile, SourceFile.filename).join(SourceFile, SourceFile.id == PortalFile.source_file_id).where(PortalFile.engagement_id == engagement_id)
    if kind:
        q = q.where(PortalFile.kind == kind)
    rows = (await db.execute(q.order_by(PortalFile.created_at.desc(), PortalFile.id))).all()
    periods = allowed_periods(engagement, await after_months(db, engagement))
    coverage = {k: {p: None for p in periods} for k in PORTAL_KINDS}
    for f, _name in rows:
        if f.is_current and f.status == "parsed" and f.period in coverage[f.kind]:
            coverage[f.kind][f.period] = {"portal_file_id": str(f.id), "gstin": f.gstin}
    return {"items": [file_view(f, name) for f, name in rows], "coverage": coverage, "periods": periods}


async def documents(db: AsyncSession, firm_id: uuid.UUID, portal_file_id: uuid.UUID, section: str | None, limit: int, offset: int) -> dict[str, Any]:
    f = await db.get(PortalFile, portal_file_id)
    if f is None or f.firm_id != firm_id:
        raise NotFoundError("Portal file not found")
    q = select(PortalDocument).where(PortalDocument.portal_file_id == f.id)
    if section:
        q = q.where(PortalDocument.section == section)
    rows = (await db.execute(q.order_by(PortalDocument.section, PortalDocument.doc_date, PortalDocument.doc_no, PortalDocument.id))).scalars().all()
    return {"items": [{"id": str(r.id), "section": r.section, "counterparty_gstin": r.counterparty_gstin, "counterparty_name": r.counterparty_name, "doc_type": r.doc_type,
                       "doc_no": r.doc_no, "doc_date": r.doc_date.isoformat() if r.doc_date else None, "value": str(r.value) if r.value is not None else None,
                       "taxable_value": str(r.taxable_value), "igst": str(r.igst), "cgst": str(r.cgst), "sgst": str(r.sgst), "cess": str(r.cess),
                       "itc_available": r.itc_available, "itc_unavailable_reason": r.itc_unavailable_reason, "reverse_charge": r.reverse_charge,
                       "place_of_supply": r.place_of_supply} for r in rows[offset: offset + limit]], "total": len(rows), "limit": limit, "offset": offset}


async def decide(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    """Record the auditor's decision on a probable pair. A later decision on the same pair replaces the earlier (both rows are kept)."""
    await scope.get_engagement(db, engagement_id, firm_id)
    kind, decision = body.get("kind"), body.get("decision")
    if kind not in MATCH_KINDS:
        raise InvalidRequestError(f"kind must be one of {', '.join(MATCH_KINDS)}")
    if decision not in DECISIONS:
        raise InvalidRequestError("decision must be 'accept' or 'reject'")
    books_key, portal_key = (body.get("books_key") or "").strip(), (body.get("portal_key") or "").strip()
    if not books_key or not portal_key:
        raise InvalidRequestError("books_key and portal_key are required")
    await db.execute(update(M9MatchDecision).where(M9MatchDecision.engagement_id == engagement_id, M9MatchDecision.kind == kind,
                                                   M9MatchDecision.books_key == books_key, M9MatchDecision.portal_key == portal_key,
                                                   M9MatchDecision.is_current.is_(True)).values(is_current=False))
    row = M9MatchDecision(firm_id=firm_id, engagement_id=engagement_id, kind=kind, books_key=books_key, portal_key=portal_key, decision=decision, note=body.get("note"),
                          actor_id=actor_id)
    db.add(row)
    await db.flush()
    record_audit(db, firm_id=firm_id, action=f"gst_match.{decision}", object_type="m9_match_decision", object_id=row.id, actor_id=actor_id, detail={"kind": kind})
    await db.commit()
    return {"id": str(row.id), "kind": kind, "books_key": books_key, "portal_key": portal_key, "decision": decision, "note": row.note}
