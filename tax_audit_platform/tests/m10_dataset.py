"""Golden dataset for M10 TDS (FY 2025-26): synthetic books for a partnership firm. All names and PANs are SYNTHETIC (format-valid, no real holder).

Cases (payee: what the books do -> what the module should say):
  Mehta Associates (firm)      professional fees 1,20,000 credited, NO tax                    -> not deducted, 40(a) lead, interest
  Rao & Co (firm)              fees 2,00,000, tax 20,000 deducted, deposited 18 days late      -> late deposit, interest on the delay
  Verma Logistics (company)    freight 80,000 (correct) and 2,50,000 with tax 3,000 (5,000 due) -> short deducted
  Singh Contractors (individual) contract 1,50,000, tax 1,500 at the 1% individual rate        -> correct
  Shah Brokers (no PAN)        commission 1,00,000, tax 2,000 (206AA rate gives 20,000)        -> short, no PAN
  Kapoor Consultants (firm)    fees 45,000                                                     -> below the 50,000 threshold, nothing
  Iyer Services (firm)         fees 1,00,000 in May, tax 10,000 booked by a journal in August  -> late deduction
  Gupta Associates (firm)      ONE voucher: professional 60,000 and freight 60,000, tax 7,200   -> allocation estimated, short and excess
  Desai Legal (firm)           fees 1,00,000 in March, tax 10,000 deducted and never deposited -> not deposited, 40(a) lead
Also: Office Expenses and Office Rent (no TDS section) with payments to parties, and purchases of 60 lakh from Bharat Steel Traders (no 194Q tag).
Tax deposited through the books is arranged to cover the deductions oldest first.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

from tests.factories import credit, debit, minimal_valid, voucher

PANS = {"Mehta Associates": "AAAFM1234C", "Rao & Co Chartered Accountants": "AABFR5678D", "Verma Logistics Pvt Ltd": "AAACV4321E", "Singh Contractors": "ABCPS5555F",
        "Kapoor Consultants": "AAAFK9876G", "Iyer Services": "AAAFI1357H", "Gupta Associates": "AAAFG2468J", "Desai Legal": "AAAFD3690K", "Rakesh Kumar": "ABCPR4455D"}
CREDITORS = list(PANS) + ["Shah Brokers", "Sundry Supplier Co", "Landlord Associates", "Bharat Steel Traders"]

LEDGERS = [
    ("HDFC Bank A/c", "Bank Accounts", ("Dr", "9000000.00"), {}), ("Cash", "Cash-in-Hand", ("Dr", "200000.00"), {}),
    ("Partner A Capital", "Capital Account", "BALANCE", {}), ("Partner B Capital", "Capital Account", ("Cr", "100000.00"), {}),
    ("TDS Payable", "Duties & Taxes", None, {}), ("Purchase - GST", "Purchase Accounts", None, {}),
    ("Professional Fees", "Indirect Expenses", None, {}), ("Technical Services Fee", "Indirect Expenses", None, {}), ("Freight Charges", "Indirect Expenses", None, {}),
    ("Contract Charges", "Indirect Expenses", None, {}), ("Commission Paid", "Indirect Expenses", None, {}), ("Office Rent", "Indirect Expenses", None, {}),
    ("Office Expenses", "Indirect Expenses", None, {}),
    ("Partner Remuneration", "Indirect Expenses", None, {}), ("Interest Paid", "Indirect Expenses", None, {}),
] + [(n, "Sundry Creditors", None, ({"INCOMETAXNUMBER": PANS[n]} if n in PANS else {})) for n in CREDITORS]

SHORT_DEDUCTION = "Verma Logistics Pvt Ltd"


def m10_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "Kestrel Trading Partners", "GUID": "co-m10", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"], ds["stock_items"] = [], []
    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o, _x in LEDGERS if isinstance(o, tuple))
    ledgers = []
    for i, (name, group, opening, extra) in enumerate(LEDGERS, start=1):
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")
        side, amount = opening or ("Dr", "0")
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m10-led-{i}", "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount,
                        "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No", **extra})
    ds["ledgers"] = ledgers

    docs: list[tuple] = []

    def add(day, vtype, entries, party=None, narration=""):
        docs.append((day, vtype, entries, party, narration))

    def purchase(day, party, expense, gross, tds="0", narration="Services"):
        """Dr expense, Cr TDS payable (when tax is deducted), Cr party with the balance."""
        net = f"{float(gross) - float(tds):.2f}"
        e = [debit(expense, gross)] + ([credit("TDS Payable", tds)] if float(tds) else []) + [credit(party, net, ISPARTYLEDGER="Yes")]
        add(day, "Purchase", e, party=party, narration=narration)

    def deposit(day, amount):
        add(day, "Payment", [debit("TDS Payable", amount), credit("HDFC Bank A/c", amount)], narration="TDS deposited by challan")

    purchase(date(2025, 7, 10), "Mehta Associates", "Professional Fees", "120000.00")                                     # nothing deducted
    purchase(date(2025, 6, 15), "Rao & Co Chartered Accountants", "Professional Fees", "200000.00", "20000.00")
    purchase(date(2025, 5, 10), "Verma Logistics Pvt Ltd", "Freight Charges", "80000.00", "1600.00")
    purchase(date(2025, 9, 12), "Verma Logistics Pvt Ltd", "Freight Charges", "250000.00", "3000.00")                      # 5,000 due
    purchase(date(2025, 8, 20), "Singh Contractors", "Contract Charges", "150000.00", "1500.00")
    purchase(date(2025, 8, 25), "Shah Brokers", "Commission Paid", "100000.00", "2000.00")                                # no PAN
    purchase(date(2025, 9, 5), "Kapoor Consultants", "Professional Fees", "45000.00")                                     # below the threshold
    purchase(date(2025, 5, 20), "Iyer Services", "Professional Fees", "100000.00")
    add(date(2025, 8, 30), "Journal", [debit("Iyer Services", "10000.00", ISPARTYLEDGER="Yes"), credit("TDS Payable", "10000.00")], party="Iyer Services", narration="TDS on fees booked late")
    add(date(2025, 9, 18), "Purchase", [debit("Professional Fees", "60000.00"), debit("Freight Charges", "60000.00"), credit("TDS Payable", "7200.00"),
                                         credit("Gupta Associates", "112800.00", ISPARTYLEDGER="Yes")], party="Gupta Associates", narration="Fees and freight")
    purchase(date(2026, 3, 10), "Desai Legal", "Professional Fees", "100000.00", "10000.00", "Legal fees")                   # tax never deposited
    # deposits through the books, oldest deduction first
    for day, amount in ((date(2025, 6, 7), "1600.00"), (date(2025, 7, 25), "20000.00"), (date(2025, 9, 5), "1500.00"), (date(2025, 9, 6), "2000.00"), (date(2025, 9, 7), "10000.00"),
                        (date(2025, 10, 7), "3000.00"), (date(2025, 10, 7), "7200.00")):
        deposit(day, amount)
    # Sec 194T: remuneration to partners (A: tax deducted and deposited; B: nothing deducted) and Sec 194A: interest to a private lender with no deduction
    add(date(2025, 12, 31), "Journal", [debit("Partner Remuneration", "60000.00"), credit("TDS Payable", "6000.00"), credit("Partner A Capital", "54000.00")], narration="Partner A remuneration")
    add(date(2025, 12, 31), "Journal", [debit("Partner Remuneration", "40000.00"), credit("Partner B Capital", "40000.00")], narration="Partner B remuneration")
    deposit(date(2026, 1, 7), "6000.00")
    purchase(date(2025, 10, 15), "Rakesh Kumar", "Interest Paid", "45000.00", narration="Interest on loan")
    # no TDS section on these ledgers
    purchase(date(2025, 11, 4), "Sundry Supplier Co", "Office Expenses", "25000.00", narration="Office supplies")
    purchase(date(2025, 11, 5), "Landlord Associates", "Office Rent", "60000.00", narration="Office rent")
    purchase(date(2025, 12, 1), "Bharat Steel Traders", "Purchase - GST", "6000000.00", narration="Steel purchase")

    out, counters = [], {}
    for n, (day, vtype, entries, party, narration) in enumerate(sorted(docs, key=lambda d: d[0]), start=1):
        counters[vtype] = counters.get(vtype, 0) + 1
        out.append(voucher(f"m10-{n}", vtype, str(counters[vtype]), day.strftime("%Y%m%d"), entries, party=party, narration=narration, alter_id=n))
    ds["vouchers"] = out
    return ds
