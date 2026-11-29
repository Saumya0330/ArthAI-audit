"""Adapter protocol + shared data types for Tally export parsers."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, BinaryIO, Iterator, Protocol

PARSER_VERSION = "1.0.0"


class UnsupportedFormatError(Exception):
    """The file is not a recognisable Tally XML/JSON export."""


class RecordType(StrEnum):
    COMPANY = "company"
    GROUP = "group"
    LEDGER = "ledger"
    VOUCHER_TYPE = "voucher_type"
    VOUCHER = "voucher"
    STOCK_ITEM = "stock_item"
    UNIT = "unit"
    GODOWN = "godown"
    COST_CENTRE = "cost_centre"


# Tally entity tag → record type. Shared by every adapter so XML and JSON agree.
ENTITY_TAGS: dict[str, RecordType] = {
    "COMPANY": RecordType.COMPANY,
    "GROUP": RecordType.GROUP,
    "LEDGER": RecordType.LEDGER,
    "VOUCHERTYPE": RecordType.VOUCHER_TYPE,
    "VOUCHER": RecordType.VOUCHER,
    "STOCKITEM": RecordType.STOCK_ITEM,
    "UNIT": RecordType.UNIT,
    "GODOWN": RecordType.GODOWN,
    "COSTCENTRE": RecordType.COST_CENTRE,
}


@dataclass(frozen=True, slots=True)
class RawRecord:
    """One parsed entity from a Tally export file."""

    record_type: RecordType
    source_key: str  # Tally GUID or compound identifier
    source_seq: int  # position in file (0-based)
    payload: dict  # the full parsed fields as a dict
    byte_offset: int  # byte position in file for lineage


class TallyAdapter(Protocol):
    """Adapter interface. Each format implements this."""

    @property
    def profile(self) -> str:
        """e.g. 'tally_xml_v1', 'tally_json_v1'"""
        ...

    def sniff(self, head: bytes) -> bool:
        """Return True if the first N bytes match this format."""
        ...

    def iter_records(self, stream: BinaryIO) -> Iterator[RawRecord]:
        """Yield RawRecords in file order. Must be streaming (constant memory)."""
        ...


def as_list(value: Any) -> list:
    """
    Normalize XML/JSON single-element-vs-list ambiguity.

    Tally exports list-valued fields as a bare object when there is
    exactly one item (typical of XML-to-JSON converters). This function
    must be called at the adapter boundary for EVERY field that can
    contain a list of sub-elements.

    Examples:
        as_list(None)           → []
        as_list({"NAME": "X"})  → [{"NAME": "X"}]
        as_list([{"NAME": "X"}, {"NAME": "Y"}]) → [{"NAME": "X"}, {"NAME": "Y"}]
    """
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def extract_source_key(record_type: RecordType, payload: dict, seq: int) -> str:
    """
    Stable identifier for a record (priority order):
      1. GUID (attribute or child element — both land in ``payload["GUID"]``)
      2. REMOTEID
      3. NAME
      4. (vouchers only) VOUCHERTYPENAME|VOUCHERNUMBER|DATE
      5. ``<type>:seq:<n>`` — last resort, unique but not stable across re-exports
    """
    for field in ("GUID", "REMOTEID", "NAME"):
        key = _text(payload.get(field))
        if key:
            return key
    if record_type is RecordType.VOUCHER:
        parts = [_text(payload.get(f)) for f in ("VOUCHERTYPENAME", "VOUCHERNUMBER", "DATE")]
        if any(parts):
            return "|".join(parts)
    return f"{record_type.value}:seq:{seq}"


def strip_bom(head: bytes) -> bytes:
    """Drop a UTF-8 BOM, or transcode a UTF-16 head to UTF-8 bytes (for sniffing only)."""
    if head.startswith(b"\xef\xbb\xbf"):
        return head[3:]
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return head.decode("utf-16", errors="ignore").encode("utf-8")
        except UnicodeError:  # pragma: no cover
            return head
    return head
