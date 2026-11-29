"""Arithmetic of the computed Form 3CD clauses (no database): depreciation, employee-contribution due dates, Sec 40(b) limit, MSME payables."""
from datetime import date
from decimal import Decimal

from app.m11 import computed as c

D = Decimal
RATES = [{"block": "plant_machinery", "rate_pct": D("15")}, {"block": "computers_software", "rate_pct": D("40")}, {"block": "furniture_fittings", "rate_pct": D("10")}]
HALF = D("50")


def block(**kw):
    base = {"block": "plant_machinery", "description": "", "rate_pct": D("0"), "opening_wdv": D("0"), "additions_180_days_or_more": D("0"), "additions_under_180_days": D("0"), "deductions": D("0"), "additional_depreciation": D("0")}
    return {**base, **kw}


def test_depreciation_full_and_half_rate():
    rows, problems = c.depreciation_rows([block(opening_wdv=D("1000000"), additions_180_days_or_more=D("200000"), additions_under_180_days=D("100000"), deductions=D("50000"))], RATES, HALF)
    assert problems == []
    r = rows[0]
    # 15% of (1,000,000 - 50,000 + 200,000) = 172,500 plus half of 15% on 100,000 = 7,500
    assert (r["rate_pct"], r["depreciation"], r["total_depreciation"], r["closing_wdv"]) == ("15", "180000.00", "180000.00", "1070000.00")


def test_depreciation_additional_custom_rate_and_gaps():
    rows, problems = c.depreciation_rows([block(block="computers_software", opening_wdv=D("100000"), additional_depreciation=D("1000")),
                                          block(block="solar_pump", rate_pct=D("40"), opening_wdv=D("50000")), block(block="mystery", opening_wdv=D("10"))], RATES, HALF)
    assert [r["block"] for r in rows] == ["computers_software", "solar_pump"] and problems == ["block 'mystery' is not a common block and has no rate: enter rate_pct"]
    assert (rows[0]["depreciation"], rows[0]["total_depreciation"], rows[0]["closing_wdv"]) == ("40000.00", "41000.00", "59000.00")
    assert rows[1]["depreciation"] == "20000.00" and rows[1]["rate_pct"] == "40"


def test_deductions_above_the_block_give_no_depreciation_and_a_flag():
    (r,), _ = c.depreciation_rows([block(opening_wdv=D("10000"), deductions=D("15000"))], RATES, HALF)
    assert r["depreciation"] == "0.00" and r["closing_wdv"] == "0.00" and "short-term capital gain" in r["flags"][0]


def test_employee_contribution_due_dates():
    rows = c.deposit_rows([
        {"fund": "pf", "month": "2025-12", "amount_deducted": D("1000"), "deposited_on": "2026-01-15", "due_date": ""},      # on the due date: in time
        {"fund": "pf", "month": "2026-01", "amount_deducted": D("2000"), "deposited_on": "2026-02-16", "due_date": ""},      # one day late
        {"fund": "esi", "month": "2026-02", "amount_deducted": D("300"), "deposited_on": "", "due_date": ""},                # not deposited
        {"fund": "esi", "month": "2026-03", "amount_deducted": D("400"), "deposited_on": "2026-04-21", "due_date": "2026-04-21"},  # explicit due date
    ], 15, 15)
    assert [(r["due_date"], r["in_time"], r["delay_days"], r["inadmissible"]) for r in rows] == [
        ("2026-01-15", True, 0, "0.00"), ("2026-02-15", False, 1, "2000.00"), ("2026-03-15", False, 0, "300.00"), ("2026-04-21", True, 0, "0.00")]


def test_partner_remuneration_limit():
    f = lambda bp: c.remuneration_cap(D(bp), D("600000"), D("300000"), D("90"), D("60"))  # noqa: E731
    assert f("1000000") == D("780000.00")   # 90% of 6,00,000 + 60% of 4,00,000
    assert f("600000") == D("540000.00")
    assert f("200000") == D("300000.00")    # the floor is higher than 90% of 2,00,000
    assert f("-50000") == D("300000.00")    # a loss: the floor


def test_msme_payables_oldest_first_and_limits():
    bills = c.fifo_payables(D("10000"), [(date(2025, 6, 1), D("5000"), D("0")), (date(2025, 7, 1), D("0"), D("12000"))], date(2025, 4, 1))
    assert [(b.amount, b.paid, b.paid_on) for b in bills] == [(D("10000"), D("10000"), date(2025, 7, 1)), (D("5000"), D("2000"), None)]
    assert bills[0].day == date(2025, 3, 31)
    assert c.limit_days({"written_agreement": "yes", "agreed_days": 30}, 45, 15) == 30
    assert c.limit_days({"written_agreement": "yes", "agreed_days": 0}, 45, 15) == 45
    assert c.limit_days({"written_agreement": "yes", "agreed_days": 60}, 45, 15) == 45
    assert c.limit_days({"written_agreement": "no", "agreed_days": 45}, 45, 15) == 15


def test_bill_references_are_used_where_the_books_have_them():
    ev = [(date(2025, 6, 1), D("5000"), D("0"), (("INV-1", "new_ref", D("5000")),)),
          (date(2025, 6, 10), D("3000"), D("0"), (("INV-2", "new_ref", D("3000")),)),
          (date(2025, 7, 1), D("0"), D("3000"), (("INV-2", "against_ref", D("3000")),))]  # INV-2 is settled although INV-1 is older
    bills, basis = c.reference_payables(D("0"), ev, date(2025, 4, 1))
    assert basis == "bill_reference" and [(b.name, b.paid) for b in bills] == [("INV-1", D("0")), ("INV-2", D("3000"))]
    _, basis2 = c.reference_payables(D("0"), [(date(2025, 6, 1), D("5000"), D("0"), ())], date(2025, 4, 1))
    assert basis2 == "fifo_estimate"
    opening, _ = c.reference_payables(D("700"), [], date(2025, 4, 1))
    assert opening[0].opening is True
