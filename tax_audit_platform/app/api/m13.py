"""M13 endpoints (M13 section 10): firm AI settings and usage, agent runs, "ask your books", saved queries, the law-pack answer and the accepted review order. Suggestions are reviewed through the M3 endpoints.
There is no firm-admin role yet (authentication is the ``X-User-Id`` placeholder), so any user of the firm can change the AI settings: `[VERIFY]` when roles exist."""
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import law, planner, service
from app.agents.tools import core as tools
from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.llm import llm_service
from app.models.audit_framework import Suggestion
from app.models.m13 import AgentRun, FirmAiSettings, QueryPlan
from app.services import scope
from app.services.errors import InvalidRequestError, NotFoundError

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
User = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

firm_router = APIRouter()  # no prefix: /firm/..., /law/...
engagement_router = APIRouter()  # /engagements
run_router = APIRouter()  # /agent-runs
saved_router = APIRouter()  # /saved-queries

BOOLS = ("enabled", "use_firm_history", "allow_party_names", "debug_capture")


def settings_view(s: FirmAiSettings) -> dict[str, Any]:
    return {"enabled": bool(s.enabled), "use_firm_history": bool(s.use_firm_history), "allow_party_names": bool(s.allow_party_names), "debug_capture": bool(s.debug_capture),
            "monthly_budget_usd": str(s.monthly_budget_usd) if s.monthly_budget_usd is not None else None, "style_guide": s.style_guide, "alias_flags": s.alias_flags or {},
            "aliases": list(llm_service.ALIASES), "debug_capture_note": "Nothing stores prompt or completion text yet: the switch has no effect until encrypted capture is built."}


@firm_router.get("/firm/ai-settings")
async def get_ai_settings(db: Db, firm_id: Firm) -> dict[str, Any]:
    return settings_view(await llm_service.get_settings(db, firm_id))


@firm_router.put("/firm/ai-settings")
async def put_ai_settings(body: dict[str, Any], db: Db, firm_id: Firm) -> dict[str, Any]:
    unknown = set(body) - set(BOOLS) - {"monthly_budget_usd", "style_guide", "alias_flags"}
    if unknown:
        raise InvalidRequestError(f"unknown settings: {', '.join(sorted(unknown))}")
    s = await db.get(FirmAiSettings, firm_id)
    if s is None:
        s = FirmAiSettings(firm_id=firm_id, enabled=False, use_firm_history=False, allow_party_names=True, debug_capture=False, alias_flags={})
        db.add(s)
    for k in BOOLS:
        if k in body:
            if not isinstance(body[k], bool):
                raise InvalidRequestError(f"{k} must be true or false")
            setattr(s, k, body[k])
    if "monthly_budget_usd" in body:
        raw = body["monthly_budget_usd"]
        try:
            s.monthly_budget_usd = None if raw is None else Decimal(str(raw))
        except Exception:  # noqa: BLE001
            raise InvalidRequestError("monthly_budget_usd must be a number or null") from None
        if s.monthly_budget_usd is not None and s.monthly_budget_usd < 0:
            raise InvalidRequestError("monthly_budget_usd must not be negative")
    if "style_guide" in body:
        if not isinstance(body["style_guide"], (str, type(None))):
            raise InvalidRequestError("style_guide must be text")
        s.style_guide = body["style_guide"] or None
    if "alias_flags" in body:
        flags = body["alias_flags"]
        if not isinstance(flags, dict) or set(flags) - set(llm_service.ALIASES) or not all(isinstance(v, bool) for v in flags.values()):
            raise InvalidRequestError("alias_flags must map aliases to true or false")
        s.alias_flags = flags
    s.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return settings_view(await llm_service.get_settings(db, firm_id))


@firm_router.get("/firm/ai-usage")
async def ai_usage(db: Db, firm_id: Firm, date_from: Annotated[datetime | None, Query(alias="from")] = None, date_to: Annotated[datetime | None, Query(alias="to")] = None) -> dict[str, Any]:
    return {"items": await llm_service.usage(db, firm_id, date_from, date_to), "month_cost_usd": str(await llm_service.month_cost(db, firm_id))}


@firm_router.post("/law/ask")
async def law_ask(body: dict[str, Any], db: Db, firm_id: Firm) -> dict[str, Any]:
    question = str(body.get("question") or "").strip()
    if not question:
        raise InvalidRequestError("question is required")
    fy_start = fy_end = None
    eng_id = None
    if body.get("engagement_id"):
        eng = await scope.get_engagement(db, uuid.UUID(str(body["engagement_id"])), firm_id)
        fy_start, fy_end, eng_id = eng.fy_start, eng.fy_end, eng.id
    out = await law.ask(db, firm_id=firm_id, engagement_id=eng_id, question=question, fy_start=fy_start, fy_end=fy_end)
    await db.commit()
    return out


# ----------------------------------------------------------------------------------------------- agents
@engagement_router.post("/{engagement_id}/agents/{alias}/run", status_code=202)
async def run_agent(engagement_id: uuid.UUID, alias: str, db: Db, firm_id: Firm, user_id: User, body: dict[str, Any] | None = None) -> dict[str, Any]:
    run = await service.start_run(db, firm_id, engagement_id, alias, (body or {}).get("scope"), user_id)
    return {"agent_run_id": str(run.id), "status": run.status}


@engagement_router.get("/{engagement_id}/agent-runs")
async def list_runs(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    await scope.get_engagement(db, engagement_id, firm_id)
    rows = (await db.execute(select(AgentRun).where(AgentRun.engagement_id == engagement_id).order_by(AgentRun.created_at.desc()).limit(100))).scalars().all()
    return [service.run_view(r) for r in rows]


@run_router.get("/{run_id}")
async def get_run(run_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await service.get_run(db, firm_id, run_id)


@engagement_router.post("/{engagement_id}/ask")
async def ask(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm, user_id: User) -> dict[str, Any]:
    if not await llm_service.is_enabled(db, firm_id, "query_plan"):
        raise llm_service.LLMDisabled("AI is not enabled for this firm (query_plan)")
    ctx = await tools.build_context(db, firm_id, engagement_id)
    return await planner.ask(ctx, str(body.get("question") or ""), user_id)


@engagement_router.get("/{engagement_id}/saved-queries")
async def saved_queries(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    return await planner.list_saved(await tools.build_context(db, firm_id, engagement_id))


@engagement_router.post("/{engagement_id}/saved-queries", status_code=201)
async def save_query(engagement_id: uuid.UUID, body: dict[str, Any], db: Db, firm_id: Firm) -> dict[str, Any]:
    try:
        plan_id = uuid.UUID(str(body.get("plan_id")))
    except ValueError:
        raise InvalidRequestError("plan_id is required") from None
    if not str(body.get("name") or "").strip():
        raise InvalidRequestError("name is required")
    return await planner.save(await tools.build_context(db, firm_id, engagement_id), plan_id, body["name"])


@saved_router.post("/{plan_id}/run")
async def run_saved(plan_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    row = await db.get(QueryPlan, plan_id)
    if row is None or row.firm_id != firm_id:
        raise NotFoundError("Query plan not found")
    return await planner.run_saved(await tools.build_context(db, firm_id, row.engagement_id), plan_id)  # no model call


@engagement_router.get("/{engagement_id}/review-order")
async def review_order(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    """The finding review order of the latest ACCEPTED triage suggestion (a view preference; it changes no severity or status)."""
    await scope.get_engagement(db, engagement_id, firm_id)
    s = (await db.execute(select(Suggestion).where(Suggestion.engagement_id == engagement_id, Suggestion.kind == "triage_rank", Suggestion.status == "accepted")
                          .order_by(Suggestion.decided_at.desc()).limit(1))).scalar_one_or_none()
    if s is None:
        return {"order": [], "groups": [], "reasons": {}, "suggestion_id": None}
    return {"order": s.payload.get("order", []), "groups": s.payload.get("groups", []), "reasons": s.payload.get("reasons", {}), "suggestion_id": str(s.id)}
