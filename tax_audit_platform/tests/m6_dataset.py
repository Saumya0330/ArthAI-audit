"""Golden dataset for M6 (FY 2025-26). Every voucher exists to trigger - or deliberately NOT trigger - one rule; the expected
findings are asserted in ``tests/test_m6_scrutiny.py``. Boundaries covered: 40A(3) 10,000.00 / 10,000.01, transporter
35,000.00 / 35,000.01, 269ST 1,99,999.99 / 2,00,000.00, 269SS 19,999.99 alone vs 5,000 on 15,000 outstanding.

Ledger names are chosen so the M5 engine maps them (tags ``cash``, ``bank``, ``loan_taken_unsecured``, ``fixed_asset``,
``drawings``, ``advance_tax`` and the transporter flag) without manual edits.

Creation order = date order (numeric MASTERID / ALTERID), except the one deliberately back-dated voucher (created last) and the
one deliberately edited-later voucher (huge ALTERID).
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
from typing import Any

from tests.factories import credit, debit, minimal_valid, voucher

HOLIDAYS = {date(2026, 1, 26), date(2025, 8, 15), date(2025, 10, 2), date(2025, 12, 25)}
SUNDAY_DAY = date(2025, 4, 6)
HOLIDAY_DAY = date(2026, 1, 26)

# name, group, opening ("Dr"/"Cr", amount) or None for a zero-balance ledger
LEDGERS = [
    ("Cash", "Cash-in-Hand", ("Dr", "500000.00")), ("HDFC Bank A/c", "Bank Accounts", ("Dr", "1000000.00")),
    ("Partner A Capital", "Capital Account", "BALANCE"), ("Partner B Capital", "Capital Account", ("Cr", "100000.00")),
    ("Proprietor Drawings", "Capital Account", None),
    ("Loan from Mr Verma", "Unsecured Loans", ("Cr", "15000.00")), ("Loan from Partner A", "Unsecured Loans", None),
    ("Loan from Mr Rao", "Unsecured Loans", ("Cr", "50000.00")), ("Loan from Mr Sood", "Unsecured Loans", None),
    ("Plant and Machinery", "Fixed Assets", ("Dr", "200000.00")),
    ("Bharat Wholesale Supplies", "Sundry Creditors", ("Cr", "40000.00")), ("Punjab Roadways", "Sundry Creditors", None),
    ("Kumar Traders", "Sundry Creditors", None), ("Western Packaging Co", "Sundry Creditors", None), ("Asset Vendor Co", "Sundry Creditors", None),
    ("Sharma Electronics", "Sundry Debtors", ("Dr", "100000.00")), ("Gupta Traders", "Sundry Debtors", None),
    ("Singh Hardware", "Sundry Debtors", ("Dr", "50000.00")), ("Mehta & Sons", "Sundry Debtors", None), ("Reddy Distributors", "Sundry Debtors", None),
    ("Advance Tax", "Current Assets", None), ("Provision for Expenses", "Provisions", None),
    ("Sales - GST", "Sales Accounts", None), ("Purchase - GST", "Purchase Accounts", None),
    ("Office Rent", "Indirect Expenses", None), ("Repairs & Maintenance", "Indirect Expenses", None), ("Telephone & Internet", "Indirect Expenses", None),
    ("Salaries", "Indirect Expenses", None), ("Professional Fees", "Indirect Expenses", None), ("Office Expenses", "Indirect Expenses", None),
]


def bill(name: str, btype: str, amount: str) -> dict[str, Any]:
    return {"BILLALLOCATIONS.LIST": {"NAME": name, "BILLTYPE": btype, "AMOUNT": amount}}


def workday(d: date) -> date:
    """Move a date forward until it is neither a Sunday nor a national holiday (keeps ordinary vouchers out of the weekend rule)."""
    while d.weekday() == 6 or d in HOLIDAYS:
        d += timedelta(days=1)
    return d


class Books:
    def __init__(self) -> None:
        self.items: list[tuple[date, int, str, list[dict], dict]] = []

    def add(self, day: date, vtype: str, entries: list[dict], *, party: str | None = None, narration: str = "", fixed_day: bool = False, **extra: Any) -> None:
        self.items.append((day if fixed_day else workday(day), len(self.items), vtype, entries, {"party": party, "narration": narration, **extra}))

    def pay(self, day: date, target: str, amount: str, *, source: str = "Cash", party: str | None = None, narration: str = "Payment made", line: dict | None = None, **kw: Any) -> None:
        self.add(day, "Payment", [debit(target, amount, **(line or {})), credit(source, amount, **kw.pop("src_extra", {}))], party=party, narration=narration, **kw)

    def receive(self, day: date, source: str, amount: str, *, into: str = "Cash", party: str | None = None, narration: str = "Receipt", line: dict | None = None, **kw: Any) -> None:
        self.add(day, "Receipt", [debit(into, amount), credit(source, amount, **(line or {}))], party=party, narration=narration, **kw)

    def build(self) -> list[dict]:
        """Assign numbers in date order; MASTERID/ALTERID follow creation order (the 'late' voucher is created last)."""
        ordered = sorted((i for i in self.items if not i[4].get("created_last")), key=lambda i: (i[0], i[1])) + [i for i in self.items if i[4].get("created_last")]
        counters: dict[str, int] = {}
        out = []
        for n, (day, _o, vtype, entries, meta) in enumerate(ordered, start=1):
            counters[vtype] = counters.get(vtype, 0) + 1
            flags = {k: v for k, v in meta.items() if k.startswith("IS")}
            p = voucher(f"m6-{n}", vtype, str(counters[vtype]), day.strftime("%Y%m%d"), entries, party=meta["party"], narration=meta["narration"],
                        alter_id=meta.get("alter_id", n), **flags)
            if meta.get("reference"):
                p["REFERENCE"] = meta["reference"]
            out.append(p)
        return out


def m6_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "M6 Cases Co", "GUID": "co-m6", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"], ds["stock_items"] = [], []

    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o in LEDGERS if isinstance(o, tuple))
    ledgers = []
    for i, (name, group, opening) in enumerate(LEDGERS, start=1):
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")
        side, amount = opening or ("Dr", "0")
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m6-led-{i}", "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount,
                        "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No"})
    ds["ledgers"] = ledgers

    b = Books()
    D = lambda m, d: date(2025 if m >= 4 else 2026, m, d)  # noqa: E731

    # ---- 40A(3): the day limit is EXCEEDED, not reached
    b.pay(D(4, 10), "Office Rent", "10000.00", narration="Rent for April")
    b.pay(D(4, 11), "Office Rent", "10000.01", narration="Rent for April balance")
    # ---- split payments (each day within the limit)
    b.pay(D(5, 5), "Kumar Traders", "6000.00", party="Kumar Traders", narration="Part payment")
    b.pay(D(5, 6), "Kumar Traders", "6000.00", party="Kumar Traders", narration="Part payment")
    # ---- transporter limit
    b.pay(D(6, 10), "Punjab Roadways", "35000.00", party="Punjab Roadways", narration="Freight settled")
    b.pay(D(6, 20), "Punjab Roadways", "35000.01", party="Punjab Roadways", narration="Freight settled")
    # ---- payment to Government (Rule 6DD hint), excluded unless the auditor includes it
    b.pay(D(7, 15), "Advance Tax", "50000.00", narration="Advance tax instalment")
    # ---- assets: cash for an asset, and a supplier bill that was debited to an asset
    b.add(D(8, 1), "Purchase", [debit("Plant and Machinery", "120000.00"), credit("Asset Vendor Co", "120000.00", **bill("AV-1", "New Ref", "120000.00"))],
          party="Asset Vendor Co", narration="Machine bought on credit")
    b.pay(D(8, 12), "Plant and Machinery", "80000.00", party="Asset Vendor Co", narration="Cash paid for machine")
    b.pay(D(9, 5), "Asset Vendor Co", "12000.00", party="Asset Vendor Co", narration="Part settlement of AV-1", line=bill("AV-1", "Agst Ref", "-12000.00"))
    # ---- 40A(3A): settles last year's balance of the creditor
    b.pay(D(9, 15), "Bharat Wholesale Supplies", "12000.00", party="Bharat Wholesale Supplies", narration="Old balance settled")
    # ---- not expenditure: drawings
    b.pay(D(9, 20), "Proprietor Drawings", "30000.00", narration="Drawings")
    # ---- loans repaid in cash (269T): amount alone, then balance before the repayment
    b.pay(D(10, 5), "Loan from Mr Rao", "25000.00", narration="Loan repaid")
    b.pay(D(10, 20), "Loan from Mr Rao", "5000.00", narration="Loan repaid")
    # ---- salaries in cash (concentration lead); each day within the limit
    for m in (4, 5, 6, 7, 8, 9, 10):
        b.pay(D(m, 25), "Salaries", "9000.00", narration="Salary for the month")
    # ---- contra: deposit and withdrawal (never 40A(3) / 269ST)
    b.add(D(4, 20), "Contra", [debit("HDFC Bank A/c", "100000.00"), credit("Cash", "100000.00")], narration="Cash deposited")
    b.add(D(4, 21), "Contra", [debit("Cash", "50000.00"), credit("HDFC Bank A/c", "50000.00")], narration="Cash withdrawn")

    # ---- 269ST: a day's receipts, one big receipt, one bill paid in parts, and the 1,99,999.99 / 2,00,000.00 boundary
    b.receive(D(11, 3), "Sharma Electronics", "150000.00", party="Sharma Electronics", narration="Cash received")
    b.receive(D(11, 3), "Sharma Electronics", "90000.00", party="Sharma Electronics", narration="Cash received")
    b.receive(D(11, 10), "Singh Hardware", "250000.00", party="Singh Hardware", narration="Cash received")
    b.add(D(10, 1), "Sales", [debit("Gupta Traders", "210000.00", **bill("INV-9", "New Ref", "-210000.00")), credit("Sales - GST", "210000.00")],
          party="Gupta Traders", narration="Sale INV-9")
    for day in (D(10, 10), D(10, 20), D(10, 30)):
        b.receive(day, "Gupta Traders", "70000.00", party="Gupta Traders", narration="Part payment INV-9", line=bill("INV-9", "Agst Ref", "70000.00"))
    b.receive(D(12, 2), "Mehta & Sons", "199999.99", party="Mehta & Sons", narration="Cash received")
    b.receive(D(12, 3), "Reddy Distributors", "200000.00", party="Reddy Distributors", narration="Cash received")

    # ---- 269SS: cash on top of an outstanding balance; a journal; the same amount through a bank; just under the limit
    b.receive(D(5, 20), "Loan from Mr Verma", "5000.00", narration="Loan taken")
    b.add(D(6, 30), "Journal", [debit("Partner A Capital", "50000.00"), credit("Loan from Partner A", "50000.00")], narration="Loan by transfer from capital")
    b.receive(D(7, 1), "Loan from Mr Verma", "100000.00", into="HDFC Bank A/c", narration="Loan received in bank")
    b.receive(D(7, 10), "Loan from Mr Sood", "19999.99", narration="Loan taken")

    # ---- duplicates
    for _ in range(2):
        b.pay(D(7, 22), "Repairs & Maintenance", "7000.00", source="HDFC Bank A/c", narration="Repairs to shutter")
    b.pay(D(8, 5), "Kumar Traders", "4500.00", source="HDFC Bank A/c", party="Kumar Traders", narration="Paid by cheque")
    b.pay(D(8, 8), "Kumar Traders", "4500.00", source="HDFC Bank A/c", party="Kumar Traders", narration="Paid by cheque")
    b.add(D(8, 10), "Purchase", [debit("Purchase - GST", "20000.00"), credit("Western Packaging Co", "20000.00")], party="Western Packaging Co",
          narration="Packing material", reference="BILL-6038")
    b.add(D(8, 20), "Purchase", [debit("Purchase - GST", "22000.00"), credit("Western Packaging Co", "22000.00")], party="Western Packaging Co",
          narration="Packing material", reference="bill 6038")

    # ---- patterns, narrations, substance
    b.pay(D(11, 14), "Professional Fees", "100000.00", source="HDFC Bank A/c", narration="Audit and advisory fees")
    b.pay(D(11, 18), "Professional Fees", "60000.00", source="HDFC Bank A/c", narration="")  # blank narration, large
    b.pay(SUNDAY_DAY, "Telephone & Internet", "1234.56", source="HDFC Bank A/c", narration="Sunday bill", fixed_day=True, alter_id=99999)  # edited-later lead
    b.pay(HOLIDAY_DAY, "Telephone & Internet", "2345.67", source="HDFC Bank A/c", narration="Republic Day bill", fixed_day=True)
    b.add(D(12, 10), "Sales", [debit("Gupta Traders", "650000.00"), credit("Sales - GST", "650000.00")], party="Gupta Traders", narration="Large sale")
    b.add(D(12, 15), "Journal", [debit("Sales - GST", "5000.00"), credit("Gupta Traders", "5000.00")], narration="Sales adjusted")
    b.add(D(11, 20), "Debit Note", [debit("Western Packaging Co", "3000.00"), credit("Purchase - GST", "3000.00")], party="Western Packaging Co", narration="Goods returned")
    b.pay(D(12, 20), "Office Expenses", "15000.00", source="HDFC Bank A/c", narration="School fee of director's son")
    b.pay(D(12, 22), "Repairs & Maintenance", "80000.00", source="HDFC Bank A/c", narration="Purchase of laptop")
    b.pay(D(12, 24), "Telephone & Internet", "800.50", source="HDFC Bank A/c", narration="Being amount paid")
    b.receive(D(12, 26), "Sharma Electronics", "5000.33", into="HDFC Bank A/c", party="Sharma Electronics", narration="Cash")
    b.pay(D(12, 28), "Office Expenses", "15500.00", source="HDFC Bank A/c", narration="Misc expenses",
          src_extra={"BANKALLOCATIONS.LIST": {"TRANSACTIONTYPE": "Cash", "AMOUNT": "15500.00"}})
    b.pay(D(3, 10), "Telephone & Internet", "700.25", source="HDFC Bank A/c", narration="Bill paid in advance", ISPOSTDATED="Yes", fixed_day=True)
    b.pay(D(4, 15), "Telephone & Internet", "555.55", source="HDFC Bank A/c", narration="Late entered bill", created_last=True, fixed_day=True)

    # ---- 110 ordinary journals created after the early vouchers (so 'edited later' has a population to compare with)
    day = date(2025, 6, 2)
    for i in range(110):
        day = workday(day)
        b.add(day, "Journal", [debit("Telephone & Internet", f"{101 + i}.11"), credit("Provision for Expenses", f"{101 + i}.11")], narration=f"Monthly telephone bill {i + 1}")
        day += timedelta(days=1)
    ds["vouchers"] = b.build()
    return ds
