"""M13 agents on the golden books with the fake provider: tools are scoped and read-only, every agent writes suggestions only, invalid model output is dropped and recorded, the verifier gates drafts,
and nothing becomes data until a person accepts."""
import uuid

import pytest
from sqlalchemy import func, select

from app.agents import law, planner, service
from app.agents.tools import core as tools
from app.llm import llm_service as llm
from app.models.audit_framework import Finding, FindingEvent, LawReference, Suggestion
from app.models.m13 import FirmAiSettings, LlmCall
from app.services import mapping_service, suggestion_service
from app.services.errors import GateFailedError, NotFoundError
from tests import factories
from tests.test_m11_form3cd import make_engagement, queued, run_stages  # noqa: F401

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "fake")
    monkeypatch.setattr(service, "enqueue_run", lambda run_id: None)
    llm.reset_fakes()
    yield
    llm.reset_fakes()


async def enable(db, firm_id, **kw):
    s = await db.get(FirmAiSettings, firm_id)
    if s is None:
        db.add(FirmAiSettings(firm_id=firm_id, enabled=True, **kw))
    else:
        s.enabled = True
    await db.commit()


async def go(db, session_factory, eng, alias, scope=None):
    """Start a run (not queued to a worker) and execute it; returns (run view, suggestions of the alias)."""
    fid, eid = eng.firm_id, eng.id
    run = await service.start_run(db, fid, eid, alias, scope, None)
    run_id = run.id
    await service.run_job(run_id, session_factory)
    await db.refresh(run)  # the worker session changed it
    view = await service.get_run(db, fid, run_id)
    sugg = (await db.execute(select(Suggestion).where(Suggestion.engagement_id == eid, Suggestion.task_alias == alias).order_by(Suggestion.created_at).execution_options(populate_existing=True))).scalars().all()
    return view, sugg


async def test_ai_switched_off_is_refused_and_the_tools_are_scoped_and_read_only(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    assert await llm.is_enabled(db_session, fid)  # on by default
    db_session.add(FirmAiSettings(firm_id=fid, enabled=False))
    await db_session.commit()
    with pytest.raises(llm.LLMDisabled):
        await service.start_run(db_session, fid, eid, "triage", None, None)
    with pytest.raises(Exception, match="alias must be"):
        await service.start_run(db_session, fid, eid, "verifier", None, None)
    ctx = await tools.build_context(db_session, fid, eid)
    before = (await db_session.execute(select(func.count()).select_from(Suggestion))).scalar_one()

    page = await tools.search_ledgers(ctx, limit=3)
    assert len(page["items"]) == 3 and page["truncated"] is True and len(page["items"]) <= tools.ROW_LIMIT
    assert (await tools.search_ledgers(ctx, limit=100000))["limit"] == tools.ROW_LIMIT  # a caller cannot lift the cap
    led = page["items"][0]
    detail = (await tools.get_ledger(ctx, led["ledger_id"]))["ledger"]
    assert detail["name"] and not any(c.isdigit() for c in (detail["pan"] or "")[5:9]) and not any(c.isdigit() for c in (detail["gstin"] or "")[7:11])  # identifiers are masked
    st = await tools.ledger_statement(ctx, led["ledger_id"], limit=2)
    assert len(st["items"]) <= 2
    assert (await tools.search_vouchers(ctx, limit=2))["items"]
    assert await tools.mapping_of(ctx, "no-such-ledger") is None
    with pytest.raises(NotFoundError):
        await tools.get_ledger(ctx, str(uuid.uuid4()))
    other = await make_engagement(db_session, file_store)  # a second engagement (same firm): its ledger ids are not found through this context
    octx = await tools.build_context(db_session, other.firm_id, other.id)
    foreign = (await tools.search_ledgers(octx, limit=1))["items"][0]["ledger_id"]
    with pytest.raises(NotFoundError):
        await tools.get_ledger(ctx, foreign)
    stranger = await factories.make_firm(db_session, "Other firm")
    with pytest.raises(NotFoundError):
        await tools.build_context(db_session, stranger.id, eid)
    assert (await db_session.execute(select(func.count()).select_from(Suggestion))).scalar_one() == before  # reading wrote nothing


async def test_mapping_agent_validates_codes_and_never_sets_msme(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    await run_stages(db_session, session_factory, eng, ["m5.mapping_review"])
    await enable(db_session, fid)
    draft = await mapping_service.create_draft(db_session, fid, eid, "latest_approved")
    entries = [e for e in (await db_session.execute(select(tools.MappingEntry).where(tools.MappingEntry.mapping_version_id == draft.id).order_by(tools.MappingEntry.ledger_key))).scalars() if e.head_code]
    a, b = entries[0], entries[1]
    a_key, b_key, a_head, a_sub, a_id = a.ledger_key, b.ledger_key, a.head_code, a.subhead_code, a.id

    def respond(req):
        return {"items": [
            {"ledger_key": a_key, "head_code": a_head, "subhead_code": a_sub, "tags": ["tag-not-in-pack"], "party_attributes": {"msme_status": "micro"}, "confidence": 0.8, "rationale": "Name and group match.", "evidence": ["not-a-voucher"]},
            {"ledger_key": b_key, "head_code": "NO.SUCH.HEAD", "confidence": 0.7, "rationale": "x"},
            {"ledger_key": "a ledger that was not sent", "head_code": a_head, "confidence": 0.9, "rationale": "x"}]}

    llm.register_fake("mapping_suggest", respond)
    view, sugg = await go(db_session, session_factory, eng, "mapping_suggest", {"ledger_keys": [a_key, b_key]})
    assert view["status"] == "completed", view["error"]
    kinds = sorted(s.kind for s in sugg)
    assert "ledger_mapping" in kinds and kinds.count("ledger_mapping") == 1  # only the valid head became a suggestion
    head = next(s for s in sugg if s.kind == "ledger_mapping")
    assert head.payload["head_code"] == a_head and head.status == "pending" and head.task_alias == "mapping_suggest" and head.prompt_version == "v1" and head.model_id == llm.DEFAULT_MODEL
    party = [s for s in sugg if s.kind == "party_attribute"]
    assert all(s.payload["party"].get("msme_status") in (None, "unknown") for s in party)  # MSME is never suggested
    notes = " | ".join(view["notes"])
    assert "NO.SUCH.HEAD" in notes and "not a ledger of this batch" in notes and "tag-not-in-pack" in notes
    # nothing was applied: the draft entries are unchanged until a person accepts
    assert (await db_session.get(tools.MappingEntry, a_id)).head_code == a_head
    # a second run does not repeat a pending suggestion
    _, again = await go(db_session, session_factory, eng, "mapping_suggest", {"ledger_keys": [a_key, b_key]})
    assert sum(1 for s in again if s.kind == "ledger_mapping") == 1
    accepted = await suggestion_service.accept(db_session, fid, head.id, note="ok")
    assert accepted.status == "accepted" and accepted.applied_ref.startswith("mapping_entry:")


async def test_narration_agent_makes_leads_with_computed_amounts_and_accepting_creates_a_draft_manual_finding(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    await run_stages(db_session, session_factory, eng, ["m6.scrutiny"])
    await enable(db_session, fid)
    ctx = await tools.build_context(db_session, fid, eid)
    vouchers = [v for v in (await tools.search_vouchers(ctx, limit=50))["items"] if v["narration"]]
    v1 = vouchers[0]
    seen = {}

    def respond(req):
        import json

        seen["body"] = json.loads(req.messages[0]["content"])
        return {"leads": [{"category": "personal_expense", "voucher_keys": [v1["voucher_id"], "bogus-key"], "reason": "The narration reads like a private purchase.", "confidence": 0.6}]}

    llm.register_fake("narration_leads", respond)
    view, sugg = await go(db_session, session_factory, eng, "narration_leads", {"limit": 50})
    assert view["status"] == "completed", view["error"]
    assert all(set(v) <= {"key", "date", "type", "size", "party", "narration"} for v in seen["body"]["vouchers"])  # a size bucket, never an exact amount
    assert len(sugg) == 1 and sugg[0].kind == "finding_lead" and sugg[0].cited_evidence == [v1["voucher_id"]] and "voucher keys not in the batch" in " ".join(view["notes"])
    assert sugg[0].payload["amount"] == str(__import__("decimal").Decimal(v1["amount"])) and sugg[0].payload["severity"] == "low" and sugg[0].payload["rule_id"] == "AI.NARRATION.PERSONAL_EXPENSE"
    done = await suggestion_service.accept(db_session, fid, sugg[0].id)
    f = await db_session.get(Finding, uuid.UUID(done.applied_ref.split(":")[1]))
    assert f.rule_id == "AI.NARRATION.PERSONAL_EXPENSE" and f.severity == "low" and f.rule_review_status == "draft" and f.module == "MANUAL" and f.status == "open"


async def test_triage_ranks_without_changing_anything_and_the_order_is_a_view_preference(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    await run_stages(db_session, session_factory, eng, ["m6.scrutiny"])
    await enable(db_session, fid)
    ctx = await tools.build_context(db_session, fid, eid)
    open_ids = [f["id"] for f in (await tools.findings(ctx, status="open", limit=200))["items"]]
    assert len(open_ids) > 3
    llm.register_fake("triage", lambda req: {"groups": [{"finding_ids": open_ids[:2], "reason": "Same rule family and party."}, {"finding_ids": [open_ids[2]], "reason": "single"}], "order": [*reversed(open_ids[1:]), "not-a-finding"],
                                             "reasons": {open_ids[0]: "small"}})
    before = {f.id: (f.severity, f.status) for f in (await db_session.execute(select(Finding))).scalars()}
    view, sugg = await go(db_session, session_factory, eng, "triage")
    assert view["status"] == "completed", view["error"]
    p = sugg[0].payload
    assert sorted(p["order"]) == sorted(open_ids) and p["order"][-1] == open_ids[0] and "not-a-finding" not in p["order"] and len(p["groups"]) == 1  # a missing id is appended, a bogus id dropped, one-member groups removed
    assert "left out were appended" in " ".join(view["notes"])
    await suggestion_service.accept(db_session, fid, sugg[0].id)
    after = {f.id: (f.severity, f.status) for f in (await db_session.execute(select(Finding).execution_options(populate_existing=True))).scalars()}
    assert after == before  # severities and statuses never change


async def test_py_ledger_link_agent_drops_unknown_and_duplicate_ledgers_and_accepting_appends_the_link(db_session, session_factory, file_store, queued, monkeypatch):
    from app.m4 import run_outputs

    eng = await make_engagement(db_session, file_store)
    fid = eng.firm_id
    await enable(db_session, fid)

    async def fake_candidates(db, firm_id, engagement_id):
        return {"unlinked_prior_year": [{"ledger_name": "Sharma Traders A/c", "closing_net": "150000.00"}, {"ledger_name": "Old Bank", "closing_net": "5000.00"}],
                "unlinked_current_year": [{"ledger_name": "Sharma Traders", "opening_net": "150000.00"}, {"ledger_name": "New Bank", "opening_net": "5000.00"}]}

    monkeypatch.setattr(run_outputs, "prior_year_candidates", fake_candidates)
    llm.register_fake("py_ledger_link", lambda req: {"links": [
        {"cy_ledger_key": "Sharma Traders", "py_ledger_key": "Sharma Traders A/c", "reason": "Same name with an A/c suffix, equal balance.", "confidence": 0.9},
        {"cy_ledger_key": "New Bank", "py_ledger_key": "Sharma Traders A/c", "reason": "dup", "confidence": 0.5},
        {"cy_ledger_key": "Ghost", "py_ledger_key": "Old Bank", "reason": "no such ledger", "confidence": 0.5}]})
    view, sugg = await go(db_session, session_factory, eng, "py_ledger_link")
    assert view["status"] == "completed" and len(sugg) == 1 and sugg[0].payload == {"py_ledger_name": "Sharma Traders A/c", "cy_ledger_name": "Sharma Traders"}
    assert "one ledger only" in " ".join(view["notes"]) and "not in the unlinked lists" in " ".join(view["notes"])
    done = await suggestion_service.accept(db_session, fid, sugg[0].id)
    assert done.applied_ref == "input:prior_year.ledger_links"


async def test_clause_draft_is_verified_and_a_failed_draft_cannot_be_accepted(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    await run_stages(db_session, session_factory, eng, ["m6.scrutiny"])
    await enable(db_session, fid)
    ctx = await tools.build_context(db_session, fid, eid)
    f = (await tools.findings(ctx, limit=1))["items"][0]
    good = f"The books show: {f['title']}"
    verdict = {"supported": True}
    llm.register_fake("clause_draft", lambda req: {"text": good, "claims": []})
    llm.register_fake("verifier", lambda req: {"sentences": [{"sentence": good, "verdict": "supported" if verdict["supported"] else "unsupported", "reason": "no source"}]})
    view, sugg = await go(db_session, session_factory, eng, "clause_draft", {"target": "finding_observation", "finding_id": f["id"]})
    assert view["status"] == "completed", view["error"]
    s = sugg[0]
    assert s.kind == "draft_text" and s.verifier_status == "passed" and s.verifier_report["deterministic"]["passed"] and s.verifier_report["model"]["ran"]
    done = await suggestion_service.accept(db_session, fid, s.id, edits={"text": good + " (edited by the auditor)"})
    ev = (await db_session.execute(select(FindingEvent).where(FindingEvent.finding_id == uuid.UUID(f["id"]), FindingEvent.event_type == "comment"))).scalars().all()
    assert done.applied_ref == f"finding:{f['id']}" and any("edited by the auditor" in (e.note or "") for e in ev)

    # a draft with an amount that no source holds fails the deterministic layer and cannot be accepted
    await llm.purge_cache(db_session, fid)  # identical inputs are served from the cache by design
    await db_session.commit()
    llm.register_fake("clause_draft", lambda req: {"text": "The books show a payment of Rs. 7,77,777.00 to a party.", "claims": []})
    view, sugg = await go(db_session, session_factory, eng, "clause_draft", {"target": "finding_observation", "finding_id": f["id"]})
    bad = sugg[-1]
    assert bad.verifier_status == "failed" and any(u["type"] == "amount" for u in bad.verifier_report["deterministic"]["unmatched"]) and "cannot be accepted" in " ".join(view["notes"])
    with pytest.raises(GateFailedError):
        await suggestion_service.accept(db_session, fid, bad.id)
    # a conclusory draft fails even if the model layer says "supported"
    await llm.purge_cache(db_session, fid)
    await db_session.commit()
    llm.register_fake("clause_draft", lambda req: {"text": f"{f['title']} is fraudulent.", "claims": []})
    _, sugg = await go(db_session, session_factory, eng, "clause_draft", {"target": "finding_observation", "finding_id": f["id"]})
    assert sugg[-1].verifier_status == "failed"


async def test_a_refusal_is_recorded_as_no_suggestion_and_costs_are_logged(db_session, session_factory, file_store, queued):
    eng = await make_engagement(db_session, file_store)
    fid = eng.firm_id
    await run_stages(db_session, session_factory, eng, ["m6.scrutiny"])
    await enable(db_session, fid)
    llm.register_fake("triage", lambda req: llm.Refuse())
    view, sugg = await go(db_session, session_factory, eng, "triage")
    assert view["status"] == "completed" and sugg == [] and "declined" in " ".join(view["notes"])
    calls = (await db_session.execute(select(LlmCall).where(LlmCall.alias == "triage"))).scalars().all()
    assert [c.outcome for c in calls] == ["refused"]
    llm.register_fake("triage", lambda req: (_ for _ in ()).throw(llm.LLMError("provider down")))
    view, _ = await go(db_session, session_factory, eng, "triage")
    assert view["status"] == "failed" and "provider down" in view["error"]


async def test_query_planner_validates_executes_saves_and_reruns_without_the_model(db_session, session_factory, file_store, queued, monkeypatch):
    eng = await make_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    await enable(db_session, fid)
    ctx = await tools.build_context(db_session, fid, eid)
    plans = {"p": {"entity": "vouchers", "filters": [{"field": "amount", "op": "gte", "value": 0}], "group_by": ["voucher_type"], "aggregates": [{"fn": "count", "as": "n"}, {"fn": "sum", "field": "amount", "as": "total"}],
                   "sort": [{"field": "total", "dir": "desc"}], "limit": 10}}
    llm.register_fake("query_plan", lambda req: {"plan": plans["p"], "explanation": "Vouchers by type."})
    out = await planner.ask(ctx, "How many vouchers are there of each type?")
    assert out["validation"]["valid"] and out["columns"] == ["voucher_type", "n", "total"] and out["rows"] and out["stats"]["result_digest"]
    assert sum(r["n"] for r in out["rows"]) > 0 and [Decimal_(r["total"]) for r in out["rows"]] == sorted((Decimal_(r["total"]) for r in out["rows"]), reverse=True)
    saved = await planner.save(ctx, uuid.UUID(out["plan_id"]), "Vouchers by type")
    llm.reset_fakes()
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "anthropic")  # any model call now would fail: the re-run must not make one
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    again = await planner.run_saved(ctx, uuid.UUID(saved["id"]))
    assert again["rows"] == out["rows"] and again["stats"]["result_digest"] == out["stats"]["result_digest"]
    assert [x["name"] for x in await planner.list_saved(ctx)] == ["Vouchers by type"]
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "fake")

    # in-memory entities and text filters (a value is only ever a bound parameter)
    plans["p"] = {"entity": "tb_lines", "filters": [{"field": "name", "op": "contains", "value": "'; DROP TABLE voucher; --"}], "limit": 5}
    llm.register_fake("query_plan", lambda req: {"plan": plans["p"]})
    out = await planner.ask(ctx, "Any ledger with a strange name?")
    assert out["validation"]["valid"] and out["rows"] == []
    plans["p"] = {"entity": "tb_lines", "filters": [{"field": "closing_net", "op": "gt", "value": "0"}], "sort": [{"field": "closing_net", "dir": "desc"}], "limit": 3}
    out = await planner.ask(ctx, "Largest closing balances")
    assert len(out["rows"]) == 3 and out["truncated"] is True
    plans["p"] = {"entity": "voucher_lines", "filters": [{"field": "ledger", "op": "in", "value": ["Cash", "x"]}, {"field": "voucher_date", "op": "gte", "value": "2025-04-01"}], "limit": 5}
    out = await planner.ask(ctx, "Cash lines")
    assert out["validation"]["valid"] and len(out["rows"]) <= 5

    # allow-list and grammar violations are never executed
    for bad in ({"entity": "pg_catalog.pg_tables"}, {"entity": "vouchers", "filters": [{"field": "password", "op": "eq", "value": 1}]}, {"entity": "vouchers", "filters": [{"field": "narration", "op": "gt", "value": "a"}]},
                {"entity": "vouchers", "group_by": ["voucher_type; DROP TABLE x"]}, {"entity": "vouchers", "aggregates": [{"fn": "avg", "field": "amount"}]}, {"entity": "vouchers", "aggregates": [{"fn": "sum", "field": "narration"}]},
                {"entity": "vouchers", "sort": [{"field": "amount", "dir": "up"}]}, {"entity": "vouchers", "limit": 0}, {"entity": "vouchers", "raw_sql": "select 1"}, "select * from voucher"):
        v = planner.validate(bad)
        assert v["valid"] is False and v["errors"], bad
    assert planner.validate({"entity": "vouchers", "limit": 100000})["plan"]["limit"] == planner.MAX_LIMIT
    plans["p"] = {"entity": "vouchers", "filters": [{"field": "nope", "op": "eq", "value": 1}]}
    out = await planner.ask(ctx, "bad plan")
    assert out["validation"]["valid"] is False and out["rows"] == [] and out["plan_id"]


def Decimal_(x):
    from decimal import Decimal

    return Decimal(x)


async def test_law_search_ranks_by_text_and_authority_and_answers_only_from_retrieved_entries(db_session, session_factory, file_store, queued):
    from datetime import date

    from sqlalchemy.dialects.postgresql import REGCONFIG
    from sqlalchemy import cast

    eng = await make_engagement(db_session, file_store)
    fid = eng.firm_id
    await enable(db_session, fid)
    for ref, level, title, text_, frm, to in (("TEST:S40A3", 1, "Section 40A(3) cash payments", "Payments in cash above the limit may be disallowed.", date(2000, 4, 1), None),
                                              ("TEST:BLOG", 4, "A blog on cash payments", "Cash payments commentary.", date(2000, 4, 1), None),
                                              ("TEST:OLD", 1, "Section 40A(3) as it stood long ago", "Cash payments old limit.", date(1990, 4, 1), date(1999, 3, 31))):
        db_session.add(LawReference(ref_id=ref, source_type="act" if level == 1 else "secondary", authority_level=level, title=title, citation_text=title, summary=text_, effective_from=frm, effective_to=to, version="1",
                                    search_tsv=func.to_tsvector(cast("english", REGCONFIG), f"{ref} {title} {text_}")))
    await db_session.commit()
    hits = await law.search(db_session, "cash payment limit", fy_start=eng.fy_start, fy_end=eng.fy_end)
    refs = [h.ref_id for h in hits]
    assert "TEST:S40A3" in refs and "TEST:BLOG" in refs and "TEST:OLD" not in refs  # an entry out of force in the engagement's year is left out
    assert refs.index("TEST:S40A3") < refs.index("TEST:BLOG")  # the Act ranks above a blog of the same relevance
    llm.register_fake("law_answer", lambda req: {"answer": "Cash payments above the limit may be disallowed.", "citations": ["TEST:S40A3", "TEST:INVENTED"], "found": True})
    out = await law.ask(db_session, firm_id=fid, engagement_id=eng.id, question="cash payment limit", fy_start=eng.fy_start, fy_end=eng.fy_end)
    assert out["found"] and out["citations"] == ["TEST:S40A3"]  # a citation that was not retrieved is dropped
    none = await law.ask(db_session, firm_id=fid, engagement_id=eng.id, question="zzzz qqqq unrelated")
    assert none["found"] is False and "nothing relevant" in none["answer"] and none["citations"] == []
    llm.register_fake("law_answer", lambda req: {"answer": "From memory.", "citations": ["TEST:NOT_RETRIEVED"], "found": True})
    uncited = await law.ask(db_session, firm_id=fid, engagement_id=eng.id, question="cash payment limit")
    assert uncited["found"] is False and uncited["citations"] == []
