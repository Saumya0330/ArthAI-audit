"""Tally XML streaming parser (lxml.iterparse, constant memory).

Payload shape (identical to what the JSON adapter produces for the same data):
  * leaf element            → its stripped text            ``{"AMOUNT": "-1180.00"}``
  * element with children   → nested dict
  * repeated child tags     → list; a repeated tag that does not already end in ``.LIST``
                              is stored as ``TAG.LIST``
  * XML attributes on an entity root (e.g. ``<LEDGER NAME="Cash">``) become keys, unless a
    child element of the same name exists.  Attributes on leaf elements are dropped.
A single child under a ``*.LIST`` tag stays a bare dict — callers must use ``as_list``.
"""
from __future__ import annotations

from typing import BinaryIO, Iterator

from lxml import etree

from app.ingestion.adapters.base import (
    ENTITY_TAGS,
    RawRecord,
    extract_source_key,
    strip_bom,
)

# Parents under which Tally places entities.
_ENTITY_PARENTS = frozenset({"TALLYMESSAGE", "COLLECTION"})


class CountingStream:
    """File wrapper recording how many bytes the parser has consumed.

    lxml reads in blocks, so ``position`` has block granularity: it is an upper bound on
    where the entity ends, good enough for lineage / chunk bookkeeping.
    """

    def __init__(self, raw: BinaryIO):
        self._raw = raw
        self.position = 0

    def read(self, size: int = -1) -> bytes:
        data = self._raw.read(size)
        self.position += len(data)
        return data


def _element_to_value(elem: etree._Element):
    children = [c for c in elem if isinstance(c.tag, str)]
    if not children:
        return (elem.text or "").strip()
    return _container_to_dict(elem, children)


def _container_to_dict(elem: etree._Element, children: list[etree._Element]) -> dict:
    grouped: dict[str, list] = {}
    for child in children:
        grouped.setdefault(child.tag, []).append(_element_to_value(child))

    result: dict = {}
    for tag, values in grouped.items():
        if len(values) == 1:
            result[tag] = values[0]
        else:
            result[tag if tag.endswith(".LIST") else f"{tag}.LIST"] = values

    for attr, value in elem.attrib.items():
        result.setdefault(attr, value)
    return result


def element_to_payload(elem: etree._Element) -> dict:
    """Convert an entity element to its payload dict (always a dict, even if empty)."""
    children = [c for c in elem if isinstance(c.tag, str)]
    if children:
        return _container_to_dict(elem, children)
    payload = dict(elem.attrib)
    text = (elem.text or "").strip()
    if text:
        payload.setdefault("#text", text)
    return payload


def _drop_processed(elem: etree._Element) -> None:
    """Free the element and its already-seen siblings (keeps memory flat)."""
    elem.clear()
    parent = elem.getparent()
    if parent is not None:
        while elem.getprevious() is not None:
            del parent[0]


class TallyXmlAdapter:
    @property
    def profile(self) -> str:
        return "tally_xml_v1"

    def sniff(self, head: bytes) -> bool:
        head = strip_bom(head).lstrip()
        return head.startswith(b"<") and (b"ENVELOPE" in head or b"TALLYMESSAGE" in head)

    def iter_records(self, stream: BinaryIO) -> Iterator[RawRecord]:
        counting = CountingStream(stream)
        # recover: Tally exports often contain illegal control-char references (&#4;).
        # resolve_entities=False / no_network: never expand external entities (XXE safety).
        context = etree.iterparse(
            counting,
            events=("end",),
            huge_tree=True,
            recover=True,
            resolve_entities=False,
            no_network=True,
        )
        seq = 0
        for _event, elem in context:
            tag = elem.tag
            if not isinstance(tag, str):
                continue
            parent = elem.getparent()
            parent_tag = parent.tag if parent is not None else None

            if tag == "TALLYMESSAGE":
                _drop_processed(elem)
                continue
            if parent_tag not in _ENTITY_PARENTS:
                continue  # nested element: handled as part of its entity

            record_type = ENTITY_TAGS.get(tag)
            if record_type is None:
                _drop_processed(elem)
                continue

            payload = element_to_payload(elem)
            yield RawRecord(
                record_type=record_type,
                source_key=extract_source_key(record_type, payload, seq),
                source_seq=seq,
                payload=payload,
                byte_offset=counting.position,
            )
            seq += 1
            _drop_processed(elem)
