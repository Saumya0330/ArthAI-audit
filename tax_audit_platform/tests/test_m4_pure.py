"""M4 pure logic: linking, FIFO, bill-wise grouping, ageing, quantity arithmetic (no DB)."""
from datetime import date
from decimal import Decimal

import pytest

from app.ingestion.aggregate_builder import split_net
from app.m4.bills import (
    UNKNOWN_BUCKET, BillLine, Movement, OpeningBill, OpenBill, age_days, billwise_bills, bucket_label, due_date,
    fifo_open_bills, old_threshold_days,
)
from app.m4.linking import link_ledgers, normalize_for_link

D = Decimal
FY_START, FY_END = date(2025, 4, 1), date(2026, 3, 31)
OPENING_DATE = date(2025, 3, 31)
BUCKETS = [
    {"label": "0-30", "from_days": 0, "to_days": 30}, {"label": "31-60", "from_days": 31, "to_days": 60},
    {"label": "61-90", "from_days": 61, "to_days": 90}, {"label": "91-180", "from_days": 91, "to_days": 180},
    {"label": "181-365", "from_days": 181, "to_days": 365}, {"label": ">365", "from_days": 366, "to_days": 99999},
]


def test_split_net():
    assert split_net(D("5")) == (D("5"), D("0")) and split_net(D("-5")) == (D("0"), D("5")) and split_net(D("0")) == (D("0"), D("0"))


# ------------------------------------------------------------------ linking
@pytest.mark.parametrize("raw, expected", [
    ("rent a/c", "rent"), ("rent account", "rent"), ("rent", "rent"), ("abc pvt. ltd.", "abc"),
    ("abc & sons", "abc and sons"), ("abc  and   sons", "abc and sons"), ("m/s. xyz-traders", "ms xyztraders"),
    ("a/c", ""), ("bank ac", "bank"),
])
def test_normalize_for_link(raw, expected):
    assert normalize_for_link(raw) == expected


def test_link_order_manual_exact_normalized_none():
    py = ["cash", "rent a/c", "abc & sons", "old name", "unmatched", "stock"]
    cy = ["cash", "rent", "abc and sons", "new name", "stock account"]
    got = link_ledgers(py, cy, manual=[("Old Name", "New Name")])
    assert got["old name"] == ("new name", "manual")
    assert got["cash"] == ("cash", "exact")
    assert got["rent a/c"] == ("rent", "normalized") and got["abc & sons"] == ("abc and sons", "normalized")
    assert got["stock"] == ("stock account", "normalized")
    assert got["unmatched"] == (None, "none")


def test_normalized_match_requires_uniqueness_on_both_sides():
    # two PY ledgers normalise to 'rent' -> ambiguous -> neither is linked
    assert link_ledgers(["rent a/c", "rent account"], ["rent"])["rent a/c"] == (None, "none")
    # two CY ledgers normalise to 'rent' -> ambiguous
    got = link_ledgers(["rent a/c"], ["rent", "rent account"])
    assert got["rent a/c"] == (None, "none")


def test_manual_link_wins_over_exact_and_needs_both_ledgers():
    got = link_ledgers(["a", "b"], ["a", "b"], manual=[("a", "b"), ("ghost", "a")])
    assert got["a"] == ("b", "manual")
    assert got["b"] == (None, "none")  # CY 'b' was taken by the manual link; no second automatic link
    assert link_ledgers(["a"], ["a"], manual=[("a", "nope")])["a"] == ("a", "exact")


def test_manual_merge_many_py_to_one_cy():
    got = link_ledgers(["x1", "x2"], ["x"], manual=[("x1", "x"), ("x2", "x")])
    assert got == {"x1": ("x", "manual"), "x2": ("x", "manual")}


def test_manual_link_uses_name_normalisation_of_the_names_entered():
    got = link_ledgers(["café"], ["new cafe"], manual=[("  CAFÉ ", "New Cafe")])
    assert got["café"] == ("new cafe", "manual")


# ------------------------------------------------------------------ FIFO
def mv(day, amount, side="dr", seq=0, name=None):
    return Movement(day, seq, D(str(amount)), side, name or f"{day}-{amount}")


def test_fifo_exact_partial_and_most_recent_first():
    moves = [mv(date(2025, 5, 1), 100), mv(date(2025, 6, 1), 200), mv(date(2025, 7, 1), 300)]
    bills = fifo_open_bills(D("350"), moves, OPENING_DATE)
    assert [(b.bill_date, b.original, b.outstanding, b.settled) for b in bills] == [
        (date(2025, 7, 1), D("300"), D("300"), D("0")), (date(2025, 6, 1), D("200"), D("50"), D("150"))]
    assert all(b.origin == "fifo" and b.side == "dr" for b in bills)
    assert sum(b.outstanding for b in bills) == D("350")


def test_fifo_exactly_one_movement_and_zero_balance():
    assert [b.outstanding for b in fifo_open_bills(D("300"), [mv(date(2025, 7, 1), 300), mv(date(2025, 6, 1), 9)], OPENING_DATE)] == [D("300")]
    assert fifo_open_bills(D("0"), [mv(date(2025, 7, 1), 300)], OPENING_DATE) == []


def test_fifo_more_balance_than_movements_leaves_an_unknown_age_opening_bill():
    bills = fifo_open_bills(D("500"), [mv(date(2025, 7, 1), 100)], OPENING_DATE)
    assert [(b.origin, b.outstanding, b.age_known, b.bill_date) for b in bills] == [
        ("fifo", D("100"), True, date(2025, 7, 1)), ("opening", D("400"), False, OPENING_DATE)]
    assert age_days(bills[1], FY_END) is None and age_days(bills[0], FY_END) == 273


def test_fifo_credit_balance_uses_credit_movements_and_ignores_opposite_side():
    moves = [mv(date(2025, 5, 1), 1000, "cr"), mv(date(2025, 6, 1), 400, "dr"), mv(date(2025, 7, 1), 300, "cr")]
    bills = fifo_open_bills(D("-800"), moves, OPENING_DATE)
    assert [(b.side, b.outstanding, b.original) for b in bills] == [("cr", D("300"), D("300")), ("cr", D("500"), D("1000"))]


def test_fifo_same_day_uses_tally_order():
    moves = [mv(date(2025, 5, 1), 100, seq=1, name="first"), mv(date(2025, 5, 1), 100, seq=2, name="second")]
    assert [b.name for b in fifo_open_bills(D("100"), moves, OPENING_DATE)] == ["second"]  # the later entry is consumed first


# ------------------------------------------------------------------ bill-wise
def L(name, typ, net, day=date(2025, 6, 1), days=None):
    return BillLine(name, typ, D(str(net)), day, days)


def test_billwise_new_against_partial_and_full_settlement():
    res = billwise_bills([], [L("INV-1", "new_ref", 1000), L("INV-1", "against_ref", -400),
                              L("INV-2", "new_ref", 500, date(2025, 7, 1)), L("INV-2", "against_ref", -500)], D("0"), OPENING_DATE)
    assert [(b.name, b.original, b.settled, b.outstanding, b.side, b.origin) for b in res.bills] == [
        ("INV-1", D("1000"), D("400"), D("600"), "dr", "new_ref")]  # INV-2 fully settled -> gone
    assert res.outstanding_net == D("600")


def test_billwise_advance_on_account_and_payable_side():
    res = billwise_bills([], [L("ADV", "advance", -500), L("OA", "on_account", -200), L("B1", "new_ref", -900), L("B1", "against_ref", 300)],
                         D("0"), OPENING_DATE)
    assert (res.advance_net, res.on_account_net) == (D("-500"), D("-200"))
    (b,) = res.bills
    assert (b.side, b.original, b.settled, b.outstanding) == ("cr", D("900"), D("300"), D("600")) and res.outstanding_net == D("-600")


def test_billwise_opening_bills_and_fallback():
    detailed = billwise_bills([OpeningBill("OLD-1", D("4000"), date(2024, 1, 15), 30)], [L("OLD-1", "against_ref", -1500)], D("4000"), OPENING_DATE)
    assert [(b.name, b.outstanding, b.origin, b.age_known) for b in detailed.bills] == [("OLD-1", D("2500"), "opening", True)]
    fallback = billwise_bills([], [], D("-700"), OPENING_DATE)
    (b,) = fallback.bills
    assert (b.name, b.side, b.outstanding, b.origin, b.age_known, b.bill_date) == ("Opening balance", "cr", D("700"), "opening", False, OPENING_DATE)
    assert billwise_bills([], [], D("0"), OPENING_DATE).bills == []


def test_against_unknown_bill_is_not_invented():
    res = billwise_bills([], [L("GHOST", "against_ref", -300)], D("0"), OPENING_DATE)
    assert res.bills == [] and res.outstanding_net == D("0")  # shows up as 'unallocated' at ledger level


def test_overpaid_bill_flips_side():
    (b,) = billwise_bills([], [L("X", "new_ref", 100), L("X", "against_ref", -130)], D("0"), OPENING_DATE).bills
    assert (b.side, b.outstanding, b.original, b.settled) == ("cr", D("30"), D("100"), D("100"))


# ------------------------------------------------------------------ ageing
@pytest.mark.parametrize("age, label", [
    (0, "0-30"), (30, "0-30"), (31, "31-60"), (60, "31-60"), (61, "61-90"), (90, "61-90"), (91, "91-180"),
    (180, "91-180"), (181, "181-365"), (365, "181-365"), (366, ">365"), (4000, ">365"), (None, UNKNOWN_BUCKET)])
def test_bucket_edges(age, label):
    assert bucket_label(age, BUCKETS) == label


def test_old_threshold_follows_the_last_bucket():
    assert old_threshold_days(BUCKETS) == 366
    assert old_threshold_days([{"label": "a", "from_days": 0, "to_days": 10}, {"label": "b", "from_days": 11, "to_days": 99999}]) == 11


def test_due_date():
    assert due_date(date(2025, 4, 10), 30, 45) == date(2025, 5, 10)  # the bill's own period wins
    assert due_date(date(2025, 4, 10), None, 45) == date(2025, 5, 25)
    assert due_date(date(2025, 4, 10), None, None) is None and due_date(None, 30, 30) is None


def test_age_at_fy_end():
    bill = OpenBill("b", date(2025, 3, 31), None, D("1"), D("0"), D("1"), "dr", "fifo")
    assert age_days(bill, FY_END) == 365 and age_days(OpenBill("b", date(2026, 3, 31), None, D("1"), D("0"), D("1"), "dr", "fifo"), FY_END) == 0


# ------------------------------------------------------------------ qty x rate tolerance
@pytest.mark.parametrize("qty, rate, amount, tol, mismatch", [
    ("10", "20.00", "200.00", "1.00", False), ("10", "20.00", "190.00", "1.00", True), ("10", "20.00", "199.50", "1.00", False),
    ("3", "33.333", "100.00", "1.00", False), ("7", "0.145", "1.00", "0.00", True), ("7", "0.145", "1.00", "0.02", False),
])
def test_quantity_times_rate_rule(qty, rate, amount, tol, mismatch):
    from app.m4.rules_tb import inventory_line_mismatch

    assert inventory_line_mismatch(D(qty), D(rate), D(amount), D(tol)) is mismatch
