"""Law-pack retrieval and the "Ask the law pack" agent (M13 section 7). Search is Postgres full text over ``law_reference`` (our short summaries and citations, not full copyrighted texts), ranked by text
relevance and then by authority level (1 = the Act, 4 = secondary), limited to entries in force during the engagement's financial year. The model answers ONLY from the retrieved entries; when nothing
relevant is retrieved the answer is "the law pack has nothing relevant" and no model call is made."""
from __future__ import annotations

import json
import re
import uuid
from datetime import date
from typing import Any

from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import LawAnswer
from app.llm import llm_service
from app.llm import prompts as prompt_files
from app.models.audit_framework import LawReference
from app.services import library_service

WORD = re.compile(r"[A-Za-z0-9]{3,}")
MAX_ENTRIES = 8


def _query_words(question: str) -> list[str]:
    seen: list[str] = []
    for w in WORD.findall(question.lower()):
        if w not in seen:
            seen.append(w)
    return seen[:12]


async def search(db: AsyncSession, query: str, *, source_types: list[str] | None = None, fy_start: date | None = None, fy_end: date | None = None, limit: int = MAX_ENTRIES) -> list[LawReference]:
    """Entries matching ANY word of the query (ranked), in force during the financial year when it is given."""
    words = _query_words(query)
    if not words:
        return []
    tsq = func.to_tsquery(cast("english", REGCONFIG), " | ".join(words))
    cond = [LawReference.search_tsv.op("@@")(tsq)]
    if source_types:
        cond.append(LawReference.source_type.in_(source_types))
    if fy_end is not None:
        cond.append(or_(LawReference.effective_from.is_(None), LawReference.effective_from <= fy_end))
    if fy_start is not None:
        cond.append(or_(LawReference.effective_to.is_(None), LawReference.effective_to >= fy_start))
    rows = (await db.execute(select(LawReference).where(*cond).order_by(func.ts_rank(LawReference.search_tsv, tsq).desc(), LawReference.authority_level, LawReference.ref_id).limit(limit))).scalars().all()
    return list(rows)


async def get(db: AsyncSession, ref_id: str) -> LawReference:
    return await library_service.get_law_reference(db, ref_id)


def entry_dict(r: LawReference) -> dict[str, Any]:
    return {"ref_id": r.ref_id, "source_type": r.source_type, "authority_level": r.authority_level, "title": r.title, "citation_text": r.citation_text, "summary": r.summary,
            "effective_from": r.effective_from.isoformat() if r.effective_from else None, "effective_to": r.effective_to.isoformat() if r.effective_to else None}


async def ask(db: AsyncSession, *, firm_id: uuid.UUID, engagement_id: uuid.UUID | None, question: str, fy_start: date | None = None, fy_end: date | None = None) -> dict[str, Any]:
    """``{answer, citations, found, entries}``. Citations that are not among the retrieved entries are dropped and the answer is marked not found when none is left."""
    entries = await search(db, question, fy_start=fy_start, fy_end=fy_end)
    if not entries:
        return {"answer": "The law pack has nothing relevant to this question.", "citations": [], "found": False, "entries": []}
    p = prompt_files.load("law_answer")
    body = {"question": question, "financial_year": {"from": fy_start.isoformat() if fy_start else None, "to": fy_end.isoformat() if fy_end else None}, "entries": [entry_dict(e) for e in entries]}
    res = await llm_service.complete("law_answer", db=db, system=p.text, messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False)}], schema=LawAnswer, firm_id=firm_id,
                                     engagement_id=engagement_id, purpose="law question", prompt_version=p.version)
    out: LawAnswer = res.data
    known = {e.ref_id for e in entries}
    cites = [c for c in out.citations if c in known]
    if out.found and not cites:
        return {"answer": "The law pack has nothing relevant to this question.", "citations": [], "found": False, "entries": [entry_dict(e) for e in entries]}
    return {"answer": out.answer, "citations": cites, "found": out.found, "entries": [entry_dict(e) for e in entries]}
