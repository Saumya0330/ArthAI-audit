"""Golden dataset for M4 (FY 2025-26). Every number is hand-designed; the expected values used by the
tests are written out in ``tests/test_m4_*.py`` and explained here.

Openings (Dr positive): Cash 5,000 | HDFC Bank 100,000 | ICICI OD -20,000 | Stock in Hand 30,000 |
Debtor A 4,000 | Old Debtor 2,500 | Interest Received -1,000 | Owner Capital -120,500   => sum 0.

Vouchers (audit population unless noted):
 S1  Sales 1       2025-04-10  Debtor A Dr 5,900 (bill INV-1, new ref)      / Sales Cr 5,900
 R1  Receipt 1     2025-05-05  HDFC Dr 3,000                                / Debtor A Cr 3,000 (against INV-1)
 R2  Receipt 2     2025-06-01  HDFC Dr 500                                  / Debtor A Cr 500   (advance ADV-1)
 R3  Receipt 3     2025-06-15  HDFC Dr 200                                  / Debtor A Cr 200   (on account)
 S2  Sales 2       2025-07-01  Debtor B Dr 1,000                            / Sales Cr 1,000
 R4  Receipt 4     2025-07-20  HDFC Dr 1,800                                / Debtor B Cr 1,800   -> Debtor B closes Cr 800
 P1  Purchase 1    2025-08-01  Purchases Dr 10,000                          / Creditor X Cr 10,000
 P2  Purchase 2    2025-10-01  Purchases Dr 6,000                           / Creditor X Cr 6,000
 PY1 Payment 1     2025-11-01  Creditor X Dr 5,000                          / HDFC Cr 5,000     -> X closes Cr 11,000
 PY2 Payment 2     2025-12-01  Creditor Y Dr 3,000                          / HDFC Cr 3,000     -> Y closes Dr 3,000
 PY3 Payment 3     2025-04-05  Rent Dr 2,000                                / Cash Cr 2,000
 PY4 Payment 4     2025-09-01  Rent Dr 4,000                                / Cash Cr 4,000     -> Cash -1,000 that day
 R5  Receipt 5     2025-09-10  Cash Dr 6,000                                / Sales Cr 6,000
 J1  Journal 1     2025-10-15  Suspense Ledger Dr 7,000                     / Owner Capital Cr 7,000
 J2  Journal 2     2025-11-15  OPTIONAL: Rent Dr 900                        / HDFC Cr 900
 S3  Sales 3       2025-12-20  CANCELLED: Debtor B Dr 100                   / Sales Cr 100
 P3  Purchase 3    2026-01-10  stock: Item A in 5 @100 = 500 (Purchases)    / HDFC Cr 500
 S4  Sales 4       2026-02-10  stock: Item A out 20 @150 = 3,000 (Sales)    / HDFC Dr 3,000
 P4  Purchase 4    2026-02-20  stock: Item C in 3 @50 = 150 (Purchases)     / HDFC Cr 150
 P5  Purchase 5    2026-03-01  stock: Item B in 10 @20 stated 190 (!=200)    / HDFC Cr 190
 S5  Sales 5       2026-03-05  Debtor A Dr 1,000 (bill INV-5 stated 900)    / Sales Cr 1,000
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from tests.factories import credit, debit, minimal_valid, voucher

ITEM_A, ITEM_B, ITEM_C, ITEM_D = "Item A", "Item B", "Item C", "Item D"


def bill(name: str, btype: str, amount: str) -> dict[str, Any]:
    return {"BILLALLOCATIONS.LIST": {"NAME": name, "BILLTYPE": btype, "AMOUNT": amount}}


def inventory(item: str, qty: str, rate: str, amount: str, *, out: bool, ledger: str, unit: str = "Nos") -> dict[str, Any]:
    """An inventory entry carrying its own ledger posting (how Tally books sales/purchases of stock)."""
    posting = credit(ledger, amount) if out else debit(ledger, amount)
    return {
        "STOCKITEMNAME": item, "ACTUALQTY": f" {qty} {unit}", "RATE": f"{rate}/{unit}",
        "AMOUNT": amount if out else f"-{amount}", "ISDEEMEDPOSITIVE": "No" if out else "Yes",
        "ACCOUNTINGALLOCATIONS.LIST": posting,
    }


def m4_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "M4 Cases Co", "GUID": "co-m4", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"] = [{"NAME": "Retail Debtors", "PARENT": "Sundry Debtors", "GUID": "grp-1"}]

    def led(name, parent, opening="0", deemed="Yes", **extra):
        n = len(ds.get("ledgers_built", [])) + 1
        ds.setdefault("ledgers_built", []).append({
            "NAME": name, "PARENT": parent, "GUID": f"led-{n}", "OPENINGBALANCE": opening, "ISDEEMEDPOSITIVE": deemed, **extra})

    led("Cash", "Cash-in-Hand", "-5000.00")
    led("HDFC Bank", "Bank Accounts", "-100000.00")
    led("ICICI OD", "Bank Accounts", "20000.00", "No")
    led("Stock in Hand", "Stock-in-Hand", "-30000.00")
    led("Debtor A", "Sundry Debtors", "-4000.00", ISBILLWISEON="Yes", CREDITPERIOD="30",
        **{"BILLALLOCATIONS.LIST": {"NAME": "OLD-1", "BILLDATE": "20240115", "OPENINGBALANCE": "-4000.00"}})
    led("Old Debtor", "Sundry Debtors", "-2500.00")
    led("Debtor B", "Retail Debtors")
    led("Creditor X", "Sundry Creditors", deemed="No")
    led("Creditor Y", "Sundry Creditors", deemed="No")
    led("Interest Received", "Indirect Incomes", "1000.00", "No")
    led("Owner Capital", "Capital Account", "120500.00", "No")
    led("Suspense Ledger", "Suspense A/c", deemed="No")
    led("Sales", "Sales Accounts", deemed="No")
    led("Purchases", "Purchase Accounts")
    led("Rent", "Indirect Expenses")
    ds["ledgers"] = ds.pop("ledgers_built")

    ds["stock_items"] = [
        {"NAME": ITEM_A, "BASEUNITS": "Nos", "OPENINGBALANCE": "10 Nos", "OPENINGVALUE": "-1000.00", "GUID": "stk-a",
         "CLOSINGBALANCE": "-4 Nos", "CLOSINGVALUE": "0.00"},
        {"NAME": ITEM_B, "BASEUNITS": "Nos", "OPENINGBALANCE": "5 Nos", "OPENINGVALUE": "-500.00", "GUID": "stk-b",
         "CLOSINGBALANCE": "15 Nos", "CLOSINGVALUE": "500.00"},
        {"NAME": ITEM_C, "BASEUNITS": "Nos", "OPENINGBALANCE": "0 Nos", "OPENINGVALUE": "0.00", "GUID": "stk-c",
         "CLOSINGBALANCE": "3 Nos", "CLOSINGVALUE": "150.00"},
        {"NAME": ITEM_D, "BASEUNITS": "Nos", "OPENINGBALANCE": "4 Nos", "OPENINGVALUE": "-40.00", "GUID": "stk-d"},
    ]

    v = []
    v.append(voucher("m4-s1", "Sales", "1", "20250410", party="Debtor A", entries=[
        debit("Debtor A", "5900.00", ISPARTYLEDGER="Yes", **bill("INV-1", "New Ref", "-5900.00")), credit("Sales", "5900.00")]))
    v.append(voucher("m4-r1", "Receipt", "1", "20250505", party="Debtor A", entries=[
        debit("HDFC Bank", "3000.00"), credit("Debtor A", "3000.00", ISPARTYLEDGER="Yes", **bill("INV-1", "Agst Ref", "3000.00"))]))
    v.append(voucher("m4-r2", "Receipt", "2", "20250601", party="Debtor A", entries=[
        debit("HDFC Bank", "500.00"), credit("Debtor A", "500.00", ISPARTYLEDGER="Yes", **bill("ADV-1", "Advance", "500.00"))]))
    v.append(voucher("m4-r3", "Receipt", "3", "20250615", party="Debtor A", entries=[
        debit("HDFC Bank", "200.00"), credit("Debtor A", "200.00", ISPARTYLEDGER="Yes", **bill("ON-ACC", "On Account", "200.00"))]))
    v.append(voucher("m4-s2", "Sales", "2", "20250701", party="Debtor B", entries=[debit("Debtor B", "1000.00"), credit("Sales", "1000.00")]))
    v.append(voucher("m4-r4", "Receipt", "4", "20250720", party="Debtor B", entries=[debit("HDFC Bank", "1800.00"), credit("Debtor B", "1800.00")]))
    v.append(voucher("m4-p1", "Purchase", "1", "20250801", party="Creditor X", entries=[debit("Purchases", "10000.00"), credit("Creditor X", "10000.00")]))
    v.append(voucher("m4-p2", "Purchase", "2", "20251001", party="Creditor X", entries=[debit("Purchases", "6000.00"), credit("Creditor X", "6000.00")]))
    v.append(voucher("m4-py1", "Payment", "1", "20251101", party="Creditor X", entries=[debit("Creditor X", "5000.00"), credit("HDFC Bank", "5000.00")]))
    v.append(voucher("m4-py2", "Payment", "2", "20251201", party="Creditor Y", entries=[debit("Creditor Y", "3000.00"), credit("HDFC Bank", "3000.00")]))
    v.append(voucher("m4-py3", "Payment", "3", "20250405", entries=[debit("Rent", "2000.00"), credit("Cash", "2000.00")]))
    v.append(voucher("m4-py4", "Payment", "4", "20250901", entries=[debit("Rent", "4000.00"), credit("Cash", "4000.00")]))
    v.append(voucher("m4-r5", "Receipt", "5", "20250910", entries=[debit("Cash", "6000.00"), credit("Sales", "6000.00")]))
    v.append(voucher("m4-j1", "Journal", "1", "20251015", entries=[debit("Suspense Ledger", "7000.00"), credit("Owner Capital", "7000.00")]))
    v.append(voucher("m4-j2", "Journal", "2", "20251115", ISOPTIONAL="Yes", entries=[debit("Rent", "900.00"), credit("HDFC Bank", "900.00")]))
    v.append(voucher("m4-s3", "Sales", "3", "20251220", party="Debtor B", ISCANCELLED="Yes", entries=[debit("Debtor B", "100.00"), credit("Sales", "100.00")]))

    def stock_voucher(guid, vtype, number, day, inv, other):
        p = voucher(guid, vtype, number, day, entries=[other])
        p["ALLINVENTORYENTRIES.LIST"] = inv
        return p

    v.append(stock_voucher("m4-p3", "Purchase", "3", "20260110", inventory(ITEM_A, "5", "100.00", "500.00", out=False, ledger="Purchases"), credit("HDFC Bank", "500.00")))
    v.append(stock_voucher("m4-s4", "Sales", "4", "20260210", inventory(ITEM_A, "20", "150.00", "3000.00", out=True, ledger="Sales"), debit("HDFC Bank", "3000.00")))
    v.append(stock_voucher("m4-p4", "Purchase", "4", "20260220", inventory(ITEM_C, "3", "50.00", "150.00", out=False, ledger="Purchases"), credit("HDFC Bank", "150.00")))
    v.append(stock_voucher("m4-p5", "Purchase", "5", "20260301", inventory(ITEM_B, "10", "20.00", "190.00", out=False, ledger="Purchases"), credit("HDFC Bank", "190.00")))
    v.append(voucher("m4-s5", "Sales", "5", "20260305", party="Debtor A", entries=[
        debit("Debtor A", "1000.00", ISPARTYLEDGER="Yes", **bill("INV-5", "New Ref", "-900.00")), credit("Sales", "1000.00")]))
    ds["vouchers"] = v
    return ds


# Expected closing nets (Dr positive), audit population, derived by hand from the docstring above:
EXPECTED_CLOSING_NET = {
    "Cash": 5000 - 2000 - 4000 + 6000,                       # 5,000
    "HDFC Bank": 100000 + 3000 + 500 + 200 + 1800 - 5000 - 3000 + 3000 - 500 - 150 - 190,   # 99,660 (optional J2 excluded)
    "ICICI OD": -20000,
    "Stock in Hand": 30000,
    "Debtor A": 4000 + 5900 - 3000 - 500 - 200 + 1000,       # 7,200
    "Old Debtor": 2500,
    "Debtor B": 1000 - 1800,                                 # -800 (cancelled S3 excluded)
    "Creditor X": -10000 - 6000 + 5000,                      # -11,000
    "Creditor Y": 3000,
    "Interest Received": -1000,
    "Owner Capital": -120500 - 7000,                         # -127,500
    "Suspense Ledger": 7000,
    "Sales": -(5900 + 1000 + 6000 + 3000 + 1000),            # -16,900 (cancelled S3 excluded)
    "Purchases": 10000 + 6000 + 500 + 150 + 190,             # 16,840
    "Rent": 2000 + 4000,                                     # 6,000 (optional J2 excluded)
}


def m4_prior_year() -> dict[str, Any]:
    """FY 2024-25 books of the same client: openings only (closing = opening), designed against m4_cases.

    PY closing (Dr positive): Cash 5,000 | HDFC Bank 99,000 | Stock in Hand 30,000 | Debtor A 4,000 |
    'Old Debtor A/c' 2,500 | 'Proprietor Capital' -136,500 | Interest Received -1,000 | Retired Loan -3,000  => 0.
    Against m4_cases openings: Cash, Stock, Debtor A exact; 'Old Debtor A/c' normalised -> Old Debtor;
    HDFC differs by +1,000; Proprietor Capital manual-linked to Owner Capital differs by +16,000;
    ICICI OD has no PY (cy_only); Retired Loan has no CY (py_only); Interest Received is a P&L ledger with opening.
    """
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "M4 Cases Co", "GUID": "co-m4py", "STARTINGFROM": "20240401", "ENDINGAT": "20250331"}
    ds["groups"] = []
    rows = [
        ("Cash", "Cash-in-Hand", "-5000.00", "Yes"), ("HDFC Bank", "Bank Accounts", "-99000.00", "Yes"),
        ("Stock in Hand", "Stock-in-Hand", "-30000.00", "Yes"), ("Debtor A", "Sundry Debtors", "-4000.00", "Yes"),
        ("Old Debtor A/c", "Sundry Debtors", "-2500.00", "Yes"), ("Proprietor Capital", "Capital Account", "136500.00", "No"),
        ("Interest Received", "Indirect Incomes", "1000.00", "No"), ("Retired Loan", "Loans (Liability)", "3000.00", "No"),
    ]
    ds["ledgers"] = [{"NAME": n, "PARENT": g, "GUID": f"pled-{i}", "OPENINGBALANCE": o, "ISDEEMEDPOSITIVE": d}
                     for i, (n, g, o, d) in enumerate(rows, 1)]
    ds["vouchers"] = []
    return ds
