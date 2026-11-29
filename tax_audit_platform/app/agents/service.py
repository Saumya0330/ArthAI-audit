"""The agents (M13 section 6) and their run lifecycle. An agent reads through the tools (``app.agents.tools.core``), makes bounded model calls through ``llm_service`` and writes ONLY suggestions
(``suggestion_service.create``); a person accepts and the owning module's applier turns it into data. Nothing here changes a status, a conclusion, a number or a mapping.

Every model output is validated against its schema and against the pinned code lists before it is stored; anything dropped is recorded in ``agent_run.notes`` (never hidden). A refusal records
"no suggestion" for that batch and is never retried with a changed prompt."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents import schemas, verifier
from app.agents.tools import core as tools
from app.llm import llm_service
from app.llm import prompts as prompt_files
from app.mapping import facts as mapping_facts
from app.mapping.edit import EntryChanges, apply_changes
from app.models.audit_framework import Suggestion
from app.models.m13 import AgentRun
from app.services import lifecycle, mapping_service, scope, suggestion_service
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

AGENT_ALIASES = ("mapping_suggest", "narration_leads", "triage", "py_ledger_link", "clause_draft")
MAPPING_BATCH = 20
NARRATION_BATCH = 40
MAX_NARRATION_VOUCHERS = 200
REFUSED = "no suggestion: the model declined this batch"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def bucket(amount: Decimal | str | None) -> str:
    """A size bucket instead of an exact amount: the model never sees the figure."""
    a = abs(Decimal(str(amount or 0)))
    for limit, label in ((Decimal(10_000), "under 10 thousand"), (Decimal(100_000), "10 thousand to 1 lakh"), (Decimal(1_000_000), "1 to 10 lakh"), (Decimal(10_000_000), "10 lakh to 1 crore")):
        if a < limit:
            return label
    return "over 1 crore"


# ----------------------------------------------------------------------------------------------- run lifecycle
async def start_run(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, alias: str, scope_: dict[str, Any] | None, actor_id: uuid.UUID | None, *, enqueue: bool = True, trigger: str = "manual") -> AgentRun:
    if alias not in AGENT_ALIASES:
        raise InvalidRequestError(f"alias must be one of {', '.join(AGENT_ALIASES)}")
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    if not await llm_service.is_enabled(db, firm_id, alias):
        raise llm_service.LLMDisabled(f"AI is not enabled for this firm ({alias})")
    run = AgentRun(firm_id=firm_id, engagement_id=engagement_id, alias=alias, trigger=trigger, scope=scope_ or {}, status="queued", actor_id=actor_id)
    db.add(run)
    await db.commit()
    await db.refresh(run)
    if enqueue:
        enqueue_run(run.id)
    return run


def enqueue_run(run_id: uuid.UUID) -> None:
    """Hand the run to the worker. Isolated so tests can replace it."""
    from app.worker.tasks import run_agent  # noqa: PLC0415 - importing configures the broker

    run_agent.send(str(run_id))


def run_view(r: AgentRun, cost: str | None = None) -> dict[str, Any]:
    return {"id": str(r.id), "engagement_id": str(r.engagement_id), "alias": r.alias, "trigger": r.trigger, "scope": r.scope, "status": r.status, "suggestion_count": r.suggestion_count,
            "llm_call_ids": r.llm_call_ids, "notes": r.notes, "error": r.error, "created_at": r.created_at.isoformat(), "finished_at": r.finished_at.isoformat() if r.finished_at else None, "cost_usd": cost}


async def get_run(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> dict[str, Any]:
    from sqlalchemy import func  # noqa: PLC0415

    from app.models.m13 import LlmCall  # noqa: PLC0415

    r = await db.get(AgentRun, run_id)
    if r is None or r.firm_id != firm_id:
        raise NotFoundError("Agent run not found")
    cost = (await db.execute(select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.id.in_([uuid.UUID(x) for x in r.llm_call_ids])))).scalar_one() if r.llm_call_ids else Decimal(0)
    return run_view(r, str(cost))


class Recorder:
    """Collects what one run did: the suggestions made, the model calls used, and every note (dropped item, refusal)."""

    def __init__(self, run: AgentRun):
        self.run, self.notes, self.calls, self.count = run, [], [], 0

    def note(self, text: str) -> None:
        self.notes.append(text)

    def call(self, res: llm_service.LLMResult) -> None:
        if res.llm_call_id:
            self.calls.append(res.llm_call_id)


async def run_job(run_id: uuid.UUID, session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Executes a queued run (worker or test). A run that is not queued is left alone (a retried message is a no-op)."""
    async with session_factory() as db:
        run = await db.get(AgentRun, run_id)
        if run is None or run.status != "queued":
            return
        run.status = "running"
        await db.commit()
        firm_id, engagement_id, alias, scope_ = run.firm_id, run.engagement_id, run.alias, dict(run.scope or {})
        rec = Recorder(run)
        error = None
        try:
            settings = await llm_service.get_settings(db, firm_id)
            ctx = await tools.build_context(db, firm_id, engagement_id, allow_firm_history=bool(settings.use_firm_history))
            await AGENTS[alias](ctx, rec, scope_, settings)
        except llm_service.LLMError as exc:
            error = f"{type(exc).__name__}: {exc}"
        except (NotFoundError, ConflictError, InvalidRequestError) as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - recorded, never swallowed silently
            error = f"{type(exc).__name__}: {exc}"
        await db.rollback()
        run = await db.get(AgentRun, run_id)
        run.status, run.error, run.suggestion_count = ("failed" if error else "completed"), error, rec.count
        run.llm_call_ids, run.notes, run.finished_at = rec.calls, rec.notes, _now()
        await db.commit()


# ----------------------------------------------------------------------------------------------- shared helpers
async def _pending_keys(db: AsyncSession, engagement_id: uuid.UUID, kind: str) -> set[str]:
    return set((await db.execute(select(Suggestion.target_ref).where(Suggestion.engagement_id == engagement_id, Suggestion.kind == kind, Suggestion.status == "pending", Suggestion.target_ref.is_not(None)))).scalars())


async def _ask(ctx: tools.AgentContext, rec: Recorder, alias: str, body: dict[str, Any], schema: type, purpose: str) -> Any | None:
    """One model call; ``None`` after a refusal or invalid output (recorded)."""
    p = prompt_files.load(alias)
    try:
        res = await llm_service.complete(alias, db=ctx.db, system=p.text, messages=[{"role": "user", "content": json.dumps(body, ensure_ascii=False, sort_keys=True)}], schema=schema,
                                         firm_id=ctx.firm_id, engagement_id=ctx.engagement_id, purpose=purpose, prompt_version=p.version)
    except llm_service.LLMRefusal:
        await ctx.db.commit()
        rec.note(f"{purpose}: {REFUSED}")
        return None
    except llm_service.LLMOutputError as exc:
        await ctx.db.commit()
        rec.note(f"{purpose}: {exc}")
        return None
    await ctx.db.commit()
    rec.call(res)
    return res


async def _suggest(ctx: tools.AgentContext, rec: Recorder, res: llm_service.LLMResult, alias: str, **kw: Any) -> Suggestion:
    s = await suggestion_service.create(ctx.db, firm_id=ctx.firm_id, engagement_id=ctx.engagement_id, provider=res.provider, model_id=res.model_id, task_alias=alias, prompt_version=res.prompt_version,
                                        inputs_digest=res.inputs_digest, **kw)
    rec.count += 1
    return s


# ----------------------------------------------------------------------------------------------- 6.1 mapping agent
def _party_ok(attrs: dict[str, str]) -> dict[str, str]:
    """A suggestion never sets an MSME status other than unknown."""
    out = {k: v for k, v in attrs.items() if isinstance(v, str)}
    if out.get("msme_status") not in (None, "unknown"):
        out["msme_status"] = "unknown"
    return out


async def mapping_agent(ctx: tools.AgentContext, rec: Recorder, scope_: dict[str, Any], settings: Any) -> None:
    version = await tools._mapping_version(ctx)  # noqa: SLF001
    if version is None or version.status != "draft":
        rec.note("suggestions are made only for a DRAFT mapping version: create a draft first")
        return
    ref = await mapping_facts.reference_of(ctx.db, version)
    entries = (await ctx.db.execute(select(tools.MappingEntry).where(tools.MappingEntry.mapping_version_id == version.id).order_by(tools.MappingEntry.ledger_key))).scalars().all()
    wanted = set(scope_.get("ledger_keys") or [])
    todo = [e for e in entries if (e.ledger_key in wanted if wanted else (e.head_code is None or e.needs_review))]
    if not todo:
        rec.note("no ledger needs a suggestion")
        return
    scope_ledgers = {s.facts.key: s for s in await mapping_facts.snapshot_ledgers(ctx.db, ctx.snapshot_id)}
    heads = [{"code": h.code, "parent": h.parent_code, "label": h.label, "statement": h.statement, "nature": h.nature} for h in ref.heads.values() if h.mappable]
    tag_list = [{"code": t.code, "label": t.label, "description": t.description, "applies_to": t.applies_to} for t in ref.tags.values()]
    pending_map = await _pending_keys(ctx.db, ctx.engagement_id, "ledger_mapping")
    pending_tag = await _pending_keys(ctx.db, ctx.engagement_id, "tax_tag")
    pending_party = await _pending_keys(ctx.db, ctx.engagement_id, "party_attribute")
    for i in range(0, len(todo), MAPPING_BATCH):
        chunk = todo[i: i + MAPPING_BATCH]
        items, by_key = [], {}
        for e in chunk:
            sl = scope_ledgers.get(e.ledger_key)
            if sl is None:
                rec.note(f"{e.ledger_key}: not in the active snapshot, skipped")
                continue
            stmt = await tools.ledger_statement(ctx, str(sl.ledger_id), limit=8)
            by_key[e.ledger_key] = e
            names = ctx.allow_firm_history and await tools.firm_mapping_examples(ctx, e.ledger_name) or []
            items.append({"ledger_key": e.ledger_key, "name": llm_service.redact(e.ledger_name), "group_path": sl.facts.group_path, "nature": sl.facts.nature, "closing_size": bucket(sl.closing_net),
                          "counter_ledgers": sorted({c for x in stmt["items"] for c in (x.get("counter_ledgers") or [])})[:8],
                          "narrations": [llm_service.redact(x["narration"]) for x in stmt["items"] if x.get("narration")][:5], "voucher_types": sorted({x["voucher_type"] for x in stmt["items"]}),
                          "voucher_keys": [x["voucher_id"] for x in stmt["items"]], "firm_examples": names})
        if not items:
            continue
        res = await _ask(ctx, rec, "mapping_suggest", {"ledgers": items, "allowed_heads": heads, "allowed_tags": tag_list}, schemas.MappingSuggestions, f"mapping batch {i // MAPPING_BATCH + 1}")
        if res is None:
            continue
        sent = {it["ledger_key"]: it for it in items}
        for out in res.data.items:
            entry = by_key.get(out.ledger_key)
            if entry is None:
                rec.note(f"{out.ledger_key}: not a ledger of this batch, dropped")
                continue
            cited = [v for v in out.evidence if v in sent[out.ledger_key]["voucher_keys"]]
            state = mapping_service.state_of(entry)
            common = dict(target_type="mapping_entry", target_ref=entry.ledger_key, rationale=out.rationale, cited_evidence=cited, confidence=Decimal(str(round(out.confidence, 4))))
            if out.head_code and entry.ledger_key not in pending_map:
                changes = EntryChanges(head_code=out.head_code, subhead_code=out.subhead_code)
                problems = apply_changes(state, changes, ref, "suggestion", None).problems
                if problems:
                    rec.note(f"{out.ledger_key}: head {out.head_code} rejected ({problems[0]['message']})")
                else:
                    await _suggest(ctx, rec, res, "mapping_suggest", kind="ledger_mapping", payload={"ledger_key": entry.ledger_key, "head_code": out.head_code, "subhead_code": out.subhead_code}, **common)
            if out.tags and entry.ledger_key not in pending_tag:
                good = [t for t in out.tags if t in ref.tags and t not in (entry.tags or [])]
                bad = [t for t in out.tags if t not in ref.tags]
                if bad:
                    rec.note(f"{out.ledger_key}: tags not in the pinned pack dropped: {', '.join(bad)}")
                if good:
                    problems = apply_changes(state, EntryChanges(add_tags=good), ref, "suggestion", None).problems
                    if problems:
                        rec.note(f"{out.ledger_key}: tags rejected ({problems[0]['message']})")
                    else:
                        await _suggest(ctx, rec, res, "mapping_suggest", kind="tax_tag", payload={"ledger_key": entry.ledger_key, "add": good}, **common)
            party = _party_ok(out.party_attributes)
            if party and entry.ledger_key not in pending_party:
                problems = apply_changes(state, EntryChanges(party=party), ref, "suggestion", None).problems
                if problems:
                    rec.note(f"{out.ledger_key}: party attributes rejected ({problems[0]['message']})")
                else:
                    await _suggest(ctx, rec, res, "mapping_suggest", kind="party_attribute", payload={"ledger_key": entry.ledger_key, "party": party}, **common)


# ----------------------------------------------------------------------------------------------- 6.2 narration agent
async def narration_agent(ctx: tools.AgentContext, rec: Recorder, scope_: dict[str, Any], settings: Any) -> None:
    limit = min(int(scope_.get("limit") or MAX_NARRATION_VOUCHERS), MAX_NARRATION_VOUCHERS)
    page = await tools.search_vouchers(ctx, narration=scope_.get("narration"), limit=limit)
    vouchers = [v for v in page["items"] if (v.get("narration") or "").strip()]
    if not vouchers:
        rec.note("no voucher with a narration in scope")
        return
    existing = await tools.findings(ctx, stage="m6.scrutiny", limit=50)
    known = [{"rule_id": f["rule_id"], "title": f["title"]} for f in existing["items"]]
    pending = await _pending_keys(ctx.db, ctx.engagement_id, "finding_lead")
    allow_party = bool(settings.allow_party_names)
    for i in range(0, len(vouchers), NARRATION_BATCH):
        chunk = vouchers[i: i + NARRATION_BATCH]
        sent = {str(v["voucher_id"]): v for v in chunk}
        body = {"vouchers": [{"key": k, "date": v.get("date"), "type": v.get("voucher_type"), "size": bucket(v.get("amount")), "party": llm_service.redact(v.get("party")) if allow_party else None,
                              "narration": llm_service.redact(v["narration"])} for k, v in sent.items()], "existing_findings": known}
        res = await _ask(ctx, rec, "narration_leads", body, schemas.NarrationLeads, f"narration batch {i // NARRATION_BATCH + 1}")
        if res is None:
            continue
        for lead in res.data.leads:
            keys = [k for k in lead.voucher_keys if k in sent]
            if len(keys) != len(lead.voucher_keys):
                rec.note(f"lead {lead.category}: voucher keys not in the batch were dropped")
            ref = f"{lead.category}:{','.join(sorted(keys))}"
            if not keys or ref in pending:
                continue
            total = sum((Decimal(str(sent[k].get("amount") or 0)) for k in keys), Decimal(0))  # computed from the vouchers, never taken from the model
            await _suggest(ctx, rec, res, "narration_leads", kind="finding_lead", target_type="voucher", target_ref=ref, rationale=lead.reason, cited_evidence=keys,
                           confidence=Decimal(str(round(lead.confidence, 4))),
                           payload={"title": f"AI lead: {lead.category.replace('_', ' ')}", "detail": f"{lead.reason} (vouchers: {', '.join(keys)})", "severity": "low", "category": lead.category,
                                    "rule_id": f"AI.NARRATION.{lead.category.upper()}", "amount": str(total)})
            pending.add(ref)


# ----------------------------------------------------------------------------------------------- 6.6 triage agent
async def triage_agent(ctx: tools.AgentContext, rec: Recorder, scope_: dict[str, Any], settings: Any) -> None:
    page = await tools.findings(ctx, status="open", limit=tools.ROW_LIMIT)
    items = page["items"]
    if len(items) < 2:
        rec.note("fewer than two open findings: nothing to rank")
        return
    if page["truncated"]:
        rec.note(f"only the first {tools.ROW_LIMIT} of {page['total']} open findings were ranked")
    body = {"findings": [{"id": f["id"], "rule_family": f["rule_id"].rsplit(".", 1)[0], "rule_id": f["rule_id"], "severity": f["severity"], "size": bucket(f["amount"]), "stage": f["stage"]} for f in items]}
    res = await _ask(ctx, rec, "triage", body, schemas.TriageOut, "triage")
    if res is None:
        return
    ids = [f["id"] for f in items]
    out: schemas.TriageOut = res.data
    order = [i for i in dict.fromkeys(out.order) if i in ids]
    missing = [i for i in ids if i not in order]
    if len(order) != len(out.order):
        rec.note("ids that are not open findings were dropped from the order")
    if missing:
        rec.note(f"{len(missing)} finding(s) the model left out were appended in the original order")
        order += missing
    groups = [{"finding_ids": [i for i in g.finding_ids if i in ids], "reason": g.reason} for g in out.groups]
    groups = [g for g in groups if len(g["finding_ids"]) > 1]
    await _suggest(ctx, rec, res, "triage", kind="triage_rank", target_type="engagement", target_ref="open_findings", rationale="Review order proposed from severity, size against materiality and duplicates.",
                   payload={"order": order, "groups": groups, "reasons": {k: v for k, v in out.reasons.items() if k in ids}})


# ----------------------------------------------------------------------------------------------- 6.7 PY ledger-link agent
async def py_link_agent(ctx: tools.AgentContext, rec: Recorder, scope_: dict[str, Any], settings: Any) -> None:
    from app.m4 import run_outputs  # noqa: PLC0415

    cand = await run_outputs.prior_year_candidates(ctx.db, ctx.firm_id, ctx.engagement_id)
    py, cy = cand["unlinked_prior_year"], cand["unlinked_current_year"]
    if not py or not cy:
        rec.note("no unlinked ledgers on both sides")
        return
    body = {"previous_year": [{"key": r["ledger_name"], "balance": bucket(r["closing_net"])} for r in py[:200]], "current_year": [{"key": r["ledger_name"], "balance": bucket(r["opening_net"])} for r in cy[:200]]}
    res = await _ask(ctx, rec, "py_ledger_link", body, schemas.LedgerLinks, "ledger links")
    if res is None:
        return
    pyn, cyn = {r["ledger_name"] for r in py}, {r["ledger_name"] for r in cy}
    pending = await _pending_keys(ctx.db, ctx.engagement_id, "py_ledger_link")
    used_py, used_cy = set(), set()
    for link in res.data.links:
        if link.py_ledger_key not in pyn or link.cy_ledger_key not in cyn:
            rec.note(f"{link.cy_ledger_key} <- {link.py_ledger_key}: a ledger that is not in the unlinked lists, dropped")
            continue
        if link.py_ledger_key in used_py or link.cy_ledger_key in used_cy:
            rec.note(f"{link.cy_ledger_key}: a ledger may link to one ledger only, the second proposal was dropped")
            continue
        ref = f"{link.py_ledger_key}->{link.cy_ledger_key}"
        used_py.add(link.py_ledger_key)
        used_cy.add(link.cy_ledger_key)
        if ref in pending:
            continue
        await _suggest(ctx, rec, res, "py_ledger_link", kind="py_ledger_link", target_type="ledger", target_ref=ref, rationale=link.reason, confidence=Decimal(str(round(link.confidence, 4))),
                       payload={"py_ledger_name": link.py_ledger_key, "cy_ledger_name": link.cy_ledger_key})


# ----------------------------------------------------------------------------------------------- 6.4 clause-drafting agent
def _source(sid: str, kind: str, value: Any) -> verifier.Source:
    return verifier.Source(sid, value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str, ensure_ascii=False), kind)


async def clause_draft_agent(ctx: tools.AgentContext, rec: Recorder, scope_: dict[str, Any], settings: Any) -> None:
    target = scope_.get("target", "clause_remark")
    sources: list[verifier.Source] = []
    payload_base: dict[str, Any]
    if target == "clause_remark":
        clause = str(scope_.get("clause") or "")
        if not clause:
            raise InvalidRequestError("scope.clause is required")
        view = await tools.clause_view(ctx, clause)
        sources.append(_source(f"clause:{clause}", "clause", {"clause": view.get("clause"), "title": view.get("title"), "status": view.get("status"), "value": view.get("value"), "remarks": view.get("remarks")}))
        query, payload_base, ref = f"{view.get('title')} {clause}", {"target": "clause_remark", "clause": clause}, f"clause:{clause}"
    elif target == "finding_observation":
        f = await tools.finding_detail(ctx, str(scope_.get("finding_id") or ""))
        fid = str(f["id"])
        sources.append(_source(f"finding:{fid}", "finding", {k: f.get(k) for k in ("rule_id", "title", "detail", "amount", "severity", "status", "parameters", "population")}))
        query, payload_base, ref = f"{f.get('title')} {f.get('rule_id')}", {"target": "finding_observation", "finding_id": fid}, f"finding:{fid}"
    elif target == "fs_note":
        code = str(scope_.get("note_code") or "")
        if not code:
            raise InvalidRequestError("scope.note_code is required")
        from app.services import statements_service  # noqa: PLC0415
        from app.models.audit_framework import AuditRun  # noqa: PLC0415

        run = (await ctx.db.execute(select(AuditRun).where(AuditRun.engagement_id == ctx.engagement_id, AuditRun.status.in_(("completed", "partial"))).order_by(AuditRun.queued_at.desc()).limit(1))).scalar_one_or_none()
        if run is None:
            raise ConflictError("no finished audit run to read the note from")
        note = await statements_service.note(ctx.db, ctx.firm_id, run.id, code)
        sources.append(_source(f"note:{code}", "statement", note))
        query, payload_base, ref = f"accounting policy note {code}", {"target": "fs_note", "note_code": code}, f"note:{code}"
    else:
        raise InvalidRequestError("scope.target must be clause_remark, finding_observation or fs_note")
    for hit in await tools.law_search(ctx, query, limit=4):
        sources.append(_source(hit["ref_id"], "law", f"{hit['ref_id']} {hit['title']} {hit['citation_text']} {hit['summary'] or ''}"))
    body = {"target": target, "sources": [{"id": s.id, "kind": s.kind, "text": llm_service.redact(s.text)[:4000]} for s in sources], "style_guide": settings.style_guide or ""}
    res = await _ask(ctx, rec, "clause_draft", body, schemas.ClauseDraft, f"draft {ref}")
    if res is None:
        return
    draft: schemas.ClauseDraft = res.data
    report = await verifier.verify_draft(ctx.db, firm_id=ctx.firm_id, engagement_id=ctx.engagement_id, draft=draft, sources=sources)
    await ctx.db.commit()
    await _suggest(ctx, rec, res, "clause_draft", kind="draft_text", target_type=target, target_ref=ref, rationale=f"AI draft; verifier {report['status']}.", cited_evidence=[s.id for s in sources],
                   payload={**payload_base, "text": draft.text, "claims": [c.model_dump() for c in draft.claims]}, verifier_status=report["status"], verifier_report=report)
    if report["status"] == "failed":
        rec.note(f"{ref}: the verifier rejected the draft; it is stored but cannot be accepted")


AGENTS = {"mapping_suggest": mapping_agent, "narration_leads": narration_agent, "triage": triage_agent, "py_ledger_link": py_link_agent, "clause_draft": clause_draft_agent}
