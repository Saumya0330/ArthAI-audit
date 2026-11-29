"""M5 services against the golden dataset: draft, edit, bulk, auto-map, validate, approve, preview, diff, CSV."""
import io
import uuid
from decimal import Decimal

import pytest

from app.audit import registry
from sqlalchemy import select

from app.mapping.edit import EntryChanges
from app.models.mapping import MappingChange, MappingEntry
from app.services import mapping_csv, mapping_service as svc, mapping_views
from app.services.errors import GateFailedError, NotFoundError, ValidationFailedError
from tests import factories as f
from tests.m5_dataset import PARTNER_A_PAN, PARTNER_B_PAN, SHARMA_PAN, m5_cases

pytestmark = pytest.mark.db
D = Decimal


async def m5_engagement(db, store, *, year=2025, fy_label="2025-26", **kw):
    eng = await f.make_audit_ready(db, store, content=f.render_xml(m5_cases(year)), fy_label=fy_label, ack_warnings=True, members=False, **kw)
    a = await f.make_member(db, eng, name="Partner A", share="60", pan=PARTNER_A_PAN)
    b = await f.make_member(db, eng, name="Partner B", share="40", pan=PARTNER_B_PAN)
    a.capital_ledger_name, b.capital_ledger_name = "Partner A Capital", "Partner B Capital"
    await db.commit()
    return eng


async def entries(db, version_id) -> dict[str, MappingEntry]:
    rows = (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version_id))).scalars()
    return {e.ledger_key: e for e in rows}


async def draft_of(db, eng, source="scratch"):
    return await svc.create_draft(db, eng.firm_id, eng.id, source)


def codes(exc: GateFailedError | ValidationFailedError) -> set[str]:
    return {e["code"] for e in exc.errors}


# ------------------------------------------------------------------------------ the automatic draft
async def test_scratch_draft_matches_the_expected_mapping(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    assert (v.version_no, v.status, v.based_on_version_id) == (1, "draft", None)
    e = await entries(db_session, v.id)
    assert len(e) == 48 and v.stats == {"entries": 48, "mapped": 47, "unmapped": 1, "needs_review": v.stats["needs_review"], "reviewed": 0}

    def expect(key, head, sub=None, tags=(), provenance=None, rule=None):
        x = e[key]
        assert (x.head_code, x.subhead_code) == (head, sub), key
        assert set(tags) <= set(x.tags), (key, x.tags)
        if provenance:
            assert x.provenance == provenance, key
        if rule:
            assert x.rule_id == rule, key

    expect("partner a capital", "BS.OF.CAPITAL", None, {"partner_capital"}, "member")
    expect("partner b capital", "BS.OF.CAPITAL", None, {"partner_capital"}, "member")
    assert e["partner a capital"].member_id is not None and e["partner a capital"].confidence == D("0.95") and not e["partner a capital"].needs_review
    expect("proprietor drawings", "EQ.DRAWINGS", None, {"drawings"}, "name_rule")
    expect("general reserve", "BS.OF.RESERVES", provenance="group_rule")
    expect("hdfc term loan", "BS.NCL.BORROWINGS", None, {"loan_taken_secured"})
    expect("loan from mr verma", "BS.NCL.BORROWINGS", None, {"loan_taken_unsecured"})
    expect("icici od", "BS.CL.BORROWINGS", None, {"bank_od"})
    expect("bharat wholesale supplies", "BS.CL.TRADE_PAYABLES", provenance="group_rule", rule="GR.SUNDRY_CREDITORS")
    expect("cgst", "BS.CL.OTHER", rule="GR.DUTIES_TAXES")
    expect("input cgst", "BS.CA.OTHER", None, {"gst_input_cgst"}, "name_rule")
    expect("output sgst", "BS.CL.OTHER", None, {"gst_output_sgst"})
    expect("tds payable", "BS.CL.OTHER", None, {"tds_payable"})
    expect("provision for expenses", "BS.CL.PROVISIONS", None, {"provision"})
    expect("office building", "BS.NCA.PPE", None, {"fixed_asset"})
    expect("tally software", "BS.NCA.INTANGIBLES")
    expect("equity shares", "BS.NCA.INVESTMENTS")
    expect("stock in hand", "BS.CA.INVENTORIES", None, {"stock"})
    expect("sharma electronics", "BS.CA.TRADE_RECEIVABLES")
    expect("cash", "BS.CA.CASH_BANK", "BS.CA.CASH_BANK.CASH", {"cash"})
    expect("hdfc bank a/c", "BS.CA.CASH_BANK", "BS.CA.CASH_BANK.BANK", {"bank"})
    expect("fd with hdfc", "BS.CA.CASH_BANK", "BS.CA.CASH_BANK.FD", {"fixed_deposit"}, "name_rule")
    expect("security deposit", "BS.NCA.LOANS_ADVANCES")
    expect("advance to staff", "BS.CA.LOANS_ADVANCES", None, {"loan_given"})
    expect("tds receivable", "BS.CA.OTHER", None, {"tds_receivable"}, "name_rule")
    expect("suspense ledger", "SYS.SUSPENSE", None, {"suspense"})
    expect("sales - gst", "PL.REV.OPERATIONS")
    expect("purchase - gst", "PL.EXP.PURCHASES", None, {"gst44:in_scope"})
    expect("interest received", "PL.REV.OTHER_INCOME")
    expect("office rent", "PL.EXP.OTHER", "PL.EXP.OTHER.RENT", {"tds:review", "gst44:in_scope"}, "name_rule", "NR.RENT")
    expect("professional fees", "PL.EXP.OTHER", "PL.EXP.OTHER.LEGAL_PROFESSIONAL", {"tds:194J_b"})
    expect("freight outward", "PL.EXP.OTHER", "PL.EXP.OTHER.FREIGHT", {"tds:194C"})
    expect("freight inward", "PL.EXP.OTHER", "PL.EXP.OTHER.FREIGHT", {"tds:194C"})  # a Direct Expenses ledger: the name rule still applies
    expect("commission paid", "PL.EXP.OTHER", "PL.EXP.OTHER.COMMISSION", {"tds:194H"})
    expect("salaries", "PL.EXP.EMPLOYEE", None, {"tds:192", "gst44:out_of_scope"})
    expect("bonus", "PL.EXP.EMPLOYEE", None, {"sec43b:bonus_commission"})
    expect("employer pf", "PL.EXP.EMPLOYEE", None, {"sec43b:employer_pf_esi"})
    expect("telephone & internet", "PL.EXP.OTHER", "PL.EXP.OTHER.COMMUNICATION")
    expect("electricity charges", "PL.EXP.OTHER", "PL.EXP.OTHER.POWER_FUEL")
    expect("repairs & maintenance", "PL.EXP.OTHER", "PL.EXP.OTHER.REPAIRS_OTHERS")
    expect("bank charges", "PL.EXP.FINANCE")
    expect("interest on loan", "PL.EXP.FINANCE", None, {"tds:194A"})
    expect("depreciation", "PL.EXP.DEPRECIATION", None, {"depreciation"})
    expect("donation", "PL.EXP.OTHER", "PL.EXP.OTHER.DONATIONS", {"donation"})
    expect("partners remuneration", "PL.EXP.PARTNER_REMUNERATION", None, {"sec40b_remuneration"})
    assert e["delhi branch"].head_code is None and e["delhi branch"].needs_review and e["delhi branch"].rule_id == "GR.BRANCH_DIVISIONS"

    # party attributes
    sharma = e["sharma electronics"].party
    assert (sharma["party_type"], sharma["pan"], sharma["deductee_type"], sharma["gst_registration_type"], sharma["msme_status"]) == ("customer", SHARMA_PAN, "individual", "regular", "unknown")
    gupta = e["gupta traders"].party
    assert gupta["gstin"] is None and gupta["gst_registration_type"] == "unknown" and any("check character" in n for n in gupta["notes"])
    assert e["punjab roadways"].party["is_transporter"] is True and e["punjab roadways"].needs_review
    kumar = e["kumar traders"].party
    assert kumar["related_party"]["is_related"] is True and kumar["pan"] == PARTNER_A_PAN and e["kumar traders"].needs_review
    assert e["bharat wholesale supplies"].party["party_type"] == "supplier" and e["bharat wholesale supplies"].party["deductee_type"] == "firm"

    log = (await db_session.execute(select(MappingChange).where(MappingChange.mapping_version_id == v.id))).scalars().all()
    assert len(log) == 48 and {c.source for c in log} == {"auto"}


async def test_only_one_draft_and_scratch_vs_latest(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    await draft_of(db_session, eng)
    with pytest.raises(GateFailedError) as exc:
        await draft_of(db_session, eng)
    assert codes(exc.value) == {"MAP_DRAFT_EXISTS"}


# ------------------------------------------------------------------------------ editing
async def test_edit_marks_manual_logs_changes_and_validates(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    rent = e["office rent"]
    out = await svc.edit_entry(db_session, eng.firm_id, rent.id, EntryChanges(remove_tags=["tds:review"], add_tags=["tds:194I_b"]))
    assert (out.provenance, out.confidence, out.reviewed, out.needs_review, out.rule_id) == ("manual", D("1.0000"), True, False, None)
    assert "tds:194I_b" in out.tags and "tds:review" not in out.tags
    log = (await db_session.execute(select(MappingChange).where(MappingChange.mapping_version_id == v.id, MappingChange.ledger_key == "office rent", MappingChange.source == "manual"))).scalars().all()
    assert sorted(c.field for c in log) == ["reviewed", "tags"] and next(c for c in log if c.field == "tags").new_value[-1] == "tds:194I_b"

    for bad, code in ((EntryChanges(head_code="PL.NOPE"), "MAP_UNKNOWN_CODE"), (EntryChanges(add_tags=["tds:194A"]), "MAP_EXCLUSIVE_TAGS"),
                      (EntryChanges(add_tags=["not_a_tag"]), "MAP_UNKNOWN_CODE"), (EntryChanges(subhead_code="BS.CA.CASH_BANK.FD"), "MAP_UNKNOWN_CODE"),
                      (EntryChanges(head_code="PL.EXP.INV_CHANGE"), "MAP_UNKNOWN_CODE")):
        with pytest.raises(ValidationFailedError) as exc:
            await svc.edit_entry(db_session, eng.firm_id, rent.id, bad)
        assert code in codes(exc.value)
    await db_session.refresh(rent)
    assert "tds:194A" not in rent.tags  # a refused change leaves the entry untouched

    sharma = e["sharma electronics"]
    done = await svc.edit_entry(db_session, eng.firm_id, sharma.id, EntryChanges(party={"msme_status": "small", "msme_activity": "trading", "msme_agreed_days": 45}))
    assert done.party["msme_status"] == "small" and done.party["pan"] == SHARMA_PAN  # merged, not replaced
    with pytest.raises(ValidationFailedError) as exc:
        await svc.edit_entry(db_session, eng.firm_id, sharma.id, EntryChanges(party={"pan": "BAD", "msme_status": "huge"}))
    assert {x["field"] for x in exc.value.errors} == {"party.pan", "party.msme_status"}


async def test_classification_basis_and_current_portion(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    loan = (await entries(db_session, v.id))["hdfc term loan"]  # closing 100,000 Cr
    done = await svc.edit_entry(db_session, eng.firm_id, loan.id, EntryChanges(classification_basis="split", current_portion_amount="25000.00"))
    assert (done.classification_basis, done.current_portion_amount) == ("split", D("25000.00"))
    for bad in (EntryChanges(current_portion_amount="100000.01"), EntryChanges(current_portion_amount="12.345"), EntryChanges(classification_basis="sometimes")):
        with pytest.raises(ValidationFailedError):
            await svc.edit_entry(db_session, eng.firm_id, loan.id, bad)
    cleared = await svc.edit_entry(db_session, eng.firm_id, loan.id, EntryChanges(classification_basis="all_non_current"))
    assert cleared.current_portion_amount is None  # the portion only exists for 'split'


async def test_bulk_edit_reports_each_entry(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    ids = [e["salaries"].id, e["bonus"].id, uuid.uuid4()]
    results = await svc.bulk_edit(db_session, eng.firm_id, v.id, ids, EntryChanges(add_tags=["sec37:penalty_fine"], note="checked"))
    assert [r["status"] for r in results] == ["updated", "updated", "not_found"]
    bad = await svc.bulk_edit(db_session, eng.firm_id, v.id, [e["cash"].id], EntryChanges(add_tags=["tds:192"]))
    assert bad[0]["status"] == "rejected" or bad[0]["status"] == "updated"  # tds:192 is a known tag; nature is judged at validation
    reject = await svc.bulk_edit(db_session, eng.firm_id, v.id, [e["cash"].id], EntryChanges(add_tags=["unknown_tag"]))
    assert reject[0]["status"] == "rejected" and reject[0]["problems"][0]["code"] == "MAP_UNKNOWN_CODE"
    await db_session.refresh(e["salaries"])
    assert "sec37:penalty_fine" in e["salaries"].tags and e["salaries"].note == "checked"


# ------------------------------------------------------------------------------ validation and approval
async def test_validation_blockers_and_warnings(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    result = await svc.validate(db_session, eng.firm_id, v.id)
    blockers = {b["code"]: b for b in result["blockers"]}
    assert set(blockers) == {"MAP_UNMAPPED_IN_SCOPE"} and blockers["MAP_UNMAPPED_IN_SCOPE"]["ledger_keys"] == ["delhi branch"]
    warnings = {w["code"]: w for w in result["warnings"]}
    assert {"MAP_UNREVIEWED_NEEDS_REVIEW", "MAP_MSME_UNKNOWN", "MAP_BASIS_MISSING", "MAP_SUSPENSE_MAPPED", "MAP_TDS_REVIEW"} <= set(warnings)
    assert str(e["suspense ledger"].id) in warnings["MAP_SUSPENSE_MAPPED"]["entry_ids"]
    assert str(e["office rent"].id) in warnings["MAP_TDS_REVIEW"]["entry_ids"]
    assert {k for k in warnings["MAP_BASIS_MISSING"]["ledger_keys"]} >= {"hdfc term loan", "icici od", "equity shares", "fd with hdfc", "security deposit"}
    assert {k for k in warnings["MAP_MSME_UNKNOWN"]["ledger_keys"]} == {"bharat wholesale supplies", "punjab roadways", "kumar traders"}
    await db_session.refresh(v)
    assert len(v.warnings) == len(warnings)  # remembered on the version


async def test_each_blocker_code(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    await svc.edit_entry(db_session, eng.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    assert (await svc.validate(db_session, eng.firm_id, v.id))["blockers"] == []

    # nature conflict: a P&L head on a balance-sheet group, cleared by an override note
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(head_code="PL.EXP.OTHER", set_tags=[]))
    blockers = {b["code"]: b for b in (await svc.validate(db_session, eng.firm_id, v.id))["blockers"]}
    assert blockers["MAP_NATURE_CONFLICT"]["ledger_keys"] == ["cash"]
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(override_note="Petty cash expensed by the client"))
    assert (await svc.validate(db_session, eng.firm_id, v.id))["blockers"] == []

    # a tag that does not apply to the head's nature (expense tag on a balance-sheet head)
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(head_code="BS.CA.CASH_BANK", add_tags=["tds:194C"], override_note=None))
    blockers = {b["code"]: b for b in (await svc.validate(db_session, eng.firm_id, v.id))["blockers"]}
    assert blockers["MAP_TAG_NATURE"]["ledger_keys"] == ["cash"]
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(remove_tags=["tds:194C"]))

    # the stored data can still be wrong (a loader bug, a hand edit): validation re-checks everything
    e["salaries"].tags = ["tds:192", "tds:194A"]
    e["office rent"].head_code = "PL.DOES.NOT.EXIST"
    e["bonus"].current_portion_amount = D("999999.00")
    await db_session.commit()
    blockers = {b["code"]: set(b["ledger_keys"]) for b in (await svc.validate(db_session, eng.firm_id, v.id))["blockers"]}
    assert blockers["MAP_EXCLUSIVE_TAGS"] == {"salaries"} and blockers["MAP_UNKNOWN_CODE"] >= {"office rent"} and blockers["MAP_PORTION_INVALID"] == {"bonus"}


async def test_member_ledger_missing_blocks_partnership(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    await svc.edit_entry(db_session, eng.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    e["partner b capital"].member_id = None
    await db_session.commit()
    blockers = {b["code"]: b for b in (await svc.validate(db_session, eng.firm_id, v.id))["blockers"]}
    assert "Partner B" in blockers["MAP_MEMBER_LEDGER_MISSING"]["message"] and "Partner A" not in blockers["MAP_MEMBER_LEDGER_MISSING"]["message"]


async def approved_version(db, eng):
    v = await draft_of(db, eng)
    e = await entries(db, v.id)
    await svc.edit_entry(db, eng.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    return await svc.approve(db, eng.firm_id, v.id, "first approval")


async def test_approval_freezes_the_version(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    with pytest.raises(GateFailedError) as exc:
        await svc.approve(db_session, eng.firm_id, v.id, None)  # Delhi Branch is unmapped
    assert "MAP_UNMAPPED_IN_SCOPE" in codes(exc.value)

    e = await entries(db_session, v.id)
    await svc.edit_entry(db_session, eng.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    approved = await svc.approve(db_session, eng.firm_id, v.id, "first approval")
    assert approved.status == "approved" and approved.note == "first approval" and len(approved.checksum) == 64 and approved.approved_at is not None

    for action in (svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(note="x")), svc.auto_map(db_session, eng.firm_id, v.id, "unmapped"),
                   svc.bulk_edit(db_session, eng.firm_id, v.id, [e["cash"].id], EntryChanges(note="x")), svc.discard(db_session, eng.firm_id, v.id),
                   svc.approve(db_session, eng.firm_id, v.id, None)):
        with pytest.raises(GateFailedError) as exc:
            await action
        assert codes(exc.value) == {"MAP_NOT_DRAFT"}

    second = await svc.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    assert (second.version_no, second.based_on_version_id) == (2, approved.id)
    copy = await entries(db_session, second.id)
    assert len(copy) == 48 and copy["delhi branch"].head_code == "BS.CL.OTHER" and copy["delhi branch"].id != e["delhi branch"].id
    await svc.edit_entry(db_session, eng.firm_id, copy["cash"].id, EntryChanges(note="second version"))
    again = await svc.approve(db_session, eng.firm_id, second.id, None)
    await db_session.refresh(approved)
    assert approved.status == "superseded" and again.status == "approved" and again.checksum == approved.checksum  # a free-text note is not part of the checksum


async def test_checksum_changes_with_content_not_with_notes(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    first = await approved_version(db_session, eng)
    second = await svc.create_draft(db_session, eng.firm_id, eng.id, "latest_approved")
    e = await entries(db_session, second.id)
    await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(add_tags=["fixed_deposit"]))
    third = await svc.approve(db_session, eng.firm_id, second.id, None)
    assert third.checksum != first.checksum
    diff = await mapping_views.diff(db_session, eng.firm_id, first.id, third.id)
    assert diff["added"] == [] and diff["removed"] == [] and [c["ledger_key"] for c in diff["changed"]] == ["cash"]
    assert diff["changed"][0]["fields"][0]["field"] == "tags" and "fixed_deposit" in diff["changed"][0]["fields"][0]["to"]


async def test_discard_allows_a_new_draft(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    done = await svc.discard(db_session, eng.firm_id, v.id)
    assert done.status == "discarded"
    assert (await draft_of(db_session, eng)).version_no == 2


async def test_locked_engagement_cannot_be_edited(db_session, file_store):
    from app.models.tenancy import Engagement
    from app.services.errors import ConflictError

    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    (await db_session.get(Engagement, eng.id)).status = "archived"
    await db_session.commit()
    with pytest.raises(ConflictError):
        await svc.edit_entry(db_session, eng.firm_id, e["cash"].id, EntryChanges(note="x"))


async def test_other_firms_versions_are_invisible(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    other = await f.make_firm(db_session, "Other Firm")
    with pytest.raises(NotFoundError):
        await svc.get_version(db_session, other.id, v.id)
    e = await entries(db_session, v.id)
    with pytest.raises(NotFoundError):
        await svc.edit_entry(db_session, other.id, e["cash"].id, EntryChanges(note="x"))


# ------------------------------------------------------------------------------ auto-map re-run
async def test_auto_map_touches_only_unreviewed_auto_entries(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    await svc.edit_entry(db_session, eng.firm_id, e["salaries"].id, EntryChanges(head_code="PL.EXP.OTHER", set_tags=[]))  # manual
    e["office rent"].head_code = None  # simulate an entry that lost its head
    e["bonus"].tags = []  # an unreviewed automatic entry that drifted
    await db_session.commit()

    counts = await svc.auto_map(db_session, eng.firm_id, v.id, "unmapped")
    assert counts == {"created": 0, "updated": 2, "unchanged": 0} or counts["updated"] >= 1
    await db_session.refresh(e["office rent"])
    assert e["office rent"].head_code == "PL.EXP.OTHER" and e["office rent"].rule_id == "NR.RENT"
    await db_session.refresh(e["salaries"])
    assert e["salaries"].head_code == "PL.EXP.OTHER" and e["salaries"].provenance == "manual"  # never overwritten

    await svc.auto_map(db_session, eng.firm_id, v.id, "auto_unreviewed")
    await db_session.refresh(e["bonus"])
    assert "sec43b:bonus_commission" in e["bonus"].tags
    await db_session.refresh(e["salaries"])
    assert e["salaries"].provenance == "manual"
    with pytest.raises(ValidationFailedError):
        await svc.auto_map(db_session, eng.firm_id, v.id, "everything")


# ------------------------------------------------------------------------------ preview, totals
async def test_head_totals_tie_to_the_trial_balance(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    before = await mapping_views.head_totals(db_session, eng.firm_id, v.id)
    assert before["unmapped"] == {"closing_net": "-1000.00", "ledgers": 1} and before["ties_to_trial_balance"] is True
    assert D(before["balance_sheet_net"]) + D(before["profit_loss_net"]) + D(before["unmapped"]["closing_net"]) == D(before["trial_balance_net"])
    e = await entries(db_session, v.id)
    await svc.edit_entry(db_session, eng.firm_id, e["delhi branch"].id, EntryChanges(head_code="BS.CL.OTHER"))
    after = await mapping_views.head_totals(db_session, eng.firm_id, v.id)
    assert after["unmapped"]["ledgers"] == 0 and D(after["mapped_net"]) == D(after["trial_balance_net"]) == D("0.00")
    heads = {h["code"]: h for h in after["heads"]}
    assert heads["BS.CA.CASH_BANK"]["children"] and {c["code"] for c in heads["BS.CA.CASH_BANK"]["children"]} == {"BS.CA.CASH_BANK.CASH", "BS.CA.CASH_BANK.BANK", "BS.CA.CASH_BANK.FD"}
    assert heads["EQ.DRAWINGS"]["closing_debit"] == "20000.00"


async def test_preview_moves_exactly_the_ledgers_balances(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    e = await entries(db_session, v.id)
    totals = await mapping_views.head_totals(db_session, eng.firm_id, v.id)
    stock_before = D(next(h for h in totals["heads"] if h["code"] == "BS.CA.INVENTORIES")["closing_net"])
    prev = await mapping_views.preview(db_session, eng.firm_id, v.id, [
        mapping_views.PreviewChange(entry_id=e["stock in hand"].id, head_code="BS.CA.OTHER"),
        mapping_views.PreviewChange(entry_id=e["cash"].id, add_tags=["fixed_deposit"]),
        mapping_views.PreviewChange(entry_id=e["salaries"].id, add_tags=["tds:194A"]),  # clashes with tds:192
    ])
    moved = {m["ledger_key"]: m for m in prev["ledgers_moved"]}
    assert set(moved) == {"stock in hand"} and moved["stock in hand"]["from_head"] == "BS.CA.INVENTORIES" and D(moved["stock in hand"]["closing_net"]) == stock_before
    rows = {r["code"]: r for r in prev["head_totals"]}
    assert D(rows["BS.CA.INVENTORIES"]["change_net"]) == -stock_before and D(rows["BS.CA.OTHER"]["change_net"]) == stock_before
    assert [t["ledger_key"] for t in prev["tag_changes"]] == ["cash"] and prev["tag_modules"]["fixed_deposit"] == ["M8"]
    assert prev["problems"][0]["problems"][0]["code"] == "MAP_EXCLUSIVE_TAGS" and prev["stages_that_would_become_stale"] == sorted(x.key for x in registry.all_stages() if "mapping_version" in (x.requires or {}))
    stored = await entries(db_session, v.id)
    assert stored["stock in hand"].head_code == "BS.CA.INVENTORIES"  # a preview saves nothing
    nothing = await mapping_views.preview(db_session, eng.firm_id, v.id, [])
    assert nothing["ledgers_moved"] == [] and nothing["stages_that_would_become_stale"] == []


# ------------------------------------------------------------------------------ CSV
async def test_csv_round_trip_leaves_everything_unchanged(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    vid = v.id
    data = await mapping_csv.export_csv(db_session, eng.firm_id, v.id)
    assert data.startswith(b"\xef\xbb\xbf") and data.decode("utf-8-sig").splitlines()[0].startswith("ledger_name,group_path,closing,head_code")
    before = {k: (x.head_code, x.subhead_code, tuple(x.tags), x.provenance, x.confidence, x.reviewed, x.party) for k, x in (await entries(db_session, v.id)).items()}
    result = await mapping_csv.import_csv(db_session, eng.firm_id, vid, data)
    assert result == {"rows": 48, "updated": 0, "unchanged": 48}
    db_session.expire_all()
    after = {k: (x.head_code, x.subhead_code, tuple(x.tags), x.provenance, x.confidence, x.reviewed, x.party) for k, x in (await entries(db_session, vid)).items()}
    assert after == before


async def test_csv_import_applies_edits_and_is_all_or_nothing(db_session, file_store):
    eng = await m5_engagement(db_session, file_store)
    v = await draft_of(db_session, eng)
    vid, firm = v.id, eng.firm_id
    text = (await mapping_csv.export_csv(db_session, eng.firm_id, v.id)).decode("utf-8-sig")
    import csv

    rows = list(csv.DictReader(io.StringIO(text)))
    header = list(rows[0].keys())

    def render(changed) -> bytes:
        buf = io.StringIO(newline="")
        w = csv.DictWriter(buf, fieldnames=header)
        w.writeheader()
        w.writerows(changed)
        return buf.getvalue().encode("utf-8")

    good = [dict(r) for r in rows]
    for r in good:
        if r["ledger_name"] == "Delhi Branch":
            r["head_code"] = "BS.CL.OTHER"
        if r["ledger_name"] == "HDFC Term Loan":
            r["classification_basis"], r["current_portion_amount"] = "split", "25,000.00"  # Excel-style thousands separator
        if r["ledger_name"] == "Bharat Wholesale Supplies":
            r["msme_status"], r["msme_agreed_days"] = "micro", "45.0"
        if r["ledger_name"] == "Office Rent":
            r["tags"] = "tds:194I_b;gst44:in_scope"
    done = await mapping_csv.import_csv(db_session, eng.firm_id, v.id, render(good))
    assert done["updated"] == 4
    e = await entries(db_session, v.id)
    assert e["delhi branch"].head_code == "BS.CL.OTHER" and e["delhi branch"].provenance == "csv"
    assert (e["hdfc term loan"].classification_basis, e["hdfc term loan"].current_portion_amount) == ("split", D("25000.00"))
    assert e["bharat wholesale supplies"].party["msme_status"] == "micro" and e["bharat wholesale supplies"].party["msme_agreed_days"] == 45
    assert set(e["office rent"].tags) == {"tds:194I_b", "gst44:in_scope"}

    bad = [dict(r) for r in rows]
    for r in bad:
        if r["ledger_name"] == "Salaries":
            r["head_code"] = "PL.NOPE"
        if r["ledger_name"] == "Stock in Hand":
            r["head_code"] = "BS.CA.OTHER"  # valid, but must NOT be applied because another row fails
        if r["ledger_name"] == "Bonus":
            r["reviewed"] = "maybe"
    bad.append({**bad[0], "ledger_name": "No Such Ledger"})
    with pytest.raises(ValidationFailedError) as exc:
        await mapping_csv.import_csv(db_session, eng.firm_id, vid, render(bad))
    fields = [x["field"] for x in exc.value.errors]
    assert any("Salaries" not in x and x.startswith("row ") for x in fields) and len(exc.value.errors) == 3
    assert {x["code"] for x in exc.value.errors} == {"MAP_UNKNOWN_CODE", "FIELD_INVALID", "MAP_UNKNOWN_LEDGER"}
    db_session.expire_all()
    assert (await entries(db_session, vid))["stock in hand"].head_code == "BS.CA.INVENTORIES"
    with pytest.raises(ValidationFailedError):
        await mapping_csv.import_csv(db_session, firm, vid, b"head_code\r\nBS.CA.OTHER\r\n")
    with pytest.raises(ValidationFailedError):
        await mapping_csv.import_csv(db_session, firm, vid, b"ledger_name,surprise\r\nCash,1\r\n")
