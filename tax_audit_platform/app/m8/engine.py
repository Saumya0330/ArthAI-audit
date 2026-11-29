"""Financial-statement engine (M8 section 6). PURE: ledger balances, accepted adjustments and settings in, statement lines out.

Sign convention: ``net`` is Dr - Cr (debit positive), as everywhere else. A presented amount is ``sign * net`` with sign +1 for
asset / expense heads and -1 for equity / liability / income heads, so every line reads in its natural direction.
The books are never changed: adjustments, regroupings and the closing-stock input create PRESENTATION entries only, each traceable
in ``components`` (the data behind the drill-down).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.m8.layout import (
    BALANCE_SHEET, FD_CURRENT_HEAD, FD_NON_CURRENT_HEAD, FD_SUBHEAD, INV_CHANGE_HEAD, MATURITY_PAIRS, PROFIT_AND_LOSS, UNMAPPED, LineDef,
)

ZERO = Decimal("0")
CENT = Decimal("0.01")
TRADE_PAYABLES, TRADE_RECEIVABLES = "BS.CL.TRADE_PAYABLES", "BS.CA.TRADE_RECEIVABLES"
CL_BORROWINGS, CL_OTHER, CA_LOANS = "BS.CL.BORROWINGS", "BS.CL.OTHER", "BS.CA.LOANS_ADVANCES"
INVENTORIES, CASH_BANK = "BS.CA.INVENTORIES", "BS.CA.CASH_BANK"
MSE_STATUSES = ("micro", "small")
ROUND_STEP = {"rupees": Decimal("1"), "hundreds": Decimal("100"), "thousands": Decimal("1000"), "lakhs": Decimal("100000")}


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def round_presentation(x: Decimal, mode: str) -> Decimal:
    """Nearest multiple of the unit (rupee, hundred, thousand, lakh), half up. Presentation only."""
    step = ROUND_STEP[mode]
    return ((x / step).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * step).quantize(CENT)


@dataclass(frozen=True)
class HeadInfo:
    code: str
    label: str
    statement: str  # BS | PL
    nature: str  # equity | liability | asset | income | expense
    parent: str | None = None

    @property
    def sign(self) -> int:
        return 1 if self.nature in ("asset", "expense") else -1


@dataclass(frozen=True)
class Led:
    """A ledger as the statements see it (after mapping and adjustments)."""

    key: str
    name: str
    head: str | None
    subhead: str | None
    tags: frozenset[str]
    party: dict[str, Any] | None
    member_id: Any
    basis: str | None
    portion: Decimal | None
    net: Decimal
    opening_net: Decimal = ZERO
    moved: bool = False  # the ledger has movement in the year
    ledger_id: Any = None
    source: str = "ledger"  # ledger | adjustment | system
    adjustments: tuple[int, ...] = ()


@dataclass
class Adj:
    no: int
    type: str
    lines: list[dict[str, Any]]  # {ledger_key | head_code, debit, credit}


@dataclass
class Placed:
    led: Led
    head: str
    net: Decimal
    reasons: list[str] = field(default_factory=list)
    bucket: str | None = None  # 'MSE' | 'OTHERS' for trade payables


@dataclass
class Presented:
    placed: list[Placed]
    head_net: dict[str, Decimal]
    mse_net: Decimal
    others_net: Decimal
    events: list[dict[str, Any]]
    basis_missing: list[dict[str, Any]]
    mse_unknown: list[dict[str, Any]]


# ----------------------------------------------------------------------------------- adjusted ledgers
def apply_adjustments(leds: list[Led], adjustments: list[Adj], heads: dict[str, HeadInfo]) -> tuple[list[Led], list[dict[str, Any]]]:
    """Accepted adjustments move ledger balances (``ledger_key``) or head totals (``head_code``, as a pseudo ledger)."""
    by_key = {l.key: l for l in leds}
    extra: list[Led] = []
    trace: list[dict[str, Any]] = []
    for adj in sorted(adjustments, key=lambda a: a.no):
        for ln in adj.lines:
            delta = Decimal(str(ln.get("debit") or 0)) - Decimal(str(ln.get("credit") or 0))
            if delta == 0:
                continue
            if ln.get("ledger_key"):
                key = ln["ledger_key"]
                base = by_key.get(key) or Led(key, key, None, None, frozenset(), None, None, None, None, ZERO, source="adjustment")
                by_key[key] = replace(base, net=base.net + delta, adjustments=base.adjustments + (adj.no,))
                trace.append({"adj_no": adj.no, "ledger_key": key, "amount": str(delta)})
            else:
                head = ln["head_code"]
                extra.append(Led(f"adj:{adj.no}:{head}:{len(extra)}", f"Adjustment {adj.no} ({heads[head].label if head in heads else head})", head, None, frozenset(), None,
                                 None, None, None, delta, source="adjustment", adjustments=(adj.no,)))
                trace.append({"adj_no": adj.no, "head_code": head, "amount": str(delta)})
    return sorted(by_key.values(), key=lambda l: l.key) + extra, trace


def apply_current_tax(leds: list[Led], amount: Decimal) -> tuple[list[Led], dict[str, Any]]:
    """``fs.current_tax``: presented as a provision only when the books carry no tax expense."""
    booked = sum((l.net for l in leds if l.head == "PL.TAX"), ZERO)
    if amount <= 0:
        return leds, {"applied": False, "reason": "no current tax entered"}
    if booked != 0:
        return leds, {"applied": False, "reason": "tax expense is already booked; the entered amount was not added"}
    return leds + [Led("sys:current_tax_expense", "Provision for current tax (system adjustment)", "PL.TAX", None, frozenset(), None, None, None, None, amount, source="system"),
                   Led("sys:current_tax_provision", "Provision for current tax (system adjustment)", "BS.CL.PROVISIONS", None, frozenset({"provision"}), None, None, None, None, -amount,
                       source="system")], {"applied": True, "amount": str(amount)}


def apply_closing_stock(leds: list[Led], closing_input: Decimal | None) -> tuple[list[Led], dict[str, Any]]:
    """M8 section 6.1 step 3: stock ledgers WITH movement are used as booked; otherwise the closing stock input replaces the ledger
    balance and the difference is booked to 'changes in inventories' (opening less closing)."""
    stock = [l for l in leds if l.head == INVENTORIES]
    book_net, opening = sum((l.net for l in stock), ZERO), sum((l.opening_net for l in stock), ZERO)
    if not stock and closing_input is None:
        return leds, {"mode": "none", "opening": str(ZERO), "closing": str(ZERO)}
    if any(l.moved for l in stock):
        return leds, {"mode": "ledger", "opening": str(opening), "closing": str(book_net),
                      "note": "Stock is booked by journal: the ledger balance is used and the matching entries sit in the mapped profit and loss ledgers, so changes in inventories is not computed again."}
    if closing_input is None:
        return leds, {"mode": "missing", "opening": str(opening), "closing": str(book_net)}
    delta = closing_input - book_net
    added = [Led("sys:closing_stock", "Closing stock (engagement input)", INVENTORIES, None, frozenset({"stock"}), None, None, None, None, delta, source="system"),
            Led("sys:inventory_change", "Changes in inventories (opening less closing)", INV_CHANGE_HEAD, None, frozenset(), None, None, None, None, -delta, source="system")]
    return leds + added, {"mode": "input", "opening": str(opening), "closing": str(closing_input), "change_in_inventories": str(opening - closing_input)}


# ----------------------------------------------------------------------------------- presentation rules (M8 section 6.3)
def present(leds: list[Led]) -> Presented:
    placed: list[Placed] = []
    events: list[dict[str, Any]] = []
    basis_missing: list[dict[str, Any]] = []
    mse_unknown: list[dict[str, Any]] = []

    def event(kind: str, led: Led, frm: str, to: str, amount: Decimal) -> None:
        events.append({"type": kind, "ledger_key": led.key, "ledger": led.name, "from_head": frm, "to_head": to, "net": str(amount)})

    for led in leds:
        if led.net == 0:
            continue
        head = led.head or UNMAPPED
        net = led.net
        pieces: list[tuple[str, Decimal, list[str]]] = []
        if head == CASH_BANK and net < 0 and "bank" in led.tags:
            pieces.append((CL_BORROWINGS, net, ["bank balance is a credit: shown as a borrowing"]))
            event("bank_credit", led, head, CL_BORROWINGS, net)
        elif head == TRADE_RECEIVABLES and net < 0:
            pieces.append((CL_OTHER, net, ["debtor with a credit balance: advance from customer (not netted)"]))
            event("debtor_credit", led, head, CL_OTHER, net)
        elif head == TRADE_PAYABLES and net > 0:
            pieces.append((CA_LOANS, net, ["creditor with a debit balance: advance to supplier (not netted)"]))
            event("creditor_debit", led, head, CA_LOANS, net)
        else:
            moved = False
            for nc, c in MATURITY_PAIRS:
                if head in (nc, c):
                    moved = True
                    pieces += _maturity(led, head, nc, c, net, basis_missing, event)
                    break
            if not moved and led.subhead == FD_SUBHEAD and head == CASH_BANK:
                pieces += _maturity(led, head, FD_NON_CURRENT_HEAD, FD_CURRENT_HEAD, net, basis_missing, event)
                moved = True
            if not moved:
                pieces.append((head, net, []))
        for h, n, reasons in pieces:
            p = Placed(led, h, n, reasons)
            if h == TRADE_PAYABLES:
                status = (led.party or {}).get("msme_status", "unknown")
                p.bucket = "MSE" if status in MSE_STATUSES else "OTHERS"
                if status == "unknown":
                    mse_unknown.append({"ledger_key": led.key, "ledger": led.name, "amount": str(-n)})
            placed.append(p)

    head_net: dict[str, Decimal] = {}
    for p in placed:
        head_net[p.head] = head_net.get(p.head, ZERO) + p.net
    mse = sum((p.net for p in placed if p.bucket == "MSE"), ZERO)
    others = sum((p.net for p in placed if p.bucket == "OTHERS"), ZERO)
    return Presented(placed, head_net, mse, others, events, basis_missing, mse_unknown)


def _maturity(led: Led, head: str, nc: str, c: str, net: Decimal, missing: list, event) -> list[tuple[str, Decimal, list[str]]]:
    basis = led.basis
    if basis is None:
        missing.append({"ledger_key": led.key, "ledger": led.name, "head": head, "amount": str(abs(net))})
        return [(head, net, [])]
    if basis == "all_current":
        if head != c:
            event("maturity", led, head, c, net)
        return [(c, net, ["maturity basis: all current"])]
    if basis == "all_non_current":
        if head != nc:
            event("maturity", led, head, nc, net)
        return [(nc, net, ["maturity basis: all non-current"])]
    portion = min(led.portion or ZERO, abs(net))  # split: the current portion moves to the current head
    cur_net = portion if net > 0 else -portion
    event("maturity", led, nc, c, cur_net)
    out = []
    if net - cur_net != 0:
        out.append((nc, net - cur_net, ["maturity basis: non-current part"]))
    if cur_net != 0:
        out.append((c, cur_net, ["maturity basis: current portion"]))
    return out


# ----------------------------------------------------------------------------------- statements
@dataclass
class LineValue:
    line: LineDef
    amount: Decimal
    previous: Decimal | None
    components: list[dict[str, Any]]


@dataclass
class Statements:
    lines: list[tuple[str, LineValue]]  # (statement 'BS'|'PL', value) in display order
    pat: Decimal
    pat_previous: Decimal | None
    totals: dict[str, Decimal]
    previous_totals: dict[str, Decimal] | None


def head_sign(code: str, heads: dict[str, HeadInfo]) -> int:
    return heads[code].sign if code in heads else 1  # SYS.* / UNMAPPED: assets


def evaluate(layout: tuple[LineDef, ...], pres: Presented, heads: dict[str, HeadInfo], pat: Decimal | None) -> dict[str, Decimal]:
    by_code = {l.code: l for l in layout}
    memo: dict[str, Decimal] = {}

    def val(code: str) -> Decimal:
        if code in memo:
            return memo[code]
        d = by_code.get(code)
        if d is None:  # a head line referenced by the owners' funds sum, e.g. EQ.DRAWINGS
            d = by_code[code]
        if d.kind == "header":
            out = ZERO
        elif d.kind == "head":
            out = sum((head_sign(h, heads) * pres.head_net.get(h, ZERO) for h in d.heads), ZERO)
        elif d.kind == "sub":
            out = -(pres.mse_net if code.endswith(".MSE") else pres.others_net)
        elif d.kind == "special":
            if code == "BS.OF.PROFIT":
                out = pat if pat is not None else ZERO
            elif code == "PL.INV_CHANGE":
                out = pres.head_net.get(INV_CHANGE_HEAD, ZERO)
            else:
                raise KeyError(code)
        else:  # sum
            out = sum((val(c) for c in d.children), ZERO) - sum((val(c) for c in d.minus), ZERO)
        memo[code] = out
        return out

    for d in layout:
        val(d.code)
    return memo


def build_statements(cur: Presented, prev: Presented | None, heads: dict[str, HeadInfo], business_type: str) -> Statements:
    pl_cur = evaluate(PROFIT_AND_LOSS, cur, heads, None)
    pl_prev = evaluate(PROFIT_AND_LOSS, prev, heads, None) if prev else None
    pat, pat_prev = pl_cur["PL.PAT"], (pl_prev["PL.PAT"] if pl_prev else None)
    bs_cur = evaluate(BALANCE_SHEET, cur, heads, pat)
    bs_prev = evaluate(BALANCE_SHEET, prev, heads, pat_prev) if prev else None

    def comps(pres: Presented, d: LineDef) -> list[dict[str, Any]]:
        out = []
        for p in pres.placed:
            if (d.kind == "head" and p.head in d.heads) or (d.kind == "sub" and p.head == TRADE_PAYABLES and p.bucket == d.code.rsplit(".", 1)[1]):
                out.append({"ledger_key": p.led.key, "ledger": p.led.name, "head": p.head, "amount": str(head_sign(p.head, heads) * p.net), "source": p.led.source,
                            "adjustments": list(p.led.adjustments), "reasons": p.reasons})
        return out

    always_pl = {"PL.REV_OPS"}
    if business_type in ("manufacturing", "mixed"):
        always_pl.add("PL.MATERIALS")
    if business_type in ("trading", "mixed"):
        always_pl.add("PL.PURCHASES")
    lines: list[tuple[str, LineValue]] = []
    for statement, layout, now, before in (("BS", BALANCE_SHEET, bs_cur, bs_prev), ("PL", PROFIT_AND_LOSS, pl_cur, pl_prev)):
        for d in layout:
            a, b = now[d.code], (before[d.code] if before else None)
            if d.kind == "header":
                lines.append((statement, LineValue(d, ZERO, None, [])))
                continue
            shown = d.always or d.is_total or a != 0 or (b or ZERO) != 0 or d.code in always_pl
            if d.kind == "sub":
                shown = a != 0 or (b or ZERO) != 0
            if shown:
                lines.append((statement, LineValue(d, a, b, comps(cur, d) if d.kind in ("head", "sub") else [])))
    totals = {k: v for k, v in {**bs_cur, **pl_cur}.items()}
    ptotals = {k: v for k, v in {**(bs_prev or {}), **(pl_prev or {})}.items()} if prev else None
    return Statements(lines, pat, pat_prev, totals, ptotals)


def rounded_lines(stmts: Statements, mode: str) -> list[dict[str, Any]]:
    """Presentation layer: each line rounded from its own unrounded value; any difference between a rounded total and the sum of the
    rounded lines that make it up is carried by a dedicated 'Rounding difference' line (never forced into a ledger)."""
    out = []
    by_code = {v.line.code: v for _s, v in stmts.lines}
    for statement, v in stmts.lines:
        out.append({"statement": statement, "value": v, "rounded": round_presentation(v.amount, mode),
                    "rounded_previous": round_presentation(v.previous, mode) if v.previous is not None else None})
    diffs = {}
    for statement, v in stmts.lines:
        d = v.line
        if d.kind == "sum" and d.is_total and d.children and statement == "BS":
            parts = [by_code[c] for c in d.children if c in by_code and by_code[c].line.kind == "sum"]
            if parts:
                diffs[d.code] = round_presentation(v.amount, mode) - sum((round_presentation(p.amount, mode) for p in parts), ZERO)
    return out, diffs  # type: ignore[return-value]
