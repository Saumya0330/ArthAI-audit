"""M8 pure engine: regrouping, maturity split, MSE split, closing stock, adjustments, statements and rounding (no database)."""
from decimal import Decimal as D

from app.m8 import engine
from app.m8.engine import Adj, HeadInfo, Led

HEADS = {h.code: h for h in [
    HeadInfo("BS.OF.CAPITAL", "Capital", "BS", "equity"), HeadInfo("BS.OF.CURRENT", "Current", "BS", "equity"), HeadInfo("EQ.DRAWINGS", "Drawings", "BS", "equity"),
    HeadInfo("BS.CL.TRADE_PAYABLES", "Trade payables", "BS", "liability"), HeadInfo("BS.CL.BORROWINGS", "ST borrowings", "BS", "liability"),
    HeadInfo("BS.NCL.BORROWINGS", "LT borrowings", "BS", "liability"), HeadInfo("BS.CL.OTHER", "Other CL", "BS", "liability"),
    HeadInfo("BS.CL.PROVISIONS", "ST provisions", "BS", "liability"), HeadInfo("BS.CA.TRADE_RECEIVABLES", "Receivables", "BS", "asset"),
    HeadInfo("BS.CA.CASH_BANK", "Cash and bank", "BS", "asset"), HeadInfo("BS.CA.INVENTORIES", "Inventories", "BS", "asset"),
    HeadInfo("BS.CA.LOANS_ADVANCES", "ST loans", "BS", "asset"), HeadInfo("BS.NCA.PPE", "PPE", "BS", "asset"),
    HeadInfo("PL.REV.OPERATIONS", "Revenue", "PL", "income"), HeadInfo("PL.EXP.PURCHASES", "Purchases", "PL", "expense"),
    HeadInfo("PL.EXP.INV_CHANGE", "Inventory change", "PL", "expense"), HeadInfo("PL.EXP.OTHER", "Other expenses", "PL", "expense"),
    HeadInfo("PL.TAX", "Tax", "PL", "expense")]}


def led(key, head, net, **kw):
    base = dict(subhead=None, tags=frozenset(), party=None, member_id=None, basis=None, portion=None)
    return Led(key=key, name=key.title(), head=head, net=D(net), **{**base, **kw})


def books():
    return [
        led("capital", "BS.OF.CAPITAL", "-100000"), led("creditor", "BS.CL.TRADE_PAYABLES", "-30000", party={"msme_status": "micro"}),
        led("creditor2", "BS.CL.TRADE_PAYABLES", "-20000", party={"msme_status": "unknown"}),
        led("debtor", "BS.CA.TRADE_RECEIVABLES", "60000"), led("bank", "BS.CA.CASH_BANK", "90000"), led("machinery", "BS.NCA.PPE", "50000"),
        led("sales", "PL.REV.OPERATIONS", "-200000"), led("purchases", "PL.EXP.PURCHASES", "120000"), led("rent", "PL.EXP.OTHER", "30000"),
    ]


def totals(leds, prev=None):
    cur = engine.present(leds)
    return cur, engine.build_statements(cur, engine.present(prev) if prev else None, HEADS, "trading")


def test_balance_sheet_balances_and_profit_carries():
    cur, st = totals(books())
    assert st.pat == D("50000")
    assert st.totals["BS.TOTAL_EL"] == st.totals["BS.TOTAL_AS"] == D("200000")
    assert st.totals["BS.OF.PROFIT"] == st.pat


def test_mse_split_unknown_goes_to_others():
    cur, _ = totals(books())
    assert cur.mse_net == D("-30000") and cur.others_net == D("-20000")
    assert [u["ledger_key"] for u in cur.mse_unknown] == ["creditor2"]


def test_contra_balances_regrouped_not_netted():
    leds = books() + [led("cust_adv", "BS.CA.TRADE_RECEIVABLES", "-5000"), led("sup_adv", "BS.CL.TRADE_PAYABLES", "4000"), led("od", "BS.CA.CASH_BANK", "-7000", tags=frozenset({"bank"}))]
    cur = engine.present(leds)
    assert cur.head_net["BS.CL.OTHER"] == D("-5000")
    assert cur.head_net["BS.CA.LOANS_ADVANCES"] == D("4000")
    assert cur.head_net["BS.CL.BORROWINGS"] == D("-7000")
    assert {e["type"] for e in cur.events} == {"debtor_credit", "creditor_debit", "bank_credit"}


def test_maturity_split_and_missing_basis():
    leds = [led("lt", "BS.NCL.BORROWINGS", "-100000", basis="split", portion=D("30000")), led("none", "BS.NCL.BORROWINGS", "-5000")]
    cur = engine.present(leds)
    assert cur.head_net["BS.CL.BORROWINGS"] == D("-30000")
    assert cur.head_net["BS.NCL.BORROWINGS"] == D("-75000")
    assert [m["ledger_key"] for m in cur.basis_missing] == ["none"]


def test_closing_stock_input_replaces_unmoved_stock_and_changes_inventories():
    leds = [led("stock", "BS.CA.INVENTORIES", "40000", opening_net=D("40000"), tags=frozenset({"stock"}))]
    new, info = engine.apply_closing_stock(leds, D("55000"))
    assert info["mode"] == "input" and sum(l.net for l in new) == D("40000")
    cur = engine.present(new)
    assert cur.head_net["BS.CA.INVENTORIES"] == D("55000") and cur.head_net["PL.EXP.INV_CHANGE"] == D("-15000")


def test_moved_stock_ledger_is_used_as_booked():
    leds = [led("stock", "BS.CA.INVENTORIES", "40000", moved=True)]
    new, info = engine.apply_closing_stock(leds, D("55000"))
    assert info["mode"] == "ledger" and new == leds


def test_adjustment_by_ledger_and_by_head_stays_balanced():
    adj = [Adj(1, "adjustment", [{"ledger_key": "rent", "debit": "0", "credit": "5000"}, {"head_code": "BS.CL.PROVISIONS", "debit": "0", "credit": "0"},
                                 {"ledger_key": "debtor", "debit": "5000", "credit": "0"}]),
           Adj(2, "reclassification", [{"head_code": "BS.CL.OTHER", "debit": "0", "credit": "300"}, {"head_code": "BS.CL.PROVISIONS", "debit": "300", "credit": "0"}])]
    new, trace = engine.apply_adjustments(books(), adj, HEADS)
    assert sum(l.net for l in new) == sum(l.net for l in books())
    cur, st = totals(new)
    assert st.pat == D("55000")
    assert st.totals["BS.TOTAL_EL"] == st.totals["BS.TOTAL_AS"]
    assert {t["adj_no"] for t in trace} == {1, 2}


def test_current_tax_added_only_when_not_booked():
    new, info = engine.apply_current_tax(books(), D("1000"))
    assert info["applied"] and engine.present(new).head_net["PL.TAX"] == D("1000")
    booked = books() + [led("tax", "PL.TAX", "500"), led("taxprov", "BS.CL.PROVISIONS", "-500")]
    assert engine.apply_current_tax(booked, D("1000"))[1]["applied"] is False


def test_previous_year_comparatives_and_zero_lines_left_out():
    cur, st = totals(books(), prev=[led("capital", "BS.OF.CAPITAL", "-80000"), led("bank", "BS.CA.CASH_BANK", "80000")])
    codes = {v.line.code: v for _s, v in st.lines}
    assert codes["BS.OF.CAPITAL"].previous == D("80000") and "BS.CL.OTHER" not in codes and "PL.TAX" not in codes


def test_rounding_is_presentation_only():
    assert engine.round_presentation(D("1234.50"), "rupees") == D("1235.00")
    assert engine.round_presentation(D("1234567.00"), "thousands") == D("1235000.00")
    assert engine.round_presentation(D("149999.00"), "lakhs") == D("100000.00")
    _cur, st = totals(books())
    _lines, diffs = engine.rounded_lines(st, "lakhs")
    assert st.totals["BS.TOTAL_EL"] == D("200000")
    assert isinstance(diffs, dict)
