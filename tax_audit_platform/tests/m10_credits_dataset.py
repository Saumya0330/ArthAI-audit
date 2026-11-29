"""Deductee-side golden data for M10 (FY 2025-26): the client RECEIVES income with TDS deducted by its customers. Books plus text files that follow the synthetic sample layouts
the CA supplied (tests/golden_files/m10/*.txt; their PAN is replaced by the client's PAN in the tests).

Books vs Form 26AS / TIS:
  Alpha Industries Limited        income 10,000, TDS 1,000          26AS 10,000 / 1,000 (two transactions)          -> matched
  Epsilon Bank Limited            income 20,000, TDS 2,000          26AS 20,000 / 2,000 (includes a reversal row)   -> matched
  Delta Consulting Private Ltd    income 80,000, TDS 8,000          TIS 1,00,000 (no 26AS row)                      -> variance: income short by 20,000; TDS not in 26AS
  Omega Traders                   income 5,000, TDS 500             not in 26AS                                     -> books only
  Zeta Corporation Limited        not in the books                  26AS 50,000 / 5,000 (appended below)             -> 26AS only
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

from tests.factories import credit, debit, minimal_valid, voucher

GOLDEN = Path(__file__).resolve().parent / "golden_files" / "m10"
SAMPLE_PAN = "ABCPX1234Z"
CUSTOMERS = ["Alpha Industries Limited", "Epsilon Bank Limited", "Delta Consulting Private Limited", "Omega Traders"]

LEDGERS = [("HDFC Bank A/c", "Bank Accounts", ("Dr", "1000000.00")), ("Partner A Capital", "Capital Account", "BALANCE"), ("Partner B Capital", "Capital Account", ("Cr", "100000.00")),
           ("TDS Receivable", "Current Assets", None), ("Sales - Services", "Sales Accounts", None)] + [(n, "Sundry Debtors", None) for n in CUSTOMERS]


def m10_credits_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "Larkspur Advisory Partners", "GUID": "co-m10c", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"], ds["stock_items"] = [], []
    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o in LEDGERS if isinstance(o, tuple))
    rows = []
    for i, (name, group, opening) in enumerate(LEDGERS, start=1):
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")
        side, amount = opening or ("Dr", "0")
        rows.append({"NAME": name, "PARENT": group, "GUID": f"m10c-led-{i}", "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount, "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No"})
    ds["ledgers"] = rows
    docs = []

    def sale(day, party, income, tds):
        net = f"{float(income) - float(tds):.2f}"
        docs.append((day, [debit(party, net, ISPARTYLEDGER="Yes"), debit("TDS Receivable", tds), credit("Sales - Services", income)], party))

    sale(date(2025, 6, 10), "Alpha Industries Limited", "10000.00", "1000.00")
    sale(date(2025, 10, 1), "Epsilon Bank Limited", "20000.00", "2000.00")
    sale(date(2025, 9, 15), "Delta Consulting Private Limited", "80000.00", "8000.00")
    sale(date(2025, 11, 20), "Omega Traders", "5000.00", "500.00")
    ds["vouchers"] = [voucher(f"m10c-{n}", "Sales", str(n), d.strftime("%Y%m%d"), e, party=p, narration="Professional receipts", alter_id=n) for n, (d, e, p) in enumerate(sorted(docs, key=lambda x: x[0]), start=1)]
    return ds


def sample(name: str, pan: str) -> bytes:
    return (GOLDEN / name).read_text(encoding="utf-8").replace(SAMPLE_PAN, pan).encode("utf-8")


ZETA_BLOCK = """  Sr. No.                                    Name of Deductor                                   TAN of Deductor       Total Amount Paid/         Total Tax Deducted #            Total TDS
                                                                                                                            Credited                                             Deposited
    3                                  ZETA CORPORATION LIMITED                                  MUMZ33333Z                     50000.00                       5000.00                  5000.00
  Sr. No.    Section 1            Transaction Date   Status of Booking*      Date of Booking       Remarks**            Amount Paid /            Tax Deducted ##              TDS Deposited
                                                                                                                          Credited
    1              194J             05-Aug-2025                 F             20-Sep-2025                -                       50000.00                       5000.00                  5000.00
"""


def sample_26as_with_zeta(pan: str) -> bytes:
    text = sample("sample-26as-layout.txt", pan)
    marker = "PART-II-Details of Tax Deducted at Source for 15G / 15H"
    return text.decode("utf-8").replace(marker, ZETA_BLOCK + "\n" + marker).encode("utf-8")
