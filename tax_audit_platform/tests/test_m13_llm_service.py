"""M13 llm_service: registry overrides, disabled by default, fake provider determinism, schema validation and retry, refusal, budget, usage log without content, cache, redaction, prompts."""
from decimal import Decimal

import pytest
from pydantic import BaseModel
from sqlalchemy import func, select

from app.llm import llm_service as svc
from app.llm import prompts as prompt_files
from app.models.m13 import FirmAiSettings, LlmCall
from tests import factories


class Out(BaseModel):
    answer: str
    n: int


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "fake")
    svc.reset_fakes()
    yield
    svc.reset_fakes()


def test_model_ids_come_from_the_registry_and_can_be_overridden_by_environment(monkeypatch):
    assert set(svc.TASK_MODELS) == set(svc.ALIASES) and all(svc.model_for(a) == svc.DEFAULT_MODEL for a in svc.ALIASES)
    monkeypatch.setenv("AUDIT_LLM_DEFAULT_MODEL", "some-default")
    monkeypatch.setenv("AUDIT_LLM_MODEL__TRIAGE", "cheap-one")
    assert svc.model_for("triage") == "cheap-one" and svc.model_for("verifier") == "some-default"
    with pytest.raises(svc.LLMError):
        svc.model_for("nope")
    assert svc.TASK_MODELS["triage"].effort == "low" and svc.TASK_MODELS["verifier"].effort == "high"  # effort is explicit per alias


def test_redaction_masks_identifiers_but_keeps_the_text_readable():
    t = svc.redact("Paid ABCPS1234F (GSTIN 27ABCPS1234F1Z5) via a@b.com call 9876543210 or +91 98765 43210 for rent")
    assert "ABCPS1234F" not in t and "ABCPS****F" in t and "27ABCPS****F1Z5" in t and "a@b.com" not in t and "[email]" in t and t.count("[phone]") >= 1 and "rent" in t
    assert svc.redact(None) == "" and svc.redact("plain narration") == "plain narration"


def test_cost_uses_the_price_table_and_batches_are_half_price():
    full = svc.cost_of(svc.DEFAULT_MODEL, 1_000_000, 100_000, 0)
    assert full == Decimal("2.250000") and svc.cost_of(svc.DEFAULT_MODEL, 1_000_000, 100_000, 0, batch=True) == Decimal("1.125000")


def test_prompt_files_have_headers_and_match_their_paths():
    for a in svc.ALIASES:
        p = prompt_files.load(a)
        assert p.alias == a and p.version == "v1" and p.schema and p.changelog and len(p.text) > 200
    assert "claude" not in " ".join(prompt_files.load(a).text.lower() for a in svc.ALIASES)  # prompts never name a model


@pytest.mark.db
async def test_enabled_by_default_can_be_switched_off_then_calls_are_logged_without_content_and_cached(db_session):
    firm = await factories.make_firm(db_session)
    kw = dict(db=db_session, system="You answer.", messages=[{"role": "user", "content": "secret client narration"}], schema=Out, firm_id=firm.id, purpose="test")
    svc.register_fake("triage", lambda req: {"answer": "ok", "n": 2})
    assert await svc.is_enabled(db_session, firm.id)  # on by default
    settings = FirmAiSettings(firm_id=firm.id, enabled=False)
    db_session.add(settings)
    await db_session.commit()
    with pytest.raises(svc.LLMDisabled):
        await svc.complete("triage", **kw)
    settings.enabled, settings.alias_flags = True, {"verifier": False}
    await db_session.commit()
    assert await svc.is_enabled(db_session, firm.id, "triage") and not await svc.is_enabled(db_session, firm.id, "verifier")
    first = await svc.complete("triage", **kw)
    await db_session.commit()
    assert first.data == Out(answer="ok", n=2) and not first.from_cache and first.model_id == svc.DEFAULT_MODEL and first.usage["input"] > 0 and first.llm_call_id
    again = await svc.complete("triage", **kw)  # same alias, prompt version and inputs: the stored result, no new request
    await db_session.commit()
    assert again.from_cache and again.data == first.data
    rows = (await db_session.execute(select(LlmCall))).scalars().all()
    assert len(rows) == 1 and rows[0].outcome == "ok" and rows[0].alias == "triage" and rows[0].inputs_digest == first.inputs_digest
    assert not any(c.name in ("prompt", "completion", "content", "text", "messages") for c in LlmCall.__table__.columns)  # usage only, never the content


@pytest.mark.db
async def test_invalid_output_is_retried_once_then_refused_and_a_refusal_is_recorded(db_session):
    firm = await factories.make_firm(db_session)
    db_session.add(FirmAiSettings(firm_id=firm.id, enabled=True))
    await db_session.commit()
    kw = dict(db=db_session, system="s", messages=[{"role": "user", "content": "q"}], schema=Out, firm_id=firm.id, purpose="t")
    calls = []

    def flaky(req):
        calls.append(1)
        return {"answer": "x"} if len(calls) == 1 else {"answer": "fixed", "n": 1}

    svc.register_fake("triage", flaky)
    got = await svc.complete("triage", **kw)
    assert got.data.answer == "fixed" and len(calls) == 2  # one retry
    svc.register_fake("law_answer", lambda req: {"nonsense": True})
    with pytest.raises(svc.LLMOutputError):
        await svc.complete("law_answer", **kw)
    svc.register_fake("py_ledger_link", lambda req: svc.Refuse())
    with pytest.raises(svc.LLMRefusal):
        await svc.complete("py_ledger_link", **kw)
    await db_session.commit()
    outcomes = {r.alias: r.outcome for r in (await db_session.execute(select(LlmCall))).scalars()}
    assert outcomes == {"triage": "ok", "law_answer": "invalid_output", "py_ledger_link": "refused"}


@pytest.mark.db
async def test_monthly_budget_stops_further_calls(db_session):
    firm = await factories.make_firm(db_session)
    db_session.add(FirmAiSettings(firm_id=firm.id, enabled=True, monthly_budget_usd=Decimal("0.01")))
    db_session.add(LlmCall(firm_id=firm.id, alias="triage", provider="fake", model_id=svc.DEFAULT_MODEL, cost_usd=Decimal("0.02")))
    await db_session.commit()
    svc.register_fake("triage", lambda req: {"answer": "a", "n": 1})
    with pytest.raises(svc.LLMBudgetExceeded):
        await svc.complete("triage", db=db_session, system="s", messages=[{"role": "user", "content": "q"}], schema=Out, firm_id=firm.id)
    assert (await svc.month_cost(db_session, firm.id)) == Decimal("0.020000")
    use = await svc.usage(db_session, firm.id, None, None)
    assert use[0]["alias"] == "triage" and use[0]["cost_usd"].startswith("0.02") and (await db_session.execute(select(func.count()).select_from(LlmCall))).scalar_one() == 1


@pytest.mark.db
async def test_a_provider_that_never_answers_raises_LLMTimeout_and_is_logged(db_session, monkeypatch):
    import asyncio
    firm = await factories.make_firm(db_session)
    db_session.add(FirmAiSettings(firm_id=firm.id, enabled=True))
    await db_session.commit()

    async def hang(_req):
        await asyncio.sleep(10)

    monkeypatch.setattr(svc, "_generate", hang)
    monkeypatch.setitem(svc.TASK_MODELS, "triage", svc.TaskModel("triage", "low", 100, -4, "TriageOut"))  # wait_for gets 1 s
    with pytest.raises(svc.LLMTimeout):
        await svc.complete("triage", db=db_session, system="s", messages=[{"role": "user", "content": "q"}], schema=Out, firm_id=firm.id)
    assert (await db_session.execute(select(LlmCall.outcome))).scalars().all() == ["error"]


@pytest.mark.db
async def test_batch_results_are_keyed_by_custom_id_and_one_failure_does_not_fail_the_rest(db_session):
    firm = await factories.make_firm(db_session)
    db_session.add(FirmAiSettings(firm_id=firm.id, enabled=True))
    await db_session.commit()

    def handler(req):
        return {"answer": req.messages[0]["content"], "n": 1} if req.messages[0]["content"] != "bad" else svc.Refuse()

    svc.register_fake("mapping_suggest", handler)
    items = [svc.BatchItem(c, "s", [{"role": "user", "content": c}]) for c in ("a", "bad", "b")]
    out = await svc.complete_batch("mapping_suggest", items, db=db_session, schema=Out, firm_id=firm.id)
    assert out["a"].data.answer == "a" and out["b"].data.answer == "b" and isinstance(out["bad"], svc.LLMRefusal)


def test_gemini_is_the_default_provider_and_needs_GEMINI_API_KEY(monkeypatch, tmp_path):
    import asyncio

    monkeypatch.delenv("AUDIT_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(svc, "ENV_FILE", tmp_path / "missing.env")  # no app/.env, so no key anywhere
    assert svc.provider_name() == "gemini"
    req = svc.Request("triage", svc.DEFAULT_MODEL, "s", [], None, svc.TASK_MODELS["triage"])
    with pytest.raises(svc.LLMError, match="GEMINI_API_KEY"):
        asyncio.run(svc._generate(req))  # noqa: SLF001


def test_the_live_provider_needs_a_key_and_never_runs_in_tests(monkeypatch):
    import asyncio

    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    req = svc.Request("triage", svc.DEFAULT_MODEL, "s", [], None, svc.TASK_MODELS["triage"])
    with pytest.raises(svc.LLMError):
        asyncio.run(svc._generate(req))  # noqa: SLF001
