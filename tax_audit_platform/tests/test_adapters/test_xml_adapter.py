"""XML adapter tests against golden files (no database)."""
import io
import json
from collections import Counter
from pathlib import Path

import pytest

from app.ingestion.adapters import TallyXmlAdapter, UnsupportedFormatError, detect_adapter
from app.ingestion.adapters.base import RecordType
from app.ingestion.adapters.xml_adapter import CountingStream
from app.ingestion.normalizers import as_list
from tests import factories

GOLDEN = Path(__file__).resolve().parents[1] / "golden_files"


def parse(path_or_bytes):
    data = path_or_bytes.read_bytes() if isinstance(path_or_bytes, Path) else path_or_bytes
    return list(TallyXmlAdapter().iter_records(io.BytesIO(data)))


def test_golden_counts_match_expected():
    records = parse(GOLDEN / "minimal_valid.xml")
    expected = json.loads((GOLDEN / "expected" / "minimal_valid_counts.json").read_text())
    assert dict(Counter(r.record_type.value for r in records)) == expected


def test_record_fields_and_keys():
    records = parse(GOLDEN / "minimal_valid.xml")
    ledger = next(r for r in records if r.record_type is RecordType.LEDGER)
    assert ledger.payload["NAME"] == "ABC Traders"  # from the NAME attribute
    assert ledger.source_key == "led-1"  # GUID wins
    assert ledger.payload["OPENINGBALANCE"] == "-10000.00"
    assert [r.source_seq for r in records] == list(range(len(records)))

    v1 = next(r for r in records if r.record_type is RecordType.VOUCHER)
    entries = as_list(v1.payload["ALLLEDGERENTRIES.LIST"])
    assert [e["LEDGERNAME"] for e in entries] == ["ABC Traders", "Sales"]
    assert entries[0]["AMOUNT"] == "-1180.00"
    assert as_list(entries[0]["BILLALLOCATIONS.LIST"])[0]["NAME"] == "INV-1"


def test_single_element_list_stays_bare_dict_but_as_list_fixes_it():
    records = parse(GOLDEN / "single_element_lists.xml")
    v = next(r for r in records if r.record_type is RecordType.VOUCHER)
    raw = v.payload["ALLLEDGERENTRIES.LIST"]
    assert isinstance(raw, dict)  # the quirk
    assert len(as_list(raw)) == 1
    inv = as_list(v.payload["ALLINVENTORYENTRIES.LIST"])
    assert len(inv) == 1
    assert len(as_list(inv[0]["ACCOUNTINGALLOCATIONS.LIST"])) == 1


def test_repeated_plain_tag_becomes_list_suffix():
    xml = b"""<ENVELOPE><BODY><DATA><TALLYMESSAGE>
      <LEDGER NAME="X"><ADDRESS>a</ADDRESS><ADDRESS>b</ADDRESS><GUID>g</GUID></LEDGER>
    </TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    (rec,) = parse(xml)
    assert rec.payload["ADDRESS.LIST"] == ["a", "b"]


def test_nested_entities_are_not_mistaken_for_top_level():
    # A <GROUP> or <LEDGER> *inside* a voucher must not be emitted as its own record.
    xml = b"""<ENVELOPE><BODY><DATA><TALLYMESSAGE>
      <VOUCHER><GUID>v</GUID><DATE>20240401</DATE><LEDGER>inner</LEDGER><GROUP>g</GROUP></VOUCHER>
    </TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    records = parse(xml)
    assert [r.record_type for r in records] == [RecordType.VOUCHER]


def test_source_key_fallbacks():
    xml = b"""<ENVELOPE><BODY><DATA><TALLYMESSAGE>
      <LEDGER NAME="OnlyName"></LEDGER>
      <VOUCHER><VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><VOUCHERNUMBER>7</VOUCHERNUMBER><DATE>20240401</DATE></VOUCHER>
      <VOUCHER><NARRATION>x</NARRATION></VOUCHER>
    </TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    keys = [r.source_key for r in parse(xml)]
    assert keys[0] == "OnlyName"
    assert keys[1] == "Sales|7|20240401"
    assert keys[2] == "voucher:seq:2"


def test_xxe_is_not_expanded(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOPSECRET")
    xml = f"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY xxe SYSTEM "file://{secret.as_posix()}">]>
      <ENVELOPE><BODY><DATA><TALLYMESSAGE><LEDGER NAME="X"><NARRATION>&xxe;</NARRATION></LEDGER>
      </TALLYMESSAGE></DATA></BODY></ENVELOPE>""".encode()
    records = parse(xml)
    assert all("TOPSECRET" not in json.dumps(r.payload) for r in records)


def test_utf16_with_bom():
    data = factories.render_xml(factories.minimal_valid(), encoding="utf-16")
    data = b"\xff\xfe" + data.decode("utf-16").encode("utf-16-le") if not data.startswith(b"\xff\xfe") else data
    assert TallyXmlAdapter().sniff(data[:8192])
    records = parse(data)
    assert len(records) == 17


def test_recovers_from_illegal_control_char_reference():
    xml = b"""<ENVELOPE><BODY><DATA><TALLYMESSAGE>
      <LEDGER NAME="A"><GUID>g1</GUID><NARRATION>bad &#4; char</NARRATION></LEDGER>
      <LEDGER NAME="B"><GUID>g2</GUID></LEDGER>
    </TALLYMESSAGE></DATA></BODY></ENVELOPE>"""
    assert [r.payload["NAME"] for r in parse(xml)] == ["A", "B"]


def test_streaming_memory_is_flat():
    """Parse a large synthetic file; the element tree must be freed as we go."""
    import tracemalloc

    n = 6000
    parts = [b"<ENVELOPE><BODY><DATA>"]
    for i in range(n):
        parts.append(
            f"<TALLYMESSAGE><VOUCHER><GUID>g{i}</GUID><DATE>20240401</DATE>"
            f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>A</LEDGERNAME><AMOUNT>1</AMOUNT></ALLLEDGERENTRIES.LIST>"
            f"</VOUCHER></TALLYMESSAGE>".encode()
        )
    parts.append(b"</DATA></BODY></ENVELOPE>")
    data = b"".join(parts)

    tracemalloc.start()
    count = sum(1 for _ in TallyXmlAdapter().iter_records(io.BytesIO(data)))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert count == n
    assert peak < len(data) * 3  # a retained tree would be many times the file size


def test_counting_stream_tracks_bytes():
    s = CountingStream(io.BytesIO(b"abcdef"))
    s.read(4)
    s.read(10)
    assert s.position == 6


def test_sniff_and_detect():
    xml_head = (GOLDEN / "minimal_valid.xml").read_bytes()[:8192]
    assert detect_adapter(xml_head).profile == "tally_xml_v1"
    with pytest.raises(UnsupportedFormatError):
        detect_adapter(b"just,some,csv\n1,2,3")


def test_committed_golden_files_match_generator():
    for name, build in factories.VARIANTS.items():
        assert (GOLDEN / f"{name}.xml").read_bytes() == factories.render_xml(build()), name
    assert (GOLDEN / "minimal_valid.json").read_bytes() == factories.render_json(factories.minimal_valid())
