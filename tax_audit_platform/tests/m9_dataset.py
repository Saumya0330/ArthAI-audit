"""Golden dataset for M9 GST (FY 2025-26): synthetic books plus synthetic portal files, built so that every rule has a case.

All names, PANs and GSTINs are SYNTHETIC (format- and checksum-valid, no real registration; the trade names are invented in the usual
Indian style). The portal files follow the CA's sample workbooks (GSTR-2B / GSTR-1) and the portal GSTR-3B JSON keys.

Books (own state 27, Maharashtra). Inward documents:
  I1  Aug  S1  exact match with GSTR-2B           I2  Aug  S2  same number, 2-day date gap  (normalized)
  I3  Aug  S1  CGST/SGST differ from 2B           I4  Sep  S1  not in 2B at all
  I5  Sep  S2  different number, same tax/date    I6  Sep  S5  caterer: exact, catering = blocked-credit lead
  I7  Sep  S6  motor car repairs: 2B says ITC unavailable   I8  Sep  S8  GSTIN with a bad check character, CGST/SGST from state 24
  I9  1-Oct S1 unpaid bill, 181 days at year end   I10 2-Oct S1 unpaid bill, exactly 180 days (not flagged)
  I11 20-Mar S1 first appears in the December 2026 GSTR-2B (after the 30 November cut-off)   I12 Mar S2 exact in the March 2B
  I13 Aug  Maruti Roadways: reverse charge booked   I14 Nov legal fee with no GST and no reverse-charge liability
  I15 exempt registered, I16 composition, I17 unknown registration, I18 capital purchase (July), I19 salaries (out of scope)
Outward: O1 Aug exact, O2 Aug IGST exact, O3 Aug B2C (cash), O4 Sep not in GSTR-1; GSTR-1 September also carries INV/0099 not in the books.
"""
from __future__ import annotations

import io
import json
from copy import deepcopy
from datetime import date
from decimal import Decimal
from typing import Any

import openpyxl

from tests.factories import credit, debit, minimal_valid, synthetic_gstin, voucher

D = Decimal
S1_PAN, S2_PAN, S5_PAN, S6_PAN, S8_PAN, C1_PAN, C2_PAN, ZE_PAN, S4_PAN = ("AABCS4521K", "AAFCK7788M", "AAJFS5521R", "AAKCO9021B", "AAECD6612H",
                                                                         "AAGFP3040N", "AAHCC8812P", "AAMCZ1190D", "AADFG7345C")
S1 = synthetic_gstin(S1_PAN, "27")  # Sunrise Industrial Supplies, Pune
S2 = synthetic_gstin(S2_PAN, "29")  # Kaveri Packaging Pvt Ltd, Bengaluru
S4 = synthetic_gstin(S4_PAN, "27")  # Ganesh Stationers (composition dealer)
S5 = synthetic_gstin(S5_PAN, "27")  # Shree Ram Caterers
S6 = synthetic_gstin(S6_PAN, "27")  # Orbit Auto Services
S8 = synthetic_gstin(S8_PAN, "24")[:-1] + ("0" if not synthetic_gstin(S8_PAN, "24").endswith("0") else "1")  # a wrong check character
C1 = synthetic_gstin(C1_PAN, "27")  # Patel Hardware Mart, Nashik
C2 = synthetic_gstin(C2_PAN, "33")  # Chennai Build Mart
ZE = synthetic_gstin(ZE_PAN, "27")  # Zenith Electricals: in GSTR-2B only

LEDGERS = [
    ("HDFC Bank A/c", "Bank Accounts", ("Dr", "5000000.00"), {}), ("Cash", "Cash-in-Hand", ("Dr", "200000.00"), {}),
    ("Partner A Capital", "Capital Account", "BALANCE", {}), ("Partner B Capital", "Capital Account", ("Cr", "100000.00"), {}), ("Plant and Machinery", "Fixed Assets", None, {}),
    ("Input CGST", "Duties & Taxes", None, {}), ("Input SGST", "Duties & Taxes", None, {}), ("Input IGST", "Duties & Taxes", None, {}),
    ("Output CGST", "Duties & Taxes", None, {}), ("Output SGST", "Duties & Taxes", None, {}), ("Output IGST", "Duties & Taxes", None, {}),
    ("RCM Payable", "Duties & Taxes", None, {}),
    ("Purchase - GST", "Purchase Accounts", None, {}), ("Sales - GST", "Sales Accounts", None, {}),
    ("Sunrise Industrial Supplies", "Sundry Creditors", None, {"PARTYGSTIN": S1, "INCOMETAXNUMBER": S1_PAN, "ISBILLWISEON": "Yes"}),
    ("Kaveri Packaging Pvt Ltd", "Sundry Creditors", None, {"PARTYGSTIN": S2, "INCOMETAXNUMBER": S2_PAN}),
    ("Ganesh Stationers", "Sundry Creditors", None, {"PARTYGSTIN": S4, "INCOMETAXNUMBER": S4_PAN, "GSTREGISTRATIONTYPE": "Composition"}),
    ("Shree Ram Caterers", "Sundry Creditors", None, {"PARTYGSTIN": S5, "INCOMETAXNUMBER": S5_PAN}),
    ("Orbit Auto Services", "Sundry Creditors", None, {"PARTYGSTIN": S6, "INCOMETAXNUMBER": S6_PAN}),
    ("Delta Components LLP", "Sundry Creditors", None, {"PARTYGSTIN": S8, "INCOMETAXNUMBER": S8_PAN}),
    ("Maruti Roadways", "Sundry Creditors", None, {"GSTREGISTRATIONTYPE": "Unregistered/Consumer"}),
    ("Lakshmi Legal Associates", "Sundry Creditors", None, {"GSTREGISTRATIONTYPE": "Unregistered/Consumer"}),
    ("Local Tea Vendor", "Sundry Creditors", None, {}),
    ("Patel Hardware Mart", "Sundry Debtors", None, {"PARTYGSTIN": C1, "INCOMETAXNUMBER": C1_PAN}),
    ("Chennai Build Mart", "Sundry Debtors", None, {"PARTYGSTIN": C2, "INCOMETAXNUMBER": C2_PAN}),
    ("Staff Catering Expenses", "Indirect Expenses", None, {}), ("Motor Car Repairs", "Indirect Expenses", None, {}),
    ("Goods Transport Charges", "Indirect Expenses", None, {}), ("Legal Charges", "Indirect Expenses", None, {}),
    ("Books and Periodicals", "Indirect Expenses", None, {}), ("Printing & Stationery", "Indirect Expenses", None, {}),
    ("Office Expenses", "Indirect Expenses", None, {}), ("Salaries", "Indirect Expenses", None, {}), ("Bad Debts", "Indirect Expenses", None, {}),
]


def _entries(party: str | None, taxable: str, cgst: str, sgst: str, igst: str, item: str, *, inward: bool, rcm: str | None = None) -> list[dict]:
    """The usual Tally layout: taxable and tax lines against the party total (party carries the bill allocation when given)."""
    t = lambda x: D(x)  # noqa: E731
    tax = t(cgst) + t(sgst) + t(igst)
    total = t(taxable) + tax
    lines = []
    if inward:
        lines.append(debit(item, taxable))
        for name, v in (("Input CGST", cgst), ("Input SGST", sgst), ("Input IGST", igst)):
            if t(v):
                lines.append(debit(name, v))
        if rcm:
            lines.append(credit("RCM Payable", rcm))
            total = total - t(rcm)
        lines.append(credit(party, f"{total:.2f}", ISPARTYLEDGER="Yes"))
    else:
        lines.append(debit(party, f"{total:.2f}", ISPARTYLEDGER="Yes"))
        lines.append(credit(item, taxable))
        for name, v in (("Output CGST", cgst), ("Output SGST", sgst), ("Output IGST", igst)):
            if t(v):
                lines.append(credit(name, v))
    return lines


def m9_cases() -> dict[str, Any]:
    ds = deepcopy(minimal_valid())
    ds["company"] = {"NAME": "Meridian Trading Co", "GUID": "co-m9", "STARTINGFROM": "20250401", "ENDINGAT": "20260331"}
    ds["groups"], ds["stock_items"] = [], []
    fixed = sum(int(float(o[1]) * 100) * (1 if o[0] == "Dr" else -1) for _n, _g, o, _x in LEDGERS if isinstance(o, tuple))
    ledgers = []
    for i, (name, group, opening, extra) in enumerate(LEDGERS, start=1):
        if opening == "BALANCE":
            opening = ("Cr", f"{fixed / 100:.2f}")
        side, amount = opening or ("Dr", "0")
        ledgers.append({"NAME": name, "PARENT": group, "GUID": f"m9-led-{i}", "OPENINGBALANCE": f"-{amount}" if side == "Dr" else amount,
                        "ISDEEMEDPOSITIVE": "Yes" if side == "Dr" else "No", **extra})
    ds["ledgers"] = ledgers

    docs: list[tuple] = []  # (day, vtype, number, entries, party, narration, reference, reference_date)

    def add(day, vtype, entries, party=None, narration="", number=None, reference=None, ref_date=None):
        docs.append((day, vtype, number, entries, party, narration, reference, ref_date))

    def inward(day, party, ref, taxable, cgst, sgst, igst, item="Purchase - GST", ref_date=None, bill=False, narration="Purchase", rcm=None):
        e = _entries(party, taxable, cgst, sgst, igst, item, inward=True, rcm=rcm)
        if bill:
            e[-1].update({"BILLALLOCATIONS.LIST": {"NAME": ref, "BILLTYPE": "New Ref", "AMOUNT": e[-1]["AMOUNT"]}})
        add(day, "Purchase", e, party=party, narration=narration, reference=ref, ref_date=ref_date or day)

    def pay_bill(day, party, ref, amount):
        add(day, "Payment", [debit(party, amount, ISPARTYLEDGER="Yes", **{"BILLALLOCATIONS.LIST": {"NAME": ref, "BILLTYPE": "Agst Ref", "AMOUNT": f"-{amount}"}}),
                             credit("HDFC Bank A/c", amount)], party=party, narration=f"Paid against {ref}")

    def outward(day, party, number, taxable, cgst, sgst, igst):
        add(day, "Sales", _entries(party, taxable, cgst, sgst, igst, "Sales - GST", inward=False), party=party, narration="Sale of goods", number=number)

    inward(date(2025, 8, 12), "Sunrise Industrial Supplies", "SIP/2025-26/0101", "100000.00", "9000.00", "9000.00", "0")                       # I1
    inward(date(2025, 8, 22), "Kaveri Packaging Pvt Ltd", "KP-7788", "50000.00", "0", "0", "9000.00", ref_date=date(2025, 8, 20))              # I2
    inward(date(2025, 8, 25), "Sunrise Industrial Supplies", "SIP/2025-26/0107", "40000.00", "3600.00", "3600.00", "0")                     # I3
    inward(date(2025, 9, 5), "Sunrise Industrial Supplies", "SIP/2025-26/0120", "30000.00", "2700.00", "2700.00", "0")                       # I4
    inward(date(2025, 9, 10), "Kaveri Packaging Pvt Ltd", "KP-7801", "30000.00", "0", "0", "5400.00")                                          # I5
    inward(date(2025, 9, 14), "Shree Ram Caterers", "SRC/55", "20000.00", "500.00", "500.00", "0", item="Staff Catering Expenses", narration="Staff lunch")  # I6
    inward(date(2025, 9, 18), "Orbit Auto Services", "OAS/9001", "15000.00", "1350.00", "1350.00", "0", item="Motor Car Repairs", narration="Car service")  # I7
    inward(date(2025, 9, 20), "Delta Components LLP", "DC-445", "10000.00", "900.00", "900.00", "0")                                           # I8
    inward(date(2025, 10, 1), "Sunrise Industrial Supplies", "SIP/2025-26/0130", "20000.00", "1800.00", "1800.00", "0", bill=True)           # I9
    inward(date(2025, 10, 2), "Sunrise Industrial Supplies", "SIP/2025-26/0131", "10000.00", "900.00", "900.00", "0", bill=True)             # I10
    inward(date(2026, 3, 20), "Sunrise Industrial Supplies", "SIP/2025-26/0555", "60000.00", "5400.00", "5400.00", "0")                      # I11
    inward(date(2026, 3, 10), "Kaveri Packaging Pvt Ltd", "KP-8000", "10000.00", "0", "0", "1800.00")                                          # I12
    inward(date(2025, 8, 30), "Maruti Roadways", "MR/771", "30000.00", "750.00", "750.00", "0", item="Goods Transport Charges", narration="Freight inward", rcm="1500.00")  # I13
    # Rule 37 (180 days) and Sec 16(4): bill-wise invoices paid late / in time / in part, and prior-year invoices booked either side of 30 November
    inward(date(2025, 6, 10), "Sunrise Industrial Supplies", "SIP/2025-26/0050", "20000.00", "1800.00", "1800.00", "0", bill=True)                  # I22 paid after 193 days
    pay_bill(date(2025, 12, 20), "Sunrise Industrial Supplies", "SIP/2025-26/0050", "23600.00")
    inward(date(2025, 6, 12), "Sunrise Industrial Supplies", "SIP/2025-26/0052", "10000.00", "900.00", "900.00", "0", bill=True)                   # I23 paid in 50 days
    pay_bill(date(2025, 8, 1), "Sunrise Industrial Supplies", "SIP/2025-26/0052", "11800.00")
    inward(date(2025, 6, 15), "Sunrise Industrial Supplies", "SIP/2025-26/0055", "10000.00", "900.00", "900.00", "0", bill=True)                   # I24 half paid in time
    pay_bill(date(2025, 7, 15), "Sunrise Industrial Supplies", "SIP/2025-26/0055", "5900.00")
    inward(date(2025, 12, 5), "Sunrise Industrial Supplies", "SIP/2024-25/0900", "10000.00", "900.00", "900.00", "0", ref_date=date(2025, 2, 10))   # I20 prior-year invoice, booked 5 Dec
    inward(date(2025, 11, 30), "Sunrise Industrial Supplies", "SIP/2024-25/0910", "10000.00", "900.00", "900.00", "0", ref_date=date(2025, 2, 15))  # I21 booked ON 30 Nov
    add(date(2025, 11, 12), "Purchase", [debit("Legal Charges", "25000.00"), credit("Lakshmi Legal Associates", "25000.00", ISPARTYLEDGER="Yes")],
        party="Lakshmi Legal Associates", narration="Advocate fee", reference="LLA/112", ref_date=date(2025, 11, 12))  # I14
    add(date(2025, 7, 2), "Purchase", [debit("Books and Periodicals", "8000.00"), credit("Sunrise Industrial Supplies", "8000.00", ISPARTYLEDGER="Yes")],
        party="Sunrise Industrial Supplies", narration="Exempt supply of books", reference="SIP/EX/12", ref_date=date(2025, 7, 2))                  # I15
    add(date(2025, 6, 5), "Purchase", [debit("Printing & Stationery", "12000.00"), credit("Ganesh Stationers", "12000.00", ISPARTYLEDGER="Yes")],
        party="Ganesh Stationers", narration="Bill of supply", reference="GS/881", ref_date=date(2025, 6, 5))                                      # I16
    add(date(2025, 6, 20), "Payment", [debit("Office Expenses", "3000.00"), credit("Cash", "3000.00")], party="Local Tea Vendor", narration="Tea and snacks")  # I17
    inward(date(2025, 7, 15), "Kaveri Packaging Pvt Ltd", "KP-7000", "300000.00", "0", "0", "54000.00", item="Plant and Machinery", narration="Machine")      # I18
    add(date(2025, 7, 31), "Payment", [debit("Salaries", "50000.00"), credit("HDFC Bank A/c", "50000.00")], narration="July salaries")        # I19
    add(date(2025, 12, 31), "Journal", [debit("Bad Debts", "4000.00"), credit("Chennai Build Mart", "4000.00")], narration="Written off")  # not a supply

    outward(date(2025, 8, 14), "Patel Hardware Mart", "INV-2025-26/0001", "100000.00", "9000.00", "9000.00", "0")                              # O1
    outward(date(2025, 8, 28), "Chennai Build Mart", "INV-2025-26/0002", "200000.00", "0", "0", "36000.00")                                    # O2
    add(date(2025, 8, 30), "Sales", [debit("Cash", "59000.00"), credit("Sales - GST", "50000.00"), credit("Output CGST", "4500.00"), credit("Output SGST", "4500.00")],
        narration="Cash sales for the month", number="CS-0830")                                                                                 # O3
    outward(date(2025, 9, 8), "Patel Hardware Mart", "INV-2025-26/0003", "80000.00", "7200.00", "7200.00", "0")                                # O4

    out = []
    counters: dict[str, int] = {}
    for n, (day, vtype, number, entries, party, narration, reference, ref_date) in enumerate(sorted(docs, key=lambda d: d[0]), start=1):
        counters[vtype] = counters.get(vtype, 0) + 1
        p = voucher(f"m9-{n}", vtype, number or str(counters[vtype]), day.strftime("%Y%m%d"), entries, party=party, narration=narration, alter_id=n)
        if reference:
            p["REFERENCE"] = reference
            p["REFERENCEDATE"] = (ref_date or day).strftime("%Y%m%d")
        out.append(p)
    ds["vouchers"] = out
    return ds


# ----------------------------------------------------------------------------------- portal files
def _wb(rows_by_sheet: dict[str, list[list[Any]]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in rows_by_sheet.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _period_label(period: str) -> str:
    y, m = period.split("-")
    names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    return f"{names[int(m) - 1]} {y} ({m}{y})"


def _d(day: date) -> str:
    return day.strftime("%d-%m-%Y")


B2B_2B_HEAD = ["Supplier GSTIN", "Supplier trade/legal name", "Supplier's GSTR-1/5 filing date", "Supplier's GSTR-1/5 filing period", "Invoice no", "Invoice type",
               "Invoice date", "Invoice value", "Place of supply", "Reverse charge", "ITC available", "Reason ITC unavailable", "Item no", "Rate (%)", "Taxable value",
               "IGST", "CGST", "SGST", "Cess", "Invoice total: Taxable value", "Invoice total: IGST", "Invoice total: CGST", "Invoice total: SGST", "Invoice total: Cess"]
CDNR_2B_HEAD = ["Supplier GSTIN", "Supplier trade/legal name", "Supplier's GSTR-1/5 filing date", "Supplier's GSTR-1/5 filing period", "Note no", "Note type", "Note date",
                "Note value", "Place of supply", "Reverse charge", "ITC available", "Reason ITC unavailable", "Taxable value", "IGST", "CGST", "SGST", "Cess"]


def gstr2b_xlsx(own: str, period: str, invoices: list[dict[str, Any]], notes: list[dict[str, Any]] | None = None) -> bytes:
    """``invoices``: gstin, name, no, date, taxable, igst, cgst, sgst, [itc 'Y'/'N', reason]."""
    b2b = [B2B_2B_HEAD]
    for i in invoices:
        total = D(i["taxable"]) + D(i["igst"]) + D(i["cgst"]) + D(i["sgst"])
        b2b.append([i["gstin"], i["name"], _d(i["date"]), period.replace("-", "")[4:] + period[:4], i["no"], "R", _d(i["date"]), float(total), "27-Maharashtra", "N",
                    i.get("itc", "Y"), i.get("reason", ""), 1, 18, float(D(i["taxable"])), float(D(i["igst"])), float(D(i["cgst"])), float(D(i["sgst"])), 0,
                    float(D(i["taxable"])), float(D(i["igst"])), float(D(i["cgst"])), float(D(i["sgst"])), 0])
    cdnr = [CDNR_2B_HEAD]
    for n in notes or []:
        total = D(n["taxable"]) + D(n["igst"]) + D(n["cgst"]) + D(n["sgst"])
        cdnr.append([n["gstin"], n["name"], _d(n["date"]), period.replace("-", "")[4:] + period[:4], n["no"], "C", _d(n["date"]), float(total), "27-Maharashtra", "N", "Y", "",
                     float(D(n["taxable"])), float(D(n["igst"])), float(D(n["cgst"])), float(D(n["sgst"])), 0])
    summary = [["Return", "GSTR-2B"], ["GSTIN (the receiver)", own], ["Return period", _period_label(period)], ["Version", "1.0"]]
    return _wb({"Summary": summary, "B2B": b2b, "CDNR": cdnr})


B2B_1_HEAD = ["Recipient GSTIN/UIN", "Invoice no", "Invoice date", "Invoice value", "Place of supply", "Reverse charge", "Invoice type", "Item no", "Rate (%)", "Taxable value",
              "IGST", "CGST", "SGST", "Cess"]
B2CS_HEAD = ["Supply type", "Type (E/OE)", "Place of supply", "Rate (%)", "Taxable value", "IGST", "CGST", "SGST", "Cess"]


def gstr1_xlsx(own: str, period: str, b2b: list[dict[str, Any]], b2cs: list[dict[str, Any]] | None = None) -> bytes:
    rows = [B2B_1_HEAD]
    for i in b2b:
        total = D(i["taxable"]) + D(i["igst"]) + D(i["cgst"]) + D(i["sgst"])
        rows.append([i["gstin"], i["no"], _d(i["date"]), float(total), i.get("pos", "27-Maharashtra"), "N", "R", 1, 18, float(D(i["taxable"])), float(D(i["igst"])),
                     float(D(i["cgst"])), float(D(i["sgst"])), 0])
    cs = [B2CS_HEAD] + [["INTRA", "OE", "27-Maharashtra", 18, float(D(r["taxable"])), 0, float(D(r["cgst"])), float(D(r["sgst"])), 0] for r in b2cs or []]
    summary = [["Return", "GSTR-1"], ["GSTIN (the supplier filing the return)", own], ["Return period", _period_label(period)]]
    return _wb({"Summary": summary, "B2B": rows, "B2CS": cs})


def _tax(txval=0, i=0, c=0, s=0, cess=0) -> dict[str, float]:
    return {"txval": float(txval), "iamt": float(i), "camt": float(c), "samt": float(s), "csamt": float(cess)}


def gstr3b_json(own: str, period: str, *, outward=_tax(), rcm=_tax(), itc_other=_tax(), itc_rcm=_tax(), itc_rev=_tax()) -> bytes:
    """A filed-return JSON with the portal / API key structure (``sup_details``, ``itc_elg``, ``inward_sup`` ...)."""
    y, m = period.split("-")
    amt = lambda t: {k: v for k, v in t.items() if k != "txval"}  # noqa: E731
    data = {
        "gstin": own, "ret_period": f"{m}{y}",
        "sup_details": {"osup_det": outward, "osup_zero": _tax(), "osup_nil_exmp": {"txval": 0.0}, "isup_rev": rcm, "osup_nongst": {"txval": 0.0}},
        "inter_sup": {"unreg_details": [], "comp_details": [], "uin_details": []},
        "itc_elg": {"itc_avl": [{"ty": "IMPG", **amt(_tax())}, {"ty": "IMPS", **amt(_tax())}, {"ty": "ISRC", **amt(itc_rcm)}, {"ty": "ISD", **amt(_tax())},
                                {"ty": "OTH", **amt(itc_other)}],
                    "itc_rev": [{"ty": "RUL", **amt(itc_rev)}, {"ty": "OTH", **amt(_tax())}], "itc_net": amt(_tax()),
                    "itc_inelg": [{"ty": "RUL", **amt(_tax())}, {"ty": "OTH", **amt(_tax())}]},
        "inward_sup": {"isup_details": [{"ty": "GST", "inter": 0.0, "intra": 0.0}, {"ty": "NONGST", "inter": 0.0, "intra": 0.0}]},
        "intr_ltfee": {"intr_details": amt(_tax())},
    }
    return json.dumps(data, indent=2).encode("utf-8")


def tally_style_3b_skeleton() -> bytes:
    """The Tally 'return view' file the CA supplied: headings only, UTF-16 with a byte-order mark. Must be refused."""
    body = {"gstr3breturnviewdtls": {"gstr3breturnviewdtls": [{"gstrretviewparticulars": "3.1 Tax on Outward and Reverse Charge Inward Supplies"}]}}
    return json.dumps(body).encode("utf-16")
