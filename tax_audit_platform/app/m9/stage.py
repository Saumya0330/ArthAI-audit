"""Stage ``m9.gst`` runner (M9 section 7): the books GST register, ITC and outward matching against the uploaded portal files, the monthly / annual
summary, and Clause 44; then the ``M9.*`` rules (``app.m9.rules``) read the result from ``ctx.population._m9``.

Coverage: a books document is compared with the portal only for months the portal return was uploaded for; the other months are reported as
SKIPPED (``M9.GST.SOURCE_MISSING``) and the remaining checks still run."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4.keys import PARTY_BALANCES, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m6 import helpers
from app.m8.stage import table_rows
from app.m9 import books as books_mod
from app.m9 import matching, recon
from app.m9.keys import DECISION_PROVIDER, MODULE, PORTAL_PROVIDER, STAGE
from app.m9.normalize import ZERO, fy_months
from app.models.m9 import M9BooksGstDoc, M9Clause44, M9Match, M9Summary, PortalDocument

CAPITAL_HEADS = ("BS.NCA.PPE", "BS.NCA.CWIP", "BS.NCA.INTANGIBLES", "BS.NCA.INTANGIBLES_UD")
# Clause 44 covers expenditure on SUPPLIES. These are not supplies (employment is Schedule III, the rest are accounting entries), so they are excluded and listed.
NON_SUPPLY_HEADS = ("PL.EXP.EMPLOYEE", "PL.EXP.PARTNER_REMUNERATION", "PL.EXP.DEPRECIATION")
NON_SUPPLY_SUBHEADS = ("PL.EXP.FINANCE.PARTNER_INTEREST", "PL.EXP.OTHER.BAD_DEBTS", "PL.EXP.OTHER.DONATIONS")
NON_SUPPLY_TAGS = ("provision",)
ITC_PORTAL_SECTIONS = ("B2B", "CDNR")
OUTWARD_PORTAL_SECTIONS = ("B2B", "CDNR")


@dataclass
class M9Result:
    """Everything the rules need (cached on ``ctx.population._m9``)."""

    gstin: str
    fy_start: date
    fy_end: date
    months: list[str]
    allowed_months: list[str]
    books: helpers.Books
    register: books_mod.Register
    portal: list[dict[str, Any]]
    coverage: dict[str, list[str]]  # kind -> months with a parsed file
    itc: list[matching.Match] = field(default_factory=list)
    outward: list[matching.Match] = field(default_factory=list)
    itc_skipped: list[books_mod.BooksDoc] = field(default_factory=list)
    outward_skipped: list[books_mod.BooksDoc] = field(default_factory=list)
    summary: list[dict[str, Any]] = field(default_factory=list)
    sources_3b: dict[str, str] = field(default_factory=dict)
    gstr3b: dict[str, dict[str, dict[str, Decimal]]] = field(default_factory=dict)
    clause44: dict[str, Any] = field(default_factory=dict)
    clause44_excluded: list[dict[str, Any]] = field(default_factory=list)
    doc_ids: dict[str, uuid.UUID] = field(default_factory=dict)  # voucher key -> m9_books_gst_doc id
    tolerance: Decimal = Decimal("1.00")
    window_days: int = 7


# ----------------------------------------------------------------------------------- inputs
async def load_portal(ctx: StageContext, gstin: str) -> list[dict[str, Any]]:
    files = (ctx.inputs.provider(PORTAL_PROVIDER, {}) or {}).get("files", [])
    ids = [uuid.UUID(f["id"]) for f in files if f.get("gstin") == gstin]
    if not ids:
        return []
    rows = (await ctx.db.execute(select(PortalDocument).where(PortalDocument.portal_file_id.in_(ids)).order_by(PortalDocument.kind, PortalDocument.period,
                                                                                                              PortalDocument.section, PortalDocument.doc_date, PortalDocument.doc_no, PortalDocument.id))).scalars()
    return [{"id": r.id, "kind": r.kind, "period": r.period, "section": r.section, "counterparty_gstin": r.counterparty_gstin, "counterparty_name": r.counterparty_name,
             "doc_type": r.doc_type, "doc_no": r.doc_no, "doc_no_norm": r.doc_no_norm, "doc_date": r.doc_date, "value": r.value, "taxable_value": r.taxable_value,
             "igst": r.igst, "cgst": r.cgst, "sgst": r.sgst, "cess": r.cess, "itc_available": r.itc_available, "itc_unavailable_reason": r.itc_unavailable_reason,
             "place_of_supply": r.place_of_supply, "reverse_charge": r.reverse_charge} for r in rows]


def books_to_match(d: books_mod.BooksDoc) -> matching.Doc:
    return matching.Doc(key=d.voucher_key, gstin=d.party_gstin, number_norm=d.doc_no_norm, day=d.doc_date, doc_type=d.doc_type,
                        tax=tuple(d.tax[c] for c in recon.COMPONENTS), taxable=d.taxable_value, ref=d)  # type: ignore[arg-type]


def portal_to_match(r: dict[str, Any]) -> matching.Doc:
    d = matching.Doc(key="", gstin=r["counterparty_gstin"], number_norm=r["doc_no_norm"], day=r["doc_date"], doc_type=r["doc_type"],
                     tax=tuple(r[c] for c in recon.COMPONENTS), taxable=r["taxable_value"], ref=r)  # type: ignore[arg-type]
    return matching.Doc(**{**d.__dict__, "key": matching.portal_key(d)})


def decisions_from(ctx: StageContext, kind: str) -> dict[tuple[str, str], str]:
    rows = (ctx.inputs.provider(DECISION_PROVIDER, {}) or {}).get("decisions", [])
    return {(r["books_key"], r["portal_key"]): r["decision"] for r in rows if r["kind"] == kind}


# ----------------------------------------------------------------------------------- clause 44
def build_clause44(books: helpers.Books, exempt_ledgers: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Lines of expenditure (P&L expense heads and capital additions) split into in-scope lines and the lines excluded (tag ``gst44:out_of_scope`` or not a supply).

    ``exempt_ledgers``: the case-folded expense ledger names the auditor listed as exempt, nil-rated or non-GST supplies."""
    lines: list[dict[str, Any]] = []
    excluded: dict[str, dict[str, Any]] = {}
    for v in books.vouchers:
        has_gst = any(t.startswith("gst_input_") or t.startswith("gst_output_") or t == books_mod.RCM_TAG for ln in v.lines for t in ln.ledger.tags)
        person = helpers.counterparty(v, books.ledgers)
        for ln in v.lines:
            head = ln.ledger.head or ""
            if not (head.startswith("PL.EXP.") or head in CAPITAL_HEADS) or head == "PL.EXP.INV_CHANGE":
                continue
            amount = ln.debit - ln.credit
            reason = ("tagged gst44:out_of_scope" if "gst44:out_of_scope" in ln.ledger.tags else
                      "not a supply (employment, depreciation, bad debts, donations, partner payments or a provision)"
                      if head in NON_SUPPLY_HEADS or (ln.ledger.subhead or "").startswith(NON_SUPPLY_SUBHEADS) or set(NON_SUPPLY_TAGS) & ln.ledger.tags else None)
            if reason:
                e = excluded.setdefault(ln.ledger.key, {"ledger_key": ln.ledger.key, "ledger": ln.ledger.name, "head": head, "amount": ZERO, "reason": reason})
                e["amount"] += amount
                continue
            pl = person.ledger if person else None
            lines.append({"party_key": pl.key if pl is not None else "(no party)", "party_name": pl.name if pl is not None else "(no party)",
                          "registration_type": (pl.party or {}).get("gst_registration_type") if pl is not None else None, "has_gst_lines": has_gst,
                          "exempt": ln.ledger.name.casefold() in exempt_ledgers, "amount": amount})
    return lines, sorted(excluded.values(), key=lambda e: e["ledger_key"])


# ----------------------------------------------------------------------------------- runner
async def gst_runner(ctx: StageContext) -> None:
    inp, firm_id, run_id = ctx.inputs, ctx.engagement.firm_id, ctx.audit_run_id
    gstin = str(inp.get("m9.company_gstin") or "")
    tol = inp.get("m9.amount_tolerance", Decimal("1.00"))
    window = int(inp.get("m9.date_window_days", 7))
    after = int(inp.get("m9.include_2b_periods_after_fy", 8))
    months = fy_months(ctx.engagement.fy_start)
    allowed = fy_months(ctx.engagement.fy_start, after)

    books = getattr(ctx.population, "_m6_books", None)
    if books is None:
        books = await helpers.load_books(ctx.db, ctx.snapshot_id, await ctx.mapping.entries(), ctx.engagement.fy_start)
        ctx.population._m6_books = books  # type: ignore[attr-defined]
    ref_dates = {r.id: r.reference_date for r in (await ctx.db.execute(text(
        f"SELECT v.id, v.reference_date FROM voucher v WHERE {ctx.population.voucher_filter_sql()}"), {"snapshot_id": ctx.snapshot_id})).all()}
    register = books_mod.build_register(books, ref_dates)
    # the mapping keeps only VALID party GSTINs; the ledger master's own GSTIN is shown (and tested) even when it is wrong
    raw = {r.name_key: r.gstin for r in (await ctx.db.execute(text("SELECT name_key, gstin FROM ledger WHERE snapshot_id = :s AND gstin IS NOT NULL AND gstin <> ''"), {"s": ctx.snapshot_id})).all()}
    for d in register.docs:
        if d.party_gstin is None and d.party_ledger_key in raw:
            d.party_gstin = raw[d.party_ledger_key].strip().upper()
    portal = await load_portal(ctx, gstin)

    coverage: dict[str, list[str]] = {k: sorted({r["period"] for r in portal if r["kind"] == k}) for k in ("gstr2b", "gstr2a", "gstr1", "gstr3b")}
    result = M9Result(gstin, ctx.engagement.fy_start, ctx.engagement.fy_end, months, allowed, books, register, portal, coverage, tolerance=tol, window_days=window)

    # ---- ITC: books inward documents against GSTR-2B (months with a 2B file only)
    covered_2b = set(coverage["gstr2b"])
    # a reverse-charge document is not in GSTR-2B (its ITC comes through the 3B), so it is left out of this comparison
    inward = [d for d in register.docs if d.direction == "inward" and d.total_tax > 0 and d.rcm_tax == 0]
    result.itc_skipped = [d for d in inward if recon.month_of(d.voucher_date) not in covered_2b]
    b_docs = [books_to_match(d) for d in inward if recon.month_of(d.voucher_date) in covered_2b]
    p_docs = [portal_to_match(r) for r in portal if r["kind"] == "gstr2b" and r["section"] in ITC_PORTAL_SECTIONS]
    result.itc = matching.run_matching(b_docs, p_docs, tolerance=tol, window_days=window, decisions=decisions_from(ctx, "itc")) if covered_2b else []

    # ---- outward: books documents to registered customers against GSTR-1 (months with a GSTR-1 file only)
    covered_1 = set(coverage["gstr1"])
    outward = [d for d in register.docs if d.direction == "outward" and d.party_gstin]
    result.outward_skipped = [d for d in outward if recon.month_of(d.voucher_date) not in covered_1]
    b_out = [books_to_match(d) for d in outward if recon.month_of(d.voucher_date) in covered_1]
    p_out = [portal_to_match(r) for r in portal if r["kind"] == "gstr1" and r["section"] in OUTWARD_PORTAL_SECTIONS]
    result.outward = matching.run_matching(b_out, p_out, tolerance=tol, window_days=window, decisions=decisions_from(ctx, "outward")) if covered_1 else []

    # ---- GSTR-3B (file rows, else the manual table) and the summary
    three_b_rows = [r for r in portal if r["kind"] == "gstr3b"]
    manual = table_rows(inp.get("m9.gstr3b_manual", []))
    result.gstr3b, result.sources_3b = recon.gstr3b_by_period(three_b_rows, manual, gstin)
    by_kind = lambda k: {p: [r for r in portal if r["kind"] == k and r["period"] == p] for p in coverage[k]}  # noqa: E731
    result.summary = recon.build_summary(recon.SummaryInputs(
        periods=months,
        books_outward=[(recon.month_of(d.voucher_date), recon.sign_of(d.doc_type), d.taxable_value, d.tax)
                       for d in register.docs if d.direction == "outward"],
        books_inward=[(recon.month_of(d.voucher_date), d.taxable_value * recon.sign_of(d.doc_type), {c: d.tax[c] * recon.sign_of(d.doc_type) for c in recon.COMPONENTS},
                       d.rcm_tax * recon.sign_of(d.doc_type)) for d in register.docs if d.direction == "inward"],
        gstr1=by_kind("gstr1"), gstr2b=by_kind("gstr2b"), gstr3b=result.gstr3b, sources_3b=result.sources_3b))

    # ---- clause 44
    exempt = {str(r.get("ledger_name", "")).strip().casefold() for r in table_rows(inp.get("m9.clause44_exempt_ledgers", []))}
    lines, excluded = build_clause44(books, exempt)
    result.clause44, result.clause44_excluded = recon.clause44_table(lines), excluded

    ctx.population._m9 = result  # type: ignore[attr-defined]

    await persist(ctx, result, firm_id, run_id)
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def persist(ctx: StageContext, r: M9Result, firm_id, run_id) -> None:
    doc_rows = []
    for d in r.register.docs:
        r.doc_ids[d.voucher_key] = uuid.uuid4()
        doc_rows.append({"id": r.doc_ids[d.voucher_key], "firm_id": firm_id, "audit_run_id": run_id, "voucher_id": d.voucher_id, "voucher_key": d.voucher_key,
                         "direction": d.direction, "party_ledger_key": d.party_ledger_key, "party_name": d.party_name, "party_gstin": d.party_gstin,
                         "party_registration_type": d.party_registration_type, "doc_type": d.doc_type, "doc_no": d.doc_no, "doc_no_norm": d.doc_no_norm,
                         "doc_no_is_fallback": d.doc_no_is_fallback, "doc_date": d.doc_date, "voucher_date": d.voucher_date, "taxable_value": d.taxable_value,
                         "igst": d.tax["igst"], "cgst": d.tax["cgst"], "sgst": d.tax["sgst"], "cess": d.tax["cess"], "rcm_tax": d.rcm_tax,
                         "expense_ledgers": d.expense_ledgers, "narration": d.narration})
    await bulk_insert(ctx.write_db, M9BooksGstDoc, doc_rows)
    match_rows = []
    for kind, matches in (("itc", r.itc), ("outward", r.outward)):
        for m in matches:
            b, p = (m.books.ref if m.books else None), (m.portal.ref if m.portal else None)
            match_rows.append({
                "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "kind": kind, "gstin": r.gstin,
                "books_doc_id": r.doc_ids.get(b.voucher_key) if b else None, "portal_document_id": p["id"] if p else None,
                "books_key": m.books.key if m.books else None, "portal_key": m.portal.key if m.portal else None, "tier": m.tier, "bucket": m.bucket,
                "differences": m.differences, "decision_applied": m.decision_applied,
                "summary": {"party": (b.party_name if b else (p or {}).get("counterparty_name")), "gstin": (m.books or m.portal).gstin,
                            "books": ({"number": b.doc_no, "date": b.doc_date.isoformat(), "taxable": str(b.taxable_value), "tax": str(b.total_tax), "doc_type": b.doc_type} if b else None),
                            "portal": ({"number": p["doc_no"], "date": p["doc_date"].isoformat() if p["doc_date"] else None, "taxable": str(p["taxable_value"]),
                                        "tax": str(sum((p[c] for c in recon.COMPONENTS), ZERO)), "period": p["period"], "section": p["section"], "doc_type": p["doc_type"],
                                        "itc_available": p["itc_available"]} if p else None)}})
    await bulk_insert(ctx.write_db, M9Match, match_rows)
    await bulk_insert(ctx.write_db, M9Summary, [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "scope": s["scope"], "period": s["period"], "gstin": r.gstin,
                                                 "rows": s["rows"], "sources": s["sources"]} for s in r.summary])
    c44 = r.clause44
    rows44 = [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "row_type": "table", "key": "clause44",
               "data": {k: str(v) for k, v in c44["table"].items()}}]
    rows44 += [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "row_type": "party", "key": p["party_key"],
                "data": {**p, "amount": str(p["amount"]), "no_gst_unclassified": str(p["no_gst_unclassified"])}} for p in c44["parties"]]
    rows44 += [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "row_type": "excluded", "key": e["ledger_key"], "data": {**e, "amount": str(e["amount"])}}
               for e in r.clause44_excluded]
    await bulk_insert(ctx.write_db, M9Clause44, rows44)


async def serialize_gst(db, run_id):
    return await serialize_tables(db, run_id, [(M9BooksGstDoc, ["voucher_key"]), (M9Match, ["kind", "books_key", "portal_key"]), (M9Summary, ["scope", "period"]),
                                               (M9Clause44, ["row_type", "key"])])


define_stage(
    key=STAGE, module=MODULE, title="GST reconciliation and clause 44", depends_on=[TRIAL_BALANCE, PARTY_BALANCES],
    requires={"mapping_version": True, "inputs": ["m9.company_gstin"]},
    runner=gst_runner, serialize_outputs=serialize_gst, output_tables=("m9_books_gst_doc", "m9_match", "m9_summary", "m9_clause44"),
    description="Reconciles the books' GST documents with the uploaded GSTR-2B, GSTR-1 and GSTR-3B (document, monthly and annual), leads for ITC "
                "eligibility and reverse charge, and the Form 3CD clause 44 break-up of expenditure.",
)
