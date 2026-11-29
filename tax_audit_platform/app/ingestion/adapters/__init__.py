"""Adapter registry + format detection. Add a new format = add a class to ``ADAPTERS``."""
from app.ingestion.adapters.base import (
    PARSER_VERSION,
    RawRecord,
    RecordType,
    TallyAdapter,
    UnsupportedFormatError,
    as_list,
)
from app.ingestion.adapters.json_adapter import TallyJsonAdapter
from app.ingestion.adapters.xml_adapter import TallyXmlAdapter

ADAPTERS: list[type] = [TallyXmlAdapter, TallyJsonAdapter]


def detect_adapter(head: bytes) -> TallyAdapter:
    """Detect format from first 8KB of file content."""
    for adapter_cls in ADAPTERS:
        adapter = adapter_cls()
        if adapter.sniff(head):
            return adapter
    raise UnsupportedFormatError(
        "Could not detect Tally export format from file content. "
        "Expected Tally XML (ENVELOPE/TALLYMESSAGE tags) or Tally JSON."
    )


__all__ = [
    "ADAPTERS", "PARSER_VERSION", "RawRecord", "RecordType", "TallyAdapter",
    "TallyJsonAdapter", "TallyXmlAdapter", "UnsupportedFormatError", "as_list", "detect_adapter",
]
