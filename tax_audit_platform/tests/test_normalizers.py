"""Unit + property tests for normalizers (no database needed)."""
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, settings as h_settings, strategies as st

from app.ingestion.normalizers import (
    as_list,
    clean_text,
    convert_tally_amount,
    is_valid_amount,
    normalize_name_key,
    parse_quantity,
    parse_tally_boolean,
    parse_tally_date,
    safe_int,
    sha256_dict,
)


# ---- §11.2: the 14 mandatory sign-conversion cases --------------------------------------------
@pytest.mark.parametrize("amount, deemed, expected_debit, expected_credit", [
    # Normal sales: party debit (amount negative, deemed=Yes → debit)
    ("-1180.00", "Yes", Decimal("1180.00"), Decimal("0")),
    # Normal sales: sales credit (amount positive, deemed=No → credit)
    ("1000.00", "No", Decimal("0"), Decimal("1000.00")),
    # Normal purchase: purchase debit
    ("-5000.00", "Yes", Decimal("5000.00"), Decimal("0")),
    # Normal purchase: party credit
    ("5000.00", "No", Decimal("0"), Decimal("5000.00")),
    # Payment: bank credit
    ("10000.00", "No", Decimal("0"), Decimal("10000.00")),
    # Payment: expense debit
    ("-10000.00", "Yes", Decimal("10000.00"), Decimal("0")),
    # Zero amount
    ("0", "Yes", Decimal("0"), Decimal("0")),
    ("0", "No", Decimal("0"), Decimal("0")),
    # None / empty
    (None, None, Decimal("0"), Decimal("0")),
    ("", "", Decimal("0"), Decimal("0")),
    # Reversal: credit entry where deemed positive
    ("500.00", "Yes", Decimal("0"), Decimal("500.00")),
    # Reversal: debit entry where not deemed positive
    ("-500.00", "No", Decimal("500.00"), Decimal("0")),
    # Whitespace
    ("  1234.56  ", "No", Decimal("0"), Decimal("1234.56")),
    # Invalid amount string
    ("abc", "Yes", Decimal("0"), Decimal("0")),
])
def test_convert_tally_amount(amount, deemed, expected_debit, expected_credit):
    debit, credit = convert_tally_amount(amount, deemed)
    assert debit == expected_debit
    assert credit == expected_credit


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1,000.00", "12abc"])
def test_convert_rejects_non_finite_or_malformed(bad):
    assert convert_tally_amount(bad, "Yes") == (Decimal("0"), Decimal("0"))
    assert not is_valid_amount(bad)


def test_is_valid_amount_accepts_blank_and_numbers():
    assert is_valid_amount(None) and is_valid_amount("") and is_valid_amount(" -12.50 ")


def test_amounts_are_decimal_never_float():
    d, c = convert_tally_amount("0.10", "No")
    assert isinstance(d, Decimal) and isinstance(c, Decimal)
    assert c == Decimal("0.10")  # float 0.1 would not survive exact comparison sums


def test_decimal_sums_are_exact():
    total = sum((convert_tally_amount("0.10", "No")[1] for _ in range(10)), Decimal("0"))
    assert total == Decimal("1.00")


@pytest.mark.parametrize("flag", [True, "TRUE", "yes", " Yes ", "1"])
def test_deemed_flag_variants(flag):
    assert convert_tally_amount("-10", flag) == (Decimal("10"), Decimal("0"))


# ---- dates ------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    ("20240401", date(2024, 4, 1)),
    (" 20250331 ", date(2025, 3, 31)),
    ("20240229", date(2024, 2, 29)),  # leap day
    ("20230229", None),  # not a leap year
    ("2024-04-01", None),
    ("2024041", None),
    ("", None),
    (None, None),
    ("abcdefgh", None),
    ("20241301", None),
])
def test_parse_tally_date(raw, expected):
    assert parse_tally_date(raw) == expected


# ---- names ------------------------------------------------------------------------------------
def test_name_key_nfc_strip_lower():
    assert normalize_name_key("  ABC Traders ") == "abc traders"
    assert normalize_name_key("Café") == normalize_name_key("Café") == "café"


def test_name_key_preserves_internal_spacing():
    assert normalize_name_key("A  B") == "a  b"


# ---- booleans / misc ----------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    ("Yes", True), ("yes", True), ("TRUE", True), ("1", True), (True, True),
    ("No", False), ("", False), (None, False), ("0", False), (False, False), ("maybe", False),
])
def test_parse_tally_boolean(raw, expected):
    assert parse_tally_boolean(raw) is expected


def test_as_list():
    assert as_list(None) == []
    assert as_list({"NAME": "X"}) == [{"NAME": "X"}]
    assert as_list([{"NAME": "X"}, {"NAME": "Y"}]) == [{"NAME": "X"}, {"NAME": "Y"}]
    assert as_list([]) == []


@pytest.mark.parametrize("raw, expected", [
    ("10 Nos", Decimal("10")), ("-5.500 Kgs", Decimal("-5.500")), ("100.00/Nos", Decimal("100.00")),
    (" 5 Nos", Decimal("5")), ("", None), (None, None), ("Nos", None),
])
def test_parse_quantity(raw, expected):
    assert parse_quantity(raw) == expected


def test_safe_int_and_clean_text():
    assert safe_int(" 42 ") == 42 and safe_int("x") is None and safe_int(None) is None
    assert clean_text("  hi ") == "hi" and clean_text("   ") is None and clean_text({"a": 1}) is None


def test_sha256_dict_is_order_independent():
    assert sha256_dict({"a": 1, "b": [1, 2]}) == sha256_dict({"b": [1, 2], "a": 1})
    assert sha256_dict({"a": 1}) != sha256_dict({"a": 2})


# ---- property: vouchers built from (amount, side) pairs always balance after conversion -------
amounts = st.decimals(min_value=Decimal("0.01"), max_value=Decimal("1000000"), places=2)


@h_settings(max_examples=200)
@given(st.lists(amounts, min_size=1, max_size=8))
def test_generated_vouchers_balance_after_normalization(debit_amounts):
    """A voucher whose debits (Tally: negative + deemed Yes) and a single balancing credit
    (positive + deemed No) are normalised must sum debit == credit."""
    total = sum(debit_amounts, Decimal("0"))
    lines = [(f"-{a}", "Yes") for a in debit_amounts] + [(f"{total}", "No")]
    sum_dr = sum_cr = Decimal("0")
    for amt, flag in lines:
        d, c = convert_tally_amount(amt, flag)
        assert (d == 0) or (c == 0)  # never both sides on one line
        sum_dr += d
        sum_cr += c
    assert sum_dr == sum_cr == total


@h_settings(max_examples=200)
@given(amounts, st.sampled_from(["Yes", "No", None, ""]))
def test_sign_decides_the_side(amount, flag):
    """Negative export amount = debit, positive = credit — for every flag value."""
    assert convert_tally_amount(str(-amount), flag) == (amount, Decimal("0"))
    assert convert_tally_amount(str(amount), flag) == (Decimal("0"), amount)
