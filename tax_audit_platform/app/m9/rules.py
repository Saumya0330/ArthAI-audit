"""Rules of stage ``m9.gst`` (M9 section 7.3). They state facts and leads from the reconciliations and never conclude on ITC eligibility:
"Requires auditor review". They read the stage result from ``ctx.population._m9``."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4.common import severity_by_materiality
from app.m6.common import fmt, voucher_ev
from app.m9 import matching, recon
from app.m9.books import BooksDoc
from app.m9.defaults import cutoff_date
from app.m9.keys import STAGE
from app.m9.normalize import ZERO, normalise_doc_no, state_code
from app.m9.stage import M9Result
from app.onboarding.validators import validate_gstin

REVIEW = "Requires auditor review."
INPUTS = ("materiality.performance", "m9.amount_tolerance", "m9.date_window_days", "m9.include_2b_periods_after_fy", "m9.gstr3b_manual", "m9.company_gstin",
          "m9.clause44_exempt_ledgers")
REFS = ("tag:gst_input_*", "tag:gst_output_*", "tag:gst_rcm_payable", "tag:gst44:*", "head:PL.EXP.*", "head:PL.REV.*", "head:BS.NCA.*")
CGST = ("CGST:S16_2_AA", "CGST:R36_4")


def m9(ctx: RuleContext) -> M9Result:
    return ctx.population._m9  # type: ignore[attr-defined]  # set by the stage runner


def pop(what: str, count: int, amount: Decimal | None = None) -> PopulationInfo:
    return PopulationInfo(description=what, count=count, amount=amount)


def _rule(rule_id: str, title: str, description: str, severity: str, citations=CGST, params=()):
    return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=citations, params=params, inputs=INPUTS, mapping_refs=REFS,
                         default_severity=severity, title=title, description=description)


def _voucher(ctx: RuleContext, d: BooksDoc):
    return next((v for v in m9(ctx).books.vouchers if v.key == d.voucher_key), None)


def _doc_draft(ctx: RuleContext, d: BooksDoc, title: str, why: str, severity: str | None, category: str, amount: Decimal, extra: dict[str, Any] | None = None,
               population: PopulationInfo | None = None) -> FindingDraft:
    v = _voucher(ctx, d)
    return FindingDraft(
        title=title, severity=severity,
        detail=(f"{d.doc_type.replace('_', ' ').title()} {d.doc_no or '(no number)'}{' (voucher number used)' if d.doc_no_is_fallback else ''} dated {d.doc_date.isoformat()} "
                f"from {d.party_name or 'an unnamed party'} ({d.party_gstin or 'no GSTIN'}): tax {fmt(d.total_tax)} - {why} {REVIEW}"),
        natural_keys=[f"voucher:{d.voucher_key}"], amount=amount, category=category, evidence=[voucher_ev(ctx, v, amount=amount)] if v else [],
        extra={"voucher_key": d.voucher_key, "party_gstin": d.party_gstin, "doc_no": d.doc_no, "tax": {c: str(d.tax[c]) for c in recon.COMPONENTS}, **(extra or {})},
        population=population or pop("books GST documents", 1, amount))


def _portal_draft(title: str, why: str, row: dict[str, Any], severity: str | None, category: str, amount: Decimal, population: PopulationInfo) -> FindingDraft:
    key = f"gstdoc:{row['counterparty_gstin']}|{row['doc_no_norm']}|{row['doc_date']}|{row['doc_type']}"
    return FindingDraft(
        title=title, severity=severity,
        detail=(f"{row['section']} {row['doc_type'].replace('_', ' ')} {row['doc_no']} dated {row['doc_date']} of {row['counterparty_name'] or row['counterparty_gstin']} "
                f"({row['counterparty_gstin']}), return period {row['period']}: tax {fmt(amount)} - {why} {REVIEW}"),
        natural_keys=[key], amount=amount, category=category, extra={"portal_document_id": str(row["id"]), "period": row["period"], "section": row["section"]}, population=population)


def _tax(row: dict[str, Any]) -> Decimal:
    return sum((row[c] for c in recon.COMPONENTS), ZERO)


def _sev(ctx: RuleContext, amount: Decimal, default: str, minimum: str | None = None) -> str:
    return severity_by_materiality(ctx, amount, default, minimum=minimum)


# ----------------------------------------------------------------------------------- ITC
@_rule("M9.ITC.NOT_IN_2B", "ITC booked but not in GSTR-2B", "Books inward documents with ITC booked that have no matching document in the uploaded GSTR-2B (Sec 16(2)(aa), Rule 36(4)).", "medium")
async def not_in_2b(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    rows = [m for m in run.itc if m.bucket == "only_in_books"]
    p = pop("books inward GST documents in months with a GSTR-2B", len(run.itc), sum((m.books.total_tax for m in run.itc if m.books), ZERO))
    return [_doc_draft(ctx, m.books.ref, "ITC booked for a document not found in GSTR-2B",
                       "no document with this supplier GSTIN and number is in the uploaded GSTR-2B. ITC is allowed only on documents reflected in GSTR-2B.",
                       _sev(ctx, m.books.total_tax, "medium", "medium"), "itc_not_in_2b", m.books.total_tax, population=p) for m in rows]


@_rule("M9.ITC.ONLY_IN_2B", "Documents in GSTR-2B not in the books", "GSTR-2B documents with no books entry may be unrecorded purchases.", "medium")
async def only_in_2b(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    rows = [m for m in run.itc if m.bucket == "only_in_portal"]
    p = pop("GSTR-2B B2B and credit/debit note documents", len(run.itc))
    return [_portal_draft("Document in GSTR-2B with no entry in the books", "it is not in the books; it may be an unrecorded purchase.", m.portal.ref,
                          _sev(ctx, m.portal.total_tax, "medium", "medium"), "itc_only_in_2b", m.portal.total_tax, p) for m in rows]


@_rule("M9.ITC.AMOUNT_MISMATCH", "ITC amount differs from GSTR-2B", "A document matched on supplier and number whose tax differs by more than the tolerance.", "low")
async def amount_mismatch(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    out = []
    for m in run.itc:
        if m.tier != "amount_differs":
            continue
        d = m.books.ref
        diff = {c: v["difference"] for c, v in m.differences.items() if c != "taxable" and Decimal(v["difference"]) != 0}
        out.append(_doc_draft(ctx, d, "Tax differs from GSTR-2B", "books and GSTR-2B differ: " + ", ".join(f"{c} {x}" for c, x in diff.items()) + ".", "low", "itc_amount_mismatch",
                              abs(sum((Decimal(x) for x in diff.values()), ZERO)), {"differences": m.differences}, pop("matched ITC documents", len(run.itc))))
    return out


def invoice_fy_end(day: date, fy_start: date, fy_end: date) -> date:
    """End of the financial year that contains ``day`` (the engagement's year shifted by whole years)."""
    for k in range(-6, 7):
        s, e = date(fy_start.year + k, fy_start.month, fy_start.day), date(fy_end.year + k, fy_end.month, fy_end.day)
        if s <= day <= e:
            return e
    return fy_end


@_rule("M9.ITC.TIME_LIMIT", "ITC possibly taken after the Sec 16(4) time limit",
       "Sec 16(4) runs from the financial year of the INVOICE: ITC cannot be taken in a GSTR-3B filed after the cut-off. Leads: (1) a prior-year invoice booked after its own year's cut-off; (2) a document that first appears in a GSTR-2B after the cut-off. The booking date is only a proxy for the 3B in which the ITC was claimed.",
       "high", CGST + ("CGST:S16_4",), params=("gst.itc_time_limit_month_day",))
async def time_limit(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    month, day = (int(x) for x in str(ctx.params.get("gst.itc_time_limit_month_day")).split("-"))
    out = []
    for d in run.register.docs:
        if d.direction != "inward" or d.total_tax <= 0 or d.rcm_tax != 0 or d.doc_date >= run.fy_start:
            continue
        cutoff = cutoff_date(invoice_fy_end(d.doc_date, run.fy_start, run.fy_end), month, day)
        if d.voucher_date > cutoff:
            out.append(_doc_draft(ctx, d, "ITC booked after the Sec 16(4) cut-off of the invoice's year",
                                  f"the invoice is dated {d.doc_date.isoformat()} (an earlier financial year, cut-off {cutoff.isoformat()}) but was booked on {d.voucher_date.isoformat()}. "
                                  "ITC of that year cannot be taken in a GSTR-3B filed after the cut-off; the booking date is a proxy, so confirm the GSTR-3B in which it was claimed.",
                                  "high", "itc_time_limit", d.total_tax, {"invoice_fy_cutoff": cutoff.isoformat(), "basis": "booking_date_proxy"}, pop("prior-year invoices with ITC", len(run.register.docs))))
    cutoff_now = cutoff_date(run.fy_end, month, day)
    first: dict[tuple, str] = {}
    for r in run.portal:
        if r["kind"] == "gstr2b" and r["section"] in ("B2B", "CDNR") and r["doc_date"] and run.fy_start <= r["doc_date"] <= run.fy_end:
            k = (r["counterparty_gstin"], r["doc_no_norm"], r["doc_type"])
            first[k] = min(first.get(k, r["period"]), r["period"])
    for m in {matching.portal_key(m.portal): m for m in run.itc if m.portal and m.books}.values():
        r = m.portal.ref
        k = (r["counterparty_gstin"], r["doc_no_norm"], r["doc_type"])
        y, mo = (int(x) for x in r["period"].split("-"))
        if first.get(k) == r["period"] and date(y, mo, 1) > cutoff_now:
            out.append(_doc_draft(ctx, m.books.ref, "ITC claimed for a document that appears in GSTR-2B after the cut-off",
                                  f"the document first appears in the GSTR-2B of {r['period']}, after {cutoff_now.isoformat()}; ITC of this year's documents cannot be taken in a GSTR-3B filed after that "
                                  "date. This alone does not prove a late claim - check which GSTR-3B claimed it.", "medium", "itc_time_limit", m.books.total_tax,
                                  {"first_2b_period": r["period"], "cutoff": cutoff_now.isoformat(), "basis": "first_2b_period"}, pop("claimed ITC documents", len(run.itc))))
    return out


@_rule("M9.ITC.RULE37_180_DAYS", "ITC to be reversed - supplier not paid within 180 days",
       "From the invoice date, the value plus tax must be paid within the Rule 37 period; the unpaid share of the ITC is reversed (with interest), and may be taken again when paid. Tested from the bill allocations: unpaid at the year end, or paid after the period.",
       "medium", ("CGST:R37",), params=("gst.rule37_days",))
async def rule37(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    days = int(ctx.params.get("gst.rule37_days"))
    voucher_of = {v.key: v for v in run.books.vouchers}
    payments: dict[tuple, list[tuple[date, Decimal]]] = {}
    for v in run.books.vouchers:
        for ln in v.lines:
            for b in ln.bills:
                if b.bill_type == "against_ref":
                    payments.setdefault((ln.ledger.id, normalise_doc_no(b.name)), []).append((v.day, abs(b.amount)))
    out, untestable = [], 0
    for d in run.register.docs:
        if d.direction != "inward" or d.doc_type != "invoice" or d.total_tax <= 0 or d.rcm_tax != 0 or not d.party_ledger_key:
            continue
        v = voucher_of.get(d.voucher_key)
        line = next((ln for ln in v.lines if ln.ledger.key == d.party_ledger_key), None) if v else None
        news = [b for b in (line.bills if line else ()) if b.bill_type == "new_ref"]
        if not news:
            untestable += 1  # no bill-wise tracking: payments cannot be linked to this invoice
            continue
        age = (run.fy_end - d.doc_date).days
        if age <= days:
            continue  # the period has not run out at the year end
        value = sum((abs(b.amount) for b in news), ZERO)
        paid = payments.get((line.ledger.id, d.doc_no_norm), [])
        in_time = sum((a for day_, a in paid if (day_ - d.doc_date).days <= days), ZERO)
        share = max(ZERO, Decimal(1) - in_time / value) if value else Decimal(1)
        if share <= 0:
            continue
        late = sorted((day_ for day_, a in paid if (day_ - d.doc_date).days > days))
        lead = (d.total_tax * share).quantize(Decimal("0.01"))
        state = (f"paid late ({(late[0] - d.doc_date).days} days after the invoice, on {late[0].isoformat()}): reverse with interest, then it may be taken again"
                 if late and sum((a for _day, a in paid), ZERO) >= value else f"{fmt(value - in_time)} of {fmt(value)} not paid within {days} days; {age} days after the invoice date at the year end")
        out.append(_doc_draft(ctx, d, "Supplier not paid within 180 days - ITC reversal lead", f"{state}. ITC on the unpaid share is {fmt(lead)}.", _sev(ctx, lead, "medium"), "itc_rule37", lead,
                              {"age_days": age, "paid_in_time": str(in_time), "invoice_value": str(value), "unpaid_share": str(share.quantize(Decimal('0.0001'))), "late_payment_dates": [x.isoformat() for x in late]},
                              pop("inward invoices tested with bill allocations", len(run.register.docs))))
    if untestable:
        out.append(FindingDraft(title="Rule 37 could not be tested for some invoices", detail=(f"{untestable} inward invoice(s) with ITC have no bill allocation, so payments cannot be linked to them; "
                                                                                                f"Rule 37 was not tested for these. {REVIEW}"),
                                natural_keys=["m9:rule37_not_testable"], severity="info", category="rule37_not_testable", extra={"documents": untestable}, population=pop("inward invoices", len(run.register.docs))))
    return out


def _keyword_hit(text: str, keywords: list[str]) -> str | None:
    t = text.casefold()
    for k in keywords:
        if re.search(rf"(?<![a-z0-9]){re.escape(k.casefold())}(?![a-z0-9])", t):
            return k
    return None


@_rule("M9.ITC.BLOCKED_17_5", "ITC on a possibly blocked item", "ITC booked on an expense ledger or narration that matches a Sec 17(5) category (a lead, never a conclusion).", "medium",
       ("CGST:S17_5",), params=("gst.blocked_17_5_keywords",))
async def blocked(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    keywords = list(ctx.params.get("gst.blocked_17_5_keywords"))
    out = []
    for d in run.register.docs:
        if d.direction != "inward" or d.total_tax <= 0:
            continue
        names = " ".join([e["name"] for e in d.expense_ledgers] + [(e.get("subhead") or "") for e in d.expense_ledgers] + [d.narration or ""])
        hit = _keyword_hit(names, keywords)
        if hit:
            out.append(_doc_draft(ctx, d, "ITC booked on a possibly blocked category",
                                  f"the expense or narration mentions '{hit}', a category listed in Sec 17(5); the exceptions in the section need the auditor's judgement.",
                                  _sev(ctx, d.total_tax, "medium"), "itc_blocked_17_5", d.total_tax, {"keyword": hit}))
    return out


@_rule("M9.ITC.UNAVAILABLE_IN_2B", "ITC claimed where GSTR-2B shows it unavailable", "GSTR-2B marks the document's ITC as unavailable but the books claimed it.", "medium")
async def unavailable(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    out = []
    for m in run.itc:
        if m.books and m.portal and m.portal.ref["itc_available"] is False:
            reason = m.portal.ref["itc_unavailable_reason"] or "no reason given"
            out.append(_doc_draft(ctx, m.books.ref, "ITC booked where GSTR-2B shows it unavailable", f"GSTR-2B ({m.portal.ref['period']}) shows ITC unavailable: {reason}.",
                                  _sev(ctx, m.books.total_tax, "medium"), "itc_unavailable", m.books.total_tax, {"reason": reason}))
    return out


# ----------------------------------------------------------------------------------- reverse charge
@_rule("M9.RCM.NOT_BOOKED", "Possible reverse-charge supply without a liability", "An expense that looks like a notified reverse-charge service, with no GST charged by the supplier and no reverse-charge liability line.", "medium",
       ("CGST:S9_3_4",), params=("gst.rcm_service_keywords",))
async def rcm_not_booked(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    keywords = list(ctx.params.get("gst.rcm_service_keywords"))
    with_rcm = {d.voucher_key for d in run.register.docs if d.rcm_tax != 0}
    with_input = {d.voucher_key for d in run.register.docs if d.direction == "inward" and d.total_tax > 0}
    out = []
    for v in run.books.vouchers:
        if v.key in with_rcm or v.key in with_input:
            continue
        for ln in v.lines:
            head = ln.ledger.head or ""
            if not head.startswith("PL.EXP.") or ln.debit <= 0:
                continue
            hit = _keyword_hit(f"{ln.ledger.name} {v.narration or ''}", keywords)
            if hit:
                person = next((x.ledger for x in v.lines if x.ledger.id == v.party_ledger_id), None)
                reg = (person.party or {}).get("gst_registration_type", "unknown") if person is not None and person.party else "unknown"
                out.append(FindingDraft(
                    title="Possible reverse-charge supply with no liability booked",
                    detail=(f"{v.type_name} {v.number} dated {v.day.isoformat()}: {ln.ledger.name} {fmt(ln.debit)} mentions '{hit}', a category notified for reverse charge; the supplier "
                            f"is {reg} and the voucher has no GST charged and no reverse-charge liability line. {REVIEW}"),
                    natural_keys=[f"voucher:{v.key}", f"ledger:{ln.ledger.key}"], amount=ln.debit, severity=_sev(ctx, ln.debit, "medium"), category="rcm_not_booked",
                    evidence=[voucher_ev(ctx, v, amount=ln.debit)], extra={"keyword": hit, "supplier_registration": reg}, population=pop("expense lines without GST", len(run.books.vouchers))))
                break
    return out


@_rule("M9.RCM.3B_MISMATCH", "Reverse-charge liability differs from GSTR-3B", "Books reverse-charge liability against GSTR-3B Table 3.1(d), for the months a GSTR-3B is available.", "low", ("CGST:S9_3_4",))
async def rcm_3b(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    tol = ctx.inputs.get("m9.amount_tolerance", Decimal("1.00"))
    out = []
    for row in run.summary:
        r = row["rows"]["rcm"]
        if row["scope"] != "annual" or r["gstr3b"] is None:
            continue
        books, filed = Decimal(r["books"]["tax"]), Decimal(r["gstr3b"]["tax"])
        covered = [p for p in run.months if p in run.gstr3b]
        partial = f" (GSTR-3B available for {len(covered)} of 12 months; the books figure is for the whole year)" if len(covered) < 12 else ""
        if abs(books - filed) > tol and len(covered) == 12:
            out.append(FindingDraft(title="Reverse-charge liability in the books differs from GSTR-3B",
                                    detail=f"Books reverse-charge tax {fmt(books)}, GSTR-3B Table 3.1(d) {fmt(filed)}, difference {fmt(books - filed)}{partial}. {REVIEW}",
                                    natural_keys=["m9:rcm_3b_annual"], amount=abs(books - filed), category="rcm_3b", extra=r, population=pop("reverse-charge tax", 12)))
    return out


# ----------------------------------------------------------------------------------- outward
def _vec_diff(a: dict[str, str], b: dict[str, str]) -> dict[str, Decimal]:
    return {k: Decimal(a[k]) - Decimal(b[k]) for k in a}


def _tax_of(v: dict[str, str]) -> Decimal:
    return sum((Decimal(v[c]) for c in recon.COMPONENTS), ZERO)


@_rule("M9.OUT.BOOKS_VS_GSTR1", "Turnover or output tax differs from GSTR-1", "Books outward taxable value and tax against GSTR-1, month by month and for the year when all months are filed.", "medium")
async def books_vs_gstr1(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    tol = ctx.inputs.get("m9.amount_tolerance", Decimal("1.00"))
    out = []
    full = all(m in run.coverage["gstr1"] for m in run.months)
    for row in run.summary:
        o = row["rows"]["outward"]
        if o["gstr1"] is None or (row["scope"] == "annual" and not full):
            continue
        d = _vec_diff(o["books"], o["gstr1"])
        if abs(d["taxable"]) > tol or abs(sum((d[c] for c in recon.COMPONENTS), ZERO)) > tol:
            tax_diff = sum((d[c] for c in recon.COMPONENTS), ZERO)
            out.append(FindingDraft(
                title=f"Books and GSTR-1 differ ({row['period']})",
                detail=(f"{row['period']}: books taxable value {fmt(Decimal(o['books']['taxable']))}, GSTR-1 {fmt(Decimal(o['gstr1']['taxable']))} (difference {fmt(d['taxable'])}); "
                        f"tax difference {fmt(tax_diff)}. {REVIEW}"), natural_keys=[f"m9:out_books_gstr1:{row['period']}"], amount=max(abs(d['taxable']), abs(tax_diff)),
                severity=_sev(ctx, max(abs(d["taxable"]), abs(tax_diff)), "medium"), category="outward_books_vs_gstr1", extra=o, population=pop("outward supplies", 1)))
    return out


@_rule("M9.OUT.GSTR1_VS_3B", "Liability in GSTR-1 differs from GSTR-3B", "Tax liability declared in GSTR-1 against GSTR-3B Table 3.1(a) and (b), month by month.", "medium")
async def gstr1_vs_3b(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    tol = ctx.inputs.get("m9.amount_tolerance", Decimal("1.00"))
    out = []
    for row in run.summary:
        o = row["rows"]["outward"]
        if row["scope"] != "monthly" or o["gstr1"] is None or o["gstr3b"] is None:
            continue
        g1, g3 = _tax_of(o["gstr1"]), _tax_of(o["gstr3b"])
        if abs(g1 - g3) > tol:
            out.append(FindingDraft(
                title=f"GSTR-1 and GSTR-3B liability differ ({row['period']})",
                detail=f"{row['period']}: GSTR-1 tax {fmt(g1)}, GSTR-3B tax {fmt(g3)}, difference {fmt(g1 - g3)} (3B source: {', '.join(row['sources']['gstr3b_source'])}). {REVIEW}",
                natural_keys=[f"m9:out_gstr1_3b:{row['period']}"], amount=abs(g1 - g3), severity=_sev(ctx, abs(g1 - g3), "medium"), category="outward_gstr1_vs_3b",
                extra=o, population=pop("monthly returns", 1)))
    return out


@_rule("M9.OUT.ONLY_IN_GSTR1", "Outward invoice in GSTR-1 but not in the books", "A B2B or credit/debit note document declared in GSTR-1 that has no entry in the books.", "medium")
async def only_in_gstr1(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    p = pop("GSTR-1 B2B and credit/debit note documents", len(run.outward))
    return [_portal_draft("Document in GSTR-1 with no entry in the books", "it is declared as an outward supply but is not in the books.", m.portal.ref,
                          _sev(ctx, m.portal.total_tax, "medium"), "outward_only_in_gstr1", m.portal.total_tax, p) for m in run.outward if m.bucket == "only_in_portal"]


@_rule("M9.OUT.ONLY_IN_BOOKS", "Outward invoice in the books but not in GSTR-1", "A books outward document to a registered customer that is not in GSTR-1.", "medium")
async def only_in_books_out(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    return [_doc_draft(ctx, m.books.ref, "Outward document not found in GSTR-1", "no document with this customer GSTIN and number is in the uploaded GSTR-1.",
                       _sev(ctx, m.books.total_tax, "medium"), "outward_only_in_books", m.books.total_tax, population=pop("books outward documents in months with a GSTR-1", len(run.outward)))
            for m in run.outward if m.bucket == "only_in_books"]


# ----------------------------------------------------------------------------------- GSTIN
@_rule("M9.GSTIN.INVALID_PARTY", "Party GSTIN fails the format or check-character test", "Party GSTINs on GST documents that are not valid.", "low", ())
async def invalid_party(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    seen: dict[str, BooksDoc] = {}
    for d in run.register.docs:
        if d.party_gstin and d.party_ledger_key and d.party_ledger_key not in seen and validate_gstin(d.party_gstin).errors:
            seen[d.party_ledger_key] = d
    return [FindingDraft(title="Party GSTIN is not valid", detail=f"{d.party_name}: GSTIN {d.party_gstin} fails the format or check-character test. {REVIEW}", natural_keys=[f"ledger:{k}"],
                         amount=None, category="gstin_invalid", extra={"gstin": d.party_gstin}, population=pop("parties with a GSTIN", len(seen))) for k, d in seen.items()]


@_rule("M9.GSTIN.TAX_TYPE_MISMATCH", "Tax type does not fit the states", "IGST charged between two parties in one state, or CGST/SGST between different states (state codes from the GSTINs).", "low", ())
async def tax_type_mismatch(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    own = state_code(run.gstin)
    out = []
    for d in run.register.docs:
        other = state_code(d.party_gstin)
        if not (own and other) or d.total_tax <= 0:
            continue
        intra = own == other
        if (intra and d.tax["igst"] > 0) or (not intra and (d.tax["cgst"] > 0 or d.tax["sgst"] > 0)):
            out.append(_doc_draft(ctx, d, "Tax type does not fit the states of the parties",
                                  f"own state {own}, party state {other}: " + ("IGST charged within one state." if intra else "CGST/SGST charged between different states."), "low", "tax_type_mismatch", d.total_tax))
    return out


# ----------------------------------------------------------------------------------- sources and clause 44
@_rule("M9.GST.SOURCE_MISSING", "Portal data not uploaded for some months", "A reconciliation was skipped for months with no uploaded return. The rest of the checks still ran.", "info", ())
async def source_missing(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    needs = {"gstr2b": "ITC reconciliation (books to GSTR-2B)", "gstr1": "outward reconciliation (books to GSTR-1)", "gstr3b": "GSTR-1 to GSTR-3B and reverse-charge comparison"}
    out = []
    for kind, what in needs.items():
        have = set(run.coverage[kind]) | (set(run.sources_3b) if kind == "gstr3b" else set())
        missing = [m for m in run.months if m not in have]
        if missing:
            out.append(FindingDraft(title=f"{kind.upper().replace('GSTR', 'GSTR-')} not uploaded for {len(missing)} month(s)",
                                    detail=f"The {what} was skipped for {', '.join(missing)}: no {kind.upper().replace('GSTR', 'GSTR-')} was uploaded. Upload the return to include these months.",
                                    natural_keys=[f"m9:source_missing:{kind}"], amount=None, category="source_missing", extra={"kind": kind, "months": missing}, population=pop("months of the year", 12)))
    return out


@_rule("M9.C44.REGISTRATION_UNKNOWN", "Supplier registration status unknown (clause 44)", "Expenditure with a supplier whose GST registration type is unknown is reported as unregistered and listed here.", "low", ("ITA1961:FORM3CD_CL44",))
async def registration_unknown(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    unknown = [p for p in run.clause44["parties"] if p["registration_type"] in ("unknown", None) and p["amount"] != 0]
    return [FindingDraft(title="Supplier GST registration is unknown", detail=(f"{p['party_name']}: expenditure {fmt(p['amount'])} is shown as unregistered in clause 44 because the registration type is "
                                                                              f"unknown. Record it in the mapping to place it correctly. {REVIEW}"),
                         natural_keys=[f"party:{p['party_key']}"], amount=abs(p["amount"]), severity=_sev(ctx, abs(p["amount"]), "low"), category="clause44_unknown",
                         extra={"vouchers": p["vouchers"]}, population=pop("clause 44 parties", len(run.clause44["parties"]))) for p in unknown]


@_rule("M9.C44.REGISTERED_NO_GST", "Registered supplier without GST on the voucher (clause 44)",
       "A registered supplier's voucher with no GST may be an exempt or nil-rated supply, a composition dealer, a reverse-charge supply or an item with a missing tax split; it is shown under 'other registered' until the expense ledger is listed as exempt.",
       "low", ("ITA1961:FORM3CD_CL44",))
async def registered_no_gst(ctx: RuleContext) -> list[FindingDraft]:
    run = m9(ctx)
    rows = [p for p in run.clause44["parties"] if p["no_gst_unclassified"] != 0]
    return [FindingDraft(title="Registered supplier's expenditure without GST needs classification",
                         detail=(f"{p['party_name']} ({p['registration_type']}): {fmt(p['no_gst_unclassified'])} on vouchers with no GST is shown under other registered suppliers in clause 44. "
                                 f"If the supply is exempt, nil-rated or non-GST, list the expense ledger in the input m9.clause44_exempt_ledgers; if the supplier is a composition dealer, correct its registration type. {REVIEW}"),
                         natural_keys=[f"party:{p['party_key']}"], amount=abs(p["no_gst_unclassified"]), severity=_sev(ctx, abs(p["no_gst_unclassified"]), "low"), category="clause44_no_gst",
                         population=pop("clause 44 parties", len(run.clause44["parties"]))) for p in rows]
