"""Stage ``m10.tds`` runner (M10 section 5, the deductor side): TDS events from the books, per payee and section computation (``app.m10.engine``),
deposits, interest and 40(a) leads, and the clause 34 rows; then the ``M10.TDS.*`` rules read the result from ``ctx.population._m10``."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4.keys import TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m6 import helpers
from app.m8.stage import table_rows
from app.m10 import engine
from app.m10.engine import Deposit, EventIn, GroupOut, Params, PayeeIn
from app.m10.keys import MODULE, STAGE, TURNOVER_INPUT
from app.models.m10 import M10Clause34, M10DeductionEvent, M10Deposit, M10PayeeSection

ZERO = Decimal("0")
FIRM_CONSTITUTIONS = ("partnership_firm", "llp")  # Sec 194T applies to a firm or LLP only
PARTNER_TAGS = frozenset({"partner_capital", "partner_current"})
PARTNER_HEADS = ("BS.OF.CAPITAL", "BS.OF.CURRENT")
NOT_SECTIONS = ("192", "not_applicable", "review")  # tds:* tags that are not a section computed here (salary is out of scope for v1)
SALARY_AND_OTHER_NON_SUPPLY_HEADS = ("PL.EXP.EMPLOYEE", "PL.EXP.PARTNER_REMUNERATION", "PL.EXP.DEPRECIATION", "PL.EXP.PURCHASES", "PL.EXP.MATERIALS", "PL.EXP.INV_CHANGE")
NATURE = {"194A": "Interest other than on securities", "194C": "Payment to contractors", "194H": "Commission or brokerage", "194I_a": "Rent - plant and machinery",
          "194I_b": "Rent - land, building, furniture", "194J_a": "Fees for technical services, royalty (a)", "194J_b": "Fees for professional services", "194Q": "Purchase of goods",
          "194R": "Benefit or perquisite", "194T": "Payments by a firm to its partners", "195": "Payment to a non-resident"}


def section_of(tags) -> str | None:
    for t in sorted(tags):
        if t.startswith("tds:") and t[4:] not in NOT_SECTIONS:
            return t[4:]
    return None


def quarter_of(day: date, fy_start: date) -> str:
    return f"Q{((day.month - fy_start.month) % 12) // 3 + 1}"


@dataclass
class Extracted:
    groups: dict[tuple[str, str], list[EventIn]] = field(default_factory=dict)
    payees: dict[str, PayeeIn] = field(default_factory=dict)
    late: dict[str, list[tuple[date, Decimal]]] = field(default_factory=dict)
    deposits: list[Deposit] = field(default_factory=list)
    untagged: dict[str, dict[str, Any]] = field(default_factory=dict)
    purchases: dict[str, dict[str, Any]] = field(default_factory=dict)  # purchases of goods per seller with no 194Q tag
    event_meta: dict[int, dict[str, Any]] = field(default_factory=dict)


def payee_of(person, ledger, declared: set[str]) -> PayeeIn:
    if person is None:
        return PayeeIn(key=f"ledger:{ledger.key}", name=ledger.name, pan=None, pan_valid=False, deductee_type="unknown", known=False)
    pa = person.ledger.party or {}
    return PayeeIn(key=f"ledger:{person.ledger.key}", name=person.ledger.name, pan=pa.get("pan"), pan_valid=bool(pa.get("pan")), deductee_type=pa.get("deductee_type", "unknown"),
                   is_transporter=bool(pa.get("is_transporter")), declaration_received=person.ledger.name.casefold() in declared, lower_certificate=pa.get("lower_deduction_certificate"),
                   payee_category=pa.get("payee_category", "unknown"))


def partner_payee(partner_ledger, expense_ledger, declared: set[str], pans: dict[str, str]) -> PayeeIn:
    """A partner is an individual; the PAN comes from the mapping attributes or, failing that, from the partner's M2 record (matched by the capital ledger name)."""
    payee = payee_of(helpers.Person(partner_ledger, True, "single_line"), expense_ledger, declared)
    pan = payee.pan or pans.get(partner_ledger.name.casefold())
    payee.pan, payee.pan_valid = pan, bool(pan)
    if payee.deductee_type == "unknown":
        payee.deductee_type = "individual"
    return payee


def extract(books: helpers.Books, declared: set[str], partner_pans: dict[str, str] | None = None) -> Extracted:
    """Events (5.2), the tax booked with them or later, the deposits made through the books, and the expense ledgers that carry no TDS tag."""
    out = Extracted()
    idx = 0
    for v in books.vouchers:
        tds_credit = sum((l.credit - l.debit for l in v.lines if "tds_payable" in l.ledger.tags), ZERO)
        deposit = sum((l.debit - l.credit for l in v.lines if "tds_payable" in l.ledger.tags), ZERO)
        lines = [(l, section_of(l.ledger.tags)) for l in v.lines if l.debit > 0 and section_of(l.ledger.tags)]
        if deposit > 0 and any(l.ledger.is_cash or l.ledger.is_bank for l in v.lines):
            out.deposits.append(Deposit(v.day, deposit, "books", challan_no=v.reference or v.number))
        if not lines:
            if tds_credit > 0:  # a journal that books tax later: Dr payee, Cr TDS payable
                debited = next((l for l in v.lines if l.debit > 0 and l.ledger.is_person and "tds_payable" not in l.ledger.tags), None)
                if debited is not None:
                    out.payees.setdefault(f"ledger:{debited.ledger.key}", payee_of(helpers.Person(debited.ledger, True, "single_line"), debited.ledger, declared))
                    out.late.setdefault(f"ledger:{debited.ledger.key}", []).append((v.day, tds_credit))
            for l in v.lines:  # purchases of goods per seller (rule M10.TDS.194Q_CHECK)
                if l.debit > 0 and l.ledger.head == "PL.EXP.PURCHASES" and not section_of(l.ledger.tags):
                    seller = helpers.counterparty(v, books.ledgers)
                    if seller:
                        b = out.purchases.setdefault(seller.ledger.key, {"seller": seller.ledger.name, "total": ZERO, "vouchers": []})
                        b["total"] += l.debit
                        b["vouchers"].append(v.key)
            for l in v.lines:  # untagged expense ledgers paid to parties (rule M10.TDS.UNTAGGED_EXPENSE_WITH_PARTY_PAYMENTS)
                if l.debit > 0 and (l.ledger.head or "").startswith("PL.EXP.") and not section_of(l.ledger.tags) and l.ledger.head not in SALARY_AND_OTHER_NON_SUPPLY_HEADS \
                        and not (l.ledger.tags & {"tds:not_applicable", "tds:192"}) and helpers.counterparty(v, books.ledgers):
                    u = out.untagged.setdefault(l.ledger.key, {"ledger": l.ledger.name, "tag": "tds:review" if "tds:review" in l.ledger.tags else "untagged", "total": ZERO, "vouchers": []})
                    u["total"] += l.debit
                    u["vouchers"].append(v.key)
            continue
        person = helpers.counterparty(v, books.ledgers)
        partners = [l for l in v.lines if l.credit > 0 and (l.ledger.tags & PARTNER_TAGS or l.ledger.head in PARTNER_HEADS)]
        total = sum((l.debit for l, _s in lines), ZERO)
        distinct = {(person.ledger.key if person else l.ledger.key, s) for l, s in lines}
        credited = any(l.credit > 0 and l.ledger.is_person and not l.ledger.is_cash and not l.ledger.is_bank for l in v.lines)
        for l, section in lines:
            if section == "194T" and partners:  # the payee is each partner credited in the voucher, in proportion to what is credited
                targets = [(partner_payee(c.ledger, l.ledger, declared, partner_pans or {}), l.debit * c.credit / sum((x.credit for x in partners), ZERO)) for c in partners]
            else:
                targets = [(payee_of(person, l.ledger, declared), l.debit)]
            for payee, base in targets:
                out.payees.setdefault(payee.key, payee)
                share = tds_credit * base / total if tds_credit > 0 and total else ZERO
                idx += 1
                out.groups.setdefault((payee.key, section), []).append(EventIn(
                    idx=idx, voucher_id=v.id, voucher_key=v.key, event_type="credit" if credited else "payment", day=v.day, base=engine.q(base),
                    deductions=[(v.day, engine.q(share))] if share > 0 else [], allocation_estimated=(len(distinct) > 1 or len(targets) > 1) and tds_credit > 0))
                out.event_meta[idx] = {"expense_ledger": l.ledger.name, "narration": v.narration}
    return out


async def load_params(ctx: StageContext) -> Params:
    rate_rows = ctx.params.get("tds.rates")
    return Params(rates=rate_rows, thresholds=ctx.params.get("tds.thresholds"), deposit_due=ctx.params.get("tds.deposit_due_rule"),
                  interest_not_deducted_pct=ctx.params.get("tds.201_1A.not_deducted_pct_per_month"), interest_not_paid_pct=ctx.params.get("tds.201_1A.not_paid_pct_per_month"),
                  floor_rate_206aa=ctx.params.get("tds.206AA.floor_rate_pct"), disallow_ia_pct=ctx.params.get("sec40a_ia.disallow_pct"), disallow_i_pct=ctx.params.get("sec40a_i.disallow_pct"),
                  threshold_194a={"bank_post_office": ctx.params.get("tds.194A.threshold_bank_post_office"), "senior_citizen": ctx.params.get("tds.194A.threshold_senior_citizen")})


@dataclass
class M10Result:
    params: Params
    fy_start: date
    fy_end: date
    return_due: date
    groups: list[GroupOut]
    figures: dict[tuple[str, str], dict[str, Decimal]]
    deposits: list[dict[str, Any]]
    statements: list[dict[str, Any]]
    untagged: dict[str, dict[str, Any]]
    gate: dict[str, Any]
    books: helpers.Books
    clause34: list[dict[str, Any]] = field(default_factory=list)
    purchases: dict[str, dict[str, Any]] = field(default_factory=dict)
    min_threshold: Decimal = ZERO
    extra_notes: list[str] = field(default_factory=list)


def gate_for(ctx: StageContext) -> dict[str, Any]:
    """Applicability gate (5.1): an individual or HUF whose preceding-year turnover does not exceed the limit need not deduct under 194A, 194C, 194H, 194I, 194J."""
    inp = ctx.inputs
    turnover = inp.get(TURNOVER_INPUT)
    constitution = ctx.engagement.constitution
    professional = (ctx.engagement.profile or {}).get("activity_type") == "profession"
    limit = ctx.params.get("tds.individual_huf_professional_receipts_limit" if professional else "tds.individual_huf_business_turnover_limit")
    like = constitution in ("individual", "huf")
    blocked = bool(like and turnover is not None and turnover <= limit)
    buyer_limit = ctx.params.get("tds.194Q.buyer_turnover_limit")
    return {"constitution": constitution, "turnover": str(turnover) if turnover is not None else None, "limit": str(limit), "individual_or_huf": like, "blocked": blocked,
            "buyer_test_passed": turnover is not None and turnover > buyer_limit, "buyer_limit": str(buyer_limit), "basis": "professional receipts" if professional else "business turnover"}


def build_clause34(groups: list[GroupOut], figures, statements, fy_start: date) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    by_section: dict[str, dict[str, Any]] = {}
    for g in groups:
        s = by_section.setdefault(g.section, {"section": g.section, "nature": NATURE.get(g.section, g.section), "total_payment": ZERO, "required_to_deduct": ZERO, "deducted_at_rate_amount": ZERO,
                                              "deducted_at_rate_tax": ZERO, "deducted_less_amount": ZERO, "deducted_less_tax": ZERO, "deducted_not_deposited": ZERO, "expected_tax": ZERO})
        s["total_payment"] += g.base_total
        s["required_to_deduct"] += g.deductible_total
        s["expected_tax"] += g.expected
        for o in g.events:
            if o.expected > 0 and o.deducted > 0:
                if o.deducted >= o.expected - engine.SHORT_TOLERANCE:
                    s["deducted_at_rate_amount"] += o.deductible_base
                    s["deducted_at_rate_tax"] += o.deducted
                else:
                    s["deducted_less_amount"] += o.deductible_base
                    s["deducted_less_tax"] += o.deducted
            s["deducted_not_deposited"] += sum((p["amount"] - p["covered"] for p in o.parts), ZERO)
    for key, s in sorted(by_section.items()):
        rows.append({"row_type": "34a", "key": key, "data": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in s.items()}})
    rows += [{"row_type": "34b", "key": f"{r['form']}-{r['quarter']}", "data": r} for r in statements]
    interest: dict[str, dict[str, Decimal]] = {}
    for (_p, section), f in figures.items():
        i = interest.setdefault(section, {"interest_not_deducted": ZERO, "interest_not_paid": ZERO})
        i["interest_not_deducted"] += f["interest_not_deducted"]
        i["interest_not_paid"] += f["interest_not_paid"]
    rows += [{"row_type": "34c", "key": k, "data": {"section": k, "nature": NATURE.get(k, k), "interest_not_deducted": str(i["interest_not_deducted"]), "interest_not_paid": str(i["interest_not_paid"]),
                                                      "total_estimate": str(i["interest_not_deducted"] + i["interest_not_paid"]), "label": "ESTIMATE"}} for k, i in sorted(interest.items())]
    return rows


def statement_rows(inp_rows: list[dict[str, Any]], due_rows: list[dict[str, Any]], groups: list[GroupOut], fy_start: date) -> list[dict[str, Any]]:
    """Clause 34(b): the statements the auditor entered, against the due dates and the tax the books show deducted in the quarter."""
    due = {(r["form"], r["quarter"]): r["due_date"] for r in due_rows}
    booked: dict[tuple[str, str], Decimal] = {}
    for g in groups:
        form = "27Q" if g.section.startswith("195") else "26Q"
        for o in g.events:
            for p in o.parts or [{"date": d, "amount": a} for d, a in o.event.deductions]:
                key = (form, quarter_of(p["date"], fy_start))
                booked[key] = booked.get(key, ZERO) + p["amount"]
    forms_expected = sorted({("27Q" if g.section.startswith("195") else "26Q") for g in groups if g.deducted > 0 or g.expected > 0})
    entered = {(str(r.get("form", "")).upper(), str(r.get("quarter", "")).upper()): r for r in inp_rows}
    rows = []
    for form in sorted({f for f, _q in entered} | set(forms_expected)):
        for quarter in ("Q1", "Q2", "Q3", "Q4"):
            r = entered.get((form, quarter))
            d = due.get((form, quarter))
            filed = r.get("filed_on") if r else None
            reported = r.get("tds_reported") if r else None
            books_tds = booked.get((form, quarter), ZERO)
            rows.append({"form": form, "quarter": quarter, "entered": r is not None, "due_date": d.isoformat() if d else None, "filed_on": filed.isoformat() if filed else None,
                         "late_days": (filed - d).days if (filed and d and filed > d) else 0, "token_no": r.get("token_no") if r else None, "tds_reported": str(reported) if reported is not None else None,
                         "tds_per_books": str(books_tds), "difference": str(reported - books_tds) if reported is not None else None,
                         "includes_all_transactions": r.get("includes_all_transactions") if r else None})
    return rows


async def tds_runner(ctx: StageContext) -> None:
    inp, firm_id, run_id = ctx.inputs, ctx.engagement.firm_id, ctx.audit_run_id
    p = await load_params(ctx)
    books = getattr(ctx.population, "_m6_books", None)
    if books is None:
        books = await helpers.load_books(ctx.db, ctx.snapshot_id, await ctx.mapping.entries(), ctx.engagement.fy_start)
        ctx.population._m6_books = books  # type: ignore[attr-defined]
    declared = {str(r.get("party_ledger", "")).strip().casefold() for r in table_rows(inp.get("tds.transporter_declarations", [])) if str(r.get("declaration_received", "")).lower() == "yes"}
    partner_pans = {str(m.get("capital_ledger_name") or "").casefold(): m["pan"] for m in ctx.engagement.members if m.get("pan") and m.get("capital_ledger_name")}
    ex = extract(books, declared, partner_pans)
    if ctx.engagement.constitution not in FIRM_CONSTITUTIONS:  # 194T is for a firm or LLP: a tagged ledger of any other client is left out
        ex.groups = {k: v for k, v in ex.groups.items() if k[1] != "194T"}
    gate = gate_for(ctx)
    return_due = inp.get("tds.return_due_date") or ctx.params.get("itr.due_date_audit_cases")

    groups: list[GroupOut] = []
    by_payee: dict[str, list[tuple[str, list[EventIn]]]] = {}
    for (payee_key, section), events in ex.groups.items():
        by_payee.setdefault(payee_key, []).append((section, events))
    for payee_key in sorted(by_payee):
        pending = ex.late.get(payee_key)
        sections = sorted(by_payee[payee_key])
        for i, (section, events) in enumerate(sections):
            groups.append(engine.compute_group(ex.payees[payee_key], section, events, p, gate_blocked=gate["blocked"], buyer_test_passed=gate["buyer_test_passed"],
                                               late_deductions=pending, final=(i == len(sections) - 1)))
    deposits = list(ex.deposits)
    for r in table_rows(inp.get("tds.subsequent_payments", [])):
        deposits.append(Deposit(r["paid_on"], r["amount"], "input", challan_no=r.get("challan_no"), section=r.get("section") or None, month=r.get("month") or None))
    applied = engine.allocate_deposits(groups, deposits, p)
    figures = {}
    for g in groups:
        f = engine.interest_and_leads(g, p, fy_end=ctx.engagement.fy_end, return_due=return_due)
        f["short"], f["not_deducted"], f["excess"] = engine.short_and_excess(g)
        f["deposited"] = sum((x["covered"] for o in g.events for x in o.parts), ZERO)
        f["max_delay"] = max((x["delay_days"] or 0 for o in g.events for x in o.parts), default=0)
        figures[(g.payee.key, g.section)] = f
    stmts = statement_rows(table_rows(inp.get("tds.statements", [])), ctx.params.get("tds.statement_due_dates"), groups, ctx.engagement.fy_start)
    min_thr = min((r["amount"] for r in p.thresholds), default=ZERO)
    result = M10Result(p, ctx.engagement.fy_start, ctx.engagement.fy_end, return_due, groups, figures, applied, stmts, ex.untagged, gate, books, purchases=ex.purchases, min_threshold=min_thr)
    result.clause34 = build_clause34(groups, figures, stmts, ctx.engagement.fy_start)
    ctx.population._m10 = result  # type: ignore[attr-defined]

    await persist(ctx, result, ex, firm_id, run_id)
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def persist(ctx: StageContext, r: M10Result, ex: Extracted, firm_id, run_id) -> None:
    ev_rows, ps_rows = [], []
    for g in r.groups:
        f = r.figures[(g.payee.key, g.section)]
        for o in g.events:
            e = o.event
            ev_rows.append({"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "payee_key": g.payee.key, "payee_name": g.payee.name, "section": g.section, "event_type": e.event_type,
                            "voucher_id": e.voucher_id, "voucher_key": e.voucher_key, "event_date": e.day, "base_amount": e.base, "deductible_base": o.deductible_base, "rate_pct": o.rate_pct,
                            "expected_tds": o.expected, "tds_deducted": o.deducted, "deducted_on": min((d for d, _a in e.deductions), default=None), "allocation_estimated": e.allocation_estimated,
                            "detail": {"notes": o.notes, "narration": ex.event_meta.get(e.idx, {}).get("narration"), "expense_ledger": ex.event_meta.get(e.idx, {}).get("expense_ledger"),
                                       "parts": [{"date": p["date"].isoformat(), "amount": str(p["amount"]), "due": p["due"].isoformat(), "paid_on": p["paid_on"].isoformat() if p["paid_on"] else None,
                                                  "covered": str(p["covered"]), "delay_days": p["delay_days"]} for p in o.parts]}})
        ps_rows.append({"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "payee_key": g.payee.key, "payee_name": g.payee.name, "pan": g.payee.pan, "deductee_type": g.payee.deductee_type,
                        "section": g.section, "applicability": g.applicability, "base_total": g.base_total, "deductible_base": g.deductible_total, "threshold_basis": g.threshold_basis,
                        "expected_tds": g.expected, "deducted_tds": g.deducted, "short_tds": f["short"], "not_deducted_tds": f["not_deducted"], "excess_tds": f["excess"], "deposited_tds": f["deposited"],
                        "max_deposit_delay_days": f["max_delay"], "interest_estimate": f["interest"], "lead_base_40a": f["lead_base"], "lead_amount_40a": f["lead_amount"],
                        "flags": {k: (v if not isinstance(v, Decimal) else str(v)) for k, v in g.flags.items()} | {"interest_label": "ESTIMATE", "lead_label": "LEAD"}})
    await bulk_insert(ctx.write_db, M10DeductionEvent, ev_rows)
    await bulk_insert(ctx.write_db, M10PayeeSection, ps_rows)
    await bulk_insert(ctx.write_db, M10Deposit, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id,
        "month": d["applied"][0]["deduction_month"] if d["applied"] else (d["deposit"].month or f"{d['deposit'].paid_on.year:04d}-{d['deposit'].paid_on.month:02d}"),
        "section": d["deposit"].section, "amount": d["deposit"].amount, "paid_on": d["deposit"].paid_on, "source": d["deposit"].source, "challan_no": d["deposit"].challan_no,
        "detail": {"applied": d["applied"], "unapplied": str(d["deposit"].amount - sum((Decimal(a["amount"]) for a in d["applied"]), ZERO))}} for d in r.deposits])
    await bulk_insert(ctx.write_db, M10Clause34, [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, **row} for row in r.clause34])


async def serialize_tds(db, run_id):
    return await serialize_tables(db, run_id, [(M10DeductionEvent, ["payee_key", "section", "event_date", "voucher_key"]), (M10PayeeSection, ["section", "payee_key"]),
                                               (M10Deposit, ["paid_on", "amount"]), (M10Clause34, ["row_type", "key"])])


define_stage(
    key=STAGE, module=MODULE, title="TDS compliance (deductor side)", depends_on=[TRIAL_BALANCE],
    requires={"mapping_version": True, "tds_turnover": True},
    runner=tds_runner, serialize_outputs=serialize_tds, output_tables=("m10_deduction_event", "m10_payee_section", "m10_deposit", "m10_clause34"),
    description="Per payee and section: was tax deductible, was it deducted at the right rate, deposited by the due date; estimated interest under 201(1A), "
                "40(a)(i)/(ia) disallowance leads, and the clause 34 rows. Every interest and disallowance figure is an estimate or a lead.",
)
