"""M5 with M3/M4: stage requirement, pinning, staleness, ctx.mapping, stage m5.mapping_review, carry-forward,
suggestion appliers and the reference-data loader."""
import shutil
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.audit import staleness
from app.audit.orchestrator import execute_run
from app.audit.packs import load_rules
from app.config import settings
from app.mapping.edit import EntryChanges
from app.mapping.view import MappingView
from app.models.audit_framework import Finding
from app.models.canonical import Ledger
from app.models.tenancy import Client, Engagement
from app.services import audit_run_service as runs
from app.services import engagement_service, input_service, snapshot_service, suggestion_service
from app.services import mapping_service as svc
from app.services.errors import ConflictError, GateFailedError, ValidationFailedError
from tests import factories as f
from tests.m5_dataset import PARTNER_A_PAN, PARTNER_B_PAN, m5_cases
from tests.test_m5_service import approved_version, draft_of, entries, m5_engagement

pytestmark = pytest.mark.db
D = Decimal
REVIEW = "m5.mapping_review"


@pytest.fixture
def queued(monkeypatch):
    monkeypatch.setattr(runs, "enqueue_audit_run", lambda run_id: None)


async def run_stage(db, session_factory, eng, stages):
    run = await runs.start_run(db, eng.firm_id, eng.id, runs.StartRequest(stages=list(stages)))
    await execute_run(run.id, session_factory)
    await db.refresh(run)
    return run


def gate_codes(exc: GateFailedError) -> set[str]:
    return {e["code"] for e in exc.errors}


# ------------------------------------------------------------------------------ gate, pin, staleness
async def test_gate_needs_an_approved_mapping_that_covers_the_ledgers(db_session, file_store, queued):
    eng = await m5_engagement(db_session, file_store)
    with pytest.raises(GateFailedError) as exc:
        await runs.start_run(db_session, eng.firm_id, eng.id, runs.StartRequest(stages=[REVIEW]))
    assert "STAGE_REQUIREMENT_MAPPING_VERSION" in gate_codes(exc.value)

    v = await approved_version(db_session, eng)
    ok = await runs.start_run(db_session, eng.firm_id, eng.id, runs.StartRequest(stages=[REVIEW]))
    assert ok.mapping_version_id == v.id and ok.stages_planned[0] == "m4.trial_balance"  # dependency planned first

    # a re-upload that brings a ledger the mapping does not know
    ds = m5_cases()
    ds["ledgers"].append({"NAME": "New Expense", "PARENT": "Indirect Expenses", "GUID": "m5-new", "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "Yes"})
    ds["vouchers"].append(f.voucher("m5-new-v", "Payment", "99", "20251201", entries=[f.debit("New Expense", "500.00"), f.credit("HDFC Bank A/c", "500.00")]))
    job = await f.ingest(db_session, file_store, eng, f.render_xml(ds), "second.xml")
    for issue in await f.issues_of(db_session, job.id):
        if issue.severity == "warning":
            issue.disposition = "acknowledged"
    await db_session.commit()
    await snapshot_service.activate_snapshot(db_session, eng.firm_id, (await f.snapshot_of(db_session, job.id)).id)
    await db_session.refresh(ok)
    ok.status = "failed"  # free the one-active-run slot (the first run was only queued)
    await db_session.commit()
    with pytest.raises(GateFailedError) as exc:
        await runs.start_run(db_session, eng.firm_id, eng.id, runs.StartRequest(stages=[REVIEW]))
    assert "STAGE_REQUIREMENT_MAPPING_COVERAGE" in gate_codes(exc.value)
    assert "new expense" in next(e["message"] for e in exc.value.errors if e["code"] == "STAGE_REQUIREMENT_MAPPING_COVERAGE")

    summary = await svc.summary(db_session, eng.firm_id, eng.id)
    assert summary["coverage_ok"] is False and summary["approved"]["uncovered_ledgers"] == 1
    # the fix is the plan's: a new draft from the approved version maps only the new ledger
    draft = await svc.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    new = await entries(db_session, draft.id)
    assert new["new expense"].head_code == "PL.EXP.OTHER" and new["new expense"].provenance == "group_rule" and len(new) == 49
    await svc.approve(db_session, eng.firm_id, draft.id, None)
    assert (await svc.summary(db_session, eng.firm_id, eng.id))["coverage_ok"] is True


async def test_mapping_review_stage_findings_and_pinning(db_session, session_factory, file_store, queued):
    eng = await m5_engagement(db_session, file_store)
    v = await approved_version(db_session, eng)
    run = await run_stage(db_session, session_factory, eng, [REVIEW])
    assert run.status == "completed", run.error_summary
    assert run.mapping_version_id == v.id and run.stages_planned == ["m4.trial_balance", REVIEW]
    found = (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id, Finding.stage_key == REVIEW).order_by(Finding.rule_id, Finding.fingerprint))).scalars().all()
    by: dict[str, list[Finding]] = {}
    for x in found:
        by.setdefault(x.rule_id, []).append(x)
    assert {k: len(x) for k, x in by.items()} == {
        "M5.MAP.UNREVIEWED_LOW_CONFIDENCE": 1, "M5.MAP.MSME_UNKNOWN_PAYABLES": 1, "M5.MAP.CLASSIFICATION_BASIS_MISSING": 1,
        "M5.MAP.TDS_REVIEW_TAGS": 1, "M5.MAP.SUSPENSE_MAPPED": 1}
    assert by["M5.MAP.MSME_UNKNOWN_PAYABLES"][0].amount == D("94000.00")  # 80,000 + 8,000 + 6,000
    assert by["M5.MAP.SUSPENSE_MAPPED"][0].amount == D("7000.00") and by["M5.MAP.SUSPENSE_MAPPED"][0].severity == "medium"
    assert "Office Rent" in by["M5.MAP.TDS_REVIEW_TAGS"][0].detail
    assert by["M5.MAP.CLASSIFICATION_BASIS_MISSING"][0].amount > 0 and by["M5.MAP.UNREVIEWED_LOW_CONFIDENCE"][0].amount > 0
    assert all("requires auditor review" in x.detail.lower() and x.module == "M5" for x in found)

    # a second approved version that fixes some things changes the findings of the next run
    second = await svc.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    e = await entries(db_session, second.id)
    await svc.edit_entry(db_session, eng.firm_id, e["office rent"].id, EntryChanges(remove_tags=["tds:review"], add_tags=["tds:194I_b"]))
    await svc.edit_entry(db_session, eng.firm_id, e["suspense ledger"].id, EntryChanges(head_code="BS.CA.OTHER", set_tags=[]))
    await svc.edit_entry(db_session, eng.firm_id, e["bharat wholesale supplies"].id, EntryChanges(party={"pan": None, "msme_status": "micro"}))
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(override_note="intended") if False else EntryChanges(note="n"))
    await svc.edit_entry(db_session, eng.firm_id, e["interest received"].id, EntryChanges(head_code="BS.CL.OTHER", override_note="Interest received kept as a liability by the client"))
    await svc.approve(db_session, eng.firm_id, second.id, None)
    run2 = await run_stage(db_session, session_factory, eng, [REVIEW])
    assert run2.mapping_version_id == second.id
    again = (await db_session.execute(select(Finding).where(Finding.audit_run_id == run2.id, Finding.stage_key == REVIEW))).scalars().all()
    rules = {x.rule_id for x in again}
    assert rules >= {"M5.MAP.NATURE_OVERRIDE", "M5.MAP.PARTY_PAN_MISSING"} and not rules & {"M5.MAP.SUSPENSE_MAPPED", "M5.MAP.TDS_REVIEW_TAGS"}
    assert next(x for x in again if x.rule_id == "M5.MAP.NATURE_OVERRIDE").severity == "info"
    assert next(x for x in again if x.rule_id == "M5.MAP.MSME_UNKNOWN_PAYABLES").amount == D("14000.00")  # Bharat is now micro


async def test_only_mapping_stages_go_stale_on_a_new_approval(db_session, session_factory, file_store, queued):
    eng = await m5_engagement(db_session, file_store)
    await approved_version(db_session, eng)
    await run_stage(db_session, session_factory, eng, [REVIEW])

    async def status():
        engagement = await db_session.get(Engagement, eng.id)
        return {s.stage_key: s for s in await staleness.stage_statuses(db_session, engagement)}

    st = await status()
    assert st[REVIEW].stale is False and st["m4.trial_balance"].stale is False
    second = await svc.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    await svc.approve(db_session, eng.firm_id, second.id, None)
    st = await status()
    assert "MAPPING_CHANGED" in st[REVIEW].stale_reasons
    assert "MAPPING_CHANGED" not in st["m4.trial_balance"].stale_reasons  # it never read the mapping


async def test_ctx_mapping_view(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await approved_version(db_session, eng)
    snap = await snapshot_service.get_active_snapshot(db_session, eng.id)
    ids = {l.name_key: l.id for l in (await db_session.execute(select(Ledger).where(Ledger.snapshot_id == snap.id))).scalars()}
    view = MappingView(db_session, v.id, snap.id)
    assert await view.head_of("office rent") == "PL.EXP.OTHER" and await view.head_of("nope") is None
    assert "tds:review" in await view.tags_of("office rent") and await view.tags_of("nope") == ()
    assert (await view.party_of("sharma electronics"))["party_type"] == "customer" and await view.party_of("cash") is None
    assert await view.ledgers_with_tag("tds:review") == [ids["office rent"]]
    under = set(await view.ledgers_under_head("PL.EXP.OTHER"))
    assert ids["office rent"] in under and ids["donation"] in under and ids["salaries"] not in under  # sub-heads included
    assert await view.ledgers_under_head("BS.CA.CASH_BANK.FD", include_subheads=False) == []
    assert await view.ledgers_under_head("BS.CA.CASH_BANK.FD") == [ids["fd with hdfc"]]
    assert (await view.entry_of("tally software")).head_code == "BS.NCA.INTANGIBLES"


# ------------------------------------------------------------------------------ carry-forward
def rename(ds, old, new):
    for l in ds["ledgers"]:
        if l["NAME"] == old:
            l["NAME"] = new
    for v in ds["vouchers"]:
        for key in ("ALLLEDGERENTRIES.LIST",):
            for en in v[key] if isinstance(v[key], list) else [v[key]]:
                if en["LEDGERNAME"] == old:
                    en["LEDGERNAME"] = new
        if v.get("PARTYLEDGERNAME") == old:
            v["PARTYLEDGERNAME"] = new


async def prior_year_approved(db, store, cy_eng):
    client = await db.get(Client, cy_eng.client_id)
    py = await engagement_service.create_for_client(db, cy_eng.firm_id, client, fy_label="2024-25")
    a = await f.make_member(db, py, name="Partner A", share="60", pan=PARTNER_A_PAN)
    b = await f.make_member(db, py, name="Partner B", share="40", pan=PARTNER_B_PAN)
    a.capital_ledger_name, b.capital_ledger_name = "Partner A Capital", "Partner B Capital"
    await db.commit()
    job = await f.ingest(db, store, py, f.render_xml(m5_cases(2024)), "py.xml")
    for issue in await f.issues_of(db, job.id):
        if issue.severity == "warning":
            issue.disposition = "acknowledged"
    await db.commit()
    await snapshot_service.activate_snapshot(db, py.firm_id, (await f.snapshot_of(db, job.id)).id)
    v = await svc.create_draft(db, py.firm_id, py.id, "scratch")
    e = await entries(db, v.id)
    await svc.edit_entry(db, py.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    await svc.edit_entry(db, py.firm_id, e["office rent"].id, EntryChanges(remove_tags=["tds:review"], add_tags=["tds:194I_b"]))
    return py, await svc.approve(db, py.firm_id, v.id, "last year")


async def test_carry_forward_by_name_by_link_and_group_change(db_session, file_store):
    ds = m5_cases()
    rename(ds, "Office Rent", "Shop Rent")  # renamed this year
    for l in ds["ledgers"]:
        if l["NAME"] == "Bonus":
            l["PARENT"] = "Direct Expenses"  # moved to another group
    eng = await f.make_audit_ready(db_session, file_store, content=f.render_xml(ds), ack_warnings=True, members=False)
    a = await f.make_member(db_session, eng, name="Partner A", share="60", pan=PARTNER_A_PAN)
    b = await f.make_member(db_session, eng, name="Partner B", share="40", pan=PARTNER_B_PAN)
    a.capital_ledger_name, b.capital_ledger_name = "Partner A Capital", "Partner B Capital"
    await db_session.commit()
    py_eng, py_version = await prior_year_approved(db_session, file_store, eng)

    plain = await svc.create_draft(db_session, eng.firm_id, eng.id, "scratch")
    e = await entries(db_session, plain.id)
    assert e["salaries"].provenance == "carry_forward" and e["salaries"].confidence == D("0.95") and e["salaries"].head_code == "PL.EXP.EMPLOYEE"
    assert e["partner a capital"].provenance == "carry_forward" and e["partner a capital"].member_id is None  # copied as last year had it
    assert e["shop rent"].provenance == "name_rule" and "tds:review" in e["shop rent"].tags  # no link yet: the name rule decides
    assert e["bonus"].provenance == "carry_forward" and e["bonus"].needs_review is True and "Group changed" in (e["bonus"].note or "")
    assert e["salaries"].needs_review is False
    assert e["delhi branch"].head_code == "BS.CL.OTHER"  # last year's manual decision comes along
    await svc.discard(db_session, eng.firm_id, plain.id)

    await input_service.put_input(db_session, eng.firm_id, eng.id, "prior_year.ledger_links", value=[{"py_ledger_name": "Office Rent", "cy_ledger_name": "Shop Rent"}])
    linked = await svc.create_draft(db_session, eng.firm_id, eng.id, "scratch")
    e2 = await entries(db_session, linked.id)
    assert e2["shop rent"].provenance == "carry_forward" and "tds:194I_b" in e2["shop rent"].tags and "tds:review" not in e2["shop rent"].tags
    assert py_version.status == "approved" and py_eng.id != eng.id


async def test_no_prior_year_means_no_carry_forward(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    assert "carry_forward" not in {e.provenance for e in (await entries(db_session, v.id)).values()}


# ------------------------------------------------------------------------------ suggestions
async def suggest(db, ids, kind, payload):
    s = await suggestion_service.create(db, firm_id=ids[0], engagement_id=ids[1], kind=kind, payload=payload)
    return s.id


async def test_appliers_write_only_to_a_draft(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    fid, eid = eng.firm_id, eng.id
    ids = (fid, eid)
    approved = await approved_version(db_session, eng)  # no draft exists any more
    sid = await suggest(db_session, ids, "ledger_mapping", {"ledger_key": "Telephone & Internet", "head_code": "PL.EXP.OTHER", "subhead_code": "PL.EXP.OTHER.POWER_FUEL"})
    done = await suggestion_service.accept(db_session, fid, sid)
    assert done.status == "accepted" and done.applied_ref.startswith("mapping_entry:")
    draft = (await svc.summary(db_session, fid, eid))["draft"]
    assert draft is not None and draft["version_no"] == 2  # created from the approved version
    approved_entries = await entries(db_session, approved.id)
    assert approved_entries["telephone & internet"].subhead_code == "PL.EXP.OTHER.COMMUNICATION"  # the approved version is untouched
    import uuid

    new = await entries(db_session, uuid.UUID(draft["id"]))
    t = new["telephone & internet"]
    assert (t.subhead_code, t.provenance, t.suggestion_id, t.confidence) == ("PL.EXP.OTHER.POWER_FUEL", "suggestion", sid, D("1.0000"))

    tag = await suggest(db_session, ids, "tax_tag", {"ledger_key": "office rent", "add": ["tds:194I_a"], "remove": ["tds:review"]})
    await suggestion_service.accept(db_session, fid, tag)
    party = await suggest(db_session, ids, "party_attribute", {"ledger_key": "gupta traders", "party": {"msme_status": "micro", "msme_activity": "manufacturing"}})
    await suggestion_service.accept(db_session, fid, party)
    db_session.expire_all()
    new = await entries(db_session, uuid.UUID(draft["id"]))
    assert "tds:194I_a" in new["office rent"].tags and "tds:review" not in new["office rent"].tags
    assert new["gupta traders"].party["msme_status"] == "micro" and new["gupta traders"].party["pan"] is None

    for payload, kind, exc in (({"ledger_key": "office rent"}, "ledger_mapping", ValidationFailedError),
                               ({"ledger_key": "office rent", "add": ["tds:194A"]}, "tax_tag", ValidationFailedError),  # clashes with tds:194I_a
                               ({"ledger_key": "no such ledger", "head_code": "BS.CL.OTHER"}, "ledger_mapping", ConflictError),
                               ({"ledger_key": "gupta traders", "party": {"msme_status": "huge"}}, "party_attribute", ValidationFailedError)):
        bad = await suggest(db_session, ids, kind, payload)
        with pytest.raises(exc):
            await suggestion_service.accept(db_session, fid, bad)


# ------------------------------------------------------------------------------ the reference-data loader
async def test_loader_is_idempotent_and_refuses_edits(db_session, tmp_path):
    first = await load_rules(db_session, settings.rules_path)
    assert {"taxonomy:icai_nce@1.0.0", "mapping-ruleset:1.0.0"} <= set(first.loaded) and not first.refused
    second = await load_rules(db_session, settings.rules_path)
    assert not second.loaded and not second.refused and {"taxonomy:icai_nce@1.0.0", "mapping-ruleset:1.0.0"} <= set(second.unchanged)

    rules = tmp_path / "rules"
    shutil.copytree(settings.rules_path, rules)
    (rules / "taxonomies" / "icai_nce" / "1.0.0" / "heads.yaml").write_text(
        (rules / "taxonomies" / "icai_nce" / "1.0.0" / "heads.yaml").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    (rules / "mapping" / "1.0.0" / "rules.yaml").write_text((rules / "mapping" / "1.0.0" / "rules.yaml").read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    report = await load_rules(db_session, rules)
    refused = {r["item"]: r["reason"] for r in report.refused}
    assert "bump the version" in refused["taxonomy:icai_nce@1.0.0"] and "bump the version" in refused["mapping-ruleset:1.0.0"]


async def test_loader_refuses_a_ruleset_with_a_bad_tag(db_session, tmp_path):
    rules = tmp_path / "rules"
    shutil.copytree(settings.rules_path, rules)
    new = rules / "mapping" / "9.9.9"
    shutil.copytree(rules / "mapping" / "1.0.0", new)
    (new / "ruleset.yaml").write_text((new / "ruleset.yaml").read_text(encoding="utf-8").replace('version: "1.0.0"', 'version: "9.9.9"', 1), encoding="utf-8")
    (new / "rules.yaml").write_text((new / "rules.yaml").read_text(encoding="utf-8").replace("add_tags: [cash]", "add_tags: [cashh]"), encoding="utf-8")
    report = await load_rules(db_session, rules)
    assert any(r["item"] == "mapping-ruleset:9.9.9" and "cashh" in r["reason"] for r in report.refused), report.as_dict()
    assert "mapping-ruleset:9.9.9" not in report.loaded
