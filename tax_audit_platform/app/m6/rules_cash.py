"""Statutory cash and mode-of-payment rules of stage ``m6.scrutiny`` (M6 section 6.1).

Comparison semantics are part of the law and are fixed here, not in parameters:
Sec 40A(3), 40A(3A) and 43(1) test "EXCEEDS" (``>``); Sec 269SS, 269T and 269ST test "OF ... OR MORE" (``>=``).
Every limit is resolved on the voucher date with ``params.get_on``. Nothing here applies Rule 6DD or concludes a
disallowance: a finding is a lead ("exception for review").
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m6 import helpers
from app.m6.common import REVIEW, books, fmt, statutory_population, voucher_ev
from app.m6.helpers import LedgerInfo, Part, StreamPart, Voucher
from app.m6.keys import STAGE

ZERO = Decimal("0")
P40A3 = ("sec40a3.cash_limit_per_day", "sec40a3.cash_limit_transporter", "rule6dd.hint_tags")
CASH_REFS = ("tag:cash", "tag:bank", "tag:bank_od", "tag:drawings", "tag:partner_capital", "tag:partner_current", "tag:fixed_asset", "tag:cwip",
             "tag:income_tax_paid", "tag:advance_tax", "head:PL.EXP.*")
LOAN_REFS = ("tag:loan_taken_secured", "tag:loan_taken_unsecured", "tag:deposit_taken", "tag:cash", "tag:bank", "tag:bank_od")


async def _streams(ctx: RuleContext) -> list[StreamPart]:
    b = await books(ctx)
    include = bool(ctx.inputs.get("m6.include_govt_payments", False))
    return b.memo(f"streams:{include}", lambda: helpers.classify_payment_parts(b, include))


def _by_person_day(parts: list[StreamPart], stream: str) -> dict[tuple[str, date], list[StreamPart]]:
    out: dict[tuple[str, date], list[StreamPart]] = defaultdict(list)
    for sp in parts:
        if sp.stream == stream:
            out[(sp.part.person.key, sp.part.voucher.day)].append(sp)
    return dict(sorted(out.items()))


def _limit(ctx: RuleContext, person: LedgerInfo, day: date) -> tuple[Decimal, bool]:
    transporter = person.is_transporter
    key = "sec40a3.cash_limit_transporter" if transporter else "sec40a3.cash_limit_per_day"
    return ctx.params.get_on(key, day), transporter


def _hint(ctx: RuleContext, group: list[StreamPart]) -> bool:
    """Rule 6DD hint: the person or a target ledger carries a 'payment to Government' tag, or is a government / bank party."""
    hints = set(ctx.params.get("rule6dd.hint_tags"))
    for sp in group:
        for led in (sp.part.person.ledger, sp.part.line.ledger):
            if led.tags & hints or led.is_govt_or_bank_party:
                return True
    return False


def _vouchers(group: list[StreamPart]) -> list[Voucher]:
    seen: dict[Any, Voucher] = {}
    for sp in group:
        seen.setdefault(sp.part.voucher.id, sp.part.voucher)
    return sorted(seen.values(), key=lambda v: (v.day, v.seq))


def _identified(group: list[StreamPart]) -> bool:
    return all(sp.part.person.identified for sp in group)


async def _flag(ctx: RuleContext, stream: str, section: str, clause: str, what: str, limit_of) -> list[FindingDraft]:
    parts = await _streams(ctx)
    groups = _by_person_day(parts, stream)
    drafts: list[FindingDraft] = []
    for (person_key, day), group in groups.items():
        person = group[0].part.person.ledger
        limit, transporter = limit_of(person, day)
        total = sum((sp.amount for sp in group), ZERO)
        if not total > limit:  # EXCEEDS
            continue
        identified = _identified(group)
        vouchers = _vouchers(group)
        hint = _hint(ctx, group)
        estimate = stream == "40A3A" and any(sp.basis == "fifo_estimate" for sp in group)
        drafts.append(FindingDraft(
            title=f"Cash payments above the Sec {section} limit in a day",
            detail=(f"Cash payments to '{person.name}' on {day.isoformat()} total {fmt(total)} against the limit of {fmt(limit)}"
                    f"{' (transporter limit)' if transporter else ''}; {what} {REVIEW} Check whether Rule 6DD applies."
                    + (" The payee or ledger looks like a payment to the Government or a bank: verify the challan or other payment evidence; the tag is only a hint." if hint else "")
                    + (" The match to last year's liability is an ESTIMATE (the oldest balance is taken as settled first because no bill reference links the payment): verify it against the creditor's ageing." if estimate else "")),
            natural_keys=[f"person:{person_key}", f"day:{day.isoformat()}"], amount=total, category=stream.lower(),
            evidence=[voucher_ev(ctx, v) for v in vouchers],
            extra={"clause_candidate": clause, "rule_6dd_possible": hint, "payee_identified": identified, "limit": str(limit),
                   "transporter": transporter, "voucher_count": len(vouchers),
                   "vouchers": [{"voucher": v.key, "amount": str(sum((sp.amount for sp in group if sp.part.voucher.id == v.id), ZERO))} for v in vouchers],
                   **({"prior_year_match": "estimated_fifo" if estimate else "bill_reference"} if stream == "40A3A" else {})},
            population=statutory_population(ctx, f"cash payments classed under Sec {section}", len(vouchers), total, identified, day=day.isoformat())))
    return drafts


@register_rule(rule_id="M6.CASH.40A3_DAY_LIMIT", version="1.0.0", stage=STAGE, citations=("ITA1961:S40A3", "ITR1962:R6DD", "ICAI:GN_TAX_AUDIT_44AB"),
               params=P40A3, inputs=("m6.include_govt_payments",), mapping_refs=CASH_REFS, default_severity="high",
               title="Cash payments above the Sec 40A(3) limit in a day",
               description="Cash payments to expenditure or creditor ledgers, per person per day, that exceed the limit (the transporter limit for transporters).")
async def cash_40a3(ctx: RuleContext) -> list[FindingDraft]:
    return await _flag(ctx, "40A3", "40A(3)", "21(d)", "the payment is expenditure of the year.", lambda p, d: _limit(ctx, p, d))


@register_rule(rule_id="M6.CASH.40A3A_PRIOR_LIABILITY", version="1.0.0", stage=STAGE, citations=("ITA1961:S40A3A", "ITR1962:R6DD", "ICAI:GN_TAX_AUDIT_44AB"),
               params=P40A3, inputs=("m6.include_govt_payments",), mapping_refs=CASH_REFS, default_severity="high",
               title="Cash payments of a previous year's liability above the limit",
               description="Cash payments in the year that settle a liability of an earlier year, per person per day, above the limit.")
async def cash_40a3a(ctx: RuleContext) -> list[FindingDraft]:
    return await _flag(ctx, "40A3A", "40A(3A)", "21(d)", "the payment settles a liability of an earlier year (a creditor's opening bill or opening balance).", lambda p, d: _limit(ctx, p, d))


@register_rule(rule_id="M6.CASH.43_1_CAPITAL", version="1.0.0", stage=STAGE, citations=("ITA1961:S43_1", "ITR1962:R6DD"),
               params=("sec43_1.cash_limit_per_day", "rule6dd.hint_tags"), inputs=("m6.include_govt_payments",), mapping_refs=CASH_REFS, default_severity="high",
               title="Cash payments for assets above the Sec 43(1) limit in a day",
               description="Cash payments debited to fixed-asset or CWIP ledgers (or settling a supplier bill that was), per person per day, above the limit.")
async def cash_43_1(ctx: RuleContext) -> list[FindingDraft]:
    return await _flag(ctx, "43_1", "43(1)", "18", "the payment is for acquiring an asset, so its cost may be reduced.",
                       lambda p, d: (ctx.params.get_on("sec43_1.cash_limit_per_day", d), False))


@register_rule(rule_id="M6.CASH.SPLIT_PAYMENTS", version="1.0.0", stage=STAGE, citations=("ITA1961:S40A3",),
               params=P40A3, inputs=("m6.split_window_days", "m6.include_govt_payments"), mapping_refs=CASH_REFS, default_severity="medium",
               title="Cash payments possibly split to stay under the limit",
               description="Cash payments to one person on several days within the split window, each day within the limit, together above it. A lead only: Sec 40A(3) is tested per day.")
async def cash_split(ctx: RuleContext) -> list[FindingDraft]:
    window = int(ctx.inputs.get("m6.split_window_days", 3))
    by_person: dict[str, list[tuple[date, list[StreamPart]]]] = defaultdict(list)
    for (person_key, day), group in _by_person_day(await _streams(ctx), "40A3").items():
        person = group[0].part.person.ledger
        if not sum((sp.amount for sp in group), ZERO) > _limit(ctx, person, day)[0]:  # days already flagged by 40A3_DAY_LIMIT are not repeated
            by_person[person_key].append((day, group))
    drafts: list[FindingDraft] = []
    for person_key in sorted(by_person):
        days = sorted(by_person[person_key], key=lambda x: x[0])
        i = 0
        while i < len(days):
            j = i
            while j + 1 < len(days) and (days[j + 1][0] - days[i][0]).days <= window:
                j += 1
            cluster = days[i:j + 1]
            person = cluster[0][1][0].part.person.ledger
            total = sum((sp.amount for _d, g in cluster for sp in g), ZERO)
            limit = _limit(ctx, person, cluster[0][0])[0]
            if len(cluster) >= 2 and total > limit:
                allparts = [sp for _d, g in cluster for sp in g]
                identified = _identified(allparts)
                vouchers = _vouchers(allparts)
                drafts.append(FindingDraft(
                    title="Cash payments to one person may have been split",
                    detail=(f"Cash payments to '{person.name}' on {len(cluster)} days between {cluster[0][0].isoformat()} and {cluster[-1][0].isoformat()} "
                            f"(window {window} days) total {fmt(total)} although each day is within the limit of {fmt(limit)}. "
                            f"This is a lead only: Sec 40A(3) is tested per day. {REVIEW}"),
                    natural_keys=[f"person:{person_key}", f"day:{cluster[0][0].isoformat()}"], amount=total, category="split_payments",
                    evidence=[voucher_ev(ctx, v) for v in vouchers],
                    extra={"days": [d.isoformat() for d, _g in cluster], "limit": str(limit), "payee_identified": identified, "window_days": window},
                    population=statutory_population(ctx, "cash payments within the limit on each day", len(vouchers), total, identified, window_days=window)))
                i = j + 1
            else:
                i += 1
    return drafts


# ----------------------------------------------------------------------------------- receipts (269ST)
def _receipt_parts(books_: helpers.Books) -> list[Part]:
    out: list[Part] = []
    for v in books_.vouchers:
        for p in helpers.cash_receipt_parts(v, books_.ledgers):
            if p.line.ledger.is_loan or p.person.ledger.is_govt_or_bank_party:
                continue  # loans / deposits taken are Sec 269SS; Government and banks are outside Sec 269ST
            out.append(p)
    return out


async def _receipts(ctx: RuleContext) -> list[Part]:
    b = await books(ctx)
    return b.memo("receipt_parts", lambda: _receipt_parts(b))


_ST_REFS = ("tag:cash", "tag:loan_taken_secured", "tag:loan_taken_unsecured", "tag:deposit_taken")


@register_rule(rule_id="M6.CASH.269ST_DAY_AGGREGATE", version="1.0.0", stage=STAGE, citations=("ITA1961:S269ST", "ICAI:GN_TAX_AUDIT_44AB"),
               params=("sec269st.limit",), mapping_refs=_ST_REFS, default_severity="high", title="Cash receipts of the limit or more from one person in a day",
               description="Cash receipts credited to customers, income or other ledgers (not loans or deposits taken, not bank contra), per payer per day, of the limit or more.")
async def cash_269st_day(ctx: RuleContext) -> list[FindingDraft]:
    groups: dict[tuple[str, date], list[Part]] = defaultdict(list)
    for p in await _receipts(ctx):
        groups[(p.person.key, p.voucher.day)].append(p)
    drafts: list[FindingDraft] = []
    for (payer_key, day), group in sorted(groups.items()):
        total = sum((p.amount for p in group), ZERO)
        limit = ctx.params.get_on("sec269st.limit", day)
        if not total >= limit:  # "OR MORE"
            continue
        vouchers = sorted({p.voucher.id: p.voucher for p in group}.values(), key=lambda v: (v.day, v.seq))
        identified = all(p.person.identified for p in group)
        drafts.append(FindingDraft(
            title="Cash receipts from one person reach the Sec 269ST limit in a day",
            detail=(f"Cash receipts from '{group[0].person.ledger.name}' on {day.isoformat()} total {fmt(total)}, which is the limit of {fmt(limit)} or more. {REVIEW}"),
            natural_keys=[f"payer:{payer_key}", f"day:{day.isoformat()}"], amount=total, category="269st_day", evidence=[voucher_ev(ctx, v) for v in vouchers],
            extra={"clause_candidate": "31(ba-bd)", "payee_identified": identified, "limit": str(limit), "voucher_count": len(vouchers)},
            population=statutory_population(ctx, "cash receipts", len(vouchers), total, identified, day=day.isoformat())))
    return drafts


@register_rule(rule_id="M6.CASH.269ST_SINGLE_TRANSACTION", version="1.0.0", stage=STAGE, citations=("ITA1961:S269ST", "ICAI:GN_TAX_AUDIT_44AB"),
               params=("sec269st.limit",), mapping_refs=_ST_REFS, default_severity="high", title="A single cash receipt of the limit or more",
               description="A voucher whose cash receipt is the limit or more, or one bill settled by several cash receipts that together reach it.")
async def cash_269st_single(ctx: RuleContext) -> list[FindingDraft]:
    parts = await _receipts(ctx)
    drafts: list[FindingDraft] = []
    by_voucher: dict[Any, list[Part]] = defaultdict(list)
    for p in parts:
        by_voucher[p.voucher.id].append(p)
    for group in sorted(by_voucher.values(), key=lambda g: (g[0].voucher.day, g[0].voucher.seq)):
        v = group[0].voucher
        total = sum((p.amount for p in group), ZERO)
        limit = ctx.params.get_on("sec269st.limit", v.day)
        if total >= limit:
            identified = all(p.person.identified for p in group)
            drafts.append(FindingDraft(
                title="A single cash receipt reaches the Sec 269ST limit",
                detail=f"{v.type_name} voucher {v.number} dated {v.day.isoformat()} records cash received of {fmt(total)}, which is the limit of {fmt(limit)} or more. {REVIEW}",
                natural_keys=[f"voucher:{v.key}"], amount=total, category="269st_single", evidence=[voucher_ev(ctx, v)],
                extra={"clause_candidate": "31(ba-bd)", "payee_identified": identified, "limit": str(limit), "basis": "single_voucher"},
                population=statutory_population(ctx, "cash receipts", 1, total, identified)))
    bills: dict[tuple[str, str], list[tuple[Part, Decimal]]] = defaultdict(list)
    for p in parts:
        for bill in p.bills:
            if bill.bill_type in ("new_ref", "against_ref") and p.line.amount > 0:
                bills[(p.person.key, bill.name)].append((p, helpers.money(bill.amount * p.amount / p.line.amount)))
    for (payer_key, bill_name), items in sorted(bills.items()):
        vouchers = sorted({p.voucher.id: p.voucher for p, _a in items}.values(), key=lambda v: (v.day, v.seq))
        total = sum((a for _p, a in items), ZERO)
        limit = ctx.params.get_on("sec269st.limit", vouchers[-1].day)
        if len(vouchers) >= 2 and total >= limit:
            identified = all(p.person.identified for p, _a in items)
            drafts.append(FindingDraft(
                title="One bill was paid in cash in parts that together reach the Sec 269ST limit",
                detail=(f"Bill '{bill_name}' of '{items[0][0].person.ledger.name}' was settled by {len(vouchers)} cash receipts totalling {fmt(total)}, "
                        f"which is the limit of {fmt(limit)} or more. {REVIEW}"),
                natural_keys=[f"payer:{payer_key}", f"bill:{bill_name}"], amount=total, category="269st_bill", evidence=[voucher_ev(ctx, v) for v in vouchers],
                extra={"clause_candidate": "31(ba-bd)", "payee_identified": identified, "limit": str(limit), "basis": "bill", "bill": bill_name},
                population=statutory_population(ctx, "cash receipts settling one bill", len(vouchers), total, identified)))
    return drafts


# ----------------------------------------------------------------------------------- loans (269SS / 269T)
def _loan_events(ctx: RuleContext, b: helpers.Books, direction: str) -> list[tuple[Voucher, LedgerInfo, Decimal, str, Decimal]]:
    """(voucher, lender ledger, amount by cash or journal, mode, credit balance of the lender BEFORE the voucher) in Tally order."""
    loan_ids = {lid for lid, l in b.ledgers.items() if l.is_loan}
    before = b.balances(loan_ids)
    out = []
    for v in b.vouchers:
        cash = sum((l.debit if direction == "accept" else l.credit for l in v.cash_lines), ZERO)
        for line in v.lines:
            led = line.ledger
            if not led.is_loan or led.is_govt_or_bank_party:
                continue
            amount = line.credit if direction == "accept" else line.debit
            if amount <= 0:
                continue
            if cash > 0:
                mode, used = "cash", min(amount, cash)
            elif v.base_type == "Journal" and not v.bank_lines:
                mode, used = "journal", amount
            else:
                continue  # through a bank: presumed compliant
            out.append((v, led, used, mode, max(ZERO, -before.get((v.id, led.id), led.opening_net))))
    return out


async def _loan_findings(ctx: RuleContext, direction: str) -> list[FindingDraft]:
    b = await books(ctx)
    key, section, clause, title = (("sec269ss.limit", "269SS", "31(a)", "Loan or deposit accepted otherwise than through a bank")
                                   if direction == "accept" else ("sec269t.limit", "269T", "31(c)", "Loan or deposit repaid otherwise than through a bank"))
    drafts: list[FindingDraft] = []
    for v, lender, amount, mode, bal in _loan_events(ctx, b, direction):
        limit = ctx.params.get_on(key, v.day)
        triggers = amount >= limit or (bal + amount >= limit if direction == "accept" else bal >= limit)
        if not triggers:
            continue
        verb = "accepted" if direction == "accept" else "repaid"
        drafts.append(FindingDraft(
            title=title,
            detail=(f"{fmt(amount)} {verb} {'from' if direction == 'accept' else 'to'} '{lender.name}' through {'cash' if mode == 'cash' else 'a journal entry with no bank line'} "
                    f"in {v.type_name} voucher {v.number} dated {v.day.isoformat()}; the amount alone or together with the {fmt(bal)} outstanding before it "
                    f"is the limit of {fmt(limit)} or more. {REVIEW}" + (" The treatment of loans moved by journal is for the ICAI guidance to settle." if mode == "journal" else "")),
            natural_keys=[f"lender:{lender.key}", f"voucher:{v.key}"], amount=amount, category=f"{section.lower()}_{mode}", evidence=[voucher_ev(ctx, v)],
            extra={"clause_candidate": clause, "mode": mode, "via_journal": mode == "journal", "outstanding_before": str(bal), "limit": str(limit)},
            population=statutory_population(ctx, f"loan and deposit ledgers; {section} (cash or non-bank journal)", 1, amount, True)))
    return drafts


@register_rule(rule_id="M6.LOAN.269SS_ACCEPTANCE", version="1.0.0", stage=STAGE, citations=("ITA1961:S269SS", "ICAI:GN_TAX_AUDIT_44AB"),
               params=("sec269ss.limit",), mapping_refs=LOAN_REFS, default_severity="high", title="Loan or deposit accepted in cash or by journal",
               description="Credits to loan-taken or deposit-taken ledgers where the counter line is cash or a journal without a bank line, of the limit or more (alone or with the amount outstanding).")
async def loan_269ss(ctx: RuleContext) -> list[FindingDraft]:
    return await _loan_findings(ctx, "accept")


@register_rule(rule_id="M6.LOAN.269T_REPAYMENT", version="1.0.0", stage=STAGE, citations=("ITA1961:S269T", "ICAI:GN_TAX_AUDIT_44AB"),
               params=("sec269t.limit",), mapping_refs=LOAN_REFS, default_severity="high", title="Loan or deposit repaid in cash or by journal",
               description="Debits to loan-taken or deposit-taken ledgers by cash or a journal without a bank line, of the limit or more, or when the balance before the repayment is the limit or more.")
async def loan_269t(ctx: RuleContext) -> list[FindingDraft]:
    return await _loan_findings(ctx, "repay")


# ----------------------------------------------------------------------------------- bank instrument typed as cash
@register_rule(rule_id="M6.MODE.BANK_INSTRUMENT_CASH", version="1.0.0", stage=STAGE, citations=("ITA1961:S40A3", "ITA1961:S269SS", "ICAI:GN_TAX_AUDIT_44AB"),
               params=("sec40a3.cash_limit_per_day", "sec269ss.limit"), mapping_refs=CASH_REFS, default_severity="medium",
               title="Bank line whose instrument is typed as cash",
               description="Only when the export carries a bank-allocation transaction type: a bank line typed cash / bearer on a payment above the 40A(3) limit or a loan credit of the 269SS limit or more. [VERIFY] field TRANSACTIONTYPE.")
async def bank_instrument_cash(ctx: RuleContext) -> list[FindingDraft]:
    b = await books(ctx)
    drafts: list[FindingDraft] = []
    for v in b.vouchers:
        for line in v.bank_lines:
            if not any(helpers.is_cash_type(a) for a in helpers.bank_allocations(line)):
                continue
            amount = line.amount
            loan_credit = any(l.ledger.is_loan and l.credit > 0 for l in v.lines)
            if line.credit > 0 and not loan_credit and amount > ctx.params.get_on("sec40a3.cash_limit_per_day", v.day) \
                    and any(l.debit > 0 and (l.ledger.is_expense or l.ledger.is_person) for l in v.lines):
                reason = "payment above the Sec 40A(3) limit"
            elif line.debit > 0 and loan_credit and amount >= ctx.params.get_on("sec269ss.limit", v.day):
                reason = "loan or deposit acceptance of the Sec 269SS limit or more"
            else:
                continue
            drafts.append(FindingDraft(
                title="A bank line is typed as cash", detail=(f"{v.type_name} voucher {v.number} dated {v.day.isoformat()}: the bank allocation of {line.ledger.name} "
                                                                 f"is typed as cash or bearer for {fmt(amount)} - a {reason}. {REVIEW}"),
                natural_keys=[f"voucher:{v.key}"], amount=amount, category="bank_instrument_cash", evidence=[voucher_ev(ctx, v)],
                extra={"reason": reason}, population=statutory_population(ctx, "vouchers whose bank allocation is typed cash or bearer", 1, amount, True)))
    return drafts
