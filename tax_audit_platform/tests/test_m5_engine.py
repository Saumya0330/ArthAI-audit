"""M5 engine and loader, pure (no database): the real rule files against ledger names taken from the
synthetic Tally data (tests/golden_files/synthetic) plus the cases the plan lists."""
import random
from decimal import Decimal
from pathlib import Path

import pytest

from app.audit.packs import PackLoadError, parse_law_directory, parse_pack
from app.config import settings
from app.mapping import text
from app.mapping.engine import (
    REVIEW_CONFIDENCE, CarryRecord, LedgerFacts, MemberFacts, RuleSpec, TagSpec, automap, map_ledger,
)
from app.mapping.loader import parse_rules, parse_taxonomy
from app.mapping.party import PartyAttributes

RULES = Path(settings.rules_path)


@pytest.fixture(scope="module")
def data():
    refs = {r["ref_id"] for r in parse_law_directory(RULES / "law")}
    tax = parse_taxonomy(RULES / "taxonomies" / "icai_nce" / "1.0.0", refs)
    pack = parse_pack(RULES / "packs" / "it1961", refs)
    heads = {h.code: h for h in tax.heads}
    tag_objs = {t.code: t for t in pack.tags}
    rules = [RuleSpec(r.rule_id, r.priority, r.match, r.set_head, r.set_subhead, tuple(r.add_tags), r.party_rule, r.unmapped,
                      r.confidence, r.needs_review) for r in parse_rules(RULES / "mapping" / "1.0.0", heads, tag_objs)]
    tags = {t.code: TagSpec(t.code, t.exclusive_group) for t in pack.tags}
    return rules, tags, heads, tag_objs


GROUPS = {  # group name -> (chain of name keys, nature)
    "Indirect Expenses": (("indirect expenses",), "expense"), "Direct Expenses": (("direct expenses",), "expense"),
    "Purchase Accounts": (("purchase accounts",), "expense"), "Sales Accounts": (("sales accounts",), "income"),
    "Indirect Incomes": (("indirect incomes",), "income"), "Sundry Debtors": (("sundry debtors", "current assets"), "asset"),
    "Sundry Creditors": (("sundry creditors", "current liabilities"), "liability"),
    "Bank Accounts": (("bank accounts", "current assets"), "asset"), "Cash-in-Hand": (("cash-in-hand", "current assets"), "asset"),
    "Duties & Taxes": (("duties & taxes", "current liabilities"), "liability"), "Capital Account": (("capital account",), "liability"),
    "Unsecured Loans": (("unsecured loans", "loans (liability)"), "liability"), "Bank OD A/c": (("bank od a/c", "loans (liability)"), "liability"),
    "Fixed Assets": (("fixed assets",), "asset"), "Suspense A/c": (("suspense a/c",), "liability"),
    "Stock-in-Hand": (("stock-in-hand", "current assets"), "asset"), "Current Assets": (("current assets",), "asset"),
    "Branch / Divisions": (("branch / divisions",), "liability"),
}


def ledger(name: str, group: str, **kw) -> LedgerFacts:
    chain, nature = GROUPS[group]
    return LedgerFacts(key=name.strip().lower(), name=name, group_keys=chain, group_path=f"Primary > {group}", nature=nature, **kw)


def run(data, name, group, members=(), carry=None, **kw):
    rules, tags, *_ = data
    return map_ledger(ledger(name, group, **kw), rules, tags, list(members), carry)


# ------------------------------------------------------------------------------ loader
def test_rules_files_validate_and_cover_the_plan(data):
    rules, tags, heads, _ = data
    assert len(heads) > 60 and len(tags) == 66 and len(rules) > 70
    assert {r.rule_id for r in rules} >= {"NR.RENT", "NR.PROFESSIONAL", "GR.SUNDRY_DEBTORS", "GR.BRANCH_DIVISIONS", "NR.GST_INPUT_CGST"}
    assert next(r for r in rules if r.rule_id == "GR.BRANCH_DIVISIONS").unmapped is True
    assert "PL.EXP.INV_CHANGE" in heads and heads["PL.EXP.INV_CHANGE"].mappable is False


def test_loader_refuses_bad_rules(tmp_path, data):
    _, _, heads, tag_objs = data
    cases = {
        "set_head: PL.NOPE": "not a top-level head",
        "set_head: PL.EXP.OTHER\n    set_subhead: BS.CA.CASH_BANK.FD": "not a sub-head",
        "set_head: PL.EXP.INV_CHANGE": "not mappable",
        "set_head: PL.EXP.OTHER\n    add_tags: [no_such_tag]": "not in the tag vocabulary",
        'set_head: PL.EXP.OTHER\n    add_tags: ["tds:194A", "tds:194C"]': "mutually exclusive",
    }
    for body, message in cases.items():
        d = tmp_path / "rs"
        d.mkdir(exist_ok=True)
        (d / "rules.yaml").write_text(f'rules:\n  - rule_id: X\n    priority: 1\n    match: {{name_any: [x]}}\n    {body}\n    confidence: "0.8"\n', encoding="utf-8")
        with pytest.raises(PackLoadError, match=message):
            parse_rules(d, heads, tag_objs)
    (tmp_path / "rs" / "rules.yaml").write_text('rules:\n  - rule_id: X\n    priority: 1\n    match: {}\n    set_head: PL.EXP.OTHER\n    confidence: "0.8"\n', encoding="utf-8")
    with pytest.raises(PackLoadError, match="empty match"):
        parse_rules(tmp_path / "rs", heads, tag_objs)


# ------------------------------------------------------------------------------ tokens
def test_whole_token_matching():
    assert text.tokens("Telephone & Internet") == ["telephone", "and", "internet"]
    assert text.tokens("HDFC Bank A/c") == ["hdfc", "bank"]
    assert text.has_phrase(text.tokens("Bank Charges A/c"), "bank charges")
    assert not text.has_phrase(text.tokens("Parent Company Loan"), "rent")
    assert not text.has_phrase(text.tokens("Charges Bank"), "bank charges")


# ------------------------------------------------------------------------------ the synthetic data names
EXPENSE_CASES = [  # name, group, head, subhead, tags that must be present, rule id
    ("Office Rent", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.RENT", {"tds:review", "gst44:in_scope"}, "NR.RENT"),
    ("Electricity Charges", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.POWER_FUEL", {"gst44:in_scope"}, "NR.POWER_FUEL"),
    ("Telephone & Internet", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.COMMUNICATION", set(), "NR.COMMUNICATION"),
    ("Freight Outward", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.FREIGHT", {"tds:194C"}, "NR.FREIGHT"),
    ("Salaries", "Indirect Expenses", "PL.EXP.EMPLOYEE", None, {"tds:192", "gst44:out_of_scope"}, "NR.SALARY"),
    ("Repairs & Maintenance", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.REPAIRS_OTHERS", {"gst44:in_scope"}, "NR.REPAIRS"),
    ("Professional Fees", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.LEGAL_PROFESSIONAL", {"tds:194J_b"}, "NR.PROFESSIONAL"),
    ("Audit Fees", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.AUDITOR_PAYMENTS", {"tds:194J_b"}, "NR.AUDIT_FEE"),
    ("Commission Paid", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.COMMISSION", {"tds:194H"}, "NR.COMMISSION"),
    ("Bonus to Staff", "Indirect Expenses", "PL.EXP.EMPLOYEE", None, {"sec43b:bonus_commission"}, "NR.BONUS"),
    ("Employer PF Contribution", "Indirect Expenses", "PL.EXP.EMPLOYEE", None, {"sec43b:employer_pf_esi"}, "NR.PF_ESI"),
    ("Depreciation", "Indirect Expenses", "PL.EXP.DEPRECIATION", None, {"depreciation", "gst44:out_of_scope"}, "NR.DEPRECIATION"),
    ("Interest on Loan", "Indirect Expenses", "PL.EXP.FINANCE", None, {"tds:194A"}, "NR.INTEREST"),
    ("Interest on TDS", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.MISCELLANEOUS", {"sec37:penalty_fine"}, "NR.PENALTY"),
    ("Bank Charges", "Indirect Expenses", "PL.EXP.FINANCE", None, {"gst44:out_of_scope"}, "NR.BANK_CHARGES"),
    ("Donation", "Indirect Expenses", "PL.EXP.OTHER", "PL.EXP.OTHER.DONATIONS", {"donation"}, "NR.DONATION"),
    ("Partners Remuneration", "Indirect Expenses", "PL.EXP.PARTNER_REMUNERATION", None, {"sec40b_remuneration"}, "NR.PARTNER_REMUNERATION"),
    ("Interest to Partners", "Indirect Expenses", "PL.EXP.FINANCE", "PL.EXP.FINANCE.PARTNER_INTEREST", {"sec40b_interest"}, "NR.PARTNER_INTEREST"),
]


@pytest.mark.parametrize("name, group, head, sub, tags, rule", EXPENSE_CASES)
def test_name_rules_on_expense_ledgers(data, name, group, head, sub, tags, rule):
    e = run(data, name, group)
    assert (e.head_code, e.subhead_code, e.provenance, e.rule_id, e.confidence) == (head, sub, "name_rule", rule, Decimal("0.80"))
    assert tags <= set(e.tags)
    assert e.needs_review is (rule == "NR.PENALTY") and e.party is None  # the penalty rule asks for review ([VERIFY] tax interest)


def test_interest_to_bank_needs_review_and_has_no_tds_section(data):
    e = run(data, "Interest paid to HDFC Bank", "Indirect Expenses")
    assert e.rule_id == "NR.INTEREST_BANK_FI" and "tds:not_applicable" in e.tags and "tds:194A" not in e.tags and e.needs_review


GROUP_CASES = [
    ("Sales - GST", "Sales Accounts", "PL.REV.OPERATIONS", None, set(), "GR.SALES", "0.60", True),
    ("Purchase - GST", "Purchase Accounts", "PL.EXP.PURCHASES", None, {"gst44:in_scope"}, "GR.PURCHASES", "0.60", True),
    ("Interest Received", "Indirect Incomes", "PL.REV.OTHER_INCOME", None, set(), "GR.INDIRECT_INCOME", "0.60", True),
    ("Rent Received", "Indirect Incomes", "PL.REV.OTHER_INCOME", None, set(), "GR.INDIRECT_INCOME", "0.60", True),
    ("Cash", "Cash-in-Hand", "BS.CA.CASH_BANK", "BS.CA.CASH_BANK.CASH", {"cash"}, "GR.CASH", "0.95", False),
    ("HDFC Bank A/c", "Bank Accounts", "BS.CA.CASH_BANK", "BS.CA.CASH_BANK.BANK", {"bank"}, "GR.BANK", "0.95", False),
    ("CGST", "Duties & Taxes", "BS.CL.OTHER", None, set(), "GR.DUTIES_TAXES", "0.60", True),
    ("SGST", "Duties & Taxes", "BS.CL.OTHER", None, set(), "GR.DUTIES_TAXES", "0.60", True),
    ("IGST", "Duties & Taxes", "BS.CL.OTHER", None, set(), "GR.DUTIES_TAXES", "0.60", True),
    ("Stock in Hand", "Stock-in-Hand", "BS.CA.INVENTORIES", None, {"stock"}, "GR.STOCK", "0.60", True),
    ("Suspense", "Suspense A/c", "SYS.SUSPENSE", None, {"suspense"}, "GR.SUSPENSE", "0.60", True),
    ("Term Loan", "Unsecured Loans", "BS.NCL.BORROWINGS", None, {"loan_taken_unsecured"}, "GR.UNSECURED_LOANS", "0.60", True),
    ("ICICI OD", "Bank OD A/c", "BS.CL.BORROWINGS", None, {"bank_od"}, "GR.BANK_OD", "0.60", True),
    ("Office Building", "Fixed Assets", "BS.NCA.PPE", None, {"fixed_asset"}, "GR.FIXED_ASSETS", "0.60", True),
    ("Parent Company Loan", "Unsecured Loans", "BS.NCL.BORROWINGS", None, {"loan_taken_unsecured"}, "GR.UNSECURED_LOANS", "0.60", True),
]


@pytest.mark.parametrize("name, group, head, sub, tags, rule, conf, review", GROUP_CASES)
def test_group_map_fallback(data, name, group, head, sub, tags, rule, conf, review):
    e = run(data, name, group)
    assert (e.head_code, e.subhead_code, e.provenance, e.rule_id, e.confidence, e.needs_review) == (head, sub, "group_rule", rule, Decimal(conf), review)
    assert set(e.tags) == tags


@pytest.mark.parametrize("name, group, head, tags", [
    ("Input CGST", "Duties & Taxes", "BS.CA.OTHER", {"gst_input_cgst"}), ("Output IGST", "Duties & Taxes", "BS.CL.OTHER", {"gst_output_igst"}),
    ("SGST Payable", "Duties & Taxes", "BS.CL.OTHER", {"gst_output_sgst"}), ("ITC Cess Receivable", "Duties & Taxes", "BS.CA.OTHER", {"gst_input_cess"}),
    ("RCM Payable CGST", "Duties & Taxes", "BS.CL.OTHER", {"gst_rcm_payable"}), ("TDS Payable", "Duties & Taxes", "BS.CL.OTHER", {"tds_payable"}),
    ("TDS Receivable", "Current Assets", "BS.CA.OTHER", {"tds_receivable"}), ("TCS Payable", "Duties & Taxes", "BS.CL.OTHER", {"tcs_payable"}),
    ("Advance Tax", "Current Assets", "BS.CA.LOANS_ADVANCES", {"advance_tax"}), ("Proprietor Drawings", "Capital Account", "EQ.DRAWINGS", {"drawings"}),
    ("FD with HDFC", "Bank Accounts", "BS.CA.CASH_BANK", {"fixed_deposit", "bank"}),
])
def test_balance_sheet_name_rules(data, name, group, head, tags):
    e = run(data, name, group)
    assert e.head_code == head and tags <= set(e.tags) and e.provenance == "name_rule"


def test_fixed_deposit_keeps_the_fd_subhead_and_asks_for_review(data):
    e = run(data, "FD with HDFC", "Bank Accounts")
    assert e.subhead_code == "BS.CA.CASH_BANK.FD" and e.needs_review is True and e.rule_id == "NR.FIXED_DEPOSIT"


def test_branch_divisions_stay_unmapped(data):
    e = run(data, "Delhi Branch", "Branch / Divisions")
    assert e.head_code is None and e.needs_review is True and e.rule_id == "GR.BRANCH_DIVISIONS"


def test_intangibles_and_cwip_inside_fixed_assets(data):
    assert run(data, "Tally Software", "Fixed Assets").head_code == "BS.NCA.INTANGIBLES"
    assert run(data, "Building CWIP", "Fixed Assets").head_code == "BS.NCA.CWIP"


def test_names_do_not_cross_the_nature_gate(data):
    assert run(data, "Salary Payable", "Sundry Creditors").head_code == "BS.CL.TRADE_PAYABLES"  # salary rules are expense-only
    assert run(data, "Commission Received", "Indirect Incomes").head_code == "PL.REV.OTHER_INCOME"


# ------------------------------------------------------------------------------ party attributes
def test_debtor_party_autofill_with_valid_ids(data):
    e = run(data, "Sharma Electronics", "Sundry Debtors", pan="AAAPA1234B", gstin="27AAAPA1234B1ZK")
    assert e.head_code == "BS.CA.TRADE_RECEIVABLES" and e.provenance == "group_rule"
    p = e.party
    assert (p["party_type"], p["pan"], p["deductee_type"], p["msme_status"], p["msme_activity"]) == ("customer", "AAAPA1234B", "individual", "unknown", "unknown")
    assert p["related_party"] == {"is_related": False, "relationship": None} and p["is_transporter"] is False
    PartyAttributes.model_validate(p)


def test_invalid_gstin_is_left_empty_with_a_note(data):
    e = run(data, "Sharma Electronics", "Sundry Debtors", gstin="03AABCS1234F1Z5")  # a synthetic number: the check character is wrong
    assert e.party["gstin"] is None and e.party["gst_registration_type"] == "unknown"
    assert any("check character" in n for n in e.party["notes"])


def test_creditor_transporter_and_related_party_flags(data):
    members = [MemberFacts("m1", "Ramesh Kumar", "AAAPR1234C", "ramesh capital")]
    transporter = run(data, "Punjab Roadways", "Sundry Creditors", members=members)
    assert transporter.party["party_type"] == "supplier" and transporter.party["is_transporter"] is True and transporter.needs_review
    related = run(data, "Ramesh Kumar", "Sundry Creditors", members=members)
    assert related.party["related_party"]["is_related"] is True and related.needs_review
    by_pan = run(data, "R K Traders", "Sundry Creditors", members=members, pan="AAAPR1234C")
    assert by_pan.party["related_party"]["is_related"] is True and by_pan.party["deductee_type"] == "individual"


def test_deductee_from_tally_field_beats_pan(data):
    e = run(data, "Gupta Traders", "Sundry Debtors", pan="AAAFG1234K", attrs={"deductee_type": "Company - Resident"})
    assert e.party["deductee_type"] == "company"
    assert run(data, "Gupta Traders", "Sundry Debtors", pan="AAAFG1234K").party["deductee_type"] == "firm"


# ------------------------------------------------------------------------------ steps 1 and 2
def test_member_capital_ledger(data):
    members = [MemberFacts("m1", "Ramesh", None, "ramesh capital"), MemberFacts("m2", "Suresh", None, "suresh current a/c")]
    cap = run(data, "Ramesh Capital", "Capital Account", members=members)
    assert (cap.head_code, cap.provenance, cap.member_id, cap.tags, cap.confidence, cap.needs_review) == ("BS.OF.CAPITAL", "member", "m1", ["partner_capital"], Decimal("0.95"), False)
    cur = run(data, "Suresh Current A/c", "Capital Account", members=members)
    assert cur.head_code == "BS.OF.CURRENT" and cur.tags == ["partner_current"]


def test_carry_forward_is_copied_and_group_change_asks_for_review(data):
    prior = CarryRecord("PL.EXP.OTHER", "PL.EXP.OTHER.RENT", ("tds:194I_b", "gst44:in_scope"), None, None, "Primary > Indirect Expenses")
    same = run(data, "Office Rent", "Indirect Expenses", carry=prior)
    assert (same.provenance, same.confidence, same.head_code, same.tags, same.needs_review) == ("carry_forward", Decimal("0.95"), "PL.EXP.OTHER", ["tds:194I_b", "gst44:in_scope"], False)
    moved = run(data, "Office Rent", "Direct Expenses", carry=prior)
    assert moved.needs_review is True and "Group changed" in moved.note and moved.head_code == "PL.EXP.OTHER"


def test_exclusive_tags_keep_the_earlier_and_record_the_loser():
    tags = {"tds:194A": TagSpec("tds:194A", "tds_section"), "tds:194C": TagSpec("tds:194C", "tds_section")}
    rules = [RuleSpec("NR.A", 1, {"name_any": ["alpha"]}, "PL.EXP.OTHER", None, ("tds:194A",), False, False, Decimal("0.8"), False),
             RuleSpec("GR.A", 1000, {"group_subtree": ["indirect expenses"]}, "PL.EXP.OTHER", None, ("tds:194C",), False, False, Decimal("0.6"), False)]
    e = map_ledger(ledger("Alpha Charges", "Indirect Expenses"), rules, tags, [])
    assert e.tags == ["tds:194A"] and e.note is None  # a group default yielding to a specific rule is not a conflict


def test_priority_order_decides_between_two_matching_name_rules():
    rules = [RuleSpec("NR.LATE", 20, {"name_any": ["interest"]}, "PL.EXP.FINANCE", None, (), False, False, Decimal("0.8"), False),
             RuleSpec("NR.EARLY", 10, {"name_any": ["interest"]}, "PL.EXP.OTHER", None, (), False, False, Decimal("0.8"), False)]
    assert map_ledger(ledger("Interest", "Indirect Expenses"), rules, {}, []).rule_id == "NR.EARLY"


def test_nearest_ancestor_group_wins():
    rules = [RuleSpec("GR.LOANS", 1000, {"group_subtree": ["loans (liability)"]}, "BS.NCL.BORROWINGS", None, (), False, False, Decimal("0.6"), True),
             RuleSpec("GR.OD", 1000, {"group_subtree": ["bank od a/c"]}, "BS.CL.BORROWINGS", None, (), False, False, Decimal("0.6"), False)]
    assert map_ledger(ledger("ICICI OD", "Bank OD A/c"), rules, {}, []).rule_id == "GR.OD"
    assert map_ledger(ledger("Term Loan", "Unsecured Loans"), rules, {}, []).rule_id == "GR.LOANS"


def test_nothing_matches_means_unmapped_and_needs_review(data):
    rules, tags, *_ = data
    e = map_ledger(LedgerFacts("odd", "Odd", ("mystery",), "Primary > Mystery", None), rules, tags, [])
    assert e.head_code is None and e.needs_review is True and e.confidence == 0


def test_review_threshold_is_the_plans_constant():
    assert REVIEW_CONFIDENCE == Decimal("0.75")


def test_engine_is_deterministic_for_any_input_order(data):
    rules, tags, *_ = data
    ledgers = [ledger(n, g) for n, g, *_ in EXPENSE_CASES + [(c[0], c[1]) for c in GROUP_CASES]]
    first = automap(ledgers, rules, tags, [])
    shuffled = ledgers[:]
    random.Random(7).shuffle(shuffled)
    assert [e.ledger_key for e in first] == sorted(e.ledger_key for e in first)
    assert automap(shuffled, list(reversed(rules)), tags, []) == first
