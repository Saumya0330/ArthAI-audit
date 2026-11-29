"""JSON adapter tests + XML/JSON equivalence (no database)."""
import io
import json
from pathlib import Path

import pytest

from app.ingestion.adapters import TallyJsonAdapter, TallyXmlAdapter, UnsupportedFormatError, detect_adapter
from app.ingestion.adapters.base import RecordType

GOLDEN = Path(__file__).resolve().parents[1] / "golden_files"


def parse_json(data: bytes):
    return list(TallyJsonAdapter().iter_records(io.BytesIO(data)))


def test_json_matches_xml_for_equivalent_data():
    xml = list(TallyXmlAdapter().iter_records(io.BytesIO((GOLDEN / "minimal_valid.xml").read_bytes())))
    js = parse_json((GOLDEN / "minimal_valid.json").read_bytes())
    assert [(r.record_type, r.source_key, r.source_seq) for r in xml] == [
        (r.record_type, r.source_key, r.source_seq) for r in js
    ]
    assert [r.payload for r in xml] == [r.payload for r in js]


def test_expected_counts():
    records = parse_json((GOLDEN / "minimal_valid.json").read_bytes())
    expected = json.loads((GOLDEN / "expected" / "minimal_valid_counts.json").read_text())
    got: dict[str, int] = {}
    for r in records:
        got[r.record_type.value] = got.get(r.record_type.value, 0) + 1
    assert got == expected


def test_single_tallymessage_object_not_list():
    doc = {"ENVELOPE": {"BODY": {"DATA": {"TALLYMESSAGE": {"LEDGER": {"NAME": "X", "GUID": "g"}}}}}}
    (rec,) = parse_json(json.dumps(doc).encode())
    assert rec.record_type is RecordType.LEDGER and rec.source_key == "g"


def test_alternate_importdata_path_and_attribute_prefix():
    doc = {"ENVELOPE": {"BODY": {"IMPORTDATA": {"REQUESTDATA": {"TALLYMESSAGE": [
        {"LEDGER": {"@NAME": "X", "GUID": "g"}}]}}}}}
    (rec,) = parse_json(json.dumps(doc).encode())
    assert rec.payload["NAME"] == "X"


def test_numbers_become_exact_strings():
    doc = {"ENVELOPE": {"BODY": {"DATA": {"TALLYMESSAGE": [
        {"VOUCHER": {"GUID": "g", "AMOUNT": 1180.10, "ALTERID": 7}}]}}}}
    (rec,) = parse_json(json.dumps(doc).encode())
    assert rec.payload["AMOUNT"] == "1180.1" and rec.payload["ALTERID"] == "7"


def test_unknown_message_types_are_ignored():
    doc = {"ENVELOPE": {"BODY": {"DATA": {"TALLYMESSAGE": [{"CURRENCY": {"NAME": "INR"}}]}}}}
    assert parse_json(json.dumps(doc).encode()) == []


def test_sniff_and_detect_json_with_bom():
    head = b"\xef\xbb\xbf  " + (GOLDEN / "minimal_valid.json").read_bytes()[:8000]
    assert detect_adapter(head).profile == "tally_json_v1"
    with pytest.raises(UnsupportedFormatError):
        detect_adapter(b'{"hello": "world"}')
