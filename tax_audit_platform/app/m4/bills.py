"""Open-bill construction and ageing (M4 section 8.4). Pure functions over plain data.

Signs: "net" = debit - credit. A receivable bill is normally +net (debit), a payable bill -net.
Bill amounts in M1 are stored as magnitudes; the side comes from the parent voucher line, so callers
pass SIGNED nets here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

ZERO = Decimal("0")
UNKNOWN_BUCKET = "Unknown age"
OPEN_ENDED_DAYS = 99999


@dataclass(frozen=True)
class Movement:
    """One same-side movement on a (non-bill-wise) party ledger."""

    day: date
    seq: int  # original Tally order tie-break (source_seq, then line_no)
    amount: Decimal  # positive magnitude
    side: str  # 'dr' | 'cr'
    name: str
    credit_days: int | None = None


@dataclass
class OpenBill:
    name: str
    bill_date: date | None
    credit_days: int | None
    original: Decimal
    settled: Decimal
    outstanding: Decimal
    side: str  # 'dr' | 'cr'
    origin: str  # 'new_ref' | 'opening' | 'fifo'
    age_known: bool = True


# ------------------------------------------------------------------------------ FIFO
def fifo_open_bills(closing_net: Decimal, movements: list[Movement], opening_date: date) -> list[OpenBill]:
    """Match a closing balance against the MOST RECENT same-side movements, going backwards.

    * closing > 0 consumes debit movements; closing < 0 consumes credit movements; opposite-side
      movements are settlements and are ignored.
    * Anything the year's movements cannot explain is an ``opening`` bill dated ``opening_date``
      (= FY start - 1 day) whose age is unknown.
    """
    if closing_net == 0:
        return []
    side = "dr" if closing_net > 0 else "cr"
    remaining = abs(closing_net)
    bills: list[OpenBill] = []
    for m in sorted((m for m in movements if m.side == side), key=lambda m: (m.day, m.seq), reverse=True):
        if remaining <= 0:
            break
        take = min(remaining, m.amount)
        bills.append(OpenBill(m.name, m.day, m.credit_days, m.amount, m.amount - take, take, side, "fifo"))
        remaining -= take
    if remaining > 0:
        bills.append(OpenBill("Opening balance", opening_date, None, remaining, ZERO, remaining, side, "opening", age_known=False))
    return bills


# ------------------------------------------------------------------------------ bill-wise
@dataclass(frozen=True)
class BillLine:
    name: str
    bill_type: str  # new_ref | against_ref | advance | on_account | other
    net: Decimal  # signed (debit positive)
    day: date
    credit_days: int | None = None


@dataclass(frozen=True)
class OpeningBill:
    name: str
    net: Decimal  # signed
    day: date | None
    credit_days: int | None = None


@dataclass
class BillwiseResult:
    bills: list[OpenBill]
    advance_net: Decimal
    on_account_net: Decimal

    @property
    def outstanding_net(self) -> Decimal:
        return sum((b.outstanding if b.side == "dr" else -b.outstanding for b in self.bills), ZERO)


def billwise_bills(
    opening_bills: list[OpeningBill], lines: list[BillLine], opening_net: Decimal, opening_date: date
) -> BillwiseResult:
    """Group bill allocations of a bill-wise ledger.

    ``new_ref`` creates a bill, ``against_ref`` settles the named bill, ``advance`` and ``on_account``
    are separate buckets. If the master carries no opening bill detail the opening balance becomes one
    ``opening`` bill of unknown age. An ``against_ref`` naming no known bill is NOT invented into a
    bill: it stays visible as ``unallocated`` (closing - allocated) for the auditor.
    """
    state: dict[str, dict[str, Any]] = {}
    if opening_bills:
        for ob in opening_bills:
            state[ob.name] = {"new": ob.net, "against": ZERO, "day": ob.day, "days": ob.credit_days, "origin": "opening",
                              "age_known": ob.day is not None}
    elif opening_net != 0:
        state["Opening balance"] = {"new": opening_net, "against": ZERO, "day": opening_date, "days": None,
                                    "origin": "opening", "age_known": False}
    advance = on_account = ZERO
    for ln in lines:
        if ln.bill_type == "new_ref":
            s = state.setdefault(ln.name, {"new": ZERO, "against": ZERO, "day": ln.day, "days": ln.credit_days,
                                           "origin": "new_ref", "age_known": True})
            s["new"] += ln.net
        elif ln.bill_type == "against_ref":
            if ln.name in state:
                state[ln.name]["against"] += ln.net
        elif ln.bill_type == "advance":
            advance += ln.net
        elif ln.bill_type == "on_account":
            on_account += ln.net

    bills: list[OpenBill] = []
    for name in sorted(state):
        s = state[name]
        net = s["new"] + s["against"]
        if net == 0:
            continue
        original = abs(s["new"])
        outstanding = abs(net)
        same_direction = (net > 0) == (s["new"] > 0)
        settled = original - outstanding if same_direction else original
        bills.append(OpenBill(name, s["day"], s["days"], original, settled, outstanding,
                              "dr" if net > 0 else "cr", s["origin"], s["age_known"]))
    return BillwiseResult(bills, advance, on_account)


# ------------------------------------------------------------------------------ dates / ageing
def due_date(bill_date: date | None, bill_credit_days: int | None, ledger_credit_days: int | None) -> date | None:
    days = bill_credit_days if bill_credit_days is not None else ledger_credit_days
    if bill_date is None or days is None:
        return None
    return bill_date + timedelta(days=days)


def age_days(bill: OpenBill, fy_end: date) -> int | None:
    return (fy_end - bill.bill_date).days if bill.age_known and bill.bill_date else None


def bucket_label(age: int | None, buckets: list[dict[str, Any]]) -> str:
    """Label of the bucket containing ``age`` (inclusive bounds); the last bucket if beyond all."""
    if age is None:
        return UNKNOWN_BUCKET
    ordered = sorted(buckets, key=lambda b: b["from_days"])
    for b in ordered:
        if b["from_days"] <= age <= b["to_days"]:
            return b["label"]
    return ordered[-1]["label"] if ordered else UNKNOWN_BUCKET


def old_threshold_days(buckets: list[dict[str, Any]]) -> int:
    """'Old balance' threshold = the LAST bucket's ``from_days`` (default 366 = older than 365 days)."""
    return max(b["from_days"] for b in buckets)
