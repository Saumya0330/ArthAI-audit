"""Query planner (M13 section 6.3): "ask your books". The model turns a question into a QUERY PLAN in a fixed JSON grammar; the validator checks the grammar and the allow-lists; the executor turns a valid
plan into a read-only query over the engagement's active snapshot (the audit population of master C2). The model never writes SQL: every column expression below is a constant of this file, every value is
a bound parameter. A saved plan re-runs deterministically WITHOUT the model. Not built: the optional model summary of the rows (the numbers of a summary would have to pass the verifier)."""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import bindparam, select, text

from app.agents import schemas
from app.agents.tools import core as tools
from app.llm import llm_service
from app.llm import prompts as prompt_files
from app.m4 import queries
from app.models.m13 import QueryPlan
from app.services import finding_service
from app.services.errors import InvalidRequestError, NotFoundError

MAX_LIMIT = 500
DEFAULT_LIMIT = 100
OPS = {"number": ("eq", "ne", "gt", "gte", "lt", "lte"), "date": ("eq", "ne", "gt", "gte", "lt", "lte"), "text": ("eq", "ne", "contains", "in"), "bool": ("eq",)}
AGG_FNS = ("sum", "count", "min", "max")
ALIAS = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


@dataclass(frozen=True)
class Field:
    name: str
    type: str  # number | date | text | bool
    sql: str | None = None  # a constant SQL expression for the SQL entities; None for the in-memory entities


# SQL entities: the base FROM + the audit population WHERE are fixed text here.
SQL_BASE = {
    "vouchers": ("FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id LEFT JOIN ledger p ON p.id = v.party_ledger_id "
                 "LEFT JOIN (SELECT voucher_id, SUM(debit) AS total FROM voucher_line GROUP BY voucher_id) t ON t.voucher_id = v.id"),
    "voucher_lines": ("FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id JOIN voucher_type vt ON vt.id = v.voucher_type_id JOIN ledger l ON l.id = vl.ledger_id "
                      "JOIN ledger_group g ON g.id = l.group_id LEFT JOIN ledger p ON p.id = v.party_ledger_id"),
}
ENTITIES: dict[str, list[Field]] = {
    "vouchers": [Field("voucher_date", "date", "v.voucher_date"), Field("voucher_type", "text", "vt.name"), Field("voucher_number", "text", "v.voucher_number"), Field("party", "text", "p.name"),
                 Field("narration", "text", "v.narration"), Field("amount", "number", "COALESCE(t.total, 0)")],
    "voucher_lines": [Field("voucher_date", "date", "v.voucher_date"), Field("voucher_type", "text", "vt.name"), Field("voucher_number", "text", "v.voucher_number"), Field("ledger", "text", "l.name"),
                      Field("ledger_group", "text", "g.name"), Field("party", "text", "p.name"), Field("narration", "text", "v.narration"), Field("debit", "number", "vl.debit"),
                      Field("credit", "number", "vl.credit")],
    "ledgers": [Field("name", "text"), Field("group_name", "text"), Field("nature", "text"), Field("is_bill_wise", "bool"), Field("credit_period_days", "number")],
    "tb_lines": [Field("name", "text"), Field("group_name", "text"), Field("nature", "text"), Field("opening_net", "number"), Field("period_debit", "number"), Field("period_credit", "number"),
                 Field("closing_net", "number"), Field("voucher_count", "number"), Field("last_voucher_date", "date")],
    "findings": [Field("stage", "text"), Field("rule_id", "text"), Field("severity", "text"), Field("status", "text"), Field("category", "text"), Field("title", "text"), Field("amount", "number")],
}


def grammar_for_prompt() -> dict[str, Any]:
    """What the model is told it may use (the same lists the validator enforces)."""
    return {"entities": {e: [{"field": f.name, "type": f.type, "ops": list(OPS[f.type])} for f in fs] for e, fs in ENTITIES.items()}, "aggregate_functions": list(AGG_FNS), "max_limit": MAX_LIMIT}


def _field(entity: str, name: str) -> Field | None:
    return next((f for f in ENTITIES.get(entity, []) if f.name == name), None)


def _coerce(f: Field, value: Any) -> Any:
    if f.type == "number":
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError("amounts are plain numbers or numeric strings")
        return Decimal(str(value))
    if f.type == "date":
        return date.fromisoformat(str(value))
    if f.type == "bool":
        if not isinstance(value, bool):
            raise ValueError("a true/false value is needed")
        return value
    return str(value)


def validate(plan: Any) -> dict[str, Any]:
    """``{valid, errors: [{code, path, message}], plan}``: the plan normalised (limit defaulted and capped) when valid. Nothing is executed here."""
    errors: list[dict[str, str]] = []

    def err(code: str, path: str, message: str) -> None:
        errors.append({"code": code, "path": path, "message": message})

    if not isinstance(plan, dict):
        return {"valid": False, "errors": [{"code": "PLAN_SHAPE", "path": "", "message": "a plan is a JSON object"}], "plan": None}
    unknown = set(plan) - {"entity", "filters", "group_by", "aggregates", "sort", "limit"}
    if unknown:
        err("PLAN_KEYS", "", f"unknown keys: {', '.join(sorted(unknown))}")
    entity = plan.get("entity")
    if entity not in ENTITIES:
        err("PLAN_ENTITY", "entity", f"entity must be one of {', '.join(ENTITIES)}")
        return {"valid": False, "errors": errors, "plan": None}
    out: dict[str, Any] = {"entity": entity, "filters": [], "group_by": [], "aggregates": [], "sort": [], "limit": DEFAULT_LIMIT}
    for i, flt in enumerate(plan.get("filters") or []):
        p = f"filters[{i}]"
        f = _field(entity, flt.get("field")) if isinstance(flt, dict) else None
        if f is None:
            err("FILTER_FIELD", p, "field is not allowed for this entity")
            continue
        if flt.get("op") not in OPS[f.type]:
            err("FILTER_OP", p, f"operator for {f.name} must be one of {', '.join(OPS[f.type])}")
            continue
        try:
            raw = flt.get("value")
            if flt["op"] == "in":
                if not isinstance(raw, list) or not raw or len(raw) > 50:
                    raise ValueError("in needs a list of 1 to 50 values")
                value: Any = [_coerce(f, v) for v in raw]
            else:
                value = _coerce(f, raw)
        except (ValueError, InvalidOperation) as exc:
            err("FILTER_VALUE", p, f"bad value for {f.name}: {exc}")
            continue
        out["filters"].append({"field": f.name, "op": flt["op"], "value": value})
    for i, g in enumerate(plan.get("group_by") or []):
        if _field(entity, g) is None:
            err("GROUP_FIELD", f"group_by[{i}]", "field is not allowed for this entity")
        else:
            out["group_by"].append(g)
    aliases: set[str] = set()
    for i, a in enumerate(plan.get("aggregates") or []):
        p = f"aggregates[{i}]"
        if not isinstance(a, dict) or a.get("fn") not in AGG_FNS:
            err("AGG_FN", p, f"fn must be one of {', '.join(AGG_FNS)}")
            continue
        name = a.get("as") or f"{a['fn']}_{a.get('field') or 'rows'}"
        f = _field(entity, a.get("field")) if a.get("field") else None
        if a["fn"] != "count" and (f is None or f.type not in ("number", "date") or (a["fn"] == "sum" and f.type != "number")):
            err("AGG_FIELD", p, f"{a['fn']} needs a numeric field" + (" or a date" if a["fn"] in ("min", "max") else ""))
            continue
        if a.get("field") and f is None:
            err("AGG_FIELD", p, "field is not allowed for this entity")
            continue
        if not ALIAS.match(name) or name in aliases or _field(entity, name):
            err("AGG_ALIAS", p, "the name must be lowercase letters, digits and underscores, unique, and not a field name")
            continue
        aliases.add(name)
        out["aggregates"].append({"fn": a["fn"], "field": a.get("field"), "as": name})
    outputs = (out["group_by"] + [a["as"] for a in out["aggregates"]]) if (out["group_by"] or out["aggregates"]) else [f.name for f in ENTITIES[entity]]
    for i, s in enumerate(plan.get("sort") or []):
        if not isinstance(s, dict) or s.get("field") not in outputs or s.get("dir", "asc") not in ("asc", "desc"):
            err("SORT", f"sort[{i}]", f"sort on one of the output columns ({', '.join(outputs)}), dir asc or desc")
        else:
            out["sort"].append({"field": s["field"], "dir": s.get("dir", "asc")})
    lim = plan.get("limit", DEFAULT_LIMIT)
    if isinstance(lim, bool) or not isinstance(lim, int) or lim < 1:
        err("LIMIT", "limit", "limit must be a whole number from 1")
    else:
        out["limit"] = min(lim, MAX_LIMIT)
        if lim > MAX_LIMIT:
            out["limit_capped_from"] = lim
    return {"valid": not errors, "errors": errors, "plan": out if not errors else None}


# ----------------------------------------------------------------------------------------------- execution
def _sql_where(entity: str, plan: dict[str, Any]) -> tuple[list[str], dict[str, Any], list[Any]]:
    where, params, expanding = [queries.population_sql("v")], {}, []
    for i, flt in enumerate(plan["filters"]):
        f, p = _field(entity, flt["field"]), f"p{i}"
        assert f is not None and f.sql is not None
        op, v = flt["op"], flt["value"]
        if op == "contains":
            where.append(f"{f.sql} ILIKE :{p} ESCAPE '\\'")
            params[p] = "%" + v.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        elif op == "in":
            where.append(f"{f.sql} IN :{p}")
            params[p] = v
            expanding.append(bindparam(p, expanding=True))
        else:
            where.append(f"{f.sql} {dict(eq='=', ne='<>', gt='>', gte='>=', lt='<', lte='<=')[op]} :{p}")
            params[p] = v
    return where, params, expanding


def _sql_query(entity: str, plan: dict[str, Any]) -> tuple[Any, list[str]]:
    sel: list[str] = []
    cols: list[str] = []
    if plan["group_by"] or plan["aggregates"]:
        for g in plan["group_by"]:
            sel.append(f"{_field(entity, g).sql} AS {g}")  # type: ignore[union-attr]
            cols.append(g)
        for a in plan["aggregates"]:
            arg = _field(entity, a["field"]).sql if a["field"] else "*"  # type: ignore[union-attr]
            sel.append(f"{a['fn'].upper()}({arg}) AS {a['as']}")
            cols.append(a["as"])
    else:
        for f in ENTITIES[entity]:
            sel.append(f"{f.sql} AS {f.name}")
            cols.append(f.name)
    where, params, expanding = _sql_where(entity, plan)
    sql = f"SELECT {', '.join(sel)} {SQL_BASE[entity]} WHERE {' AND '.join(where)}"
    if plan["group_by"]:
        sql += " GROUP BY " + ", ".join(_field(entity, g).sql for g in plan["group_by"])  # type: ignore[union-attr]
    if plan["sort"]:
        sql += " ORDER BY " + ", ".join(f"{s['field']} {s['dir'].upper()}" for s in plan["sort"])
    sql += f" LIMIT {plan['limit'] + 1}"  # one more row tells whether the result was cut
    return text(sql).bindparams(*expanding), cols


def _cmp(a: Any, op: str, b: Any) -> bool:
    if a is None:
        return op == "ne"
    if op == "eq":
        return a == b
    if op == "ne":
        return a != b
    if op == "contains":
        return str(b).lower() in str(a).lower()
    if op == "in":
        return a in b
    return {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]


def _memory_rows(entity: str, plan: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    for flt in plan["filters"]:
        rows = [r for r in rows if _cmp(r.get(flt["field"]), flt["op"], flt["value"])]
    if not (plan["group_by"] or plan["aggregates"]):
        out = rows
        cols = [f.name for f in ENTITIES[entity]]
    else:
        groups: dict[tuple, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(tuple(r.get(g) for g in plan["group_by"]), []).append(r)
        if not plan["group_by"]:
            groups.setdefault((), [])
        out = []
        for key, members in groups.items():
            row = dict(zip(plan["group_by"], key))
            for a in plan["aggregates"]:
                vals = [m[a["field"]] for m in members if a["field"] and m.get(a["field"]) is not None]
                row[a["as"]] = {"count": len(members) if not a["field"] else len(vals), "sum": sum(vals, Decimal(0)), "min": min(vals) if vals else None, "max": max(vals) if vals else None}[a["fn"]]
            out.append(row)
        cols = plan["group_by"] + [a["as"] for a in plan["aggregates"]]
    for s in reversed(plan["sort"]):
        out = sorted(out, key=lambda r, f=s["field"]: (r.get(f) is None, r.get(f)), reverse=s["dir"] == "desc")
    return out, cols


async def _entity_rows(ctx: tools.AgentContext, entity: str) -> list[dict[str, Any]]:
    if entity in ("ledgers", "tb_lines"):
        tb = await queries.ledger_tb(ctx.db, ctx.snapshot_id)
        return [{"name": r.name, "group_name": r.group_name, "nature": r.nature, "is_bill_wise": bool(r.is_bill_wise), "credit_period_days": r.credit_period_days, "opening_net": r.opening_net,
                 "period_debit": r.period_debit, "period_credit": r.period_credit, "closing_net": r.closing_net, "voucher_count": r.voucher_count, "last_voucher_date": r.last_voucher_date} for r in tb]
    rows, _ = await finding_service.list_findings(ctx.db, ctx.firm_id, ctx.engagement_id, finding_service.FindingFilters(), 5000, 0)
    return [{"stage": f.stage_key, "rule_id": f.rule_id, "severity": f.severity, "status": f.status, "category": f.category, "title": f.title, "amount": f.amount} for f in rows]


def _jsonable(v: Any) -> Any:
    return str(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, date) else v


async def execute(ctx: tools.AgentContext, plan: dict[str, Any]) -> dict[str, Any]:
    """Runs a VALIDATED plan: ``{columns, rows, truncated, stats}``. Read-only; the snapshot is the engagement's active one."""
    started = time.perf_counter()
    entity = plan["entity"]
    if entity in SQL_BASE:
        stmt, cols = _sql_query(entity, plan)
        params = {"snapshot_id": ctx.snapshot_id}
        _, p, _ = _sql_where(entity, plan)
        res = (await ctx.db.execute(stmt, {**params, **p})).all()
        rows = [dict(zip(cols, r)) for r in res]
    else:
        rows, cols = _memory_rows(entity, plan, await _entity_rows(ctx, entity))
    truncated = len(rows) > plan["limit"]
    rows = rows[: plan["limit"]]
    shown = [{c: _jsonable(r.get(c)) for c in cols} for r in rows]
    digest = hashlib.sha256(json.dumps({"c": cols, "r": shown}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return {"columns": cols, "rows": shown, "truncated": truncated, "stats": {"row_count": len(shown), "ms": int((time.perf_counter() - started) * 1000), "result_digest": digest}}


# ----------------------------------------------------------------------------------------------- the flow
def _plan_json(plan: dict[str, Any] | None) -> dict[str, Any] | None:
    """The normalised plan with values as JSON (Decimals and dates as text), for storage."""
    return None if plan is None else json.loads(json.dumps(plan, default=_jsonable))


async def _store(ctx: tools.AgentContext, question: str, plan: dict[str, Any], verdict: dict[str, Any], actor_id: uuid.UUID | None) -> QueryPlan:
    row = QueryPlan(firm_id=ctx.firm_id, engagement_id=ctx.engagement_id, question=question, plan=_plan_json(verdict["plan"]) or plan if isinstance(plan, dict) else {"raw": str(plan)},
                    validation={"valid": verdict["valid"], "errors": verdict["errors"]}, snapshot_id=ctx.snapshot_id, actor_id=actor_id)
    ctx.db.add(row)
    await ctx.db.flush()
    return row


async def ask(ctx: tools.AgentContext, question: str, actor_id: uuid.UUID | None = None) -> dict[str, Any]:
    """question -> model plan -> validator -> (if valid) executor. The plan and its validation are always stored. An invalid plan is returned with its errors and is never executed."""
    if not question.strip():
        raise InvalidRequestError("A question is required")
    p = prompt_files.load("query_plan")
    body = {"question": llm_service.redact(question), "financial_year": {"from": ctx.engagement.fy_start.isoformat(), "to": ctx.engagement.fy_end.isoformat()}, "allowed": grammar_for_prompt()}
    try:
        res = await llm_service.complete("query_plan", db=ctx.db, system=p.text, messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False, sort_keys=True)}], schema=schemas.QueryPlanOut,
                                         firm_id=ctx.firm_id, engagement_id=ctx.engagement_id, purpose="query plan", prompt_version=p.version)
    except (llm_service.LLMRefusal, llm_service.LLMOutputError) as exc:
        await ctx.db.commit()
        return {"plan_id": None, "plan": None, "validation": {"valid": False, "errors": [{"code": "NO_PLAN", "path": "", "message": str(exc)}]}, "columns": [], "rows": [], "truncated": False, "explanation": ""}
    out: schemas.QueryPlanOut = res.data
    verdict = validate(out.plan)
    row = await _store(ctx, question, out.plan, verdict, actor_id)
    result: dict[str, Any] = {"columns": [], "rows": [], "truncated": False, "stats": None}
    if verdict["valid"]:
        result = await execute(ctx, verdict["plan"])
        row.stats, row.result_digest = result["stats"], result["stats"]["result_digest"]
    await ctx.db.commit()
    return {"plan_id": str(row.id), "plan": row.plan, "validation": row.validation, "explanation": out.explanation, **result}


async def _load(ctx: tools.AgentContext, plan_id: uuid.UUID) -> QueryPlan:
    row = await ctx.db.get(QueryPlan, plan_id)
    if row is None or row.firm_id != ctx.firm_id or row.engagement_id != ctx.engagement_id:
        raise NotFoundError("Query plan not found")
    return row


async def save(ctx: tools.AgentContext, plan_id: uuid.UUID, name: str) -> dict[str, Any]:
    row = await _load(ctx, plan_id)
    if not row.validation.get("valid"):
        raise NotFoundError("Only a valid plan can be saved")
    row.saved_name = name.strip()[:120] or None
    await ctx.db.commit()
    return {"id": str(row.id), "name": row.saved_name, "question": row.question, "plan": row.plan}


async def list_saved(ctx: tools.AgentContext) -> list[dict[str, Any]]:
    rows = (await ctx.db.execute(select(QueryPlan).where(QueryPlan.engagement_id == ctx.engagement_id, QueryPlan.saved_name.is_not(None)).order_by(QueryPlan.created_at.desc()))).scalars().all()
    return [{"id": str(r.id), "name": r.saved_name, "question": r.question, "plan": r.plan} for r in rows]


async def run_saved(ctx: tools.AgentContext, plan_id: uuid.UUID) -> dict[str, Any]:
    """Re-runs a stored plan: the plan is validated again and executed; NO model is called."""
    row = await _load(ctx, plan_id)
    verdict = validate(row.plan)
    if not verdict["valid"]:
        return {"plan_id": str(row.id), "plan": row.plan, "validation": {"valid": False, "errors": verdict["errors"]}, "columns": [], "rows": [], "truncated": False, "stats": None}
    return {"plan_id": str(row.id), "plan": row.plan, "validation": {"valid": True, "errors": []}, **await execute(ctx, verdict["plan"])}
