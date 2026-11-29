"""Read-only tools of the agents (M13 section 4). Typed Python functions over the existing services, pinned to ONE engagement and its snapshot through ``AgentContext``; there is no raw SQL from a model,
every result is capped (``ROW_LIMIT``) and says when it was cut (``truncated``). Tools only read: nothing here commits, flushes or writes."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import law
from app.llm import llm_service
from app.m4 import explorer as ex
from app.models.audit_framework import Finding
from app.models.mapping import MappingEntry, MappingVersion
from app.models.tenancy import Engagement
from app.services import finding_service, form3cd_service
from app.services.errors import NotFoundError

ROW_LIMIT = 200


@dataclass
class AgentContext:
    db: AsyncSession
    firm_id: uuid.UUID
    engagement: Engagement
    snapshot_id: uuid.UUID
    allow_firm_history: bool = False

    @property
    def engagement_id(self) -> uuid.UUID:
        return self.engagement.id


async def build_context(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, *, allow_firm_history: bool = False) -> AgentContext:
    """Checks that the engagement belongs to the firm and resolves its active snapshot (404 otherwise)."""
    eng, snap = await ex.resolve(db, firm_id, engagement_id)
    return AgentContext(db, firm_id, eng, snap.id, allow_firm_history)


def _cap(limit: int | None) -> int:
    return max(1, min(limit or 50, ROW_LIMIT))


def _uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise NotFoundError("Not found") from None


# ----------------------------------------------------------------------------------------------- books (M4 explorer)
async def search_ledgers(ctx: AgentContext, text: str | None = None, group_id: str | None = None, nature: str | None = None, limit: int = 50) -> dict[str, Any]:
    n = _cap(limit)
    page = await ex.ledger_page(ctx.db, ctx.snapshot_id, search=text, group_id=_uuid(group_id) if group_id else None, nature=nature, nonzero=False, limit=n, offset=0,
                                include_optional=False, include_cancelled=False)
    return {**page, "truncated": page["total"] > n}


async def get_ledger(ctx: AgentContext, ledger_id: str) -> dict[str, Any]:
    """The ledger master and its monthly summary; PAN and GSTIN are masked (a model never needs the full identifier)."""
    out = await ex.ledger_detail(ctx.db, ctx.snapshot_id, _uuid(ledger_id), include_optional=False, include_cancelled=False)
    led = out.get("ledger") or {}
    for k in ("pan", "gstin"):
        led[k] = llm_service.redact(led.get(k)) or None
    return out


async def ledger_statement(ctx: AgentContext, ledger_id: str, date_from: date | None = None, date_to: date | None = None, limit: int = 50) -> dict[str, Any]:
    n = _cap(limit)
    out = await ex.statement(ctx.db, ctx.snapshot_id, _uuid(ledger_id), date_from=date_from, date_to=date_to, cursor=None, limit=n, include_optional=False, include_cancelled=False)
    return {**out, "truncated": out.get("next_cursor") is not None}


async def get_voucher(ctx: AgentContext, voucher_id: str) -> dict[str, Any]:
    return await ex.voucher_detail(ctx.db, ctx.snapshot_id, _uuid(voucher_id))


async def search_vouchers(ctx: AgentContext, vtype: str | None = None, date_from: date | None = None, date_to: date | None = None, ledger_id: str | None = None,
                          min_amount: Decimal | None = None, max_amount: Decimal | None = None, narration: str | None = None, limit: int = 50) -> dict[str, Any]:
    n = _cap(limit)
    out = await ex.voucher_register(ctx.db, ctx.snapshot_id, vtype=vtype, date_from=date_from, date_to=date_to, ledger_id=_uuid(ledger_id) if ledger_id else None, min_amount=min_amount,
                                    max_amount=max_amount, narration=narration, flags=None, cursor=None, limit=n, include_optional=False, include_cancelled=False)
    return {**out, "truncated": out.get("next_cursor") is not None}


# ----------------------------------------------------------------------------------------------- mapping (M5)
async def _mapping_version(ctx: AgentContext) -> MappingVersion | None:
    """The draft being worked on, else the latest approved version."""
    rows = (await ctx.db.execute(select(MappingVersion).where(MappingVersion.engagement_id == ctx.engagement_id).order_by(MappingVersion.version_no.desc()))).scalars().all()
    return next((v for v in rows if v.status == "draft"), None) or next((v for v in rows if v.status == "approved"), None)


def _entry(e: MappingEntry) -> dict[str, Any]:
    return {"ledger_key": e.ledger_key, "ledger_name": e.ledger_name, "head_code": e.head_code, "subhead_code": e.subhead_code, "tags": list(e.tags or []), "needs_review": e.needs_review, "reviewed": e.reviewed}


async def mapping_of(ctx: AgentContext, ledger_key: str) -> dict[str, Any] | None:
    v = await _mapping_version(ctx)
    if v is None:
        return None
    e = (await ctx.db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == v.id, MappingEntry.ledger_key == ledger_key))).scalar_one_or_none()
    return _entry(e) if e else None


async def ledgers_with_tag(ctx: AgentContext, tag: str, limit: int = 50) -> dict[str, Any]:
    v = await _mapping_version(ctx)
    if v is None:
        return {"items": [], "truncated": False}
    n = _cap(limit)
    rows = (await ctx.db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == v.id, MappingEntry.tags.any(tag)).order_by(MappingEntry.ledger_key).limit(n + 1))).scalars().all()
    return {"items": [_entry(e) for e in rows[:n]], "truncated": len(rows) > n}


async def firm_mapping_examples(ctx: AgentContext, ledger_name: str, k: int = 5) -> list[dict[str, Any]]:
    """Approved entries of the firm's OTHER engagements with the same ledger name: names, heads and tags only, no amounts. Only when the firm switched ``use_firm_history`` on."""
    if not ctx.allow_firm_history:
        return []
    key = ledger_name.strip().lower()
    rows = (await ctx.db.execute(
        select(MappingEntry).join(MappingVersion, MappingVersion.id == MappingEntry.mapping_version_id)
        .where(MappingVersion.firm_id == ctx.firm_id, MappingVersion.status == "approved", MappingVersion.engagement_id != ctx.engagement_id, MappingEntry.head_code.is_not(None))
        .order_by(MappingVersion.approved_at.desc().nulls_last()).limit(2000))).scalars().all()
    out, seen = [], set()
    for e in rows:
        if (e.ledger_name or "").strip().lower() == key and (e.head_code, tuple(e.tags or [])) not in seen:
            seen.add((e.head_code, tuple(e.tags or [])))
            out.append({"ledger_name": e.ledger_name, "head_code": e.head_code, "subhead_code": e.subhead_code, "tags": list(e.tags or [])})
    return out[: max(1, min(k, 10))]


# ----------------------------------------------------------------------------------------------- findings, clauses, law
def _finding(f: Finding) -> dict[str, Any]:
    return {"id": str(f.id), "stage": f.stage_key, "rule_id": f.rule_id, "severity": f.severity, "title": f.title, "detail": f.detail, "amount": str(f.amount) if f.amount is not None else None,
            "status": f.status, "category": f.category}


async def findings(ctx: AgentContext, stage: str | None = None, severity: str | None = None, status: str | None = None, search: str | None = None, limit: int = 50) -> dict[str, Any]:
    n = _cap(limit)
    rows, total = await finding_service.list_findings(ctx.db, ctx.firm_id, ctx.engagement_id, finding_service.FindingFilters(stage=stage, severity=severity, status=status, search=search), n, 0)
    return {"items": [_finding(f) for f in rows], "total": total, "truncated": total > n}


async def finding_detail(ctx: AgentContext, finding_id: str) -> dict[str, Any]:
    f = await ctx.db.get(Finding, _uuid(finding_id))
    if f is None or f.engagement_id != ctx.engagement_id:  # another engagement's finding is not found, whatever the firm
        raise NotFoundError("Finding not found")
    d = await finding_service.get_finding_detail(ctx.db, ctx.firm_id, f.id, 0, 20)
    out = {**_finding(f), "parameters": f.parameters, "population": f.population, "citations": [c.ref_id for c in d["citations"]], "evidence_count": f.evidence_count,
           "evidence": [{"seq": e.seq, "ref": getattr(e, "source_record_id", None) and str(e.source_record_id)} for e in d["evidence"]][:20],
           "comments": [e.note for e in d["events"] if e.event_type == "comment" and e.note][:20]}
    return out


async def clause_view(ctx: AgentContext, clause: str) -> dict[str, Any]:
    return await form3cd_service.clause_detail(ctx.db, ctx.firm_id, ctx.engagement_id, clause)


async def law_search(ctx: AgentContext, query: str, source_types: list[str] | None = None, limit: int = 8) -> list[dict[str, Any]]:
    return [law.entry_dict(r) for r in await law.search(ctx.db, query, source_types=source_types, fy_start=ctx.engagement.fy_start, fy_end=ctx.engagement.fy_end, limit=min(limit, 20))]


async def law_get(ctx: AgentContext, ref_id: str) -> dict[str, Any]:
    return law.entry_dict(await law.get(ctx.db, ref_id))


TOOLS = {"search_ledgers": search_ledgers, "get_ledger": get_ledger, "ledger_statement": ledger_statement, "get_voucher": get_voucher, "search_vouchers": search_vouchers, "mapping_of": mapping_of,
         "ledgers_with_tag": ledgers_with_tag, "firm_mapping_examples": firm_mapping_examples, "findings": findings, "finding_detail": finding_detail, "clause_view": clause_view,
         "law_search": law_search, "law_get": law_get}
