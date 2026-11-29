"""M7 engine (pure, no database): ending digits, Benford, selectors, reversals and the attribute rules on hand-built books."""
import math
import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.m6 import helpers as h
from app.m7 import engine as e
from app.m7.defaults import Combination, Selector

D = Decimal
FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)


def ledger(name, *, head=None, tags=(), party=None, groups=()):
    return h.LedgerInfo(uuid.uuid4(), name.lower(), name, head, None, frozenset(tags), party, tuple(groups), None, D(0))


CASH = ledger("Cash", head="BS.CA.CASH_BANK", tags={"cash"})
BANK = ledger("Bank", head="BS.CA.CASH_BANK", tags={"bank"})
SALES = ledger("Sales", head="PL.REV.OPERATIONS")
RENT = ledger("Rent", head="PL.EXP.OTHER")
CAPITAL = ledger("Capital", head="BS.OF.CAPITAL", tags={"partner_capital"})
PARTY = ledger("Kumar", head="BS.CL.TRADE_PAYABLES", party={"party_type": "supplier", "related_party": {"is_related": True}})


def voucher(day, vtype, lines, *, n=1, narration="x", master=None, alter=None, user=None, attrs=None):
    v = h.Voucher(uuid.uuid4(), f"g{n}", vtype, vtype, str(n), day, None, narration, None, master, alter, False, n, [], user, None, attrs or {})
    for i, (led, dr, cr) in enumerate(lines, start=1):
        v.lines.append(h.Line(i, led, D(dr), D(cr)))
    return v


def books_of(vs):
    leds = {l.ledger.id: l.ledger for v in vs for l in v.lines}
    return h.Books(vs, leds, FY_START)


def cfg(**kw):
    base = dict(fy_start=FY_START, fy_end=FY_END, generic_phrases=frozenset({"being amount paid"}))
    return e.JetConfig(**{**base, **kw})


def analyse(vs, config=None, later=(), min_post=None, combos=()):
    return e.analyse(books_of(vs), config or cfg(), list(combos), list(later), min_post)


# ------------------------------------------------------------------------------ small pure pieces
@pytest.mark.parametrize("amount, expected", [("48999", True), ("9999", True), ("999", False), ("77777", True), ("7777", True), ("777", False),
                                              ("48999.50", False), ("123456", False), ("0", False), ("10000", False)])
def test_ending_digit_patterns(amount, expected):
    assert e.ending_digit_pattern(D(amount)) is expected


def test_first_digit_and_expected_shares():
    assert [e.first_digit(D(x)) for x in ("123.45", "0.0045", "9", "-70")] == [1, 4, 9, 7] and e.first_digit(D("0")) is None
    assert math.isclose(sum(e.benford_expected(d) for d in range(1, 10)), 1.0)


def test_benford_conforming_and_non_conforming_populations():
    conforming = [D(d) for d in range(1, 10) for _ in range(round(e.benford_expected(d) * 1000))]
    ok = e.benford_table(conforming)
    assert ok["conforms"] is True and float(ok["mad"]) < 0.001 and ok["lines"] == len(conforming)
    skewed = e.benford_table([D(900 + i % 100) for i in range(400)])
    assert skewed["conforms"] is False and float(skewed["mad"]) > 0.15 and skewed["most_over_represented_digit"] == 9
    assert e.benford_table([])["lines"] == 0


def test_timestamp_parsing():
    assert e.parse_timestamp("20260405 11:30:00") == datetime(2026, 4, 5, 11, 30) and e.parse_timestamp("2026-04-05T11:30:00") == datetime(2026, 4, 5, 11, 30)
    assert e.parse_timestamp("20260405") == datetime(2026, 4, 5) and e.parse_timestamp("garbage") is None and e.parse_timestamp(None) is None


def test_selectors_and_combinations():
    sel = Selector(heads=("PL.*", "BS.OF.CAPITAL"), tags=("cash",))
    assert sel.matches("PL.EXP.OTHER", frozenset()) and sel.matches("BS.OF.CAPITAL", frozenset()) and sel.matches(None, frozenset({"cash"}))
    assert not sel.matches("BS.OF.CURRENT", frozenset()) and not sel.matches(None, frozenset())
    combo = Combination("X", "capital to revenue", Selector(tags=("partner_capital",)), Selector(heads=("PL.REV.*",)))
    assert e.selector_pair_matches(combo, voucher(date(2025, 5, 1), "Journal", [(CAPITAL, "10", "0"), (SALES, "0", "10")]))
    assert not e.selector_pair_matches(combo, voucher(date(2025, 5, 1), "Journal", [(SALES, "10", "0"), (CAPITAL, "0", "10")]))  # the other way round


def test_reversal_matching_needs_same_ledgers_amounts_and_the_window():
    v = voucher(date(2026, 3, 30), "Journal", [(RENT, "500", "0"), (BANK, "0", "500")], n=1)
    back = voucher(date(2026, 4, 2), "Journal", [(BANK, "500", "0"), (RENT, "0", "500")], n=2)
    wrong_amount = voucher(date(2026, 4, 2), "Journal", [(BANK, "400", "0"), (RENT, "0", "400")], n=3)
    too_late = voucher(date(2026, 4, 20), "Journal", [(BANK, "500", "0"), (RENT, "0", "500")], n=4)
    assert e.find_reversals([v], [back], 15) == {v.id: back}
    assert e.find_reversals([v], [wrong_amount, too_late], 15) == {}
    assert e.find_reversals([v], [too_late], 30) == {v.id: too_late}
    same_both_ways = voucher(date(2026, 3, 30), "Journal", [(RENT, "5", "0"), (RENT, "0", "5")], n=5)
    assert e.find_reversals([same_both_ways], [same_both_ways], 15) == {}


# ------------------------------------------------------------------------------ attributes on hand-built books
def test_basic_attributes():
    manual = voucher(date(2026, 3, 30), "Journal", [(CAPITAL, "600000.00", "0"), (SALES, "0", "600000.00")], n=1, narration="")
    sunday = voucher(date(2025, 6, 8), "Payment", [(RENT, "48999.00", "0"), (CASH, "0", "48999.00")], n=2, narration="Being amount paid")
    related = voucher(date(2025, 6, 10), "Payment", [(PARTY, "10", "0"), (BANK, "0", "10")], n=3)
    a = analyse([manual, sunday, related], cfg(weekly_offs=frozenset({"SUN"}), holidays={date(2025, 6, 10): "Local holiday"}))
    by = {v.number: a.attributes[v.id] for v in (manual, sunday, related)}
    assert by["1"] == ["MANUAL", "PERIOD_END", "HIGH_VALUE", "ROUND", "NO_NARRATION", "RARE_PAIR", "SELDOM_USED", "REVENUE_OR_CASH_VIA_JOURNAL"]
    assert by["2"] == ["ENDING_DIGITS", "NO_NARRATION", "RARE_PAIR", "SELDOM_USED", "HOLIDAY"]
    assert by["3"] == ["RARE_PAIR", "SELDOM_USED", "HOLIDAY", "RELATED_PARTY"]  # the holiday input also reaches a weekday
    assert a.score(manual.id) == 8 and a.counts["MANUAL"] == 1


def test_period_end_window_is_the_last_n_days_inclusive():
    on_edge = voucher(date(2026, 3, 25), "Payment", [(RENT, "1", "0"), (BANK, "0", "1")], n=1)
    before = voucher(date(2026, 3, 24), "Payment", [(RENT, "1", "0"), (BANK, "0", "1")], n=2)
    a = analyse([on_edge, before], cfg(period_end_days=7))
    assert "PERIOD_END" in a.attributes[on_edge.id] and "PERIOD_END" not in a.attributes[before.id]


def test_users_rare_user_and_authorised_journals():
    vs = [voucher(date(2025, 5, 1 + i % 28), "Payment", [(RENT, f"{100 + i}", "0"), (BANK, "0", f"{100 + i}")], n=i, user="accounts") for i in range(1, 40)]
    vs.append(voucher(date(2025, 8, 1), "Payment", [(RENT, "55", "0"), (BANK, "0", "55")], n=100, user="intern"))
    vs.append(voucher(date(2025, 8, 2), "Journal", [(RENT, "56", "0"), (BANK, "0", "56")], n=101, user="accounts"))
    a = analyse(vs)
    assert list(a.rare_users) == ["intern"] and a.rare_users["intern"] == D("2.4390") and "RARE_USER" in a.attributes[vs[-2].id]
    a2 = analyse(vs, cfg(authorised_users=frozenset({"ACCOUNTANT"})))
    assert [v.number for v in a2.unauthorised_journal_users["accounts"]] == ["101"] and "RARE_USER" in a2.attributes[vs[-1].id]
    none = analyse([voucher(date(2025, 5, 1), "Payment", [(RENT, "1", "0"), (BANK, "0", "1")])])
    assert any("RARE_USER not computable" in n for n in none.notes) and none.rare_users == {}


def test_post_closing_by_timestamp_by_proxy_and_not_computable():
    inside = voucher(date(2026, 3, 20), "Payment", [(RENT, "5", "0"), (BANK, "0", "5")], n=1, master="10", attrs={"CREATEDDATETIME": "20260405 09:00:00"})
    fine = voucher(date(2026, 3, 21), "Payment", [(RENT, "6", "0"), (BANK, "0", "6")], n=2, master="11", attrs={"CREATEDDATETIME": "20260330 09:00:00"})
    a = analyse([inside, fine])
    assert a.post_closing_method == "timestamp" and "POST_CLOSING" in a.attributes[inside.id] and "POST_CLOSING" not in a.attributes[fine.id]

    early = voucher(date(2026, 3, 20), "Payment", [(RENT, "5", "0"), (BANK, "0", "5")], n=1, master="10")
    late = voucher(date(2026, 3, 22), "Payment", [(RENT, "6", "0"), (BANK, "0", "6")], n=2, master="30")
    a = analyse([early, late], min_post=20)
    assert a.post_closing_method == "master_id_proxy" and "POST_CLOSING" in a.attributes[late.id] and "POST_CLOSING" not in a.attributes[early.id]
    assert any("creation-sequence proxy" in n for n in a.notes)

    a = analyse([early, late], min_post=None)
    assert a.post_closing_method is None and any("POST_CLOSING not computable" in n for n in a.notes)
    assert "POST_CLOSING" not in a.attributes[late.id]
    no_ids = voucher(date(2026, 3, 22), "Payment", [(RENT, "6", "0"), (BANK, "0", "6")], n=3)
    a = analyse([no_ids], min_post=20)
    assert a.post_closing_method is None and any("ALTERED not computable" in n for n in a.notes)


def test_seldom_used_and_rare_pair_use_the_thresholds():
    often = [voucher(date(2025, 5, 1 + i), "Payment", [(RENT, f"{10 + i}", "0"), (BANK, "0", f"{10 + i}")], n=i) for i in range(1, 6)]
    once = voucher(date(2025, 6, 1), "Payment", [(PARTY, "7", "0"), (BANK, "0", "7")], n=9)
    a = analyse(often + [once], cfg(seldom_max_entries=3))
    assert "SELDOM_USED" in a.attributes[once.id] and all("SELDOM_USED" not in a.attributes[v.id] for v in often)
    assert "RARE_PAIR" in a.attributes[once.id] and all("RARE_PAIR" not in a.attributes[v.id] for v in often)  # five vouchers share their head pair
    assert list(a.seldom) == ["kumar"] and a.seldom["kumar"][1] == 1


def test_gst_and_tds_split_legs_do_not_make_rare_pairs():
    gst = ledger("Input GST", head="BS.CA.OTHER", tags={"gst_input_cgst"})
    tds = ledger("TDS Payable", head="BS.CL.OTHER", tags={"tds_payable"})
    supplier = ledger("Supplier", head="BS.CL.TRADE_PAYABLES")
    routine = [voucher(date(2025, 5, 1 + i), "Purchase", [(RENT, "100", "0"), (gst, "18", "0"), (supplier, "0", "118")], n=i) for i in range(1, 6)]
    split = voucher(date(2025, 6, 1), "Payment", [(RENT, "100", "0"), (gst, "18", "0"), (tds, "0", "10"), (supplier, "0", "108")], n=9)
    a = analyse(routine + [split])
    assert "RARE_PAIR" not in a.attributes[split.id]  # without the tax legs the pair (expense, payables) is the routine one
    only_tax = voucher(date(2025, 6, 2), "Journal", [(gst, "18", "0"), (tds, "0", "18")], n=10)
    assert "RARE_PAIR" in analyse(routine + [only_tax]).attributes[only_tax.id]  # a voucher made only of tax legs keeps them


def test_benford_skips_small_heads_and_reports_large_ones():
    vs = [voucher(date(2025, 5, 1 + i % 28), "Payment", [(RENT, f"{900 + i}", "0"), (BANK, "0", f"{900 + i}")], n=i) for i in range(1, 80)]
    a = analyse(vs, cfg(benford_min_population=50))
    assert a.benford["PL.EXP.OTHER"]["conforms"] is False and a.benford["PL.EXP.OTHER"]["lines"] == 79
    assert set(a.benford["PL.EXP.OTHER"]["voucher_keys"]) == {v.key for v in vs}
    small = analyse(vs, cfg(benford_min_population=300))
    assert small.benford["PL.EXP.OTHER"] == {"skipped": True, "lines": 79, "minimum": 300}


def test_ending_digit_cluster_needs_three_times_the_population_share_and_ten_lines():
    plain = [voucher(date(2025, 5, 1 + i % 28), "Payment", [(RENT, f"{101 + i}.50", "0"), (BANK, "0", f"{101 + i}.50")], n=i, user="accounts") for i in range(1, 40)]
    round_ = [voucher(date(2025, 7, 1 + i), "Payment", [(RENT, "60000.00", "0"), (BANK, "0", "60000.00")], n=100 + i, user="partner") for i in range(12)]
    a = analyse(plain + round_, cfg(round_min=D("50000.00")))
    assert ("user", "partner") in {(c["kind"], c["key"]) for c in a.ending_clusters}
    few = [voucher(date(2025, 7, 1 + i), "Payment", [(RENT, "60000.00", "0"), (BANK, "0", "60000.00")], n=100 + i, user="partner") for i in range(4)]
    b = analyse(plain + few, cfg(round_min=D("50000.00")))
    assert all(c["key"] != "partner" for c in b.ending_clusters)  # four vouchers = eight lines is below the group floor of ten
