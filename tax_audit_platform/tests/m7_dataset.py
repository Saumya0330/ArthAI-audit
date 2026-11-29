"""Golden dataset for M7 journal entry testing (FY 2025-26), built on the M6 books helpers.

Scenarios (the plan's list): a period-end manual high-value journal that is reversed on 2-Apr (an out-of-period voucher); a
post-closing entry (created after next-year vouchers began); a journal crediting sales from partner capital; an expense capitalised by
journal; a debtor written off by journal; a seldom-used ledger with a high-value cash receipt; entries by a rare user; ending-digit
amounts; a Sunday posting; a blank narration; a related party; an edited-later voucher; and 105 ordinary journals whose amounts all
start with 9 (a Benford-violating head). Users: ``accounts`` posts almost everything, ``partner`` posts round amounts, ``intern`` two entries.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from typing import Any

from tests.factories import credit, debit, minimal_valid
from tests.m5_dataset import PARTNER_A_PAN
from tests.m6_dataset import LEDGERS, Books, workday

EXTRA_LEDGERS = [("Bad Debts", "Indirect Expenses", None), ("Other Income", "Indirect Incomes", None)]
SUNDAY = date(2025, 6, 8)
FILLERS = 105


def m7_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "M7 Cases Co", "GUID": "co-m7", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"], ds["stock_items"] = [], []
    specs = [s for s in LEDGERS] + EXTRA_LEDGERS
    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o in specs if isinstance(o, tuple))
    ledgers = []
    for i, (name, group, opening) in enumerate(specs, start=1):
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")
        side, amount = opening or ("Dr", "0")
        row = {"NAME": name, "PARENT": group, "GUID": f"m7-led-{i}", "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount,
               "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No"}
        if name == "Kumar Traders":
            row["INCOMETAXNUMBER"] = PARTNER_A_PAN  # same PAN as a partner: a related party
        ledgers.append(row)
    ds["ledgers"] = ledgers

    b = Books()
    D = lambda m, d: date(2025 if m >= 4 else 2026, m, d)  # noqa: E731
    users: dict[str, str] = {}  # voucher guid-order key -> user, applied after numbering

    def add(day, vtype, entries, *, user="accounts", **kw):
        n = len(b.items)
        b.add(day, vtype, entries, **kw)
        users[n] = user

    # ---- the period-end manual high-value journal, reversed on 2-Apr (out of the year)
    add(D(3, 30), "Journal", [debit("Office Expenses", "750000.00"), credit("Provision for Expenses", "750000.00")], narration="Year end provision", fixed_day=True)
    add(date(2026, 4, 2), "Journal", [debit("Provision for Expenses", "750000.00"), credit("Office Expenses", "750000.00")], narration="Reversal of year end provision", fixed_day=True)
    add(date(2026, 4, 10), "Payment", [debit("Telephone & Internet", "1500.25"), credit("HDFC Bank A/c", "1500.25")], narration="April bill", fixed_day=True)
    # ---- journals with unusual combinations
    add(D(9, 12), "Journal", [debit("Partner A Capital", "80000.00"), credit("Sales - GST", "80000.00")], narration="Adjustment of sales", user="partner")
    add(D(10, 14), "Journal", [debit("Plant and Machinery", "60000.00"), credit("Repairs & Maintenance", "60000.00")], narration="Capitalised repairs", user="partner")
    add(D(11, 17), "Journal", [debit("Bad Debts", "30000.00"), credit("Sharma Electronics", "30000.00")], narration="Debtor written off", user="partner")
    # ---- seldom-used ledger with a high-value cash receipt
    add(D(7, 21), "Receipt", [debit("Cash", "600000.00"), credit("Other Income", "600000.00")], narration="Other receipts")
    # ---- ending digits, a Sunday posting, a blank narration, a related party, a rare user
    add(D(8, 19), "Payment", [debit("Professional Fees", "48999.00"), credit("HDFC Bank A/c", "48999.00")], narration="Consulting fee")
    add(D(8, 26), "Payment", [debit("Professional Fees", "77777.00"), credit("HDFC Bank A/c", "77777.00")], narration="Consulting fee")
    add(SUNDAY, "Payment", [debit("Office Expenses", "2345.67"), credit("HDFC Bank A/c", "2345.67")], narration="Weekend purchase", fixed_day=True)
    add(D(9, 3), "Payment", [debit("Office Expenses", "3456.78"), credit("HDFC Bank A/c", "3456.78")], narration="")
    add(D(9, 4), "Payment", [debit("Kumar Traders", "4500.00"), credit("HDFC Bank A/c", "4500.00")], party="Kumar Traders", narration="Paid to supplier")
    add(D(12, 3), "Payment", [debit("Salaries", "5100.10"), credit("HDFC Bank A/c", "5100.10")], narration="Salary adjustment", user="intern")
    add(D(12, 4), "Payment", [debit("Salaries", "5200.20"), credit("HDFC Bank A/c", "5200.20")], narration="Salary adjustment", user="intern")
    # ---- the partner posts round amounts (an ending-digit / round cluster)
    for m in range(4, 16):
        add(D(m if m <= 12 else m - 12, 15), "Payment", [debit("Office Expenses", "60000.00"), credit("HDFC Bank A/c", "60000.00")], narration=f"Round payment {m}", user="partner")
    # ---- edited later: the very first voucher of the year, edited after everything else
    add(D(4, 7), "Payment", [debit("Telephone & Internet", "1111.11"), credit("HDFC Bank A/c", "1111.11")], narration="Early bill", alter_id=99999)
    # ---- 105 ordinary journals, all amounts starting with 9
    day = date(2025, 6, 9)
    for i in range(FILLERS):
        day = workday(day)
        amt = f"{900 + i % 90}.{10 + i % 80:02d}"
        add(day, "Journal", [debit("Telephone & Internet", amt), credit("Provision for Expenses", amt)], narration=f"Monthly telephone bill {i + 1}")
        day = date.fromordinal(day.toordinal() + 1)
    # ---- recorded after the next year's vouchers began: created last, dated inside the year
    add(D(3, 28), "Payment", [debit("Telephone & Internet", "2222.22"), credit("HDFC Bank A/c", "2222.22")], narration="Late bill", fixed_day=True, created_last=True)

    vouchers = b.build()
    # b.build() sorts by date; recover each voucher's user through its position in b.items (stable by (date, insertion))
    order = sorted((i for i in range(len(b.items)) if not b.items[i][4].get("created_last")), key=lambda i: (b.items[i][0], b.items[i][1])) \
        + [i for i in range(len(b.items)) if b.items[i][4].get("created_last")]
    for voucher_payload, original in zip(vouchers, order):
        voucher_payload["ENTEREDBY"] = users[original]
    ds["vouchers"] = vouchers
    return ds
