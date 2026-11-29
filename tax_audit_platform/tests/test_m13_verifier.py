"""M13 verifier: planted wrong amount / date / section / party / PAN fail, Indian number formats pass when equal, conclusory language fails, the model layer gates the result."""
import pytest

from app.agents.schemas import Claim, ClauseDraft
from app.agents.verifier import Source, deterministic_check, extract, verify_draft
from app.llm import llm_service

SRC = [
    Source("F-1", "Cash payment of Rs. 1,23,456.00 on 14-08-2025 to Sharma Traders (PAN ABCPS1234F) exceeds the limit of Rs 10,000 under Section 40A(3). 3 vouchers are affected.", "finding", ["Sharma Traders"]),
    Source("L-40A3", "Section 40A(3) of the Income-tax Act, 1961: payments in cash above the prescribed limit may be disallowed.", "law"),
]


def det(text, claims=None):
    return deterministic_check(text, SRC, claims)


def test_equal_values_pass_in_any_indian_format():
    for text in ("Cash payment of ₹1,23,456.00 was made.", "The payment of 123456 was in cash.", "Rs. 123,456 was paid in cash.", "A payment of INR 1,23,456 is shown."):
        assert det(text)["passed"], text
    ok = det("On 14 August 2025 and again 2025-08-14 a cash payment was recorded under Section 40A(3) and 3 vouchers are listed; the PAN is ABCPS1234F.")
    assert ok["passed"], ok
    assert det("A date of 14/08/2025 is shown.")["passed"]


def test_planted_errors_are_caught_one_by_one():
    cases = {
        "amount": "Cash payment of Rs. 1,23,465.00 was made.",
        "date": "The payment was on 15-08-2025.",
        "section": "This falls under Section 40A(2)(b).",
        "pan": "The PAN is ABCPS1234G.",
        "clause": "See clause 99(z) of the form.",
    }
    for kind, text in cases.items():
        r = det(text)
        assert not r["passed"] and any(u["type"] == kind for u in r["unmatched"]), (kind, r)
    assert not det("The payment was Rs 1.23 lakh.")["passed"]  # word amounts are not supported (plan Q4), never passed


def test_a_year_or_section_is_not_mistaken_for_an_amount():
    r = extract("For the year 2025 under Section 40A(3) on 01-04-2025")
    assert r["numbers"] == {__import__("decimal").Decimal("2025")} or r["numbers"] == set()
    assert det("Under Section 40A(3) on 14-08-2025 an amount of 10,000 applies.")["passed"]


def test_conclusory_language_fails_even_when_every_fact_matches():
    r = det("The payment of Rs. 1,23,456.00 is disallowed under Section 40A(3).")
    assert not r["passed"] and any(u["type"] == "conclusion" for u in r["unmatched"])
    assert not det("This payment violates Section 40A(3).")["passed"]


def test_claims_must_match_their_cited_source():
    good = [{"text": "Rs. 1,23,456.00", "type": "amount", "value": "123456.00", "source_id": "F-1"}, {"text": "Sharma Traders", "type": "party", "value": "Sharma Traders", "source_id": "F-1"},
            {"text": "14-08-2025", "type": "date", "value": "2025-08-14", "source_id": "F-1"}, {"text": "Section 40A(3)", "type": "section", "value": "40A(3)", "source_id": "L-40A3"}]
    text = "Sharma Traders was paid Rs. 1,23,456.00 in cash on 14-08-2025 (Section 40A(3))."
    assert det(text, good)["passed"]
    wrong_party = [{"text": "Gupta Stores", "type": "party", "value": "Gupta Stores", "source_id": "F-1"}]
    assert not det(text, wrong_party)["passed"]
    assert not det(text, [{"text": "x", "type": "amount", "value": "999", "source_id": "F-1"}])["passed"]
    assert not det(text, [{"text": "x", "type": "amount", "value": "3", "source_id": "NOPE"}])["passed"]


@pytest.mark.db
async def test_model_layer_gates_the_result(db_session, monkeypatch):
    from tests import factories
    from app.llm import llm_service as svc
    from app.models.m13 import FirmAiSettings

    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "fake")
    firm = await factories.make_firm(db_session)
    db_session.add(FirmAiSettings(firm_id=firm.id, enabled=True))
    await db_session.commit()
    text = "Sharma Traders was paid Rs. 1,23,456.00 in cash on 14-08-2025."
    verdicts = {"v": "supported"}
    svc.reset_fakes()
    svc.register_fake("verifier", lambda req: {"sentences": [{"sentence": text, "verdict": verdicts["v"], "reason": "no source for the reason"}]})
    draft = ClauseDraft(text=text, claims=[Claim(text="Sharma Traders", type="party", value="Sharma Traders", source_id="F-1")])
    ok = await verify_draft(db_session, firm_id=firm.id, engagement_id=None, draft=draft, sources=SRC)
    assert ok["status"] == "passed" and ok["model"]["ran"] and ok["deterministic"]["passed"]
    verdicts["v"] = "unsupported"
    svc.register_fake("verifier", lambda req: {"sentences": [{"sentence": text, "verdict": "unsupported", "reason": "x"}]})
    bad = await verify_draft(db_session, firm_id=firm.id, engagement_id=None, draft=text + " 3 vouchers are affected.", sources=SRC)  # a different input: not served from the cache
    assert bad["status"] == "failed" and not bad["model"]["passed"]
    svc.register_fake("verifier", lambda req: svc.Refuse())
    refused = await verify_draft(db_session, firm_id=firm.id, engagement_id=None, draft=text + " Section 40A(3) applies.", sources=SRC)
    assert refused["status"] == "failed" and refused["model"]["ran"] is False and "LLMRefusal" in refused["model"]["error"]
    skipped = await verify_draft(db_session, firm_id=firm.id, engagement_id=None, draft="Rs. 999 was paid.", sources=SRC)
    assert skipped["status"] == "failed" and skipped["model"]["ran"] is False and "skipped" in skipped["model"]["error"]
    assert llm_service.provider_name() == "fake"
    svc.reset_fakes()
