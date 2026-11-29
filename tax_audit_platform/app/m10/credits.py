"""Stage ``m10.credits`` (M10 section 6, the deductee side): the client's income and TDS receivable in the books against Form 26AS (and the AIS / TIS rows).

Matching is by deductor NAME (normalised, exact): the party attributes of the mapping carry no TAN, so TAN bridging is not available (open item). The buckets are
``matched``, ``variance``, ``books_only`` and ``26as_only``; an AIS / TIS "other information" row (SFT) is listed, never concluded on. Findings say "Requires auditor review"."""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.audit.context import FindingDraft, PopulationInfo, RuleContext, StageContext
from app.audit.registry import define_stage, register_rule
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4.common import severity_by_materiality
from app.m4.keys import TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m6 import helpers
from app.m6.common import fmt
from app.models.m10 import M10CreditRecon, TdsPortalEntry

from app.m10.keys import CREDITS_STAGE as STAGE
from app.m10.keys import MODULE
from app.m10.keys import TDS_FILES_PROVIDER as PROVIDER

ZERO = Decimal("0")
TOLERANCE = Decimal("1.00")
REVIEW = "Requires auditor review."
_DROP = {"limited", "ltd", "private", "pvt", "llp", "the"}


def name_key(name: str | None) -> str:
    """Normalised deductor name: lower case, ``&`` as ``and``, punctuation removed, the words limited / ltd / private / pvt / llp removed."""
    text = re.sub(r"[^a-z0-9 ]+", " ", (name or "").casefold().replace("&", " and "))
    return " ".join(w for w in text.split() if w not in _DROP)


@dataclass
class CreditResult:
    rows: list[dict[str, Any]] = field(default_factory=list)
    ais_other: list[dict[str, Any]] = field(default_factory=list)
    has_26as: bool = False
    has_ais: bool = False
    notes: list[str] = field(default_factory=list)


def books_side(books: helpers.Books) -> dict[str, dict[str, Any]]:
    """Per payer: income (credits to revenue ledgers) and TDS receivable (debits to TDS-receivable ledgers) of the vouchers whose counterparty is the payer."""
    out: dict[str, dict[str, Any]] = {}
    for v in books.vouchers:
        income = sum((l.credit - l.debit for l in v.lines if (l.ledger.head or "").startswith("PL.REV.")), ZERO)
        tds = sum((l.debit - l.credit for l in v.lines if "tds_receivable" in l.ledger.tags), ZERO)
        if income == 0 and tds == 0:
            continue
        person = helpers.counterparty(v, books.ledgers)
        if person is None:
            continue
        b = out.setdefault(name_key(person.ledger.name), {"name": person.ledger.name, "income": ZERO, "tds": ZERO, "vouchers": []})
        b["income"] += income
        b["tds"] += tds
        b["vouchers"].append(v.key)
    return out


def portal_side(entries: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[str]]:
    """26AS (final-booked) deductor totals, the AIS TDS rows (amount only) when a deductor has no 26AS row, and the AIS "other information" rows."""
    by: dict[str, dict[str, Any]] = {}
    other: list[dict[str, Any]] = []
    notes: list[str] = []
    skipped = 0
    for e in entries:
        kind = e["raw"].get("kind")
        if e["kind"] == "26as":
            if kind == "tcs":
                continue
            if e["status"] != "F":
                skipped += 1
                continue
            p = by.setdefault(name_key(e["deductor_name"]), {"name": e["deductor_name"], "tan": e["deductor_tan"], "amount": ZERO, "tds": ZERO, "source": "26as", "sections": set()})
            p["amount"] += e["amount_paid_credited"]
            p["tds"] += e["tds_deposited"]
            p["sections"].add(e["section"])
        elif kind == "tds":
            p = by.setdefault(name_key(e["deductor_name"]), {"name": e["deductor_name"], "tan": e["deductor_tan"], "amount": ZERO, "tds": None, "source": "ais", "sections": set()})
            if p["source"] == "ais":
                p["amount"] += e["amount_paid_credited"]
                p["sections"].add(e["section"])
        else:
            other.append({"source": e["raw"].get("source"), "code": e["section"], "description": e["raw"].get("description"), "amount": e["amount_paid_credited"]})
    if skipped:
        notes.append(f"{skipped} Form 26AS row(s) with a status other than F (final) were left out of the comparison")
    return by, other, notes


def reconcile(books: dict[str, dict[str, Any]], portal: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for key in sorted(set(books) | set(portal)):
        b, p = books.get(key), portal.get(key)
        if b and p:
            d_amount = (p["amount"] - b["income"])
            d_tds = None if p["tds"] is None else p["tds"] - b["tds"]
            ok = abs(d_amount) <= TOLERANCE and (d_tds is None or abs(d_tds) <= TOLERANCE)
            bucket = "matched" if ok else "variance"
        else:
            bucket = "books_only" if b else "26as_only"
            d_amount = (p["amount"] if p else -b["income"])
            d_tds = (p["tds"] if p and p["tds"] is not None else (-b["tds"] if b else None))
        rows.append({"deductor_key": key, "deductor_name": (p or b)["name"], "bucket": bucket,
                     "books": {"income": str(b["income"]), "tds": str(b["tds"]), "vouchers": len(b["vouchers"])} if b else {},
                     "portal": {"amount": str(p["amount"]), "tds": None if p["tds"] is None else str(p["tds"]), "tan": p["tan"], "sections": sorted(s for s in p["sections"] if s), "source": p["source"]} if p else {},
                     "differences": {"amount": str(d_amount), "tds": None if d_tds is None else str(d_tds)}})
    return rows


async def credits_runner(ctx: StageContext) -> None:
    firm_id, run_id = ctx.engagement.firm_id, ctx.audit_run_id
    files = (ctx.inputs.provider(PROVIDER, {}) or {}).get("files", [])
    ids = [uuid.UUID(f["id"]) for f in files]
    result = CreditResult(has_26as=any(f["kind"] == "26as" for f in files), has_ais=any(f["kind"] == "ais" for f in files))
    if ids:
        raw = (await ctx.db.execute(select(TdsPortalEntry).where(TdsPortalEntry.tds_portal_file_id.in_(ids)).order_by(TdsPortalEntry.deductor_name, TdsPortalEntry.transaction_date, TdsPortalEntry.id))).scalars()
        entries = [{"kind": e.kind, "deductor_tan": e.deductor_tan, "deductor_name": e.deductor_name, "section": e.section, "amount_paid_credited": e.amount_paid_credited,
                    "tds_deposited": e.tds_deposited, "status": e.status, "raw": e.raw} for e in raw]
        books = getattr(ctx.population, "_m6_books", None)
        if books is None:
            books = await helpers.load_books(ctx.db, ctx.snapshot_id, await ctx.mapping.entries(), ctx.engagement.fy_start)
            ctx.population._m6_books = books  # type: ignore[attr-defined]
        portal_totals, result.ais_other, result.notes = portal_side(entries)
        result.rows = reconcile(books_side(books), portal_totals)
    ctx.population._m10_credits = result  # type: ignore[attr-defined]
    await bulk_insert(ctx.write_db, M10CreditRecon, [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, **r} for r in result.rows])
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_credits(db, run_id):
    return await serialize_tables(db, run_id, [(M10CreditRecon, ["bucket", "deductor_key"])])


define_stage(key=STAGE, module=MODULE, title="TDS credits (26AS / AIS)", depends_on=[TRIAL_BALANCE], requires={"mapping_version": True}, runner=credits_runner,
             serialize_outputs=serialize_credits, output_tables=("m10_credit_recon",),
             description="Compares the TDS credits and income reported in Form 26AS and the AIS / TIS with the income and TDS receivable in the books, by deductor.")


# ----------------------------------------------------------------------------------- rules
def cr(ctx: RuleContext) -> CreditResult:
    return ctx.population._m10_credits  # type: ignore[attr-defined]


def _rule(rule_id: str, title: str, description: str, severity: str):
    return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=("ITA1961:S200_3",), inputs=("materiality.performance",), mapping_refs=("head:PL.REV.*", "tag:tds_receivable"),
                         default_severity=severity, title=title, description=description)


def _pop(run: CreditResult) -> PopulationInfo:
    return PopulationInfo(description="deductors in Form 26AS / AIS and payers in the books", count=len(run.rows))


@_rule("M10.CR.SOURCE_MISSING", "No Form 26AS or AIS uploaded", "The deductee-side reconciliation is skipped until a Form 26AS or AIS / TIS text download is uploaded.", "info")
async def source_missing(ctx: RuleContext) -> list[FindingDraft]:
    run = cr(ctx)
    if run.has_26as or run.has_ais:
        return []
    return [FindingDraft(title="Form 26AS / AIS not uploaded", detail="The TDS credit reconciliation was skipped: upload the Form 26AS (text) or the AIS / TIS text download of the client.",
                         natural_keys=["m10:credits_source_missing"], amount=None, category="source_missing", population=PopulationInfo(description="uploaded files", count=0))]


@_rule("M10.CR.26AS_INCOME_NOT_IN_BOOKS", "Amount credited per 26AS / AIS exceeds the income in the books", "A deductor reports more paid or credited to the client than the books show as income from that payer (possible unrecorded income).", "medium")
async def income_not_in_books(ctx: RuleContext) -> list[FindingDraft]:
    run, out = cr(ctx), []
    for r in run.rows:
        gap = Decimal(r["differences"]["amount"])
        if r["bucket"] in ("variance", "26as_only") and gap > TOLERANCE:
            out.append(FindingDraft(title="Income reported by a deductor is not fully in the books",
                                    detail=(f"{r['deductor_name']}: {r['portal']['source'].upper()} shows {fmt(Decimal(r['portal']['amount']))} paid or credited, the books show "
                                            f"{fmt(Decimal(r['books'].get('income', '0')))}; difference {fmt(gap)}. This is a reconciliation lead, not a conclusion on income. {REVIEW}"),
                                    natural_keys=[f"deductor:{r['deductor_key']}|income"], amount=gap, severity=severity_by_materiality(ctx, gap, "medium", minimum="medium"), category="cr_income",
                                    extra=r, population=_pop(run)))
    return out


@_rule("M10.CR.TDS_NOT_IN_26AS", "TDS receivable in the books without a 26AS credit", "TDS receivable booked from a payer is more than the tax deposited per Form 26AS (the claim is at risk).", "medium")
async def tds_not_in_26as(ctx: RuleContext) -> list[FindingDraft]:
    run, out = cr(ctx), []
    if not run.has_26as:
        return []
    for r in run.rows:
        books_tds = Decimal(r["books"].get("tds", "0"))
        portal_tds = Decimal(r["portal"]["tds"]) if r["portal"] and r["portal"]["tds"] is not None else ZERO
        if books_tds - portal_tds > TOLERANCE:
            out.append(FindingDraft(title="TDS receivable is not supported by Form 26AS", detail=(f"{r['deductor_name']}: TDS receivable in the books {fmt(books_tds)}, tax deposited per Form 26AS {fmt(portal_tds)}; "
                                                                                              f"{fmt(books_tds - portal_tds)} may not be allowed as credit. {REVIEW}"),
                                    natural_keys=[f"deductor:{r['deductor_key']}|tds_not_in_26as"], amount=books_tds - portal_tds, category="cr_tds_not_in_26as", extra=r, population=_pop(run)))
    return out


@_rule("M10.CR.TDS_IN_26AS_NOT_BOOKED", "TDS in Form 26AS not accounted in the books", "Tax deposited per Form 26AS that is not in the TDS receivable of the books.", "low")
async def tds_not_booked(ctx: RuleContext) -> list[FindingDraft]:
    run, out = cr(ctx), []
    for r in run.rows:
        if not r["portal"] or r["portal"]["tds"] is None:
            continue
        gap = Decimal(r["portal"]["tds"]) - Decimal(r["books"].get("tds", "0"))
        if gap > TOLERANCE:
            out.append(FindingDraft(title="TDS per Form 26AS is not in the books", detail=(f"{r['deductor_name']}: Form 26AS shows tax deposited {fmt(Decimal(r['portal']['tds']))}, the books carry "
                                                                                          f"{fmt(Decimal(r['books'].get('tds', '0')))}; {fmt(gap)} is not accounted. {REVIEW}"),
                                    natural_keys=[f"deductor:{r['deductor_key']}|tds_not_booked"], amount=gap, category="cr_tds_not_booked", extra=r, population=_pop(run)))
    return out


@_rule("M10.CR.AIS_OTHER_INFORMATION", "AIS / TIS information not traced to the books", "Specified financial transaction rows of the AIS / TIS (dividends, interest and similar) are listed for the auditor to trace.", "info")
async def ais_other(ctx: RuleContext) -> list[FindingDraft]:
    run = cr(ctx)
    return [FindingDraft(title=f"AIS / TIS reports {o['code'] or 'other information'} from {o['source']}", severity="info",
                         detail=f"{o['description'] or 'Information'} of {fmt(o['amount'])} reported by {o['source']}; it is not matched to the books automatically. {REVIEW}",
                         natural_keys=[f"ais:{o['code']}|{name_key(o['source'])}"], amount=o["amount"], category="cr_ais_other", extra={k: str(v) for k, v in o.items()}, population=_pop(run))
            for o in run.ais_other]
