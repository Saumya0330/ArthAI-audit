"""Computed clauses of Form 3CD (M11 section 6.4 onwards): depreciation (18), employee contributions (20(b)), Sec 40(b) (21(c)), MSME (22), Sec 41 (25), Sec 43B and 43B(h) (26),
and loans (31(a) to (c)). The arithmetic is in pure functions at the top; the providers at the bottom read the books and the engagement inputs. Facts the books do not hold are
engagement inputs (pack 1.10.0); a missing input is shown as ``needs_input``, never as zero. Every disallowance figure is an ESTIMATE for the auditor to confirm."""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.m8.stage import table_rows
from app.m11 import providers as P
from app.m11.catalogue import Clause
from app.m11.providers import Assembly, Resolved, provider

ZERO = Decimal("0")
CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def money(x: Decimal | None) -> str | None:
    """Two decimal places, always (the form shows rupees and paise)."""
    return None if x is None else str(q(x))


def dec(x: Any) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x or 0))


def parse_day(text: Any) -> date | None:
    if isinstance(text, date):
        return text
    text = (text or "").strip() if isinstance(text, str) else ""
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


# ----------------------------------------------------------------------------------- clause 18: depreciation (Sec 32, Appendix I)
def depreciation_rows(blocks: list[dict[str, Any]], pack_rates: list[dict[str, Any]], half_factor_pct: Decimal) -> tuple[list[dict[str, Any]], list[str]]:
    """Per block: depreciation = rate x (opening WDV - deductions + additions used 180 days or more) + half rate x additions used for less than 180 days.
    When the deductions exceed the block (WDV and additions), no depreciation is allowed and the excess is a short-term capital gain for the auditor (Sec 50), shown as a flag."""
    by_code = {r["block"]: dec(r["rate_pct"]) for r in pack_rates}
    out: list[dict[str, Any]] = []
    problems: list[str] = []
    for b in blocks:
        code = (b.get("block") or "").strip()
        stated = dec(b.get("rate_pct"))
        rate = stated if stated > 0 else by_code.get(code)
        if rate is None:
            problems.append(f"block '{code}' is not a common block and has no rate: enter rate_pct")
            continue
        opening, add_ge, add_lt, ded, extra = (dec(b.get(k)) for k in ("opening_wdv", "additions_180_days_or_more", "additions_under_180_days", "deductions", "additional_depreciation"))
        base = opening + add_ge + add_lt - ded
        flags = []
        if base < 0:
            flags.append("deductions exceed the block: short-term capital gain (Sec 50) for the auditor to compute")
            dep = ZERO
        else:
            full_base = max(ZERO, opening - ded + add_ge)
            dep = q(full_base * rate / HUNDRED + add_lt * rate / HUNDRED * half_factor_pct / HUNDRED)
            if dep > base:
                dep = q(base)
        closing = q(opening + add_ge + add_lt - ded - dep - extra) if base >= 0 else ZERO
        out.append({"block": code, "description": b.get("description") or code, "rate_pct": str(rate), "opening_wdv": money(opening), "additions_180_days_or_more": money(add_ge), "additions_under_180_days": money(add_lt),
                    "deductions": money(ded), "depreciation": money(dep), "additional_depreciation": money(extra), "total_depreciation": money(dep + extra), "closing_wdv": money(closing), "flags": flags})
    return out, problems


# ----------------------------------------------------------------------------------- clause 20(b): employee contributions (Sec 36(1)(va))
def due_date_for(month: str, day: int) -> date | None:
    try:
        y, m = (int(x) for x in month.split("-"))
    except ValueError:
        return None
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return date(y, m, min(day, monthrange(y, m)[1]))


def deposit_rows(rows: list[dict[str, Any]], pf_day: int, esi_day: int) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        due = parse_day(r.get("due_date")) or due_date_for(r.get("month") or "", esi_day if r.get("fund") == "esi" else pf_day)
        paid = parse_day(r.get("deposited_on"))
        amount = dec(r.get("amount_deducted"))
        in_time = paid is not None and due is not None and paid <= due
        out.append({"fund": r.get("fund"), "month": r.get("month"), "amount_deducted": money(amount), "due_date": due.isoformat() if due else None, "deposited_on": paid.isoformat() if paid else None,
                    "in_time": in_time, "delay_days": (paid - due).days if paid and due and paid > due else 0, "inadmissible": money(ZERO if in_time else amount)})
    return out


# ----------------------------------------------------------------------------------- clause 21(c): Sec 40(b)
def remuneration_cap(book_profit: Decimal, slab1: Decimal, loss_floor: Decimal, pct1: Decimal, pct2: Decimal) -> Decimal:
    """First slab: the higher of the floor and pct1 of book profit (up to the slab); balance at pct2."""
    first = max(loss_floor, pct1 / HUNDRED * min(max(book_profit, ZERO), slab1))
    return q(first + max(book_profit - slab1, ZERO) * pct2 / HUNDRED)


# ----------------------------------------------------------------------------------- Sec 43B(h): payables to micro and small enterprises
@dataclass
class PayableBill:
    day: date
    amount: Decimal
    paid: Decimal = ZERO
    paid_on: date | None = None
    opening: bool = False
    name: str | None = None


def fifo_payables(opening_credit: Decimal, events: list[tuple[date, Decimal, Decimal]], fy_start: date) -> list[PayableBill]:
    """events: (day, credit, debit) in date order. Credits create bills; debits pay the oldest bill first (an estimate: the bill reference is not used).
    An opening credit balance is a bill dated the day before the year (its true date is not in the books)."""
    bills: list[PayableBill] = [PayableBill(fy_start - timedelta(days=1), opening_credit, opening=True)] if opening_credit > 0 else []
    for day, credit, debit in events:
        if credit > 0:
            bills.append(PayableBill(day, credit))
        left = debit
        for b in bills:
            if left <= 0:
                break
            room = b.amount - b.paid
            if room <= 0:
                continue
            take = min(room, left)
            b.paid += take
            left -= take
            b.paid_on = day if b.paid >= b.amount else b.paid_on
    return bills


def reference_payables(opening_credit: Decimal, events: list[tuple[date, Decimal, Decimal, tuple]], fy_start: date) -> tuple[list[PayableBill], str]:
    """events: (day, credit, debit, bills) with bills = ((name, bill_type, amount), ...). A new reference creates a named bill; an against-reference payment settles that bill; whatever has no
    reference is settled oldest first. Returns the bills and the basis: 'bill_reference' when any reference was used, else 'fifo_estimate'."""
    if not any(e[3] for e in events):
        return fifo_payables(opening_credit, [(d, c, db) for d, c, db, _ in events], fy_start), "fifo_estimate"
    bills: list[PayableBill] = [PayableBill(fy_start - timedelta(days=1), opening_credit, opening=True)] if opening_credit > 0 else []
    by_name: dict[str, PayableBill] = {}

    def settle(target: PayableBill, amount: Decimal, day: date) -> Decimal:
        take = min(target.amount - target.paid, amount)
        if take > 0:
            target.paid += take
            target.paid_on = day if target.paid >= target.amount else target.paid_on
        return amount - max(take, ZERO)

    for day, credit, debit, refs in events:
        named = ZERO
        for name, kind, amount in refs:
            if kind == "new_ref" and credit > 0:
                b = PayableBill(day, amount, name=name)
                bills.append(b)
                by_name[name] = b
                named += amount
        if credit - named > 0:
            bills.append(PayableBill(day, credit - named))
        left = debit
        for name, kind, amount in refs:
            if kind == "against_ref" and debit > 0:
                target = by_name.get(name)
                if target is None:
                    target = next((b for b in bills if b.opening and b.paid < b.amount), None)
                if target is not None:
                    left -= amount - settle(target, amount, day)
        for b in bills:
            if left <= 0:
                break
            left = settle(b, left, day)
    return bills, "bill_reference"


def limit_days(vendor: dict[str, Any], with_agreement: int, without_agreement: int) -> int:
    if vendor.get("written_agreement") == "yes":
        agreed = int(vendor.get("agreed_days") or 0)
        return min(agreed, with_agreement) if agreed > 0 else with_agreement
    return without_agreement


# ----------------------------------------------------------------------------------- shared reading of the books
async def books_of(a: Assembly):
    from app.m6 import helpers  # noqa: PLC0415

    b = getattr(a.ctx.population, "_m6_books", None)
    if b is None:
        b = await helpers.load_books(a.db, a.ctx.snapshot_id, await a.ctx.mapping.entries(), a.engagement.fy_start)
        a.ctx.population._m6_books = b  # type: ignore[attr-defined]
    return b


def net_by_ledger(books) -> dict[Any, tuple[Decimal, Decimal]]:
    """ledger id -> (debits in the year, credits in the year)."""
    out: dict[Any, list[Decimal]] = {}
    for v in books.vouchers:
        for ln in v.lines:
            d = out.setdefault(ln.ledger.id, [ZERO, ZERO])
            d[0] += ln.debit
            d[1] += ln.credit
    return {k: (v[0], v[1]) for k, v in out.items()}


def work(a: Assembly, table: str, rows: list[dict[str, Any]]) -> None:
    a.cache.setdefault("work", {})[table] = rows


def issue(rule: str, key: str, title: str, detail: str, amount: Decimal | None, severity: str = "high") -> dict[str, Any]:
    return {"rule": rule, "key": key, "title": title, "detail": detail, "amount": money(amount), "severity": severity}


def inputs_of(a: Assembly, key: str) -> list[dict[str, Any]]:
    return table_rows(a.ctx.inputs.get(key, []))


# ----------------------------------------------------------------------------------- providers
@provider("m11.depreciation")
async def depreciation(a: Assembly, c: Clause) -> Resolved:
    blocks = inputs_of(a, "c18.blocks")
    books = await books_of(a)
    book_dep = ZERO
    dep_ids = {lid for lid, l in books.ledgers.items() if "depreciation" in l.tags}
    totals = net_by_ledger(books)
    for lid in dep_ids:
        d, cr = totals.get(lid, (ZERO, ZERO))
        book_dep += d - cr
    if not blocks:
        return Resolved(None, "needs_input", "no depreciation blocks are entered (input c18.blocks): the opening written down value and the additions of each block come from the fixed asset register, they are never taken as zero",
                        {"source": "input c18.blocks", "books_depreciation": money(book_dep) if dep_ids else None}, {})
    rows, problems = depreciation_rows(blocks, a.ctx.params.get("dep.rates"), a.ctx.params.get("dep.half_rate_factor_pct"))
    total_dep = sum((dec(r["total_depreciation"]) for r in rows), ZERO)
    work(a, "m11_depreciation_block", rows)
    a.cache["dep_adjustment"] = {"tax": total_dep, "book": book_dep if dep_ids else None}
    issues = [issue("M11.DEP.NEGATIVE_BLOCK", f"block:{r['block']}", f"Block {r['block']}: deductions exceed the block", f"{r['block']}: {'; '.join(r['flags'])}. Requires auditor review.", dec(r["deductions"]), "medium")
              for r in rows if r["flags"]]
    note = "; ".join(problems) if problems else ("ESTIMATE from the entered blocks; book depreciation is " + (money(book_dep) if dep_ids else "not identified (no ledger is tagged depreciation)") + " and is not a check of the tax figure")
    return Resolved({"rows": rows, "total_depreciation": money(total_dep)}, "needs_input" if problems else "auto", note,
                    {"source": "input c18.blocks, pack dep.rates", "books_depreciation": money(book_dep) if dep_ids else None, "issues": issues}, {})


@provider("m11.employee_funds")
async def employee_funds(a: Assembly, c: Clause) -> Resolved:
    rows = inputs_of(a, "c20b.deposits")
    books = await books_of(a)
    tagged = {lid for lid, l in books.ledgers.items() if "sec36_1_va:employee_contribution" in l.tags}
    totals = net_by_ledger(books)
    booked = sum((totals.get(lid, (ZERO, ZERO))[1] - totals.get(lid, (ZERO, ZERO))[0] for lid in tagged), ZERO)
    if not rows:
        note = "no deposit rows are entered (input c20b.deposits)" + (f"; the ledgers tagged for employees' contributions show {booked} credited in the year" if tagged else "; no ledger is tagged for employees' contributions")
        return Resolved(c.default, "needs_input", note, {"source": "input c20b.deposits", "books_credited": money(booked) if tagged else None}, {})
    out = deposit_rows(rows, a.ctx.params.get("sec36_1_va.pf_due_day"), a.ctx.params.get("sec36_1_va.esi_due_day"))
    work(a, "m11_36_1_va_item", out)
    entered = sum((dec(r["amount_deducted"]) for r in out), ZERO)
    late = [r for r in out if not r["in_time"]]
    issues = [issue("M11.36_1_VA.LATE_DEPOSIT", f"{r['fund']}:{r['month']}", f"{(r['fund'] or '').upper()} contribution for {r['month']} not deposited by the due date",
                    f"{r['amount_deducted']} deducted from employees for {r['month']}: due {r['due_date']}, " + (f"deposited {r['deposited_on']}" if r["deposited_on"] else "not deposited") + ". Under Sec 36(1)(va) the sum is not allowed unless deposited by the due date under the "
                    "relevant law (not the return due date). Requires auditor review.", dec(r["amount_deducted"])) for r in late]
    mismatch = tagged and abs(booked - entered) > Decimal("1")
    note = (f"the entered deposits total {entered}; the tagged ledgers show {booked} credited in the year: reconcile" if mismatch else None)
    return Resolved({"rows": out, "total_deducted": money(entered), "inadmissible": money(sum((dec(r["inadmissible"]) for r in out), ZERO))}, "needs_input" if mismatch else "auto", note,
                    {"source": "input c20b.deposits, pack sec36_1_va.*", "books_credited": money(booked) if tagged else None, "issues": issues}, {})


@provider("m11.sec41")
async def sec41(a: Assembly, c: Clause) -> Resolved:
    rows = inputs_of(a, "c25.items")
    if not rows:
        return Resolved(c.default, "needs_input", "no Sec 41(1) item is entered (input c25.items); confirm that no liability was remitted, ceased or written back in the year", {"source": "input c25.items"}, {})
    out = [{"description": r.get("description"), "amount": money(dec(r.get("amount"))), "basis": r.get("basis")} for r in rows]
    total = sum((dec(r["amount"]) for r in out), ZERO)
    issues = [issue("M11.41_1.ITEM", f"item:{i}", f"Sec 41(1): {r['description']}", f"{r['amount']} remitted, ceased or recovered ({r['basis']}); chargeable as business income if it was allowed earlier. Requires auditor review.", dec(r["amount"]), "medium")
              for i, r in enumerate(out)]
    return Resolved({"rows": out, "total": money(total)}, "auto", None, {"source": "input c25.items", "issues": issues}, {})


async def _creditor_candidates(a: Assembly, known: set[str]) -> list[str]:
    from sqlalchemy import select  # noqa: PLC0415

    from app.models.m4 import M4PartyBalance  # noqa: PLC0415

    head = a.head("m4.party_balances")
    if head is None:
        return []
    rows = (await a.db.execute(select(M4PartyBalance.ledger_name, M4PartyBalance.closing_net).where(M4PartyBalance.audit_run_id == head.audit_run_id, M4PartyBalance.party_side == "payable")
                               .order_by(M4PartyBalance.ledger_name))).all()
    return [n for n, bal in rows if bal < 0 and n.casefold() not in known]


@provider("m11.msme")
async def msme(a: Assembly, c: Clause) -> Resolved:
    vendors = inputs_of(a, "c22.vendors")
    books = await books_of(a)
    by_name = {l.name.casefold(): l for l in books.ledgers.values()}
    unclassified = await _creditor_candidates(a, {(v.get("ledger") or "").casefold() for v in vendors})
    if not vendors:
        return Resolved(c.default, "needs_input", "no supplier is classified (input c22.vendors); only micro and small enterprises are tested, a trader is left out by default" + (f"; {len(unclassified)} creditor ledger(s) have a balance" if unclassified else ""),
                        {"source": "input c22.vendors", "unclassified_creditors": unclassified[:50]}, a.used("m4.party_balances"))
    wa, wo = a.ctx.params.get("msme.days_with_agreement"), a.ctx.params.get("msme.days_without_agreement")
    fy_end, rows, review, issues = a.engagement.fy_end, [], [], []
    for v in vendors:
        kind = v.get("enterprise_type")
        if kind not in ("micro", "small"):
            review.append({"ledger": v.get("ledger"), "reason": f"enterprise type '{kind}' is not tested (a trader or medium enterprise is outside Sec 43B(h) by default; confirm)"})
            continue
        led = by_name.get((v.get("ledger") or "").casefold())
        if led is None:
            review.append({"ledger": v.get("ledger"), "reason": "no ledger of this name in the books"})
            continue
        events = [(vch.day, ln.credit, ln.debit, tuple((b.name, b.bill_type, b.amount) for b in ln.bills)) for vch in books.vouchers for ln in vch.lines if ln.ledger.id == led.id]
        bills, matched_by = reference_payables(max(ZERO, -led.opening_net), events, a.engagement.fy_start)
        days = limit_days(v, wa, wo)
        dated = [b for b in bills if not b.opening]
        late_paid = sum((b.amount for b in dated if b.paid >= b.amount and b.paid_on and (b.paid_on - b.day).days > days), ZERO)
        unpaid_late = sum((b.amount - b.paid for b in dated if b.amount > b.paid and (fy_end - b.day).days > days), ZERO)
        opening_unpaid = sum((b.amount - b.paid for b in bills if b.opening and b.amount > b.paid), ZERO)
        basis = "a written agreement" + (f" ({v.get('agreed_days')} days)" if v.get("agreed_days") else "") if v.get("written_agreement") == "yes" else "no written agreement"
        row = {"ledger": led.name, "enterprise_type": kind, "udyam_no": v.get("udyam_no") or None, "limit_days": days, "basis": basis, "paid_after_limit_in_year": money(q(late_paid)), "outstanding_beyond_limit": money(q(unpaid_late)),
               "interest_section_23": money(dec(v.get("interest_section_23"))), "matched_by": matched_by, "opening_unpaid_bill_date_unknown": money(q(opening_unpaid)),
               "estimate": "payments are applied to bill references where the books have them, otherwise oldest bill first (FIFO estimate: verify bill-wise settlement)" if matched_by == "bill_reference" else "FIFO estimate: no bill references in the books; payments are applied oldest bill first, verify bill-wise settlement"}
        rows.append(row)
        if unpaid_late > 0:
            issues.append(issue("M11.43BH.UNPAID_BEYOND_LIMIT", f"vendor:{led.key}", f"Payable to {led.name} outstanding beyond {days} days",
                                f"{money(q(unpaid_late))} owed to {kind} enterprise '{led.name}' was unpaid at the year end beyond the {days} days allowed ({basis}): not deductible under Sec 43B(h) until paid (ESTIMATE). Requires auditor review.", q(unpaid_late)))
    for r in rows:
        if dec(r["opening_unpaid_bill_date_unknown"]) > 0:
            issues.append(issue("M11.43BH.OPENING_DATE_UNKNOWN", f"opening:{r['ledger']}", f"Opening balance of {r['ledger']} unpaid, bill date unknown", f"{r['opening_unpaid_bill_date_unknown']} of the opening balance owed to {r['ledger']} is unpaid at the year end and its bill date is not in the books: Opening Balance - Bill Date Unknown (verify the opening ageing and the prior-year Sec 43B(h) status). It is not counted as overdue here.", dec(r['opening_unpaid_bill_date_unknown']), "medium"))
    work(a, "m11_43bh_item", rows)
    note = (f"{len(review)} supplier(s) left out for review; " if review else "") + (f"{len(unclassified)} creditor ledger(s) not classified" if unclassified else "")
    return Resolved({"rows": rows}, "needs_input" if (review or unclassified) else "auto", note or None,
                    {"source": "input c22.vendors, books, pack msme.*", "left_out": review, "unclassified_creditors": unclassified[:50], "issues": issues}, a.used("m4.party_balances"))


@provider("m11.sec43b")
async def sec43b(a: Assembly, c: Clause) -> Resolved:
    books = await books_of(a)
    totals = net_by_ledger(books)
    entered = {(r.get("ledger") or "").casefold(): r for r in inputs_of(a, "c26.sums")}
    tagged = [l for l in books.ledgers.values() if any(t.startswith("sec43b:") for t in l.tags)]
    rows, missing_input, issues = [], [], []
    seen: set[str] = set()
    for led in sorted(tagged, key=lambda l: l.name):
        d, cr = totals.get(led.id, (ZERO, ZERO))
        incurred = d - cr
        inp = entered.get(led.name.casefold())
        seen.add(led.name.casefold())
        if inp is None:
            missing_input.append(led.name)
        paid_year = dec((inp or {}).get("paid_by_year_end"))
        paid_due = dec((inp or {}).get("paid_by_return_due_date"))
        opening_paid = dec((inp or {}).get("opening_paid_in_year"))
        unpaid = max(ZERO, incurred - paid_year - paid_due) if inp else None
        rows.append({"ledger": led.name, "nature": ", ".join(sorted(t for t in led.tags if t.startswith("sec43b:"))), "pre_existing_paid_in_year": money(opening_paid) if inp else None, "incurred": money(q(incurred)),
                     "paid_by_year_end": money(paid_year) if inp else None, "paid_after_year_end_by_due_date": money(paid_due) if inp else None, "not_paid_by_due_date": money(q(unpaid)) if unpaid is not None else None, "post_year_end_payments": "entered" if inp else "Not Provided / Pending Subsequent Ledger"})
        if unpaid:
            issues.append(issue("M11.43B.NOT_PAID", f"ledger:{led.key}", f"Sec 43B sum not paid by the return due date: {led.name}", f"{money(q(unpaid))} of {led.name} (incurred {money(q(incurred))}) is not shown as paid by the due date of the return: "
                                "not allowed this year under Sec 43B (ESTIMATE from the entered payments). Requires auditor review.", q(unpaid)))
    for key, inp in entered.items():
        if key not in seen:
            rows.append({"ledger": inp.get("ledger"), "nature": inp.get("nature"), "pre_existing_paid_in_year": money(dec(inp.get("opening_paid_in_year"))), "incurred": None, "paid_by_year_end": money(dec(inp.get("paid_by_year_end"))),
                         "paid_after_year_end_by_due_date": money(dec(inp.get("paid_by_return_due_date"))), "not_paid_by_due_date": None, "note": "entered by the auditor; not a ledger tagged for Sec 43B"})
    msme_rows = (a.cache.get("work") or {}).get("m11_43bh_item") or []
    for r in msme_rows:
        rows.append({"ledger": r["ledger"], "nature": "43B(h) micro or small enterprise", "pre_existing_paid_in_year": None, "incurred": None, "paid_by_year_end": None, "paid_after_year_end_by_due_date": None, "not_paid_by_due_date": r["outstanding_beyond_limit"]})
    if not rows:
        return Resolved(c.default, "needs_input", "no ledger is tagged for Sec 43B and no sum is entered (input c26.sums); confirm that there is nothing to report", {"source": "mapping tags sec43b:*, input c26.sums"}, {})
    work(a, "m11_43b_item", rows)
    note = f"payments are not entered for: {', '.join(missing_input)}" if missing_input else None
    return Resolved({"rows": rows}, "needs_input" if missing_input else "auto", note, {"source": "mapping tags sec43b:*, input c26.sums", "issues": issues}, {})


@provider("m11.sec40b")
async def sec40b(a: Assembly, c: Clause) -> Resolved:
    books = await books_of(a)
    rem_led = {lid: l for lid, l in books.ledgers.items() if "sec40b_remuneration" in l.tags or l.head == "PL.EXP.PARTNER_REMUNERATION"}
    int_led = {lid: l for lid, l in books.ledgers.items() if "sec40b_interest" in l.tags or (l.subhead or "").startswith("PL.EXP.FINANCE.PARTNER_INTEREST")}
    if not rem_led and not int_led:
        return Resolved(c.default, "needs_input", "no ledger is tagged for partners' remuneration or interest; confirm that none was debited to the profit and loss account", {"source": "mapping tags sec40b_*"}, {})
    # who was credited: the partner ledgers on the same voucher, split in proportion to the credits
    per: dict[str, dict[str, Decimal]] = {}
    for v in books.vouchers:
        credited = [x for x in v.lines if x.credit > 0 and (x.ledger.tags & {"partner_capital", "partner_current"} or x.ledger.head in ("BS.OF.CAPITAL", "BS.OF.CURRENT"))]
        total = sum((x.credit for x in credited), ZERO)
        for ln in v.lines:
            kind = "remuneration" if ln.ledger.id in rem_led else "interest" if ln.ledger.id in int_led else None
            if kind is None or ln.debit <= 0:
                continue
            for x in credited:
                per.setdefault(x.ledger.name, {"remuneration": ZERO, "interest": ZERO})[kind] += ln.debit * x.credit / total
            if not credited:
                per.setdefault("(partner not identified)", {"remuneration": ZERO, "interest": ZERO})[kind] += ln.debit
    deed = {(r.get("partner") or "").casefold(): r for r in inputs_of(a, "c21c.partners")}
    lines = await P.m8_lines(a)
    pat = getattr(lines.get("PL.PAT"), "current_amount", None) if lines else None
    rem_total = sum((p["remuneration"] for p in per.values()), ZERO)
    prm = a.ctx.params
    adj = a.cache.get("dep_adjustment")
    dep_adj = (adj["book"] - adj["tax"]) if adj and adj["book"] is not None else ZERO  # book depreciation replaced by the tax figure (Chapter IV-D)
    book_profit = (pat + rem_total + dep_adj) if pat is not None else None
    cap = remuneration_cap(book_profit, prm.get("sec40b.slab1_book_profit"), prm.get("sec40b.slab1_loss_floor"), prm.get("sec40b.slab1_pct"), prm.get("sec40b.slab2_pct")) if book_profit is not None else None
    rate_cap = prm.get("sec40b.interest_rate_pct")
    rows, unconfirmed, issues = [], [], []
    ok_rem = ZERO
    inadmissible_rem = inadmissible_int = ZERO
    for name in sorted(per):
        r, i = per[name]["remuneration"], per[name]["interest"]
        d = deed.get(name.casefold())
        row = {"partner": name, "remuneration_booked": money(q(r)), "interest_booked": money(q(i)), "working_partner": d.get("working_partner") if d else None, "authorised_by_deed": d.get("authorised_by_deed") if d else None,
               "inadmissible_remuneration": None, "inadmissible_interest": None}
        if d is None:
            unconfirmed.append(name)
        else:
            auth = d.get("authorised_by_deed") == "yes"
            bad_r = r if (d.get("working_partner") != "yes" or not auth) else ZERO
            if d.get("working_partner") == "yes" and auth:
                ok_rem += r
            drate = dec(d.get("deed_interest_rate_pct"))
            bad_i = i if not auth else (q(i * (drate - rate_cap) / drate) if drate > rate_cap else ZERO)
            row["inadmissible_remuneration"], row["inadmissible_interest"] = money(q(bad_r)), money(q(bad_i))
            inadmissible_rem += bad_r
            inadmissible_int += bad_i
            if auth and drate == 0 and i > 0:
                row["note"] = "the interest rate in the deed is not entered: the 12 per cent limit is not tested"
        rows.append(row)
    excess = max(ZERO, ok_rem - cap) if cap is not None else None
    if excess:
        inadmissible_rem += excess
    total = q(inadmissible_rem + inadmissible_int)
    if total > 0:
        issues.append(issue("M11.40B.INADMISSIBLE", "partners", "Partners' remuneration or interest above the Sec 40(b) limit",
                            f"ESTIMATE {money(total)} (remuneration {money(q(inadmissible_rem))}, interest {money(q(inadmissible_int))}) is inadmissible under Sec 40(b); book profit {money(book_profit)}, remuneration limit {money(cap)}. Requires auditor review.", total))
    value = {"rows": rows, "book_profit": money(q(book_profit)) if book_profit is not None else None, "allowed_remuneration_limit": money(cap), "remuneration_to_authorised_working_partners": money(q(ok_rem)),
             "depreciation_adjustment": money(dep_adj), "excess_over_limit": money(q(excess)) if excess is not None else None, "inadmissible_remuneration": money(q(inadmissible_rem)), "inadmissible_interest": money(q(inadmissible_int)), "total_inadmissible": money(total)}
    work(a, "m11_partner_40b", rows)
    notes = []
    if unconfirmed:
        notes.append(f"deed particulars not entered (input c21c.partners) for: {', '.join(unconfirmed)}; nothing is disallowed for them")
    if pat is None:
        notes.append("the net profit is not available (stage m8.statements): the remuneration limit is not computed")
    notes.append("ESTIMATE: book profit is the net profit per books plus the remuneration debited" + (f", with book depreciation replaced by the tax depreciation of clause 18 (adjustment {money(dep_adj)})" if adj and adj["book"] is not None else ", with NO depreciation adjustment (clause 18 is not computed or no ledger is tagged depreciation)") + "; no other Chapter IV-D adjustment is made: review")
    return Resolved(value, "needs_input" if (unconfirmed or pat is None) else "auto", "; ".join(notes), {"source": "books, mapping tags sec40b_*, input c21c.partners, m8.statements, pack sec40b.*", "issues": issues}, a.used("m8.statements"))


async def _loans(a: Assembly, c: Clause) -> Resolved:
    if c.clause == "31(b)":
        return Resolved(c.default, "needs_input", "specified sums (for example an advance received for the transfer of an immovable property) are not tested from the books; enter them if any", {"source": "input"}, {})
    return await P._findings_provider("m6.scrutiny")(a, c)  # noqa: SLF001


provider("m11.loans_taken", "m11.loans_repaid")(_loans)
