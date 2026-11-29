"""TDS engine of the deductor side (M10 section 5.3). PURE and deterministic: events, party facts, pack tables and deposits in, per-event and
per-payee results out. No rate, threshold or due date is written here: they arrive as ``Params`` built from the pack tables.

Every interest and disallowance figure is an ESTIMATE / LEAD (the module never concludes). ``[VERIFY]`` the legal reading of each step with the CA.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal("0")
CENT = Decimal("0.01")
OPEN_END = date(9999, 12, 31)
GATED_SECTIONS = ("194A", "194C", "194H", "194I", "194J")  # an individual / HUF below the turnover limit need not deduct under these
SHORT_TOLERANCE = Decimal("1.00")


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def split_tag(tag: str) -> tuple[str, str]:
    """``194J_b`` -> (``194J``, ``b``); ``194C`` -> (``194C``, ``''``)."""
    section, _, sub = tag.partition("_")
    return section, sub


@dataclass(frozen=True)
class Params:
    rates: list[dict[str, Any]]  # section, sub_clause, payee_type, rate_pct, effective_from, effective_to
    thresholds: list[dict[str, Any]]  # section, sub_clause, basis, amount, comparison, effective_from, effective_to
    deposit_due: list[dict[str, Any]]  # month ('03' or 'other'), due_day, due_month_offset
    interest_not_deducted_pct: Decimal
    interest_not_paid_pct: Decimal
    floor_rate_206aa: Decimal
    disallow_ia_pct: Decimal
    disallow_i_pct: Decimal
    threshold_194a: dict[str, Decimal] = field(default_factory=dict)  # payee category -> aggregate threshold for 194A (bank_post_office, senior_citizen)


@dataclass
class PayeeIn:
    key: str
    name: str
    pan: str | None
    pan_valid: bool
    deductee_type: str  # individual | huf | firm | company | ... | unknown
    is_transporter: bool = False
    declaration_received: bool = False
    lower_certificate: str | None = None
    payee_category: str = "unknown"  # bank_post_office | senior_citizen | other | unknown (Sec 194A)
    known: bool = True  # False when the payee could not be identified and the expense ledger stands in


@dataclass
class EventIn:
    idx: int
    voucher_id: Any
    voucher_key: str
    event_type: str  # credit | payment
    day: date
    base: Decimal
    deductions: list[tuple[date, Decimal]] = field(default_factory=list)  # tax deducted for this event: (date, amount)
    allocation_estimated: bool = False


@dataclass
class EventOut:
    event: EventIn
    deductible_base: Decimal = ZERO
    rate_pct: Decimal | None = None
    expected: Decimal = ZERO
    deducted: Decimal = ZERO
    notes: list[str] = field(default_factory=list)
    parts: list[dict[str, Any]] = field(default_factory=list)  # one per deduction: date, amount, due, paid_on, delay_days


@dataclass
class GroupOut:
    payee: PayeeIn
    section: str  # tag code
    applicability: str
    threshold_basis: str | None
    events: list[EventOut]
    flags: dict[str, Any] = field(default_factory=dict)

    @property
    def base_total(self) -> Decimal:
        return sum((e.event.base for e in self.events), ZERO)

    @property
    def deductible_total(self) -> Decimal:
        return sum((e.deductible_base for e in self.events), ZERO)

    @property
    def expected(self) -> Decimal:
        return sum((e.expected for e in self.events), ZERO)

    @property
    def deducted(self) -> Decimal:
        return sum((e.deducted for e in self.events), ZERO)


# ----------------------------------------------------------------------------------- pack tables
def _effective(row: dict[str, Any], on: date) -> bool:
    return row["effective_from"] <= on <= row["effective_to"]


def payee_type_of(deductee_type: str) -> str:
    """Individuals and HUFs are charged the lower 194C rate; every other deductee (and an unknown one) the other rate."""
    return "individual_huf" if deductee_type in ("individual", "huf") else "others"


def rate_for(p: Params, section: str, sub: str, deductee_type: str, on: date) -> Decimal | None:
    ptype = payee_type_of(deductee_type)
    rows = [r for r in p.rates if r["section"] == section and r["sub_clause"] == sub and _effective(r, on) and r["payee_type"] in (ptype, "any")]
    if not rows:
        return None
    exact = [r for r in rows if r["payee_type"] == ptype]
    return (exact or rows)[0]["rate_pct"]


def thresholds_for(p: Params, section: str, sub: str, on: date) -> list[dict[str, Any]]:
    return [r for r in p.thresholds if r["section"] == section and r["sub_clause"] == sub and _effective(r, on)]


def _exceeds(amount: Decimal, threshold: Decimal, comparison: str) -> bool:
    return amount >= threshold if comparison == "at_least" else amount > threshold


def due_date_of(p: Params, deducted_on: date) -> date:
    key = f"{deducted_on.month:02d}"
    rule = next((r for r in p.deposit_due if r["month"] == key), None) or next(r for r in p.deposit_due if r["month"] == "other")
    y, m = deducted_on.year, deducted_on.month + rule["due_month_offset"]
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return date(y, m, min(rule["due_day"], calendar.monthrange(y, m)[1]))


def months_between(start: date, end: date) -> int:
    """Months or part of a month from ``start`` to ``end`` (a part month counts as a full month); 0 when ``end`` is not after ``start``."""
    if end <= start:
        return 0
    n = (end.year - start.year) * 12 + (end.month - start.month)
    return n + (1 if end.day > start.day else 0) if n or end.day > start.day else 0


# ----------------------------------------------------------------------------------- one payee and section
def compute_group(payee: PayeeIn, section_tag: str, events: list[EventIn], p: Params, *, gate_blocked: bool, buyer_test_passed: bool = True,
                  late_deductions: list[tuple[date, Decimal]] | None = None, final: bool = True) -> GroupOut:
    """Thresholds, rates and expected tax for one payee under one section tag.

    ``late_deductions``: tax booked later by a journal against the payee (no expense line); it is attached to the events with a shortfall, oldest first."""
    section, sub = split_tag(section_tag)
    events = sorted(events, key=lambda e: (e.day, e.idx))
    outs = [EventOut(e) for e in events]
    flags: dict[str, Any] = {"pan_missing": not payee.pan_valid, "lower_certificate": payee.lower_certificate, "transporter_declared": payee.declaration_received and payee.is_transporter,
                             "allocation_estimated": any(e.allocation_estimated for e in events), "payee_unidentified": not payee.known}

    if section == "195":
        for o in outs:
            o.notes.append("payment to a non-resident: rate depends on the Act or the treaty and is not computed here")
            o.deducted = sum((a for _d, a in o.event.deductions), ZERO)
        return GroupOut(payee, section_tag, "overseas_review", None, outs, flags)
    if gate_blocked and section in GATED_SECTIONS:
        for o in outs:
            o.deducted = sum((a for _d, a in o.event.deductions), ZERO)
            o.notes.append("the client is an individual or HUF below the turnover limit: this section does not apply to the client")
        return GroupOut(payee, section_tag, "not_applicable_entity", None, outs, flags)
    if section == "194Q" and not buyer_test_passed:
        for o in outs:
            o.deducted = sum((a for _d, a in o.event.deductions), ZERO)
            o.notes.append("the buyer's turnover in the preceding year does not exceed the limit: 194Q does not apply")
        return GroupOut(payee, section_tag, "not_applicable_entity", None, outs, flags)

    # ---- thresholds: which part of each event is deductible
    rows_by_basis: dict[str, list[dict[str, Any]]] = {}
    for o in outs:
        for r in thresholds_for(p, section, sub, o.event.day):
            rows_by_basis.setdefault(r["basis"], [])
            if r not in rows_by_basis[r["basis"]]:
                rows_by_basis[r["basis"]].append(r)
    if section == "194A" and payee.payee_category in p.threshold_194a:  # a recorded category replaces the default threshold
        rows_by_basis = {b: [{**r, "amount": p.threshold_194a[payee.payee_category]} if b == "aggregate_fy" else r for r in rows] for b, rows in rows_by_basis.items()}
        flags["threshold_category"] = payee.payee_category
    deductible_flags = [not rows_by_basis for _ in outs]  # no threshold in the pack: every payment
    bases_used = sorted(rows_by_basis)
    for r in rows_by_basis.get("single", []):
        for i, o in enumerate(outs):
            if _exceeds(o.event.base, r["amount"], r["comparison"]):
                deductible_flags[i] = True
    for r in rows_by_basis.get("aggregate_fy", []):
        total = ZERO
        for i, o in enumerate(outs):
            total += o.event.base
            if _exceeds(total, r["amount"], r["comparison"]):
                for j in range(i + 1):  # once the aggregate crosses, the whole aggregate to date is deductible
                    deductible_flags[j] = True
                for j in range(i + 1, len(outs)):
                    deductible_flags[j] = True
                break
    for r in rows_by_basis.get("per_month", []):
        by_month: dict[tuple[int, int], list[int]] = {}
        for i, o in enumerate(outs):
            by_month.setdefault((o.event.day.year, o.event.day.month), []).append(i)
        for idxs in by_month.values():
            if _exceeds(sum((outs[i].event.base for i in idxs), ZERO), r["amount"], r["comparison"]):
                for i in idxs:
                    deductible_flags[i] = True
    for i, o in enumerate(outs):
        o.deductible_base = o.event.base if deductible_flags[i] else ZERO
    for r in rows_by_basis.get("per_seller_fy", []):  # 194Q: tax only on the part above the threshold
        before = ZERO
        for o in outs:
            after = before + o.event.base
            o.deductible_base = max(ZERO, after - max(before, r["amount"])) if _exceeds(after, r["amount"], r["comparison"]) else ZERO
            before = after

    # ---- rate, expected tax
    nil = payee.is_transporter and payee.declaration_received and section == "194C"
    for o in outs:
        rate = rate_for(p, section, sub, payee.deductee_type, o.event.day)
        if rate is None:
            o.notes.append("no rate in the rule pack for this section on the event date")
            rate = ZERO
        if nil:
            rate = ZERO
            o.notes.append("transporter with a PAN and a declaration: no deduction (Sec 194C(6))")
        elif not payee.pan_valid and rate > 0:
            rate = max(rate * 2, p.floor_rate_206aa)
            o.notes.append("no valid PAN: Sec 206AA rate")
        o.rate_pct = rate
        o.expected = q(o.deductible_base * rate / 100)
        o.deducted = sum((a for _d, a in o.event.deductions), ZERO)

    # ---- tax booked later by a journal: oldest shortfall first; what is left over goes to the next section of the payee, or (``final``) stays as an excess
    leftover: list[tuple[date, Decimal]] = []
    for d, amount in sorted(late_deductions or []):
        left = amount
        for o in outs:
            gap = o.expected - o.deducted
            if left > 0 and gap > 0:
                take = min(gap, left)
                o.event.deductions.append((d, take))
                o.deducted += take
                o.notes.append(f"{take} deducted later by a journal on {d.isoformat()}")
                left -= take
        if left > 0:
            leftover.append((d, left))
    if final and leftover and outs:
        for d, left in leftover:
            outs[-1].event.deductions.append((d, left))
            outs[-1].deducted += left
        flags["allocation_estimated"] = True
        leftover = []
    if late_deductions is not None:
        late_deductions[:] = leftover

    applicability = "nil_declared" if nil else "applicable" if any(o.deductible_base > 0 for o in outs) else "below_threshold"
    return GroupOut(payee, section_tag, applicability, ",".join(bases_used) or None, outs, flags)


# ----------------------------------------------------------------------------------- deposits, interest, leads
@dataclass
class Deposit:
    paid_on: date
    amount: Decimal
    source: str  # books | input
    challan_no: str | None = None
    section: str | None = None
    month: str | None = None


def allocate_deposits(groups: list[GroupOut], deposits: list[Deposit], p: Params) -> list[dict[str, Any]]:
    """FIFO: deposits (oldest first) cover the deductions (oldest first). Each deduction part gets its due date, the date it was fully covered and the delay.

    Section and challan are NOT used to pair a deposit with a deduction (a challan covers many sections); ``Deposit.section`` is shown only."""
    parts: list[dict[str, Any]] = []
    for g in groups:
        for o in g.events:
            for d, a in sorted(o.event.deductions):
                part = {"group": g, "event": o, "date": d, "amount": a, "due": due_date_of(p, d), "paid_on": None, "covered": ZERO, "delay_days": None}
                o.parts.append(part)
                parts.append(part)
    parts.sort(key=lambda x: (x["date"], x["event"].event.idx))
    queue = [[dep, dep.amount] for dep in sorted(deposits, key=lambda d: d.paid_on)]
    out_rows = {id(dep): {"deposit": dep, "applied": []} for dep, _ in queue}
    qi = 0
    for part in parts:
        need = part["amount"]
        while need > 0 and qi < len(queue):
            dep, left = queue[qi]
            take = min(need, left)
            queue[qi][1] -= take
            need -= take
            part["covered"] += take
            part["paid_on"] = dep.paid_on  # the date that completes the cover
            out_rows[id(dep)]["applied"].append({"deduction_month": f"{part['date'].year:04d}-{part['date'].month:02d}", "amount": str(take)})
            if queue[qi][1] <= 0:
                qi += 1
        if part["covered"] < part["amount"]:
            part["paid_on"] = None
        elif part["paid_on"] is not None:
            part["delay_days"] = max(0, (part["paid_on"] - part["due"]).days)
    return list(out_rows.values())


def interest_and_leads(g: GroupOut, p: Params, *, fy_end: date, return_due: date) -> dict[str, Decimal]:
    """Estimated 201(1A) interest and the 40(a) lead for one payee and section (both labelled estimates by the caller)."""
    i_not_deducted = i_not_paid = lead_base = ZERO
    for o in g.events:
        ev = o.event
        if o.expected <= 0:
            continue
        short = max(ZERO, o.expected - o.deducted)
        if short > 0:
            i_not_deducted += short * p.interest_not_deducted_pct / 100 * months_between(ev.day, fy_end)
            if o.deducted == 0:  # Sec 40(a)(ia) is about NON-deduction (and non-deposit): a short deduction is a separate review, not part of the lead (CA reviewer)
                lead_base += o.deductible_base
        for part in o.parts:
            if part["date"] > ev.day:  # deducted later than the event: interest for the gap at the not-deducted rate
                i_not_deducted += part["amount"] * p.interest_not_deducted_pct / 100 * months_between(ev.day, part["date"])
            late = part["paid_on"] is None or part["paid_on"] > part["due"]
            if late:
                until = part["paid_on"] or fy_end
                i_not_paid += part["amount"] * p.interest_not_paid_pct / 100 * months_between(part["date"], until)
            if part["paid_on"] is None or part["paid_on"] > return_due:
                lead_base += ev.base * min(Decimal(1), part["amount"] / o.expected)
    lead_pct = p.disallow_i_pct if g.section.startswith("195") else p.disallow_ia_pct
    return {"interest": q(i_not_deducted + i_not_paid), "interest_not_deducted": q(i_not_deducted), "interest_not_paid": q(i_not_paid),
            "lead_base": q(lead_base), "lead_amount": q(lead_base * lead_pct / 100)}


def implied_undeducted_base(g: GroupOut) -> Decimal:
    """For a SHORT deduction (some tax deducted, less than expected): the shortfall in tax divided by the rate, the base on which no tax was deducted (shown for the auditor's review)."""
    total = ZERO
    for o in g.events:
        gap = o.expected - o.deducted
        if o.deducted > 0 and gap > SHORT_TOLERANCE and o.rate_pct:
            total += gap * 100 / o.rate_pct
    return q(total)


def short_and_excess(g: GroupOut) -> tuple[Decimal, Decimal, Decimal]:
    """(short, not deducted at all, excess) in tax, for the group (beyond the tolerance)."""
    short = not_deducted = excess = ZERO
    for o in g.events:
        gap = o.expected - o.deducted
        if gap > SHORT_TOLERANCE:
            if o.deducted == 0:
                not_deducted += gap
            else:
                short += gap
        elif gap < -SHORT_TOLERANCE:
            excess += -gap
    return q(short), q(not_deducted), q(excess)
