"""Tally JSON streaming parser (ijson, constant memory).

Expected structure::

    {"ENVELOPE": {"BODY": {"DATA": {"TALLYMESSAGE": [ {"LEDGER": {...}}, {"VOUCHER": {...}} ]}}}}

``TALLYMESSAGE`` may be a bare object when there is exactly one message (the
single-element quirk), and some exports nest under ``IMPORTDATA.REQUESTDATA``.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any, BinaryIO, Iterator

import ijson

from app.ingestion.adapters.base import (
    ENTITY_TAGS,
    RawRecord,
    extract_source_key,
    strip_bom,
)

# (prefix, is_list). Tried in order; the first path that yields anything wins.
_MESSAGE_PATHS: list[tuple[str, bool]] = [
    ("ENVELOPE.BODY.DATA.TALLYMESSAGE.item", True),
    ("ENVELOPE.BODY.IMPORTDATA.REQUESTDATA.TALLYMESSAGE.item", True),
    ("ENVELOPE.BODY.DATA.TALLYMESSAGE", False),
    ("ENVELOPE.BODY.IMPORTDATA.REQUESTDATA.TALLYMESSAGE", False),
]


def _jsonable(value: Any) -> Any:
    """ijson yields ``Decimal`` for non-integer numbers; JSONB cannot store those, and the
    rest of the pipeline expects Tally's string representation. Keys like ``@NAME`` (XML
    attribute convention of some converters) are normalised to ``NAME``."""
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, dict):
        return {(k[1:] if k[:1] == "@" else k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value.strip() if isinstance(value, str) else value


class TallyJsonAdapter:
    @property
    def profile(self) -> str:
        return "tally_json_v1"

    def sniff(self, head: bytes) -> bool:
        head = strip_bom(head).lstrip()
        return head.startswith(b"{") and (b'"ENVELOPE"' in head or b'"TALLYMESSAGE"' in head)

    def iter_records(self, stream: BinaryIO) -> Iterator[RawRecord]:
        seq = 0
        for path, _is_list in _MESSAGE_PATHS:
            stream.seek(0)
            produced = False
            for message in ijson.items(stream, path):
                produced = True
                for record in self._records_from_message(message, seq):
                    yield record
                    seq = record.source_seq + 1
            if produced:
                return

    def _records_from_message(self, message: Any, seq: int) -> Iterator[RawRecord]:
        if not isinstance(message, dict):
            return
        for tag, body in message.items():
            record_type = ENTITY_TAGS.get(tag)
            if record_type is None:
                continue
            # Some exports hold several entities of one tag in a single message.
            bodies = body if isinstance(body, list) else [body]
            for item in bodies:
                payload = _jsonable(item) if isinstance(item, dict) else {}
                yield RawRecord(
                    record_type=record_type,
                    source_key=extract_source_key(record_type, payload, seq),
                    source_seq=seq,
                    payload=payload,
                    byte_offset=0,  # ijson does not expose reliable per-item offsets
                )
                seq += 1
