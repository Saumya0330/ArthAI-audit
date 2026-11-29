"""M5 against the synthetic TallyPrime-style export supplied by the product team
(``tests/golden_files/synthetic``: masters.xml + vouchers.xml, 300 vouchers, FY 2024-25, GST-style ledgers).

Two facts about that export, learned the hard way, are pinned here:
* its masters carry NO stock-item masters, so M1 (correctly) blocks the voucher inventory lines (DQ004) -
  the test adds the five stock items to the export, exactly as a real Tally export would contain them;
* its GSTINs are synthetic (the check character is wrong), so the party GSTIN is left empty with a note.
"""
import re
from decimal import Decimal
from pathlib import Path

import pytest

from app.mapping.edit import EntryChanges
from app.services import mapping_service as svc
from app.services import mapping_views
from tests import factories as f
from tests.test_m5_service import entries

pytestmark = pytest.mark.db
DATA = Path(__file__).parent / "golden_files" / "synthetic"
STOCK = ("LED Bulb 9W", "Copper Wire 1.5mm", "Switch Board 6M", "Ceiling Fan 1200mm", "MCB 32A")


def synthetic_export() -> bytes:
    masters = (DATA / "masters.xml").read_text(encoding="utf-8")
    vouchers = re.search(r"<DATA>(.*)</DATA>", (DATA / "vouchers.xml").read_text(encoding="utf-8"), re.S).group(1)
    items = "".join(f'<TALLYMESSAGE><STOCKITEM NAME="{n}"><NAME>{n}</NAME><BASEUNITS>Nos</BASEUNITS></STOCKITEM></TALLYMESSAGE>' for n in STOCK)
    return masters.replace("</DATA>", items + vouchers + "</DATA>").encode("utf-8")


async def test_the_synthetic_books_map_as_a_ca_would_expect(db_session, file_store):
    eng = await f.make_audit_ready(db_session, file_store, content=synthetic_export(), fy_label="2024-25", ack_warnings=True, members=False)
    v = await svc.create_draft(db_session, eng.firm_id, eng.id, "scratch")
    e = await entries(db_session, v.id)
    assert len(e) == 23 and v.stats["unmapped"] == 0

    for name in ("sharma electronics", "gupta traders", "kaur enterprises", "mehta & sons", "reddy distributors", "singh hardware"):
        x = e[name]
        assert (x.head_code, x.rule_id, x.provenance) == ("BS.CA.TRADE_RECEIVABLES", "GR.SUNDRY_DEBTORS", "group_rule")
        assert x.party["party_type"] == "customer" and x.party["msme_status"] == "unknown" and x.party["pan"] is None
        assert x.party["gstin"] is None and any("check character" in n for n in x.party["notes"])  # synthetic GSTIN
    for name in ("bharat wholesale supplies", "punjab steel works", "western packaging co", "eastern components ltd"):
        assert e[name].head_code == "BS.CL.TRADE_PAYABLES" and e[name].party["party_type"] == "supplier"
    assert (e["cash"].subhead_code, e["cash"].tags, e["cash"].confidence) == ("BS.CA.CASH_BANK.CASH", ["cash"], Decimal("0.95"))
    assert (e["hdfc bank a/c"].subhead_code, e["hdfc bank a/c"].tags) == ("BS.CA.CASH_BANK.BANK", ["bank"])
    assert (e["sales - gst"].head_code, e["purchase - gst"].head_code) == ("PL.REV.OPERATIONS", "PL.EXP.PURCHASES")
    for gst in ("cgst", "sgst", "igst"):  # plain duty ledgers say nothing about input / output: left for a person
        assert (e[gst].head_code, e[gst].tags, e[gst].rule_id, e[gst].needs_review) == ("BS.CL.OTHER", [], "GR.DUTIES_TAXES", True)

    expected = {
        "office rent": ("PL.EXP.OTHER", "PL.EXP.OTHER.RENT", {"tds:review"}), "electricity charges": ("PL.EXP.OTHER", "PL.EXP.OTHER.POWER_FUEL", set()),
        "telephone & internet": ("PL.EXP.OTHER", "PL.EXP.OTHER.COMMUNICATION", set()), "freight outward": ("PL.EXP.OTHER", "PL.EXP.OTHER.FREIGHT", {"tds:194C"}),
        "salaries": ("PL.EXP.EMPLOYEE", None, {"tds:192", "gst44:out_of_scope"}), "repairs & maintenance": ("PL.EXP.OTHER", "PL.EXP.OTHER.REPAIRS_OTHERS", set()),
    }
    for name, (head, sub, tags) in expected.items():
        assert (e[name].head_code, e[name].subhead_code) == (head, sub) and tags <= set(e[name].tags) and e[name].provenance == "name_rule", name

    # it can be reviewed and approved end to end, and the head totals tie to the trial balance
    validation = await svc.validate(db_session, eng.firm_id, v.id)
    assert validation["blockers"] == []
    totals = await mapping_views.head_totals(db_session, eng.firm_id, v.id)
    assert totals["ties_to_trial_balance"] is True and totals["unmapped"]["ledgers"] == 0
    await svc.edit_entry(db_session, eng.firm_id, e["cgst"].id, EntryChanges(add_tags=["gst_output_cgst"]))
    approved = await svc.approve(db_session, eng.firm_id, v.id, "synthetic")
    assert approved.status == "approved" and (await svc.summary(db_session, eng.firm_id, eng.id))["coverage_ok"] is True
