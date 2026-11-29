"""Shared building blocks of M6 (M6 section 5) - PUBLIC: M7 and M11 reuse them.

* ``Books`` loads the audit population once (vouchers, lines, bill allocations, ledger classification from
  the pinned M5 mapping) and answers the cash / bank / counterparty questions.
* Everything below the loader is pure and unit-tested: cash / bank / contra classification, counterparty
  resolution, attribution of a cash voucher to its target ledgers, normalisers, running balances.

Vocabulary: a CASH line is on a ledger tagged ``cash``; a BANK line on ``bank`` / ``bank_od``. A cash PAYMENT
voucher has a cash line with credit; a cash RECEIPT a cash line with debit; a voucher whose lines are only
cash and bank lines is a CONTRA (deposit / withdrawal).
"""
from __future__ import annotations

import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.context import voucher_natural_key
from app.m4 import queries
from app.mapping import facts

ZERO = Decimal("0")
CENT = Decimal("0.01")
LAST_SEQ = 2147483647
CASH_TAG = "cash"
BANK_TAGS = frozenset({"bank", "bank_od"})
LOAN_TAGS = frozenset({"loan_taken_secured", "loan_taken_unsecured", "deposit_taken"})
CAPITAL_TAGS = frozenset({"fixed_asset", "cwip"})
TAX_TAGS = frozenset({"income_tax_paid", "advance_tax"})
NOT_EXPENDITURE_TAGS = frozenset({"drawings", "partner_capital", "partner_current", "deposit_taken"})  # plus any ``loan_*``
GOVT_BANK_PARTY_TYPES = frozenset({"government", "bank"})
CREDITOR_GROUP, DEBTOR_GROUP = "sundry creditors", "sundry debtors"


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


# ----------------------------------------------------------------------------------- normalisers
_WORDS = re.compile(r"[a-z0-9]+")


def words(value: str | None) -> list[str]:
    """Lower-case alphanumeric words of ``value`` (``Being: Amount-Paid`` -> ``['being', 'amount', 'paid']``)."""
    return _WORDS.findall((value or "").lower())


def narration_key(value: str | None) -> str:
    """Normalised narration for comparison; a narration with no letters or digits (``-``) keeps its punctuation."""
    w = words(value)
    return " ".join(w) if w else " ".join((value or "").split()).lower()


def has_phrase(haystack: str | None, phrase: str) -> bool:
    """Whole-word match: the phrase's words appear consecutively (``rent`` never matches ``parent``)."""
    h, p = words(haystack), words(phrase)
    return bool(p) and any(h[i:i + len(p)] == p for i in range(len(h) - len(p) + 1))


def has_any_phrase(haystack: str | None, phrases: list[str]) -> bool:
    return any(has_phrase(haystack, p) for p in phrases)


def invoice_ref_key(value: str | None) -> str:
    """Supplier invoice number normalised for duplicate detection: upper-case, spaces / ``-`` / ``/`` removed."""
    return re.sub(r"[\s\-/]", "", (value or "").upper())


# ----------------------------------------------------------------------------------- data classes
@dataclass(frozen=True)
class LedgerInfo:
    id: uuid.UUID
    key: str
    name: str
    head: str | None
    subhead: str | None
    tags: frozenset[str]
    party: dict[str, Any] | None
    group_keys: tuple[str, ...]
    nature: str | None
    opening_net: Decimal  # Dr positive
    attrs: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)

    @property
    def is_cash(self) -> bool:
        return CASH_TAG in self.tags

    @property
    def is_bank(self) -> bool:
        return bool(self.tags & BANK_TAGS)

    @property
    def is_loan(self) -> bool:
        return bool(self.tags & LOAN_TAGS)

    @property
    def is_capital(self) -> bool:
        return bool(self.tags & CAPITAL_TAGS)

    @property
    def party_type(self) -> str | None:
        return (self.party or {}).get("party_type")

    @property
    def is_transporter(self) -> bool:
        return bool((self.party or {}).get("is_transporter"))

    @property
    def is_person(self) -> bool:
        """A ledger that stands for a counterparty: it has party attributes with a type, or sits in the debtors / creditors subtree."""
        return bool(self.party_type) or DEBTOR_GROUP in self.group_keys or CREDITOR_GROUP in self.group_keys

    @property
    def is_creditor(self) -> bool:
        return CREDITOR_GROUP in self.group_keys

    @property
    def is_expense(self) -> bool:
        return bool(self.head and self.head.startswith("PL.EXP."))

    @property
    def is_revenue(self) -> bool:
        return bool(self.head and self.head.startswith("PL.REV."))

    @property
    def is_govt_or_bank_party(self) -> bool:
        return self.party_type in GOVT_BANK_PARTY_TYPES

    @property
    def excluded_from_expenditure(self) -> bool:
        return bool(self.tags & NOT_EXPENDITURE_TAGS) or any(t.startswith(("loan_", "partner_")) for t in self.tags)


@dataclass(frozen=True)
class Bill:
    name: str
    bill_type: str  # new_ref | against_ref | advance | on_account | other
    amount: Decimal


@dataclass
class Line:
    line_no: int
    ledger: LedgerInfo
    debit: Decimal
    credit: Decimal
    bills: tuple[Bill, ...] = ()
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def amount(self) -> Decimal:
        return self.debit if self.debit else self.credit


@dataclass
class Voucher:
    id: uuid.UUID
    guid: str | None
    base_type: str
    type_name: str
    number: str | None
    day: date
    reference: str | None
    narration: str | None
    party_ledger_id: uuid.UUID | None
    master_id: str | None
    alter_id: int | None
    is_post_dated: bool
    seq: int
    lines: list[Line] = field(default_factory=list)
    entered_by: str | None = None
    altered_by: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return voucher_natural_key(self.guid, self.type_name, self.number, self.day)

    @property
    def total_debit(self) -> Decimal:
        return sum((l.debit for l in self.lines), ZERO)

    @property
    def total_credit(self) -> Decimal:
        return sum((l.credit for l in self.lines), ZERO)

    @property
    def amount(self) -> Decimal:
        return max(self.total_debit, self.total_credit)

    @property
    def cash_lines(self) -> list[Line]:
        return [l for l in self.lines if l.ledger.is_cash]

    @property
    def bank_lines(self) -> list[Line]:
        return [l for l in self.lines if l.ledger.is_bank]

    @property
    def is_contra(self) -> bool:
        """Only cash and bank lines: a deposit or withdrawal, never expenditure or a receipt from a person."""
        return bool(self.lines) and all(l.ledger.is_cash or l.ledger.is_bank for l in self.lines)


@dataclass(frozen=True)
class Person:
    """Whom a cash voucher is attributed to, and how that was decided (M6 section 5)."""

    ledger: LedgerInfo
    identified: bool
    method: str  # 'voucher_party' | 'single_line' | 'ledger_only'

    @property
    def key(self) -> str:
        return self.ledger.key


@dataclass(frozen=True)
class Part:
    """The cash amount of one voucher that belongs to one target ledger."""

    voucher: Voucher
    line: Line
    person: Person
    amount: Decimal
    bills: tuple[Bill, ...]


# ----------------------------------------------------------------------------------- pure classification
def counterparty(v: Voucher, ledgers: dict[uuid.UUID, LedgerInfo], target: Line | None = None) -> Person | None:
    """M6 section 5: (1) the voucher's party ledger when it is a person ledger; (2) the single non-cash line's
    ledger when it has party attributes; (3) ``None`` (the caller then aggregates by the target ledger)."""
    party = ledgers.get(v.party_ledger_id) if v.party_ledger_id else None
    if party is not None and party.is_person and not party.is_cash:
        return Person(party, True, "voucher_party")
    non_cash = [l for l in v.lines if not l.ledger.is_cash]
    if len(non_cash) == 1 and non_cash[0].ledger.party is not None and non_cash[0].ledger.is_person:
        return Person(non_cash[0].ledger, True, "single_line")
    return None


def _person_for(v: Voucher, line: Line, ledgers: dict[uuid.UUID, LedgerInfo]) -> Person:
    cp = counterparty(v, ledgers, line)
    return cp if cp is not None else Person(line.ledger, False, "ledger_only")


def cash_payment_parts(v: Voucher, ledgers: dict[uuid.UUID, LedgerInfo]) -> list[Part]:
    """Cash paid by the voucher, attributed per non-cash, non-bank DEBIT line. When the debits exceed the cash
    credited (part of the payment went through the bank) each line is scaled down in proportion."""
    cash_out = sum((l.credit for l in v.cash_lines), ZERO)
    targets = [l for l in v.lines if l.debit > 0 and not l.ledger.is_cash and not l.ledger.is_bank]
    total = sum((l.debit for l in targets), ZERO)
    if cash_out <= 0 or total <= 0:
        return []
    scale = min(Decimal(1), cash_out / total)
    return [Part(v, l, _person_for(v, l, ledgers), money(l.debit * scale), l.bills) for l in targets]


def cash_receipt_parts(v: Voucher, ledgers: dict[uuid.UUID, LedgerInfo]) -> list[Part]:
    """Cash received by the voucher, attributed per non-cash, non-bank CREDIT line (scaled like payments)."""
    cash_in = sum((l.debit for l in v.cash_lines), ZERO)
    targets = [l for l in v.lines if l.credit > 0 and not l.ledger.is_cash and not l.ledger.is_bank]
    total = sum((l.credit for l in targets), ZERO)
    if cash_in <= 0 or total <= 0:
        return []
    scale = min(Decimal(1), cash_in / total)
    return [Part(v, l, _person_for(v, l, ledgers), money(l.credit * scale), l.bills) for l in targets]


def is_cash_type(allocation: dict[str, Any]) -> bool:
    """A bank allocation whose transaction type says cash / bearer (``TRANSACTIONTYPE`` is [VERIFY])."""
    kind = str(allocation.get("TRANSACTIONTYPE") or "").casefold()
    return "cash" in kind or "bearer" in kind


def bank_allocations(line: Line) -> list[dict[str, Any]]:
    raw = (line.attrs or {}).get("bank_allocations")
    if not raw:
        return []
    return [raw] if isinstance(raw, dict) else [r for r in raw if isinstance(r, dict)]


# ----------------------------------------------------------------------------------- balances
def balance_before(vouchers: list[Voucher], ledger_id: uuid.UUID, opening_net: Decimal, until: Voucher) -> Decimal:
    """Dr-positive balance of one ledger just BEFORE ``until`` in Tally order (``vouchers`` is already in that order)."""
    bal = opening_net
    for v in vouchers:
        if v is until:
            break
        for l in v.lines:
            if l.ledger.id == ledger_id:
                bal += l.debit - l.credit
    return bal


def running_balances(vouchers: list[Voucher], ledger_ids: set[uuid.UUID], openings: dict[uuid.UUID, Decimal]) -> dict[tuple[uuid.UUID, uuid.UUID], Decimal]:
    """``{(voucher id, ledger id): Dr-positive balance before that voucher}`` for the given ledgers in ONE pass."""
    bal = {lid: openings.get(lid, ZERO) for lid in ledger_ids}
    out: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {}
    for v in vouchers:
        touched: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for l in v.lines:
            if l.ledger.id in bal:
                touched[l.ledger.id] += l.debit - l.credit
        for lid, delta in touched.items():
            out[(v.id, lid)] = bal[lid]
            bal[lid] += delta
    return out


# ----------------------------------------------------------------------------------- the loaded books
@dataclass
class Books:
    vouchers: list[Voucher]  # audit population, Tally order (date, source seq, id)
    ledgers: dict[uuid.UUID, LedgerInfo]
    fy_start: date
    _cache: dict[str, Any] = field(default_factory=dict)

    def memo(self, key: str, build):
        if key not in self._cache:
            self._cache[key] = build()
        return self._cache[key]

    def balances(self, ledger_ids: set[uuid.UUID]) -> dict[tuple[uuid.UUID, uuid.UUID], Decimal]:
        return self.memo("bal:" + ",".join(sorted(map(str, ledger_ids))),
                         lambda: running_balances(self.vouchers, ledger_ids, {i: l.opening_net for i, l in self.ledgers.items()}))

    @property
    def opening_bill_names(self) -> dict[uuid.UUID, set[str]]:
        """Bill names the ledger master carries as OPENING bills (prior-year liabilities), by ledger id."""
        def build():
            out: dict[uuid.UUID, set[str]] = {}
            for lid, l in self.ledgers.items():
                raw = (l.attrs or {}).get("BILLALLOCATIONS.LIST")
                items = raw if isinstance(raw, list) else [raw] if raw else []
                names = {str(b.get("NAME")) for b in items if isinstance(b, dict) and b.get("NAME")}
                if names:
                    out[lid] = names
            return out
        return self.memo("opening_bills", build)

    @property
    def capital_bills(self) -> set[tuple[uuid.UUID, str]]:
        """(supplier ledger id, bill name) of bills created by a voucher that also debits a fixed-asset / CWIP ledger."""
        def build():
            out: set[tuple[uuid.UUID, str]] = set()
            for v in self.vouchers:
                if not any(l.ledger.is_capital and l.debit > 0 for l in v.lines):
                    continue
                for l in v.lines:
                    out.update((l.ledger.id, b.name) for b in l.bills if b.bill_type == "new_ref")
            return out
        return self.memo("capital_bills", build)


async def load_books(db: AsyncSession, snapshot_id: uuid.UUID, mapping_entries: list[Any], fy_start: date, *,
                     pop_sql: str | None = None, params: dict[str, Any] | None = None) -> Books:
    """Load the audit population once. ``mapping_entries`` come from ``await ctx.mapping.entries()``.

    ``pop_sql`` / ``params`` let M7 load another set of vouchers (for example those dated after the year end) with the
    same shape: a WHERE fragment on alias ``v`` that must bind ``:snapshot_id``."""
    scope = {s.ledger_id: s for s in await facts.snapshot_ledgers(db, snapshot_id, only_in_scope=False)}
    mapped = {m.ledger_key: m for m in mapping_entries}
    ledgers: dict[uuid.UUID, LedgerInfo] = {}
    for lid, s in scope.items():
        m = mapped.get(s.facts.key)
        ledgers[lid] = LedgerInfo(lid, s.facts.key, s.facts.name, m.head_code if m else None, m.subhead_code if m else None,
                                  frozenset(m.tags) if m else frozenset(), m.party if m else None, s.facts.group_keys, s.facts.nature,
                                  s.tb.opening_net, s.facts.attrs)

    pop = pop_sql or queries.population_sql("v")
    params = {"snapshot_id": snapshot_id, **(params or {})}
    head_rows = (await db.execute(text(f"""
        SELECT v.id, v.tally_guid, v.tally_master_id, v.tally_alter_id, vt.base_type, vt.name AS type_name, v.voucher_number, v.voucher_date,
               v.reference, v.narration, v.party_ledger_id, v.is_post_dated, v.entered_by, v.altered_by, v.attrs
        FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id LEFT JOIN source_record sr ON sr.id = v.source_record_id
        WHERE {pop} ORDER BY v.voucher_date, COALESCE(sr.source_seq, {LAST_SEQ}), v.id"""), params)).all()
    vouchers = [Voucher(r.id, r.tally_guid, r.base_type, r.type_name, r.voucher_number, r.voucher_date, r.reference, r.narration, r.party_ledger_id,
                        r.tally_master_id, r.tally_alter_id, bool(r.is_post_dated), i,
                        [], r.entered_by, r.altered_by, dict(r.attrs or {})) for i, r in enumerate(head_rows)]
    by_id = {v.id: v for v in vouchers}

    bills: dict[uuid.UUID, list[Bill]] = defaultdict(list)
    for r in (await db.execute(text(f"""
        SELECT ba.voucher_line_id, ba.bill_name, ba.bill_type, ba.amount FROM bill_allocation ba
        JOIN voucher_line vl ON vl.id = ba.voucher_line_id JOIN voucher v ON v.id = vl.voucher_id WHERE {pop}
        ORDER BY ba.voucher_line_id, ba.bill_name"""), params)).all():
        bills[r.voucher_line_id].append(Bill(r.bill_name, r.bill_type, r.amount))
    for r in (await db.execute(text(f"""
        SELECT vl.id, vl.voucher_id, vl.line_no, vl.ledger_id, vl.debit, vl.credit, vl.attrs FROM voucher_line vl
        JOIN voucher v ON v.id = vl.voucher_id WHERE {pop} ORDER BY vl.voucher_id, vl.line_no"""), params)).all():
        by_id[r.voucher_id].lines.append(Line(r.line_no, ledgers[r.ledger_id], r.debit, r.credit, tuple(bills.get(r.id, ())), dict(r.attrs or {})))
    return Books(vouchers, ledgers, fy_start)


# ----------------------------------------------------------------------------------- statutory streams
@dataclass(frozen=True)
class StreamPart:
    part: Part
    stream: str  # '40A3' | '40A3A' | '43_1'
    amount: Decimal  # may be a slice of ``part.amount`` (prior-year portion)
    basis: str | None = None  # 40A3A only: 'bill_reference' (a named opening bill) or 'fifo_estimate' (oldest balance settled first)


def classify_payment_parts(books: Books, include_govt: bool) -> list[StreamPart]:
    """Split every cash payment part into the statutory stream it is tested under (M6 section 6.1):

    * ``43_1``  - debited to a fixed-asset / CWIP ledger, or settling a supplier bill that was debited to one;
    * ``40A3A`` - settling a liability of a PREVIOUS year (a creditor's opening bill; for ledgers without bill
      references the oldest balance is settled first, as M4's FIFO ageing assumes);
    * ``40A3``  - everything else that is expenditure (``PL.EXP.*`` heads, or a creditor / party ledger).
    Drawings, partner, loan and deposit-taken ledgers and (unless ``include_govt``) income-tax ledgers are left out."""
    remaining_opening = {lid: -l.opening_net for lid, l in books.ledgers.items() if l.opening_net < 0 and l.is_person}
    opening_bills = books.opening_bill_names
    capital_bills = books.capital_bills
    out: list[StreamPart] = []
    for v in books.vouchers:
        for part in cash_payment_parts(v, books.ledgers):
            led = part.line.ledger
            if led.excluded_from_expenditure:
                continue
            if led.tags & TAX_TAGS and not include_govt:
                continue
            if led.is_capital or any(b.bill_type == "against_ref" and (led.id, b.name) in capital_bills for b in part.bills):
                out.append(StreamPart(part, "43_1", part.amount))
                continue
            if not (led.is_expense or led.is_person or (include_govt and led.tags & TAX_TAGS)):
                continue
            prior, basis = ZERO, None
            if led.id in remaining_opening or led.id in opening_bills:
                against = [b for b in part.bills if b.bill_type == "against_ref"]
                if against:
                    prior = min(part.amount, sum((b.amount for b in against if b.name in opening_bills.get(led.id, set())), ZERO))
                    basis = "bill_reference"
                elif led.id in remaining_opening:
                    prior = min(part.amount, remaining_opening[led.id])
                    basis = "fifo_estimate"  # no bill links the payment to last year: an estimate for the auditor to verify
                if led.id in remaining_opening:
                    remaining_opening[led.id] = max(ZERO, remaining_opening[led.id] - prior)
            if prior > 0:
                out.append(StreamPart(part, "40A3A", prior, basis))
            if part.amount - prior > 0:
                out.append(StreamPart(part, "40A3", part.amount - prior))
    return out


# ----------------------------------------------------------------------------------- creation / edit sequence (M6 and M7)
ALTER_MIN_COUNT = 100  # framework constants: a voucher is "edited later" when at least max(100, 5% of vouchers) created after it
ALTER_SHARE = Decimal("0.05")  # were created before its last edit


class Fenwick:
    """Counts inserted ranks below a given rank (binary indexed tree)."""

    def __init__(self, n: int):
        self.t = [0] * (n + 1)

    def add(self, i: int) -> None:
        i += 1
        while i < len(self.t):
            self.t[i] += 1
            i += i & -i

    def prefix(self, i: int) -> int:
        out = 0
        while i > 0:
            out += self.t[i]
            i -= i & -i
        return out


def numeric_master(v: Voucher) -> int | None:
    return int(v.master_id) if v.master_id and v.master_id.strip().isdigit() else None


def altered_later(vouchers: list[Voucher]) -> tuple[dict[uuid.UUID, int], int, int]:
    """``({voucher id: later vouchers created before its last edit}, threshold, vouchers with numeric ids)`` - flag where count >= threshold.
    Vouchers without a numeric ``MASTERID`` or an ``ALTERID`` are left out."""
    eligible = [v for v in vouchers if numeric_master(v) is not None and v.alter_id is not None]
    threshold = max(ALTER_MIN_COUNT, -(-int(ALTER_SHARE * 10000) * len(eligible) // 10000))  # ceil(5% of n) without floats
    rank = {a: i for i, a in enumerate(sorted({v.alter_id for v in eligible}))}
    tree = Fenwick(len(rank))
    counts: dict[uuid.UUID, int] = {}
    for v in sorted(eligible, key=lambda v: (-numeric_master(v), -v.seq)):  # newest created first
        counts[v.id] = tree.prefix(rank[v.alter_id])
        tree.add(rank[v.alter_id])
    return counts, threshold, len(eligible)
