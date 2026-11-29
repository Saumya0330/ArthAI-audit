"""The verifier (M13 section 6.5): no drafted sentence reaches a human unchecked. Two layers, both must pass.

1. ``deterministic_check`` (no model): every amount, date, PAN-like token, section / clause reference and claimed party of the draft must equal a value in the cited sources; phrases that conclude on the
   auditor's behalf fail outright. Amounts are compared as Decimals after removing Indian grouping and the rupee marks; ``1.23 lakh`` style word forms are NOT supported yet (plan Q4): a draft that uses
   them is reported as unmatched, never passed.
2. ``model_check``: the ``verifier`` alias judges every sentence from the draft and the sources only (it does not see how the draft was made).

The report is stored on the suggestion. Pass = the deterministic layer matched everything AND no sentence is unsupported or conclusory. A model layer that could not run (refused, failed) never passes."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.schemas import ClauseDraft, VerifierOut
from app.llm import llm_service
from app.llm import prompts as prompt_files

CONCLUSORY = ("is disallowed", "are disallowed", "is fraudulent", "are fraudulent", "violates", "violated", "is illegal", "is evasion", "tax evasion", "is non-compliant", "has evaded", "must be disallowed", "is liable to penalty")
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], start=1)}

_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_DMY = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
_DATE_TEXT = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})\b")
_SECTION = re.compile(r"\b(?:sec(?:tion)?s?\.?|s\.)\s*(\d+[A-Z]{0,3}(?:\([A-Za-z0-9]+\))*)", re.I)
_CLAUSE = re.compile(r"\bclause\s+(\d+[A-Za-z]?(?:\([A-Za-z0-9]+\))*)", re.I)
_PAN = re.compile(r"\b[A-Z]{5}(?:\d{4}|\*{4})[A-Z]\b")
_NUMBER = re.compile(r"(?<![\w.])(?:₹|Rs\.?|INR)?\s*(\d[\d,]*(?:\.\d+)?)(?![\w])")
_WORD_AMOUNT = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:lakh|lakhs|lac|crore|crores|million|billion)\b", re.I)


@dataclass
class Source:
    """One thing a draft may cite: ``id`` is what a claim cites; ``text`` is all the content the system holds for it (finding detail, clause value as text, law summary ...)."""
    id: str
    text: str
    kind: str = "data"
    parties: list[str] = field(default_factory=list)


def _norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _mask_spans(text: str, spans: list[tuple[int, int]]) -> str:
    out = list(text)
    for a, b in spans:
        out[a:b] = " " * (b - a)
    return "".join(out)


def extract(text: str) -> dict[str, set[Any]]:
    """The checkable tokens of a text: dates, sections, clauses, PAN-like tokens, amounts (Decimals). Dates, sections and PANs are masked before amounts are read, so a year or a section number is never taken as an amount."""
    dates: set[date] = set()
    spans: list[tuple[int, int]] = []
    for m in _DATE_ISO.finditer(text):
        try:
            dates.add(date(int(m[1]), int(m[2]), int(m[3])))
            spans.append(m.span())
        except ValueError:
            pass
    for m in _DATE_DMY.finditer(text):
        try:
            dates.add(date(int(m[3]), int(m[2]), int(m[1])))
            spans.append(m.span())
        except ValueError:
            pass
    for m in _DATE_TEXT.finditer(text):
        mon = MONTHS.get(m[2].lower()) or MONTHS.get(next((k for k in MONTHS if k.startswith(m[2].lower()[:3])), ""), 0)
        if mon:
            try:
                dates.add(date(int(m[3]), mon, int(m[1])))
                spans.append(m.span())
            except ValueError:
                pass
    sections = {m[1].lower().replace(" ", "") for m in _SECTION.finditer(text)}
    spans += [m.span() for m in _SECTION.finditer(text)]
    clauses = {m[1].lower() for m in _CLAUSE.finditer(text)}
    spans += [m.span() for m in _CLAUSE.finditer(text)]
    pans = set(_PAN.findall(text))
    spans += [m.span() for m in _PAN.finditer(text)]
    rest = _mask_spans(text, spans)
    numbers: set[Decimal] = set()
    for m in _NUMBER.finditer(rest):
        try:
            numbers.add(Decimal(m[1].replace(",", "")).normalize())
        except InvalidOperation:
            pass
    return {"dates": dates, "sections": sections, "clauses": clauses, "pans": pans, "numbers": numbers}


def _pool(sources: list[Source]) -> dict[str, set[Any]]:
    pool: dict[str, set[Any]] = {"dates": set(), "sections": set(), "clauses": set(), "pans": set(), "numbers": set()}
    for s in sources:
        for k, v in extract(s.text).items():
            pool[k] |= v
    return pool


def deterministic_check(text: str, sources: list[Source], claims: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``{passed, unmatched: [{type, token, reason}]}``; nothing here calls a model."""
    pool = _pool(sources)
    found = extract(text)
    bad: list[dict[str, str]] = []
    for w in _WORD_AMOUNT.findall(text):
        bad.append({"type": "amount", "token": w, "reason": "amounts in words (lakh, crore) are not supported; write the figure in digits"})
    for n in sorted(found["numbers"]):
        if n not in {x.normalize() for x in pool["numbers"]}:
            bad.append({"type": "amount", "token": str(n), "reason": "no cited source holds this number"})
    for d in sorted(found["dates"]):
        if d not in pool["dates"]:
            bad.append({"type": "date", "token": d.isoformat(), "reason": "no cited source holds this date"})
    for s in sorted(found["sections"]):
        if s not in pool["sections"]:
            bad.append({"type": "section", "token": s, "reason": "this section is not in any cited source or law-pack entry"})
    for c in sorted(found["clauses"]):
        if c not in pool["clauses"]:
            bad.append({"type": "clause", "token": c, "reason": "this clause reference is not in any cited source"})
    for p in sorted(found["pans"]):
        if p not in pool["pans"]:
            bad.append({"type": "pan", "token": p, "reason": "no cited source holds this PAN"})
    lowered = text.lower()
    for phrase in CONCLUSORY:
        if phrase in lowered:
            bad.append({"type": "conclusion", "token": phrase, "reason": "concludes on the auditor's behalf: phrase it as an observation"})
    by_id = {s.id: s for s in sources}
    for c in claims or []:
        src = by_id.get(str(c.get("source_id")))
        if src is None:
            bad.append({"type": "claim", "token": str(c.get("value")), "reason": f"claim cites an unknown source {c.get('source_id')!r}"})
            continue
        kind, value = c.get("type"), str(c.get("value", ""))
        if kind == "party":
            known = {_norm_key(x) for x in src.parties} | {_norm_key(src.text)}
            if _norm_key(value) not in {k for k in known if k} and not any(_norm_key(value) in k for k in known):
                bad.append({"type": "party", "token": value, "reason": "the cited source does not hold this party"})
            if _norm_key(value) not in _norm_key(text):
                bad.append({"type": "party", "token": value, "reason": "the claimed party is not in the draft text"})
        elif kind in ("amount", "count", "percentage"):
            try:
                v = Decimal(value.replace(",", "").replace("%", "").strip()).normalize()
            except InvalidOperation:
                bad.append({"type": kind, "token": value, "reason": "the claimed value is not a number"})
                continue
            if v not in {x.normalize() for x in extract(src.text)["numbers"]}:
                bad.append({"type": kind, "token": value, "reason": "the cited source does not hold this value"})
        elif kind == "date":
            ds = extract(value)["dates"]
            if not ds or not ds <= extract(src.text)["dates"]:
                bad.append({"type": "date", "token": value, "reason": "the cited source does not hold this date"})
        elif kind == "section":
            m = _SECTION.search(value) or re.match(r"(\S+)", value)
            tok = (m[1] if m else value).lower().replace(" ", "")
            if tok not in extract(src.text)["sections"] | {s.lower() for s in re.findall(r"\d+[A-Za-z]*(?:\([A-Za-z0-9]+\))*", src.text)}:
                bad.append({"type": "section", "token": value, "reason": "the cited source does not hold this section"})
    return {"passed": not bad, "unmatched": bad}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


async def model_check(db: AsyncSession, *, firm_id: uuid.UUID, engagement_id: uuid.UUID | None, text: str, sources: list[Source]) -> dict[str, Any]:
    """The ``verifier`` model call. Returns ``{ran, passed, sentences, error}``; a refusal or failure gives ``ran: False, passed: False``."""
    p = prompt_files.load("verifier")
    body = {"draft_sentences": _sentences(text), "sources": [{"id": s.id, "kind": s.kind, "text": llm_service.redact(s.text)[:4000]} for s in sources]}
    import json  # noqa: PLC0415

    try:
        res = await llm_service.complete("verifier", db=db, system=p.text, messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False)}], schema=VerifierOut, firm_id=firm_id,
                                         engagement_id=engagement_id, purpose="verify draft", prompt_version=p.version)
    except llm_service.LLMError as exc:
        return {"ran": False, "passed": False, "sentences": [], "error": f"{type(exc).__name__}: {exc}"}
    out: VerifierOut = res.data
    bad = [s for s in out.sentences if s.verdict != "supported"]
    return {"ran": True, "passed": not bad, "sentences": [s.model_dump() for s in out.sentences], "error": None}


async def verify_draft(db: AsyncSession, *, firm_id: uuid.UUID, engagement_id: uuid.UUID | None, draft: ClauseDraft | str, sources: list[Source]) -> dict[str, Any]:
    """The full report stored on a suggestion: ``{status: passed|failed, passed, deterministic, model, checked_at_version}``. The model layer is skipped when the deterministic layer already failed (nothing to gain)."""
    text = draft if isinstance(draft, str) else draft.text
    claims = [] if isinstance(draft, str) else [c.model_dump() for c in draft.claims]
    det = deterministic_check(text, sources, claims)
    model: dict[str, Any] = {"ran": False, "passed": False, "sentences": [], "error": "skipped: the deterministic check failed"}
    if det["passed"]:
        model = await model_check(db, firm_id=firm_id, engagement_id=engagement_id, text=text, sources=sources)
    passed = det["passed"] and model["passed"]
    return {"status": "passed" if passed else "failed", "passed": passed, "deterministic": det, "model": model, "prompt_version": prompt_files.load("verifier").version}
