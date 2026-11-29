"""M9 pure logic: normalisation, parsers, matching edge cases, the GSTR-3B manual fallback, clause 44 classification, the 16(4) date."""
from datetime import date
from decimal import Decimal

import pytest

from app.m9 import matching, parsers, recon
from app.m9.defaults import cutoff_date
from app.m9.matching import Doc
from app.m9.normalize import fy_months, normalise_doc_no, parse_date, parse_period, pos_code, state_code
from tests.m9_dataset import S1, S2, gstr1_xlsx, gstr2b_xlsx, gstr3b_json, tally_style_3b_skeleton, _tax

D = Decimal
Z = D("0")


# ----------------------------------------------------------------------------------- normalisation
@pytest.mark.parametrize("raw, norm", [
    ("INV/001/25-26", "INV1"), ("inv-0001", "INV1"), ("INV 1", "INV1"), ("KP-7788", "KP7788"), ("KP7788", "KP7788"), ("S1/2026/101", "S12026101"),
    ("INV/2025-26/0042", "INV42"), ("FY25/0042", "42"), ("2025-26", "202526"), ("A.B\\C/0", "ABC0"), ("  ", None), (None, None), ("000", "0"),
    ("12-34", "1234"),  # not two consecutive years: kept
])
def test_normalise_doc_no(raw, norm):
    assert normalise_doc_no(raw) == norm


def test_dates_and_periods():
    assert parse_date("05-08-2026") == date(2026, 8, 5) and parse_date("11-Sep-26") == date(2026, 9, 11) and parse_date("2026-08-05") == date(2026, 8, 5)
    assert parse_date(None) is None and parse_date(" ") is None
    with pytest.raises(ValueError):
        parse_date("31/13/2026")
    assert parse_period("082026") == "2026-08" and parse_period("August 2026 (082026)") == "2026-08" and parse_period("Aug-26") == "2026-08"
    assert parse_period("2026-08") == "2026-08" and parse_period("2026-13") is None and parse_period("garbage") is None
    assert fy_months(date(2025, 4, 1))[0] == "2025-04" and fy_months(date(2025, 4, 1))[-1] == "2026-03" and fy_months(date(2025, 4, 1), 2)[-1] == "2026-05"
    assert state_code(S1) == "27" and state_code(None) is None and pos_code("33-Tamil Nadu") == "33" and pos_code(None) is None


def test_cutoff_date_boundaries():
    assert cutoff_date(date(2026, 3, 31)) == date(2026, 11, 30) and cutoff_date(date(2026, 12, 31)) == date(2027, 11, 30) and cutoff_date(date(2026, 11, 30)) == date(2027, 11, 30)


# ----------------------------------------------------------------------------------- parsers
def test_gstr2b_parser_groups_item_rows_into_documents():
    inv = [{"gstin": S1, "name": "Sunrise", "no": "A/1", "date": date(2025, 8, 1), "taxable": "100", "igst": "0", "cgst": "9", "sgst": "9"}]
    p = parsers.parse("gstr2b", gstr2b_xlsx("27AAAAA0000A1Z5", "2025-08", inv))
    assert (p.gstin, p.period, p.format) == ("27AAAAA0000A1Z5", "2025-08", "xlsx") and len(p.documents) == 1
    d = p.documents[0]
    assert (d["doc_no_norm"], d["taxable_value"], d["cgst"], d["itc_available"], d["doc_type"]) == ("A1", D("100.00"), D("9.00"), True, "invoice")


def test_parser_refusals():
    own = "27AAAAA0000A1Z5"
    with pytest.raises(parsers.ParseFailure, match="expected GSTR-2B"):
        parsers.parse("gstr2b", gstr1_xlsx(own, "2025-08", []))
    with pytest.raises(parsers.ParseFailure, match="Excel workbook"):
        parsers.parse("gstr1", b"hello")
    with pytest.raises(parsers.ParseFailure, match="not supported yet"):
        parsers.parse("gstr1", b'{"gstin": "x"}')
    with pytest.raises(parsers.ParseFailure, match="report layout"):
        parsers.parse("gstr3b", tally_style_3b_skeleton())
    with pytest.raises(parsers.ParseFailure, match="not valid JSON"):
        parsers.parse("gstr3b", b"{broken")
    with pytest.raises(parsers.ParseFailure, match="MMYYYY"):
        parsers.parse("gstr3b", b'{"gstin": "27AAAAA0000A1Z5", "ret_period": "2026", "sup_details": {}}')
    with pytest.raises(parsers.ParseFailure, match="entered with the upload|enter it with the upload"):
        import io

        import openpyxl
        wb = openpyxl.Workbook()
        wb.active.title = "Summary"
        wb.active.append(["Return", "GSTR-2A"])
        buf = io.BytesIO()
        wb.save(buf)
        parsers.parse("gstr2a", buf.getvalue())


def test_gstr3b_json_tables_and_the_api_wrapper():
    own = "27AAAAA0000A1Z5"
    raw = gstr3b_json(own, "2025-08", outward=_tax(1000, 10, 90, 90), rcm=_tax(500, 0, 25, 25), itc_other=_tax(0, 10, 80, 80))
    p = parsers.parse("gstr3b", raw)
    by = {d["section"]: d for d in p.documents}
    assert (p.gstin, p.period) == (own, "2025-08") and by["3.1(a)"]["taxable_value"] == D("1000.00") and by["3.1(a)"]["cgst"] == D("90.00")
    assert by["3.1(d)"]["sgst"] == D("25.00") and by["4A(OTH)"]["igst"] == D("10.00") and "4A(ISRC)" in by and "4B(RUL)" in by and "4C" in by
    wrapped = b'{"data": {"status_cd": "1", "data": ' + raw + b"}}"
    assert len(parsers.parse("gstr3b", wrapped).documents) == len(p.documents)
    assert parsers.parse("gstr3b", raw.decode().encode("utf-16")).gstin == own  # UTF-16 as Tally writes it


# ----------------------------------------------------------------------------------- matching
def doc(key, gstin, no, day, igst=Z, cgst=Z, sgst=Z, doc_type="invoice"):
    return Doc(key=key, gstin=gstin, number_norm=normalise_doc_no(no), day=day, doc_type=doc_type, tax=(D(igst), D(cgst), D(sgst), Z), taxable=Z)


def run(books, portal, decisions=None, tol=D("1.00"), window=7):
    return matching.run_matching(books, portal, tolerance=tol, window_days=window, decisions=decisions)


def by_key(ms):
    return {(m.books.key if m.books else None, m.portal.key if m.portal else None): (m.tier, m.bucket) for m in ms}


def test_tiers_in_order_and_one_to_one():
    d = date(2025, 8, 1)
    ms = run([doc("b1", S1, "A/1", d, cgst="10"), doc("b2", S1, "A/2", d, cgst="10"), doc("b3", S1, "A/3", d, cgst="10")],
             [doc("p1", S1, "A-1", d, cgst="10"), doc("p2", S1, "A2", date(2025, 8, 5), cgst="10.50"), doc("p3", S1, "A3", d, cgst="99")])
    got = {m.books.key: (m.tier, m.bucket) for m in ms if m.books}
    assert got == {"b1": ("exact", "matched"), "b2": ("normalized", "matched"), "b3": ("amount_differs", "matched_with_differences")}
    assert all(m.books is None or m.portal is not None for m in ms) and len(ms) == 3  # nothing left over, nothing matched twice


def test_credit_notes_match_only_credit_notes_and_other_gstins_never():
    d = date(2025, 8, 1)
    ms = run([doc("b1", S1, "A1", d, cgst="10", doc_type="credit_note")], [doc("p1", S1, "A1", d, cgst="10", doc_type="invoice")])
    assert {m.bucket for m in ms} == {"only_in_books", "only_in_portal"}
    ms = run([doc("b1", S1, "A1", d, cgst="10")], [doc("p1", S2, "A1", d, cgst="10")])
    assert {m.bucket for m in ms} == {"only_in_books", "only_in_portal"}


def test_probable_needs_one_candidate_on_each_side_and_decisions_rule():
    d = date(2025, 9, 10)
    b, p = doc("b1", S2, "KP-7801", d, igst="5400"), doc("p1", S2, "KP-7810", date(2025, 9, 12), igst="5400")
    assert by_key(run([b], [p])) == {("b1", p.key): ("probable", "probable")}
    twin = doc("p2", S2, "KP-7811", date(2025, 9, 11), igst="5400")
    assert {m.bucket for m in run([b], [p, twin])} == {"only_in_books", "only_in_portal"}  # ambiguous: no guess
    far = doc("p3", S2, "KP-7810", date(2025, 9, 30), igst="5400")
    assert {m.bucket for m in run([b], [far])} == {"only_in_books", "only_in_portal"}  # outside the date window
    accepted = run([b], [p], {("b1", matching.portal_key(p)): "accept"})
    assert (accepted[0].tier, accepted[0].bucket, accepted[0].decision_applied) == ("probable", "matched_with_differences", "accept")
    rejected = run([b], [p], {("b1", matching.portal_key(p)): "reject"})
    assert {m.bucket for m in rejected} == {"only_in_books", "only_in_portal"}


def test_same_normalised_number_twice_is_ambiguous_for_the_amount_tier():
    d = date(2025, 8, 1)
    ms = run([doc("b1", S1, "A1", d, cgst="10"), doc("b2", S1, "A-1", d, cgst="20")], [doc("p1", S1, "A/1", d, cgst="99")])
    assert {m.tier for m in ms if m.books} == {None}  # tier 3 does not guess between two documents with one number
    ms = run([doc("b1", S1, "A1", d, cgst="10"), doc("b2", S1, "A-1", d, cgst="20")], [doc("p1", S1, "A/1", d, cgst="20")])
    assert {(m.books.key, m.tier) for m in ms if m.books and m.portal} == {("b2", "exact")}  # amounts still decide when they can


def test_tolerance_edges_and_differences():
    d = date(2025, 8, 1)
    assert run([doc("b", S1, "A1", d, cgst="10.00")], [doc("p", S1, "A1", d, cgst="11.00")])[0].tier == "exact"  # 1.00 apart: within
    m = run([doc("b", S1, "A1", d, cgst="10.00")], [doc("p", S1, "A1", d, cgst="11.01")])[0]
    assert m.tier == "amount_differs" and m.differences["cgst"] == {"books": "10.00", "portal": "11.01", "difference": "-1.01"}


# ----------------------------------------------------------------------------------- 3B and clause 44
def test_gstr3b_manual_rows_fill_only_months_without_a_file():
    rows = [{"section": "3.1(a)", "period": "2025-08", "taxable_value": D("100"), "igst": Z, "cgst": D("9"), "sgst": D("9"), "cess": Z}]
    manual = [{"gstin": None, "period": "2025-08", "table": "3.1(a)", "field": "cgst", "amount": "999"},
              {"gstin": None, "period": "2025-09", "table": "3.1(a)", "field": "taxable", "amount": "500"},
              {"gstin": None, "period": "2025-09", "table": "3.1(a)", "field": "cgst", "amount": "45"},
              {"gstin": "29OTHER", "period": "2025-10", "table": "3.1(a)", "field": "cgst", "amount": "1"}]
    tables, source = recon.gstr3b_by_period(rows, manual, "27AAAAA0000A1Z5")
    assert source == {"2025-08": "file", "2025-09": "manual"} and tables["2025-08"]["3.1(a)"]["cgst"] == D("9")  # the file wins
    assert tables["2025-09"]["3.1(a)"]["taxable"] == D("500") and tables["2025-09"]["3.1(a)"]["cgst"] == D("45") and "2025-10" not in tables


def test_clause44_classification():
    c = recon.classify_party
    assert c("regular", False) == ("registered", "other") and c("sez", True) == ("registered", "exempt_nil") and c("composition", False) == ("composition", None)
    assert c("unregistered", False) == ("unregistered", None) and c("overseas", True) == ("unregistered", None)
    assert c("unknown", False) == ("unregistered", "unknown") and c(None, False) == ("unregistered", "unknown")
    t = recon.clause44_table([
        {"party_key": "a", "party_name": "A", "registration_type": "regular", "has_gst_lines": True, "exempt": False, "amount": D("100")},
        {"party_key": "a", "party_name": "A", "registration_type": "regular", "has_gst_lines": False, "exempt": True, "amount": D("10")},
        {"party_key": "a", "party_name": "A", "registration_type": "regular", "has_gst_lines": False, "exempt": False, "amount": D("7")},
        {"party_key": "b", "party_name": "B", "registration_type": "composition", "has_gst_lines": False, "exempt": False, "amount": D("20")},
        {"party_key": "c", "party_name": "C", "registration_type": None, "has_gst_lines": False, "exempt": False, "amount": D("5")}])
    assert t["table"] == {"total": D("142"), "exempt_nil": D("10"), "composition": D("20"), "other_registered": D("107"), "total_registered": D("117"),
                          "unregistered": D("5"), "unregistered_unknown": D("5"), "registered_no_gst_unclassified": D("7")}  # the memo sits inside other_registered
    assert [p["party_key"] for p in t["parties"]] == ["a", "b", "c"] and t["parties"][0]["vouchers"] == 3 and t["parties"][0]["no_gst_unclassified"] == D("7")


def test_invoice_fy_end():
    from app.m9.rules import invoice_fy_end

    fs, fe = date(2025, 4, 1), date(2026, 3, 31)
    assert invoice_fy_end(date(2025, 2, 10), fs, fe) == date(2025, 3, 31) and invoice_fy_end(date(2025, 4, 1), fs, fe) == date(2026, 3, 31)
    assert invoice_fy_end(date(2026, 3, 31), fs, fe) == date(2026, 3, 31) and invoice_fy_end(date(2023, 12, 1), fs, fe) == date(2024, 3, 31)
