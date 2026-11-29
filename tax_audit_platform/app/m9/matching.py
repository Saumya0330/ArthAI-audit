"""Document-grain matching of books against a portal return (M9 section 7.1). PURE and deterministic.

Tiers, first match wins, each document matched at most once, a credit note only with a credit note:
  1 exact           same GSTIN, normalised number and date; every tax component within the tolerance
  2 normalized      same GSTIN and normalised number; dates within the window; every component within the tolerance
  3 amount_differs  same GSTIN and normalised number; a component beyond the tolerance      -> bucket matched_with_differences
  4 probable        same GSTIN; total tax within the tolerance; dates within the window; numbers differ; unambiguous on both sides
A probable pair stays a suggestion until the auditor accepts it (``decisions``); a rejected pair is never offered again.
A number that normalises to the same value for two documents of one GSTIN is AMBIGUOUS: tiers 1-2 then pair by date and amounts, and tier 3 does not guess.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

COMPONENTS = ("igst", "cgst", "sgst", "cess")
ZERO = Decimal("0")


@dataclass(frozen=True)
class Doc:
    """One side's document in matching form. ``key`` is the natural key (stable across runs) used by decisions."""

    key: str
    gstin: str | None
    number_norm: str | None
    day: date | None
    doc_type: str
    tax: tuple[Decimal, Decimal, Decimal, Decimal]  # igst, cgst, sgst, cess
    taxable: Decimal = ZERO
    ref: Any = None  # the caller's row (id, party name, raw number ...)

    @property
    def total_tax(self) -> Decimal:
        return sum(self.tax, ZERO)


@dataclass
class Match:
    books: Doc | None
    portal: Doc | None
    tier: str | None
    bucket: str
    differences: dict[str, dict[str, str]] = field(default_factory=dict)
    decision_applied: str | None = None


def portal_key(d: Doc) -> str:
    return f"{d.gstin}|{d.number_norm}|{d.day.isoformat() if d.day else ''}|{d.doc_type}"


def differences(b: Doc, p: Doc) -> dict[str, dict[str, str]]:
    out = {c: {"books": str(bv), "portal": str(pv), "difference": str(bv - pv)} for c, bv, pv in zip(COMPONENTS, b.tax, p.tax, strict=True)}
    out["taxable"] = {"books": str(b.taxable), "portal": str(p.taxable), "difference": str(b.taxable - p.taxable)}
    return out


def _within(b: Doc, p: Doc, tol: Decimal) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(b.tax, p.tax, strict=True))


def _days(a: date | None, b: date | None) -> int | None:
    return abs((a - b).days) if a and b else None


def run_matching(books: list[Doc], portal: list[Doc], *, tolerance: Decimal, window_days: int, decisions: dict[tuple[str, str], str] | None = None) -> list[Match]:
    decisions = decisions or {}
    free_b = {i: d for i, d in enumerate(books)}
    free_p = {i: d for i, d in enumerate(portal)}
    out: list[Match] = []

    def pair(bi: int, pi: int, tier: str, bucket: str, applied: str | None = None) -> None:
        b, p = free_b.pop(bi), free_p.pop(pi)
        out.append(Match(b, p, tier, bucket, differences(b, p), applied))

    def index_portal() -> dict[tuple, list[int]]:
        idx: dict[tuple, list[int]] = defaultdict(list)
        for i, d in free_p.items():
            if d.number_norm:
                idx[(d.gstin, d.number_norm, d.doc_type)].append(i)
        return idx

    # accepted decisions first (a person already judged the pair)
    for bi in sorted(free_b):
        b = free_b.get(bi)
        if b is None:
            continue
        for pi in sorted(free_p):
            p = free_p.get(pi)
            if p is not None and p.gstin == b.gstin and p.doc_type == b.doc_type and decisions.get((b.key, portal_key(p))) == "accept":
                pair(bi, pi, "probable", "matched_with_differences", "accept")
                break

    def tier(name: str, bucket: str, ok, unique_only: bool = False) -> None:
        idx = index_portal()
        books_count: dict[tuple, int] = defaultdict(int)
        for d in free_b.values():
            books_count[(d.gstin, d.number_norm, d.doc_type)] += 1
        for bi in sorted(free_b):
            b = free_b[bi]
            if not b.number_norm:
                continue
            key = (b.gstin, b.number_norm, b.doc_type)
            if unique_only and (len(idx.get(key, [])) != 1 or books_count[key] != 1):
                continue
            for pi in idx.get(key, []):
                p = free_p.get(pi)
                if p is not None and decisions.get((b.key, portal_key(p))) != "reject" and ok(b, p):
                    pair(bi, pi, name, bucket)
                    break

    tier("exact", "matched", lambda b, p: b.day == p.day and _within(b, p, tolerance))
    tier("normalized", "matched", lambda b, p: (_days(b.day, p.day) or 0) <= window_days and _within(b, p, tolerance))
    tier("amount_differs", "matched_with_differences", lambda b, p: True, unique_only=True)

    # probable: unambiguous on both sides
    cands: dict[int, list[int]] = {}
    for bi, b in free_b.items():
        cands[bi] = [pi for pi, p in free_p.items()
                     if p.gstin == b.gstin and p.doc_type == b.doc_type and abs(b.total_tax - p.total_tax) <= tolerance and (_days(b.day, p.day) is not None)
                     and _days(b.day, p.day) <= window_days and b.number_norm != p.number_norm and decisions.get((b.key, portal_key(p))) != "reject"]
    wanted: dict[int, list[int]] = defaultdict(list)
    for bi, ps in cands.items():
        for pi in ps:
            wanted[pi].append(bi)
    for bi in sorted(cands):
        ps = cands[bi]
        if len(ps) == 1 and len(wanted[ps[0]]) == 1 and bi in free_b and ps[0] in free_p:
            pair(bi, ps[0], "probable", "probable")

    for bi in sorted(free_b):
        out.append(Match(free_b[bi], None, None, "only_in_books"))
    for pi in sorted(free_p):
        out.append(Match(None, free_p[pi], None, "only_in_portal"))
    return out
