"""The ONE file that knows about LLM providers and models (master C8, M13 section 3). Nothing else in ``app/`` may import a provider SDK or name a model id (``tests/test_llm_boundary.py``).

* ``TASK_MODELS`` maps a task alias to its settings; the model id of every alias is ``DEFAULT_MODEL`` unless ``AUDIT_LLM_MODEL__<ALIAS>`` or ``AUDIT_LLM_DEFAULT_MODEL`` says otherwise.
* ``AUDIT_LLM_PROVIDER`` is ``gemini`` (default, via ``langchain_google_genai``; key ``GEMINI_API_KEY`` from the environment or ``app/.env``), ``anthropic`` or ``fake`` (tests: canned responses registered with ``register_fake``).
* ``complete`` is the only way to make a request: AI switched on for the firm, result cache, monthly budget, refusal handling, schema validation with one retry, and one ``llm_call`` row of usage (no prompt or completion text is stored).

The Gemini and Anthropic adapters have NOT been run against the live API (no key is used in development and no client data may be sent); `[VERIFY]` them with the live smoke test
(``AUDIT_LLM_LIVE_SMOKE=1``) before relying on them. The price table is an estimate used for budgets, `[VERIFY]` against the provider's price list."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.m13 import FirmAiSettings, LlmCall, LlmResultCache

DEFAULT_MODEL = "gemini-3.6-flash"  # override per alias with AUDIT_LLM_MODEL__<ALIAS> or for all with AUDIT_LLM_DEFAULT_MODEL
ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"  # app/.env, holds GEMINI_API_KEY
ALIASES = ("mapping_suggest", "narration_leads", "query_plan", "clause_draft", "verifier", "triage", "py_ledger_link", "law_answer")
# (input, output, cache read) US dollars per million tokens: an ESTIMATE for budgets `[VERIFY]`
PRICES: dict[str, tuple[Decimal, Decimal, Decimal]] = {DEFAULT_MODEL: (Decimal("1.25"), Decimal("10"), Decimal("0.31"))}  # gemini-2.5-pro, prompts up to 200k tokens
FALLBACK_PRICE = (Decimal("1.25"), Decimal("10"), Decimal("0.31"))
BATCH_DISCOUNT = Decimal("0.5")


@dataclass(frozen=True)
class TaskModel:
    alias: str
    effort: str  # low | medium | high
    max_tokens: int
    timeout_s: int
    schema_name: str | None


TASK_MODELS: dict[str, TaskModel] = {
    "mapping_suggest": TaskModel("mapping_suggest", "medium", 8000, 120, "MappingSuggestions"),
    "narration_leads": TaskModel("narration_leads", "medium", 8000, 120, "NarrationLeads"),
    "query_plan": TaskModel("query_plan", "medium", 3000, 60, "QueryPlanOut"),
    "clause_draft": TaskModel("clause_draft", "high", 6000, 120, "ClauseDraft"),
    "verifier": TaskModel("verifier", "high", 6000, 120, "VerifierOut"),
    "triage": TaskModel("triage", "low", 6000, 90, "TriageOut"),
    "py_ledger_link": TaskModel("py_ledger_link", "medium", 6000, 90, "LedgerLinks"),
    "law_answer": TaskModel("law_answer", "medium", 3000, 60, "LawAnswer"),
}


class LLMError(Exception):
    """Base of every error of this module."""


class LLMDisabled(LLMError):
    """AI is off for the firm (the default) or for this alias."""


class LLMBudgetExceeded(LLMError):
    """The firm's monthly budget is used up."""


class LLMRefusal(LLMError):
    """The model declined; the caller records 'no suggestion' and never retries with an altered prompt."""


class LLMOutputError(LLMError):
    """The output did not match the schema, also after one retry."""


class LLMTimeout(LLMError):
    """The provider did not answer within the task's time limit."""


@dataclass
class LLMResult:
    text: str | None
    data: Any | None
    model_id: str
    provider: str
    usage: dict[str, int]
    latency_ms: int
    request_id: str | None
    stop_reason: str | None
    fallback_used: bool = False
    from_cache: bool = False
    llm_call_id: str | None = None
    inputs_digest: str | None = None
    prompt_version: str | None = None


# ----------------------------------------------------------------------------------------------- configuration
def provider_name() -> str:
    return os.environ.get("AUDIT_LLM_PROVIDER", "gemini").strip().lower()


def model_for(alias: str) -> str:
    """The model id of an alias: env ``AUDIT_LLM_MODEL__<ALIAS>``, else ``AUDIT_LLM_DEFAULT_MODEL``, else the default."""
    if alias not in TASK_MODELS:
        raise LLMError(f"unknown task alias {alias!r}")
    return os.environ.get(f"AUDIT_LLM_MODEL__{alias.upper()}") or os.environ.get("AUDIT_LLM_DEFAULT_MODEL") or DEFAULT_MODEL


async def get_settings(db: AsyncSession, firm_id: uuid.UUID) -> FirmAiSettings:
    s = await db.get(FirmAiSettings, firm_id)
    return s if s is not None else FirmAiSettings(firm_id=firm_id, enabled=False, use_firm_history=False, allow_party_names=True, debug_capture=False, alias_flags={})


async def is_enabled(db: AsyncSession, firm_id: uuid.UUID, alias: str | None = None) -> bool:
    s = await get_settings(db, firm_id)
    return bool(s.enabled) and (alias is None or (s.alias_flags or {}).get(alias, True) is not False)


# ----------------------------------------------------------------------------------------------- redaction
_GSTIN = re.compile(r"\b(\d{2})([A-Z]{5})(\d{4})([A-Z])(\d)Z([A-Z\d])\b")
_PAN = re.compile(r"\b([A-Z]{5})(\d{4})([A-Z])\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")


def redact(text: str | None) -> str:
    """Masks GSTIN (``27ABCPX****F1Z5`` keeps the state and the last characters), PAN (``ABCPX****F``), e-mail addresses and mobile numbers before text goes to a model."""
    if not text:
        return ""
    text = _GSTIN.sub(lambda m: f"{m[1]}{m[2]}****{m[4]}{m[5]}Z{m[6]}", text)
    text = _PAN.sub(lambda m: f"{m[1]}****{m[3]}", text)
    text = _EMAIL.sub("[email]", text)
    return _PHONE.sub("[phone]", text)


# ----------------------------------------------------------------------------------------------- providers
@dataclass
class Request:
    alias: str
    model_id: str
    system: str
    messages: list[dict[str, Any]]
    schema: dict[str, Any] | None
    task: TaskModel


@dataclass
class Raw:
    text: str
    input_tokens: int
    output_tokens: int
    cache_tokens: int
    stop_reason: str
    request_id: str | None
    fallback_used: bool = False


class Refuse:
    """Returned by a fake handler to simulate a refusal."""


_FAKES: dict[str, Callable[[Request], Any]] = {}


def register_fake(alias: str, handler: Callable[[Request], Any]) -> None:
    """Tests: ``handler(request)`` returns a dict (sent as JSON), a string, or ``Refuse()``."""
    _FAKES[alias] = handler


def reset_fakes() -> None:
    _FAKES.clear()


async def _fake_generate(req: Request) -> Raw:
    handler = _FAKES.get(req.alias)
    if handler is None:
        raise LLMError(f"the fake provider has no response registered for {req.alias}")
    out = handler(req)
    prompt_len = len(req.system) + sum(len(str(m.get("content"))) for m in req.messages)
    if isinstance(out, Refuse):
        return Raw("", prompt_len // 4, 0, 0, "refusal", f"fake-{uuid.uuid4().hex[:8]}")
    text = out if isinstance(out, str) else json.dumps(out, sort_keys=True)
    return Raw(text, prompt_len // 4, len(text) // 4, 0, "end_turn", f"fake-{uuid.uuid4().hex[:8]}")


def _anthropic_kwargs(req: Request) -> dict[str, Any]:
    output_config: dict[str, Any] = {"effort": req.task.effort}
    if req.schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": req.schema}
    return {"model": req.model_id, "max_tokens": req.task.max_tokens, "messages": req.messages, "output_config": output_config,
            "system": [{"type": "text", "text": req.system, "cache_control": {"type": "ephemeral"}}]}  # the stable prefix is cached


async def _anthropic_generate(req: Request) -> Raw:
    try:
        import anthropic  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise LLMError("the anthropic package is not installed") from exc
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise LLMError("ANTHROPIC_API_KEY is not set")
    client = anthropic.AsyncAnthropic(max_retries=2, timeout=req.task.timeout_s)
    kwargs = _anthropic_kwargs(req)
    fallback = os.environ.get("AUDIT_LLM_SERVER_FALLBACK") == "1"  # `[VERIFY]` the beta name and shape live before switching this on
    if fallback:
        resp = await client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"}, **kwargs)
    else:
        resp = await client.messages.create(**kwargs)
    text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
    u = resp.usage
    return Raw(text, getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0, getattr(u, "cache_read_input_tokens", 0) or 0, resp.stop_reason or "", getattr(resp, "id", None),
               fallback_used=bool(getattr(resp, "fallback_used", False)))


_THINKING_BUDGET = {"low": 1024, "medium": 4096, "high": 8192}  # Gemini "thinking" tokens per effort level (they count against max_output_tokens)
_GEMINI_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY"}  # finish reasons treated as a refusal


def _gemini_text(content: Any) -> str:
    """The text of a LangChain message: a string, or a list of blocks (strings and ``{"type": "text"}`` dicts; thought blocks are skipped)."""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for b in content or []:
        if isinstance(b, str):
            parts.append(b)
        elif isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
    return "".join(parts)


async def _gemini_generate(req: Request) -> Raw:
    try:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: PLC0415
        from langchain_google_genai import ChatGoogleGenerativeAI  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise LLMError("the langchain-google-genai package is not installed") from exc
    load_dotenv(ENV_FILE, override=False)  # GEMINI_API_KEY lives in app/.env; a variable already in the environment wins
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise LLMError(f"GEMINI_API_KEY is not set (put it in {ENV_FILE} or the environment)")
    system = req.system
    if req.schema is not None:  # the prompt carries the schema; Gemini is asked for JSON and the answer is validated by Pydantic in complete()
        system += "\n\nReply with ONLY one JSON object (no markdown fences, no commentary) that validates against this JSON Schema:\n" + json.dumps(req.schema, ensure_ascii=False)
    messages: list[Any] = [SystemMessage(content=system)]
    for m in req.messages:
        content = m.get("content")
        content = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
        messages.append(AIMessage(content=content) if m.get("role") == "assistant" else HumanMessage(content=content))
    llm = ChatGoogleGenerativeAI(model=req.model_id, google_api_key=api_key, temperature=0, max_output_tokens=req.task.max_tokens + _THINKING_BUDGET.get(req.task.effort, 4096),
                                 thinking_budget=_THINKING_BUDGET.get(req.task.effort, 4096), timeout=req.task.timeout_s, max_retries=2,
                                 response_mime_type="application/json" if req.schema is not None else "text/plain")
    try:
        resp = await llm.ainvoke(messages)
    except Exception as exc:  # noqa: BLE001 - every provider/network failure becomes the module's error type
        if "block" in str(exc).lower() and "prompt" in str(exc).lower():  # the prompt itself was blocked by Gemini's safety filters
            return Raw("", 0, 0, 0, "refusal", None)
        raise LLMError(f"the Gemini request failed: {type(exc).__name__}: {exc}") from exc
    meta = resp.response_metadata or {}
    finish = str(meta.get("finish_reason") or "")
    text = _gemini_text(resp.content)
    if finish.upper() in _GEMINI_BLOCKED or (not text and (meta.get("prompt_feedback") or {}).get("block_reason")):
        stop = "refusal"
    elif finish.upper() == "MAX_TOKENS":
        stop = "max_tokens"
    else:
        stop = "end_turn"
    um = resp.usage_metadata or {}
    return Raw(text, int(um.get("input_tokens", 0) or 0), int(um.get("output_tokens", 0) or 0), int((um.get("input_token_details") or {}).get("cache_read", 0) or 0), stop, getattr(resp, "id", None))


async def _generate(req: Request) -> Raw:
    name = provider_name()
    if name == "fake":
        return await _fake_generate(req)
    if name == "gemini":
        return await _gemini_generate(req)
    if name == "anthropic":
        return await _anthropic_generate(req)
    raise LLMError(f"unknown provider {name!r}")


# ----------------------------------------------------------------------------------------------- cost, budget, log
def cost_of(model_id: str, input_tokens: int, output_tokens: int, cache_tokens: int, *, batch: bool = False) -> Decimal:
    p_in, p_out, p_cache = PRICES.get(model_id, FALLBACK_PRICE)
    fresh = max(input_tokens - cache_tokens, 0)
    c = (Decimal(fresh) * p_in + Decimal(output_tokens) * p_out + Decimal(cache_tokens) * p_cache) / Decimal(1_000_000)
    return (c * BATCH_DISCOUNT if batch else c).quantize(Decimal("0.000001"))


def _month_start() -> datetime:
    n = datetime.now(timezone.utc)
    return n.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def month_cost(db: AsyncSession, firm_id: uuid.UUID) -> Decimal:
    return (await db.execute(select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.firm_id == firm_id, LlmCall.created_at >= _month_start()))).scalar_one()


async def _check_budget(db: AsyncSession, settings: FirmAiSettings, firm_id: uuid.UUID) -> None:
    if settings.monthly_budget_usd is not None and await month_cost(db, firm_id) >= settings.monthly_budget_usd:
        raise LLMBudgetExceeded(f"the firm's monthly AI budget of {settings.monthly_budget_usd} USD is used up")


def digest_of(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


async def _log(db: AsyncSession, *, firm_id, engagement_id, alias, model_id, prompt_version, digest, raw: Raw | None, latency_ms: int, outcome: str, purpose: str | None, batch: bool = False) -> LlmCall:
    row = LlmCall(firm_id=firm_id, engagement_id=engagement_id, alias=alias, provider=provider_name(), model_id=model_id, prompt_version=prompt_version, inputs_digest=digest,
                  input_tokens=raw.input_tokens if raw else 0, output_tokens=raw.output_tokens if raw else 0, cache_tokens=raw.cache_tokens if raw else 0,
                  cost_usd=cost_of(model_id, raw.input_tokens, raw.output_tokens, raw.cache_tokens, batch=batch) if raw else Decimal(0), latency_ms=latency_ms,
                  stop_reason=raw.stop_reason if raw else None, request_id=raw.request_id if raw else None, fallback_used=raw.fallback_used if raw else False, outcome=outcome, purpose=purpose)
    db.add(row)
    await db.flush()
    return row


# ----------------------------------------------------------------------------------------------- the public API
def _parse(text: str, schema: type[BaseModel]) -> BaseModel:
    return schema.model_validate_json(text)


async def complete(task: str, *, db: AsyncSession, system: str, messages: list[dict[str, Any]], schema: type[BaseModel] | None = None, firm_id: uuid.UUID, engagement_id: uuid.UUID | None = None,
                   purpose: str = "", prompt_version: str = "v1", cacheable: bool = True) -> LLMResult:
    """One model request. ``data`` is the validated Pydantic object when ``schema`` is given. The caller commits the session (the usage row and the cache row are added to it)."""
    tm = TASK_MODELS.get(task)
    if tm is None:
        raise LLMError(f"unknown task alias {task!r}")
    settings = await get_settings(db, firm_id)
    if not settings.enabled or (settings.alias_flags or {}).get(task, True) is False:
        raise LLMDisabled(f"AI is not enabled for this firm ({task})")
    model_id = model_for(task)
    json_schema = schema.model_json_schema() if schema is not None else None
    digest = digest_of(task, prompt_version, system, messages, json_schema, model_id)
    if cacheable:
        hit = (await db.execute(select(LlmResultCache).where(LlmResultCache.firm_id == firm_id, LlmResultCache.task == task, LlmResultCache.prompt_version == prompt_version,
                                                             LlmResultCache.inputs_digest == digest))).scalar_one_or_none()
        if hit is not None:
            c = hit.result
            return LLMResult(c.get("text"), schema.model_validate(c["data"]) if schema is not None and c.get("data") is not None else None, c["model_id"], c["provider"], {"input": 0, "output": 0, "cache": 0},
                             0, None, "cached", from_cache=True, inputs_digest=digest, prompt_version=prompt_version)
    await _check_budget(db, settings, firm_id)
    req = Request(task, model_id, system, messages, json_schema, tm)
    started = time.perf_counter()
    data = None
    raw: Raw | None = None
    for attempt in (1, 2):
        try:
            raw = await asyncio.wait_for(_generate(req), timeout=tm.timeout_s + 5)
        except (asyncio.TimeoutError, TimeoutError):  # wait_for raises a bare TimeoutError, which is not an LLMError: without this the request ends in an unhandled 500
            await _log(db, firm_id=firm_id, engagement_id=engagement_id, alias=task, model_id=model_id, prompt_version=prompt_version, digest=digest, raw=None,
                       latency_ms=int((time.perf_counter() - started) * 1000), outcome="error", purpose=purpose)
            raise LLMTimeout(f"the model did not answer {task} within {tm.timeout_s + 5} s") from None
        except LLMError:
            await _log(db, firm_id=firm_id, engagement_id=engagement_id, alias=task, model_id=model_id, prompt_version=prompt_version, digest=digest, raw=None,
                       latency_ms=int((time.perf_counter() - started) * 1000), outcome="error", purpose=purpose)
            raise
        if raw.stop_reason == "refusal":  # always checked before the content is read
            row = await _log(db, firm_id=firm_id, engagement_id=engagement_id, alias=task, model_id=model_id, prompt_version=prompt_version, digest=digest, raw=raw,
                             latency_ms=int((time.perf_counter() - started) * 1000), outcome="refused", purpose=purpose)
            raise LLMRefusal(f"the model declined the request ({task}); call {row.id}")
        if schema is None:
            break
        try:
            data = _parse(raw.text, schema)
            break
        except (ValidationError, ValueError):
            if attempt == 2:
                await _log(db, firm_id=firm_id, engagement_id=engagement_id, alias=task, model_id=model_id, prompt_version=prompt_version, digest=digest, raw=raw,
                           latency_ms=int((time.perf_counter() - started) * 1000), outcome="invalid_output", purpose=purpose)
                raise LLMOutputError(f"the output of {task} did not match the schema after one retry") from None
    latency = int((time.perf_counter() - started) * 1000)
    row = await _log(db, firm_id=firm_id, engagement_id=engagement_id, alias=task, model_id=model_id, prompt_version=prompt_version, digest=digest, raw=raw, latency_ms=latency, outcome="ok", purpose=purpose)
    assert raw is not None
    if cacheable:
        stmt = pg_insert(LlmResultCache).values(firm_id=firm_id, task=task, prompt_version=prompt_version, inputs_digest=digest,
                                                result={"text": raw.text if schema is None else None, "data": data.model_dump(mode="json") if data is not None else None, "model_id": model_id, "provider": provider_name()})
        await db.execute(stmt.on_conflict_do_nothing())
    return LLMResult(raw.text if schema is None else None, data, model_id, provider_name(), {"input": raw.input_tokens, "output": raw.output_tokens, "cache": raw.cache_tokens}, latency, raw.request_id,
                     raw.stop_reason, fallback_used=raw.fallback_used, llm_call_id=str(row.id), inputs_digest=digest, prompt_version=prompt_version)


@dataclass
class BatchItem:
    custom_id: str
    system: str
    messages: list[dict[str, Any]]


async def complete_batch(task: str, items: list[BatchItem], *, db: AsyncSession, schema: type[BaseModel] | None, firm_id: uuid.UUID, engagement_id: uuid.UUID | None = None, purpose: str = "",
                         prompt_version: str = "v1") -> dict[str, LLMResult | LLMError]:
    """Bulk non-interactive work (50 percent price on the live provider). Results are keyed by ``custom_id``, never by position; one item failing does not fail the others.
    The live path (Message Batches API) is `[VERIFY]` untested; the fake provider answers the items one by one."""
    out: dict[str, LLMResult | LLMError] = {}
    if provider_name() == "anthropic":
        raise LLMError("complete_batch on the live provider is not verified yet `[VERIFY]`: use complete() per item")
    for it in items:
        try:
            out[it.custom_id] = await complete(task, db=db, system=it.system, messages=it.messages, schema=schema, firm_id=firm_id, engagement_id=engagement_id, purpose=purpose, prompt_version=prompt_version)
        except LLMError as exc:
            out[it.custom_id] = exc
    return out


async def usage(db: AsyncSession, firm_id: uuid.UUID, date_from: datetime | None, date_to: datetime | None) -> list[dict[str, Any]]:
    q = select(LlmCall.alias, LlmCall.model_id, func.count(), func.sum(LlmCall.input_tokens), func.sum(LlmCall.output_tokens), func.sum(LlmCall.cost_usd)).where(LlmCall.firm_id == firm_id)
    if date_from:
        q = q.where(LlmCall.created_at >= date_from)
    if date_to:
        q = q.where(LlmCall.created_at < date_to)
    rows = (await db.execute(q.group_by(LlmCall.alias, LlmCall.model_id).order_by(LlmCall.alias))).all()
    return [{"alias": a, "model_id": m, "calls": n, "input_tokens": int(i or 0), "output_tokens": int(o or 0), "cost_usd": str(c or 0)} for a, m, n, i, o, c in rows]


async def purge_cache(db: AsyncSession, firm_id: uuid.UUID) -> int:
    return (await db.execute(delete(LlmResultCache).where(LlmResultCache.firm_id == firm_id))).rowcount or 0
