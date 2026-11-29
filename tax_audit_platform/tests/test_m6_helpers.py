"""M6 helpers (pure, no database): normalisers, cash / bank / contra classification, counterparty resolution,
attribution of cash vouchers, statutory streams and the running-balance helper. M7 and M11 depend on these."""
import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.m6 import helpers as h
from app.m6.rules_int import _Fenwick

D = Decimal


def ledger(name, *, tags=(), head=None, party=None, groups=(), opening="0", attrs=None):
    return h.LedgerInfo(uuid.uuid4(), name.lower(), name, head, None, frozenset(tags), party, tuple(groups), None, D(opening), attrs or {})


def voucher(day, vtype, lines, *, party=None, number="1", seq=0, reference=None, narration=""):
    v = h.Voucher(uuid.uuid4(), f"g-{number}-{seq}", vtype, vtype, number, day, reference, narration, party.id if party else None, None, None, False, seq)
    for i, (led, dr, cr, *bills) in enumerate(lines, start=1):
        v.lines.append(h.Line(i, led, D(dr), D(cr), tuple(bills[0]) if bills else ()))
    return v


CASH = ledger("Cash", tags={"cash"})
BANK = ledger("HDFC Bank", tags={"bank"})
RENT = ledger("Office Rent", head="PL.EXP.OTHER")
SUPPLIER = ledger("Supplier", head="BS.CL.TRADE_PAYABLES", party={"party_type": "supplier"}, groups=("sundry creditors",), opening="-40000")
LEDGERS = {l.id: l for l in (CASH, BANK, RENT, SUPPLIER)}


# ------------------------------------------------------------------------------ normalisers
def test_narration_and_phrase_normalisers():
    assert h.words("Being: Amount-Paid!") == ["being", "amount", "paid"]
    assert h.narration_key("  BEING   amount paid. ") == h.narration_key("being amount paid")
    assert h.narration_key("-") == "-" and h.narration_key("  ") == ""
    assert h.has_phrase("School fee of Mr X", "school fee") and not h.has_phrase("Parent company", "rent")
    assert h.has_phrase("Purchase of Laptop", "purchase of") and not h.has_phrase("Charges bank", "bank charges")
    assert h.has_any_phrase("monthly grocery bill", ["household", "grocery"]) and not h.has_any_phrase(None, ["grocery"])


def test_invoice_reference_normaliser():
    assert h.invoice_ref_key("bill 6038") == h.invoice_ref_key("BILL-6038") == h.invoice_ref_key("Bill/6038") == "BILL6038"
    assert h.invoice_ref_key(None) == "" and h.invoice_ref_key(" - ") == ""


# ------------------------------------------------------------------------------ classification
def test_cash_bank_contra_classification():
    contra = voucher(date(2025, 4, 20), "Contra", [(BANK, "1000", "0"), (CASH, "0", "1000")])
    pay = voucher(date(2025, 4, 21), "Payment", [(RENT, "500", "0"), (CASH, "0", "500")])
    assert contra.is_contra and not pay.is_contra
    assert [l.ledger.name for l in pay.cash_lines] == ["Cash"] and contra.bank_lines[0].ledger is BANK
    assert h.cash_payment_parts(contra, LEDGERS) == [] and h.cash_receipt_parts(contra, LEDGERS) == []  # bank is the counterparty


def test_counterparty_resolution_order():
    party_v = voucher(date(2025, 4, 1), "Payment", [(RENT, "100", "0"), (CASH, "0", "100")], party=SUPPLIER)
    assert h.counterparty(party_v, LEDGERS).method == "voucher_party" and h.counterparty(party_v, LEDGERS).key == "supplier"
    single = voucher(date(2025, 4, 1), "Payment", [(SUPPLIER, "100", "0"), (CASH, "0", "100")])
    p = h.counterparty(single, LEDGERS)
    assert (p.method, p.key, p.identified) == ("single_line", "supplier", True)
    anon = voucher(date(2025, 4, 1), "Payment", [(RENT, "100", "0"), (CASH, "0", "100")])
    assert h.counterparty(anon, LEDGERS) is None  # an expense ledger has no party attributes
    parts = h.cash_payment_parts(anon, LEDGERS)
    assert parts[0].person.identified is False and parts[0].person.key == "office rent"  # aggregated by the counter ledger
    multi = voucher(date(2025, 4, 1), "Payment", [(RENT, "100", "0"), (SUPPLIER, "300", "0"), (CASH, "0", "400")])
    assert [(p.line.ledger.name, p.amount) for p in h.cash_payment_parts(multi, LEDGERS)] == [("Office Rent", D("100.00")), ("Supplier", D("300.00"))]


def test_part_cash_part_bank_payments_are_scaled_to_the_cash_actually_paid():
    mixed = voucher(date(2025, 4, 1), "Payment", [(RENT, "6000", "0"), (SUPPLIER, "4000", "0"), (CASH, "0", "5000"), (BANK, "0", "5000")])
    assert [(p.line.ledger.name, p.amount) for p in h.cash_payment_parts(mixed, LEDGERS)] == [("Office Rent", D("3000.00")), ("Supplier", D("2000.00"))]
    receipt = voucher(date(2025, 4, 1), "Receipt", [(CASH, "250", "0"), (SUPPLIER, "0", "250")])
    assert h.cash_receipt_parts(receipt, LEDGERS)[0].amount == D("250.00")


# ------------------------------------------------------------------------------ statutory streams
def books_of(vouchers, *ledgers):
    return h.Books(vouchers, {l.id: l for l in ledgers}, date(2025, 4, 1))


def test_streams_prior_year_split_and_exclusions():
    drawings = ledger("Drawings", tags={"drawings"})
    loan = ledger("Loan", tags={"loan_taken_unsecured"})
    asset = ledger("Machine", tags={"fixed_asset"})
    tax = ledger("Advance Tax", tags={"advance_tax"})
    vs = [
        voucher(date(2025, 5, 1), "Payment", [(SUPPLIER, "30000", "0"), (CASH, "0", "30000")], seq=1),   # opening is 40,000 Cr: all prior-year
        voucher(date(2025, 5, 2), "Payment", [(SUPPLIER, "20000", "0"), (CASH, "0", "20000")], seq=2),   # 10,000 prior-year + 10,000 current
        voucher(date(2025, 5, 3), "Payment", [(drawings, "50000", "0"), (CASH, "0", "50000")], seq=3),
        voucher(date(2025, 5, 4), "Payment", [(loan, "50000", "0"), (CASH, "0", "50000")], seq=4),
        voucher(date(2025, 5, 5), "Payment", [(asset, "50000", "0"), (CASH, "0", "50000")], seq=5),
        voucher(date(2025, 5, 6), "Payment", [(tax, "50000", "0"), (CASH, "0", "50000")], seq=6),
        voucher(date(2025, 5, 7), "Payment", [(RENT, "7000", "0"), (CASH, "0", "7000")], seq=7),
    ]
    b = books_of(vs, CASH, SUPPLIER, drawings, loan, asset, tax, RENT)
    got = [(sp.stream, sp.part.line.ledger.name, sp.amount) for sp in h.classify_payment_parts(b, include_govt=False)]
    assert got == [("40A3A", "Supplier", D("30000.00")), ("40A3A", "Supplier", D("10000.00")), ("40A3", "Supplier", D("10000.00")),
                   ("43_1", "Machine", D("50000.00")), ("40A3", "Office Rent", D("7000.00"))]
    with_govt = [(sp.stream, sp.part.line.ledger.name) for sp in h.classify_payment_parts(b, include_govt=True)]
    assert ("40A3", "Advance Tax") in with_govt and not any(n in ("Drawings", "Loan") for _s, n in with_govt)


def test_bill_references_drive_the_prior_year_and_capital_streams():
    vendor = ledger("Vendor", head="BS.CL.TRADE_PAYABLES", party={"party_type": "supplier"}, groups=("sundry creditors",), opening="-5000",
                    attrs={"BILLALLOCATIONS.LIST": {"NAME": "OLD-1", "OPENINGBALANCE": "-5000"}})
    machine = ledger("Machine", tags={"fixed_asset"})
    buy = voucher(date(2025, 5, 1), "Purchase", [(machine, "90000", "0"), (vendor, "0", "90000", [h.Bill("AV-1", "new_ref", D("90000"))])], seq=1)
    pay_old = voucher(date(2025, 6, 1), "Payment", [(vendor, "5000", "0", [h.Bill("OLD-1", "against_ref", D("5000"))]), (CASH, "0", "5000")], seq=2)
    pay_new = voucher(date(2025, 6, 2), "Payment", [(vendor, "20000", "0", [h.Bill("AV-1", "against_ref", D("20000"))]), (CASH, "0", "20000")], seq=3)
    b = books_of([buy, pay_old, pay_new], CASH, vendor, machine)
    assert [(sp.stream, sp.amount) for sp in h.classify_payment_parts(b, False)] == [("40A3A", D("5000.00")), ("43_1", D("20000.00"))]


# ------------------------------------------------------------------------------ balances and small pieces
def test_running_balance_before_each_voucher_in_tally_order():
    loan = ledger("Loan", tags={"loan_taken_unsecured"}, opening="-15000")
    v1 = voucher(date(2025, 5, 1), "Receipt", [(CASH, "5000", "0"), (loan, "0", "5000")], seq=1)
    v2 = voucher(date(2025, 5, 2), "Payment", [(loan, "2000", "0"), (CASH, "0", "2000")], seq=2)
    bal = h.running_balances([v1, v2], {loan.id}, {loan.id: loan.opening_net})
    assert bal[(v1.id, loan.id)] == D("-15000") and bal[(v2.id, loan.id)] == D("-20000")
    assert h.balance_before([v1, v2], loan.id, loan.opening_net, v2) == D("-20000")


def test_bank_allocation_type_detection():
    line = h.Line(1, BANK, D(0), D(100), (), {"bank_allocations": [{"TRANSACTIONTYPE": "e-Fund Transfer"}, {"TRANSACTIONTYPE": "Cash"}]})
    assert [h.is_cash_type(a) for a in h.bank_allocations(line)] == [False, True]
    assert h.bank_allocations(h.Line(1, BANK, D(0), D(1))) == [] and h.is_cash_type({"TRANSACTIONTYPE": "Bearer cheque"})


def test_fenwick_counts_items_below_a_rank():
    t = _Fenwick(5)
    for i in (3, 1, 4):
        t.add(i)
    assert [t.prefix(i) for i in range(6)] == [0, 0, 1, 1, 2, 3]


def test_money_rounds_half_up_to_paise():
    assert h.money(D("1.005")) == D("1.01") and h.money(D("2.004")) == D("2.00")
    with pytest.raises(AttributeError):
        h.money(None)  # type: ignore[arg-type]
