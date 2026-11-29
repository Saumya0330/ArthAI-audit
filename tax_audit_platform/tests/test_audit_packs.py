"""Pack/law loader (pure parse tests + DB idempotency) and the shipped rule files."""
from datetime import date
from pathlib import Path
from textwrap import dedent

import pytest
import yaml

from app.audit.packs import PackLoadError, directory_checksum, parse_law_directory, parse_pack
from app.config import settings

RULES = settings.rules_path
KNOWN = {"ITA1961:S44AB", "SA500"}


def write_pack(tmp_path: Path, params: str, *, pack: str | None = None, inputs: str | None = None) -> Path:
    d = tmp_path / "p"
    (d / "params").mkdir(parents=True)
    (d / "inputs").mkdir()
    (d / "pack.yaml").write_text(pack or dedent("""
        pack_id: t
        version: "1.0.0"
        title: T
        supported_fy: {from: 2025-04-01, to: 2026-03-31}
    """))
    (d / "params" / "x.yaml").write_text(dedent(params))
    if inputs:
        (d / "inputs" / "i.yaml").write_text(dedent(inputs))
    return d


GOOD = """
    - key: a.limit
      type: money
      scope: fy
      values:
        - {value: "100.00", effective_from: 2025-04-01, effective_to: null, citations: ["SA500"]}
"""


def test_valid_pack_parses_with_checksum(tmp_path):
    p = parse_pack(write_pack(tmp_path, GOOD), KNOWN)
    assert (p.pack_id, p.version) == ("t", "1.0.0") and len(p.checksum) == 64
    assert p.params[0].windows[0]["value"] == "100.00"
    assert p.supported_from == date(2025, 4, 1)


def test_yaml_float_rejected(tmp_path):
    bad = GOOD.replace('"100.00"', "0.05")
    with pytest.raises(PackLoadError, match="float"):
        parse_pack(write_pack(tmp_path, bad), KNOWN)


def test_missing_or_unknown_citation_rejected(tmp_path):
    with pytest.raises(PackLoadError, match="at least one citation"):
        parse_pack(write_pack(tmp_path / "a", GOOD.replace('["SA500"]', "[]")), KNOWN)
    with pytest.raises(PackLoadError, match="not defined in rules/law"):
        parse_pack(write_pack(tmp_path / "b", GOOD.replace("SA500", "NOPE")), KNOWN)


def test_overlapping_windows_rejected(tmp_path):
    two = """
    - key: a.limit
      type: money
      scope: fy
      values:
        - {value: "1.00", effective_from: 2025-04-01, effective_to: 2025-12-31, citations: ["SA500"]}
        - {value: "2.00", effective_from: 2025-12-31, effective_to: null, citations: ["SA500"]}
    """
    with pytest.raises(PackLoadError, match="overlap"):
        parse_pack(write_pack(tmp_path, two), KNOWN)


def test_gap_inside_supported_fy_rejected_but_contiguous_windows_ok(tmp_path):
    gap = """
    - key: a.limit
      type: money
      scope: fy
      values:
        - {value: "1.00", effective_from: 2025-04-01, effective_to: 2025-09-30, citations: ["SA500"]}
        - {value: "2.00", effective_from: 2025-11-01, effective_to: null, citations: ["SA500"]}
    """
    with pytest.raises(PackLoadError, match="do not cover"):
        parse_pack(write_pack(tmp_path, gap), KNOWN)
    ok = gap.replace("2025-11-01", "2025-10-01")
    assert len(parse_pack(write_pack(tmp_path / "ok", ok), KNOWN).params[0].windows) == 2


def test_values_must_start_by_supported_from(tmp_path):
    late = GOOD.replace("2025-04-01", "2025-06-01")
    with pytest.raises(PackLoadError, match="do not cover"):
        parse_pack(write_pack(tmp_path, late), KNOWN)


def test_structure_errors_name_the_key(tmp_path):
    for broken, msg in (
        (GOOD.replace("type: money", "type: bogus"), "unknown type"),
        (GOOD.replace("scope: fy", "scope: sometimes"), "unknown scope"),
        (GOOD.replace('"100.00"', '"abc"'), "decimal"),
        (GOOD + GOOD, "duplicate key"),
    ):
        with pytest.raises(PackLoadError, match=msg) as exc:
            parse_pack(write_pack(tmp_path / msg.replace(" ", "_"), broken), KNOWN)
        assert "a.limit" in str(exc.value) or "duplicate" in msg


def test_typed_params_and_table(tmp_path):
    params = """
    - key: t.count
      type: integer
      scope: fy
      values: [{value: 3, effective_from: 2025-04-01, citations: ["SA500"]}]
    - key: t.due
      type: date
      scope: fy
      values: [{value: "2026-09-30", effective_from: 2025-04-01, citations: ["SA500"]}]
    - key: t.rates
      type: table
      scope: transaction_date
      table_columns: [{name: section, type: text}, {name: rate, type: percent}]
      values:
        - value: [{section: "194C", rate: "1.0000"}]
          effective_from: 2025-04-01
          citations: ["SA500"]
    """
    p = parse_pack(write_pack(tmp_path, params), KNOWN)
    by_key = {x.key: x for x in p.params}
    assert by_key["t.count"].windows[0]["value"] == 3
    assert by_key["t.due"].windows[0]["value"] == "2026-09-30"
    assert by_key["t.rates"].windows[0]["value"]["rows"] == [{"section": "194C", "rate": "1.0000"}]
    with pytest.raises(PackLoadError):
        parse_pack(write_pack(tmp_path / "bad", params.replace('rate: "1.0000"', "rate: 1.0")), KNOWN)


def test_input_definitions_parse(tmp_path):
    inputs = """
    - {key: m.amount, label: Amount, type: money, citations: ["SA500"], default: "10.00"}
    - key: m.team
      label: Team
      type: table
      table_columns: [{name: role, type: enum, options: [a, b]}]
    """
    p = parse_pack(write_pack(tmp_path, GOOD, inputs=inputs), KNOWN)
    assert [i.key for i in p.inputs] == ["m.amount", "m.team"] and p.inputs[0].default == "10.00"
    with pytest.raises(PackLoadError, match="table_columns"):
        parse_pack(write_pack(tmp_path / "x", GOOD, inputs="- {key: k, label: L, type: table}"), KNOWN)


def test_checksum_changes_with_content_not_line_endings(tmp_path):
    d = write_pack(tmp_path, GOOD)
    a = directory_checksum(d)
    raw = (d / "params" / "x.yaml").read_bytes().replace(b"\r\n", b"\n")
    (d / "params" / "x.yaml").write_bytes(raw.replace(b"\n", b"\r\n"))  # CRLF checkout vs LF checkout
    assert directory_checksum(d) == a
    (d / "params" / "x.yaml").write_text(dedent(GOOD).replace("100.00", "101.00"))
    assert directory_checksum(d) != a


# ---------------------------------------------------------------- the shipped files
def law_ids():
    return {r["ref_id"] for r in parse_law_directory(RULES / "law")}


def test_shipped_law_references_parse_and_are_unique():
    refs = parse_law_directory(RULES / "law")
    assert {"ITA1961:S44AB", "ITA1961:S44AD", "ITA1961:S44ADA", "ITR1962:R6G", "SA230", "SA320"} <= {r["ref_id"] for r in refs}
    assert all(r["summary"] is None or "[VERIFY]" in r["summary"] or r["authority_level"] == 4 for r in refs)


def test_shipped_it1961_pack_matches_the_plan_table():
    p = parse_pack(RULES / "packs" / "it1961", law_ids())
    assert (p.pack_id, p.version, p.supported_from, p.supported_to) == ("it1961", "1.10.0", date(2025, 4, 1), date(2026, 3, 31))
    got = {x.key: x.windows[0]["value"] for x in p.params}
    m11 = {k: got.pop(k) for k in list(got) if k.startswith(("dep.", "sec36_1_va.", "msme.", "sec40b."))}  # M11 (pack 1.10.0): the depreciation table is checked in test_m11_computed
    assert len(m11) == 12 and m11["dep.half_rate_days"] == 180 and m11["sec36_1_va.pf_due_day"] == 15 and m11["msme.days_with_agreement"] == 45 and len(m11["dep.rates"]["rows"]) == 11
    m10 = {k: got.pop(k) for k in list(got) if k.startswith(("tds.", "sec40a_i", "itr."))}  # M10 (pack 1.9.0): the tables are checked in test_m10_engine against the shipped file
    assert set(m10) == {"tds.rates", "tds.thresholds", "tds.deposit_due_rule", "tds.statement_due_dates", "tds.201_1A.not_deducted_pct_per_month", "tds.201_1A.not_paid_pct_per_month", "tds.206AA.floor_rate_pct",
                        "tds.194Q.buyer_turnover_limit", "tds.individual_huf_business_turnover_limit", "tds.individual_huf_professional_receipts_limit", "sec40a_ia.disallow_pct", "sec40a_i.disallow_pct", "itr.due_date_audit_cases", "tds.194A.threshold_bank_post_office", "tds.194A.threshold_senior_citizen"}
    assert len(m10["tds.rates"]["rows"]) == 11 and len(m10["tds.thresholds"]["rows"]) == 11 and m10["sec40a_ia.disallow_pct"] == "30" and m10["itr.due_date_audit_cases"] == "2026-10-31"
    assert got == {
        "sec44ab.business_turnover_limit": "10000000.00",
        "sec44ab.business_turnover_limit_low_cash": "100000000.00",
        "sec44ab.cash_ratio_limit_pct": "5.0000",
        "sec44ab.profession_receipts_limit": "5000000.00",
        "sec44ad.turnover_limit": "20000000.00",
        "sec44ad.turnover_limit_low_cash": "30000000.00",
        "sec44ada.receipts_limit": "5000000.00",
        "sec44ada.receipts_limit_low_cash": "7500000.00",
        "form3cd.report_due_date": "2026-09-30",
        # M6 (pack 1.9.0)
        "sec40a3.cash_limit_per_day": "10000.00", "sec40a3.cash_limit_transporter": "35000.00", "sec43_1.cash_limit_per_day": "10000.00",
        "sec269ss.limit": "20000.00", "sec269t.limit": "20000.00", "sec269st.limit": "200000.00",
        "rule6dd.hint_tags": ["income_tax_paid", "advance_tax", "gst_cash_ledger"],
        # M9 (pack 1.9.0)
        "gst.itc_time_limit_month_day": "11-30", "gst.rule37_days": 180,
        "gst.rcm_service_keywords": ["advocate", "senior advocate", "legal fees", "legal", "arbitral tribunal", "legal consultancy", "sponsorship", "government", "municipal", "local authority", "royalty", "mining lease", "spectrum", "licence fee", "director sitting", "director remuneration", "director fee", "goods transport", "gta", "lorry", "truck hire", "freight", "consignment note", "security agency", "security service", "manpower", "recovery agent", "rent a cab", "motor vehicle rent", "overseas freight", "import of service"],
        "gst.blocked_17_5_keywords": ["car", "motor car", "jeep", "suv", "two wheeler", "bike", "scooter", "vehicle", "vessel", "aircraft", "motor vehicle", "food", "meal", "lunch", "dinner", "snacks", "tea", "coffee", "catering", "restaurant", "hotel", "accommodation", "guest house", "banquet", "club", "gym", "fitness", "health club", "membership fee", "membership", "health insurance", "life insurance", "beauty", "leave travel", "lta", "ltc", "employee travel", "holiday home", "works contract", "construction", "civil work", "renovation", "repair building", "immovable property", "architect", "interior", "personal", "gift", "free sample", "sample", "lost", "stolen", "destroyed", "written off", "obsolete", "spoiled", "expiry"],
    }
    assert all(x.verify_status == "unverified" and all(w["citations"] for w in x.windows) for x in p.params)
    assert {i.key for i in p.inputs} == {"materiality.overall", "materiality.performance", "materiality.basis_note", "engagement.team",
                                         "inventory.closing_stock_value", "inventory.valuation_basis", "m4.ageing_buckets", "m4.arithmetic_tolerance", "m4.opening_tolerance", "prior_year.audited", "prior_year.ledger_links", "prior_year.source", "prior_year.tb_file",
                                         "m6.additional_holidays", "m6.backdate_days", "m6.capital_keywords", "m6.duplicate_window_days", "m6.generic_narrations", "m6.include_govt_payments", "m6.large_txn_threshold", "m6.personal_keywords", "m6.round_amount_min", "m6.round_amount_multiple", "m6.split_window_days", "m6.weekly_offs",
                                         "fs.business_type", "fs.current_tax", "fs.entity_level", "fs.notes_text", "fs.profit_appropriation_mode", "fs.rounding", "fs.signatories", "m7.authorised_journal_users", "m7.benford_min_population", "m7.books_close_date", "m7.cluster_min_lines", "m7.high_value_threshold", "m7.period_end_days", "m7.rare_user_max_share_pct", "m7.reversal_window_days", "m7.score_threshold", "m7.seldom_used_max_entries", "c18.blocks", "c20b.deposits", "c21c.partners", "c22.vendors", "c25.items", "c26.sums", "tds.preceding_year_turnover", "tds.return_due_date", "tds.statements", "tds.subsequent_payments", "tds.tan", "tds.transporter_declarations", "m9.amount_tolerance", "m9.clause44_exempt_ledgers", "m9.company_gstin", "m9.date_window_days", "m9.gstr3b_manual", "m9.include_2b_periods_after_fy"}


def test_shipped_selftest_pack_parses():
    p = parse_pack(RULES / "packs" / "selftest", law_ids())
    (param,) = p.params
    assert param.scope == "transaction_date" and len(param.windows) == 2


def test_no_bare_floats_anywhere_in_shipped_yaml():
    def walk(node, where):
        if isinstance(node, float):
            raise AssertionError(f"bare float in {where}")
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{where}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{where}[{i}]")

    for f in RULES.rglob("*.yaml"):
        walk(yaml.safe_load(f.read_text(encoding="utf-8")), f.name)


# ---------------------------------------------------------------- DB loading (needs PostgreSQL)
@pytest.mark.db
async def test_load_is_idempotent_and_loads_everything(db_session):
    from sqlalchemy import func, select

    from app.audit.packs import load_rules
    from app.models.audit_framework import InputDefinition, LawReference, RulePack, RuleParam

    first = await load_rules(db_session, RULES, enable_selftest=True)
    assert "pack:it1961@1.10.0" in first.loaded and "pack:selftest@1.0.0" in first.loaded and not first.refused
    second = await load_rules(db_session, RULES, enable_selftest=True)
    assert not second.loaded and not second.refused and "pack:it1961@1.10.0" in second.unchanged

    n = lambda m: db_session.scalar(select(func.count()).select_from(m))  # noqa: E731
    assert await n(RulePack) == 2 and await n(RuleParam) == 9 + 7 + 2 + 4 + 15 + 12 and await n(InputDefinition) == 13 + 12 + 10 + 7 + 6 + 6 + 6
    assert await n(LawReference) >= 12
    hit = (await db_session.execute(select(LawReference.ref_id).where(
        LawReference.search_tsv.op("@@")(func.plainto_tsquery("english", "audit documentation"))))).scalars().all()
    assert "SA230" in hit  # full-text search works


@pytest.mark.db
async def test_selftest_pack_only_when_enabled(db_session):
    from sqlalchemy import select

    from app.audit.packs import load_rules
    from app.models.audit_framework import RulePack

    await load_rules(db_session, RULES, enable_selftest=False)
    assert (await db_session.execute(select(RulePack.pack_id))).scalars().all() == ["it1961"]


@pytest.mark.db
async def test_tampered_loaded_version_is_refused_same_checksum_noop(db_session, tmp_path):
    import shutil

    from sqlalchemy import func, select

    from app.audit.packs import load_rules
    from app.models.audit_framework import RuleParam

    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    await load_rules(db_session, rules)
    f = rules / "packs" / "it1961" / "params" / "sec44ab.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace('"10000000.00"', '"20000000.00"'), encoding="utf-8")

    report = await load_rules(db_session, rules)
    assert [r["item"] for r in report.refused] == ["pack:it1961@1.10.0"] and "bump" in report.refused[0]["reason"]
    stored = (await db_session.execute(select(RuleParam.value).where(RuleParam.key == "sec44ab.business_turnover_limit"))).scalar_one()
    assert stored == "10000000.00"  # untouched

    # bumping the version loads side by side
    pack_yaml = rules / "packs" / "it1961" / "pack.yaml"
    pack_yaml.write_text(pack_yaml.read_text(encoding="utf-8").replace('version: "1.10.0"', 'version: "1.10.1"'), encoding="utf-8")
    again = await load_rules(db_session, rules)
    assert "pack:it1961@1.10.1" in again.loaded
    assert await db_session.scalar(select(func.count()).select_from(RuleParam).where(RuleParam.key == "sec44ab.business_turnover_limit")) == 2


@pytest.mark.db
async def test_law_reference_content_change_refused(db_session, tmp_path):
    import shutil

    from app.audit.packs import load_rules

    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    await load_rules(db_session, rules)
    f = rules / "law" / "standards_on_auditing.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("SA 230 - Audit Documentation", "SA 230 renamed"), encoding="utf-8")
    report = await load_rules(db_session, rules)
    assert any(r["item"] == "law:SA230@1" for r in report.refused)


@pytest.mark.db
async def test_broken_pack_is_refused_not_fatal(db_session, tmp_path):
    import shutil

    from app.audit.packs import load_rules

    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    f = rules / "packs" / "it1961" / "params" / "form3cd.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace('"2026-09-30"', "2026-09-30.5"), encoding="utf-8")
    report = await load_rules(db_session, rules)
    assert [r["item"] for r in report.refused][0] == "pack:it1961" and report.loaded  # laws still loaded
    assert any(r["item"] == "mapping-ruleset:1.0.0" for r in report.refused)  # the ruleset needs the pack, so it waits too
