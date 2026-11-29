"""Golden dataset for M5 (FY 2025-26). Ledger names follow the synthetic Tally data the product team supplied
(``Office Rent``, ``Sales - GST``, ``CGST`` ...), extended so every reserved group, the partners' capital
ledgers, a transporter, a related-party creditor and a suspense ledger occur. Opening balances are
generated so the books balance (``Partner A Capital`` is the balancing figure).

Expected drafts are asserted in ``tests/test_m5_service.py``.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from tests.factories import credit, debit, minimal_valid, synthetic_gstin, voucher

PARTNER_A_PAN = "AAAPA1111A"
PARTNER_B_PAN = "AAAPB2222B"
VERMA_PAN = "AAAPV3333C"
SHARMA_PAN = "AAAPS4444D"
SHARMA_GSTIN = synthetic_gstin(SHARMA_PAN, "03")

# name, Tally group, opening ("Dr"|"Cr", amount) or None, extra ledger fields
BALANCE_SHEET = [
    ("Partner A Capital", "Capital Account", "BALANCE", {}),
    ("Partner B Capital", "Capital Account", ("Cr", "200000.00"), {}),
    ("Proprietor Drawings", "Capital Account", ("Dr", "20000.00"), {}),
    ("General Reserve", "Reserves & Surplus", ("Cr", "10000.00"), {}),
    ("HDFC Term Loan", "Secured Loans", ("Cr", "100000.00"), {}),
    ("Loan from Mr Verma", "Unsecured Loans", ("Cr", "50000.00"), {}),
    ("ICICI OD", "Bank OD A/c", ("Cr", "20000.00"), {}),
    ("Bharat Wholesale Supplies", "Sundry Creditors", ("Cr", "30000.00"), {"INCOMETAXNUMBER": "AAAFB5555E"}),
    ("Punjab Roadways", "Sundry Creditors", ("Cr", "8000.00"), {}),
    ("Kumar Traders", "Sundry Creditors", ("Cr", "6000.00"), {"INCOMETAXNUMBER": PARTNER_A_PAN}),
    ("CGST", "Duties & Taxes", ("Cr", "1500.00"), {}),
    ("Input CGST", "Duties & Taxes", ("Dr", "900.00"), {}),
    ("Output SGST", "Duties & Taxes", ("Cr", "1200.00"), {}),
    ("TDS Payable", "Duties & Taxes", ("Cr", "700.00"), {}),
    ("Provision for Expenses", "Provisions", ("Cr", "4000.00"), {}),
    ("Office Building", "Fixed Assets", ("Dr", "250000.00"), {}),
    ("Tally Software", "Fixed Assets", ("Dr", "15000.00"), {}),
    ("Equity Shares", "Investments", ("Dr", "40000.00"), {}),
    ("Stock in Hand", "Stock-in-Hand", ("Dr", "60000.00"), {}),
    ("Sharma Electronics", "Sundry Debtors", ("Dr", "45000.00"), {"INCOMETAXNUMBER": SHARMA_PAN, "PARTYGSTIN": SHARMA_GSTIN, "LEDSTATENAME": "Punjab"}),
    ("Gupta Traders", "Sundry Debtors", ("Dr", "25000.00"), {"PARTYGSTIN": "07AABCG5678K1Z2", "LEDSTATENAME": "Delhi"}),
    ("Cash", "Cash-in-Hand", ("Dr", "5000.00"), {}),
    ("HDFC Bank A/c", "Bank Accounts", ("Dr", "150000.00"), {}),
    ("FD with HDFC", "Bank Accounts", ("Dr", "50000.00"), {}),
    ("Security Deposit", "Deposits (Asset)", ("Dr", "10000.00"), {}),
    ("Advance to Staff", "Loans & Advances (Asset)", ("Dr", "3000.00"), {}),
    ("TDS Receivable", "Current Assets", ("Dr", "2000.00"), {}),
    ("Suspense Ledger", "Suspense A/c", ("Dr", "7000.00"), {}),
    ("Delhi Branch", "Branch / Divisions", ("Cr", "1000.00"), {}),
]

# P&L ledgers (opening zero); each gets one payment / receipt voucher so it is in scope
EXPENSES = [
    ("Office Rent", "Indirect Expenses"), ("Professional Fees", "Indirect Expenses"), ("Freight Outward", "Indirect Expenses"),
    ("Commission Paid", "Indirect Expenses"), ("Salaries", "Indirect Expenses"), ("Bonus", "Indirect Expenses"),
    ("Employer PF", "Indirect Expenses"), ("Telephone & Internet", "Indirect Expenses"), ("Electricity Charges", "Indirect Expenses"),
    ("Repairs & Maintenance", "Indirect Expenses"), ("Bank Charges", "Indirect Expenses"), ("Interest on Loan", "Indirect Expenses"),
    ("Depreciation", "Indirect Expenses"), ("Donation", "Indirect Expenses"), ("Partners Remuneration", "Indirect Expenses"),
    ("Freight Inward", "Direct Expenses"),
]


def m5_cases(year: int = 2025) -> dict[str, Any]:
    """``year`` is the calendar year the financial year starts in (2025 = FY 2025-26; 2024 builds last year's books)."""
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "M5 Cases Co", "GUID": "co-m5", "STARTINGFROM": f"{year}0401", "ENDINGAT": f"{year + 1}0331"}
    ds["groups"] = []
    ds["stock_items"] = []
    ledgers: list[dict[str, Any]] = []

    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o, _x in BALANCE_SHEET if o != "BALANCE")
    for name, group, opening, extra in BALANCE_SHEET:
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")  # the books balance when this credit equals the net debit of the rest
        side, amount = opening
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m5-led-{len(ledgers) + 1}",
                        "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount, "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No", **extra})
    for name, group in EXPENSES:
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m5-led-{len(ledgers) + 1}", "OPENINGBALANCE": "0", "ISDEEMEDPOSITIVE": "Yes"})
    for name, group in (("Sales - GST", "Sales Accounts"), ("Purchase - GST", "Purchase Accounts"), ("Interest Received", "Indirect Incomes")):
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m5-led-{len(ledgers) + 1}", "OPENINGBALANCE": "0",
                        "ISDEEMEDPOSITIVE": "No" if name != "Purchase - GST" else "Yes"})
    ds["ledgers"] = ledgers

    v = []
    for i, (name, _g) in enumerate(EXPENSES, start=1):
        v.append(voucher(f"m5-p{i}", "Payment", str(i), f"2025{4 + i // 4:02d}{10 + i:02d}", party=name,
                         entries=[debit(name, f"{1000 * i}.00"), credit("HDFC Bank A/c", f"{1000 * i}.00")]))
    v.append(voucher("m5-s1", "Sales", "1", "20250820", party="Sharma Electronics",
                     entries=[debit("Sharma Electronics", "118000.00"), credit("Sales - GST", "100000.00"), credit("Output SGST", "18000.00")]))
    v.append(voucher("m5-pu1", "Purchase", "1", "20250905", party="Bharat Wholesale Supplies",
                     entries=[debit("Purchase - GST", "50000.00"), credit("Bharat Wholesale Supplies", "50000.00")]))
    v.append(voucher("m5-r1", "Receipt", "1", "20251101", entries=[debit("HDFC Bank A/c", "2500.00"), credit("Interest Received", "2500.00")]))
    shift = year - 2025
    for p in v:
        p["DATE"] = f"{int(p['DATE'][:4]) + shift}{p['DATE'][4:]}"
    ds["vouchers"] = v
    return ds
