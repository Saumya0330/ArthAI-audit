"""Clause providers (M11 section 6.1). Each provider turns one clause (or one family of clauses sharing a ``source_ref``) into a BASELINE value with a status and lineage.
Providers read other modules' outputs from the HEAD (latest completed run) of the stage that produced them and record which head was used; they never conclude: a clause built from
findings includes only findings concluded ``exception_reportable`` and lists the open ones as pending.

Statuses: ``auto`` (computed or copied), ``needs_input`` (the auditor must supply or confirm), ``source_missing`` (the source stage has not run or the provider is not available),
``not_applicable`` (set by the assembler for a constitution the clause does not apply to)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Awaitable, Callable

from sqlalchemy import select

from app.audit.context import StageContext
from app.audit.staleness import StageHead
from app.m11.catalogue import Clause
from app.models.audit_framework import Finding
from app.models.m4 import M4StockSummary
from app.models.m8 import M8StatementLine
from app.models.m9 import M9Clause44
from app.models.m10 import M10Clause34
from app.models.onboarding import ClientGstRegistration, EngagementMember
from app.models.tenancy import Client, Engagement
from app.onboarding import reference_data as ref

ZERO = Decimal("0")
Provider = Callable[["Assembly", Clause], Awaitable["Resolved"]]
PROVIDERS: dict[str, Provider] = {}
NOT_BUILT = "the computation of this clause is not available in this version; enter the clause through the edit overlay"
PENDING_STATES = (None,)  # a finding is open until it has a conclusion


@dataclass
class Resolved:
    value: Any
    status: str
    note: str | None = None
    lineage: dict[str, Any] = field(default_factory=dict)
    used_heads: dict[str, Any] = field(default_factory=dict)


@dataclass
class Assembly:
    ctx: StageContext
    engagement: Engagement
    client: Client
    heads: dict[str, StageHead]
    cache: dict[str, Any] = field(default_factory=dict)

    @property
    def db(self):
        return self.ctx.db

    def head(self, stage_key: str) -> StageHead | None:
        h = self.heads.get(stage_key)
        return h

    def used(self, *stage_keys: str) -> dict[str, Any]:
        return {k: {"audit_run_id": str(self.heads[k].audit_run_id), "finished_at": self.heads[k].finished_at.isoformat() if self.heads[k].finished_at else None} for k in stage_keys if k in self.heads}


def provider(*refs: str):
    def deco(fn: Provider) -> Provider:
        for r in refs:
            PROVIDERS[r] = fn
        return fn

    return deco


def missing(stage_key: str) -> Resolved:
    return Resolved(None, "source_missing", f"stage {stage_key} has not run for this engagement; run it and assemble again")


def money(x: Decimal | None) -> str | None:
    return None if x is None else str(x)


# ----------------------------------------------------------------------------------- identity (clauses 1-7)
@provider("identity.name")
async def identity_name(a: Assembly, c: Clause) -> Resolved:
    return Resolved(a.client.name, "auto", lineage={"source": "client.name"})


@provider("identity.address")
async def identity_address(a: Assembly, c: Clause) -> Resolved:
    addr = a.client.address
    return Resolved(addr, "auto" if addr else "needs_input", None if addr else "the client has no address recorded", {"source": "client.address"})


@provider("identity.pan")
async def identity_pan(a: Assembly, c: Clause) -> Resolved:
    return Resolved({"pan": a.client.pan, "aadhaar": None}, "auto" if a.client.pan else "needs_input", None if a.client.pan else "the client has no PAN recorded", {"source": "client.pan"})


@provider("identity.indirect_tax")
async def identity_indirect_tax(a: Assembly, c: Clause) -> Resolved:
    regs = (await a.db.execute(select(ClientGstRegistration).where(ClientGstRegistration.client_id == a.client.id, ClientGstRegistration.status == "active")
                               .order_by(ClientGstRegistration.gstin))).scalars().all()
    if regs:
        return Resolved({"liable": True, "registrations": [{"type": "GST", "number": r.gstin, "state_code": r.state_code} for r in regs]}, "auto", lineage={"source": "client_gst_registration"})
    known_none = a.client.gst_registration_status in ("not_registered", "unregistered")
    return Resolved({"liable": False, "registrations": []} if known_none else None, "auto" if known_none else "needs_input",
                    None if known_none else "no GST registration is recorded and the client's registration status is not 'not registered'; confirm whether any indirect tax number exists", {"source": "client"})


@provider("identity.status")
async def identity_status(a: Assembly, c: Clause) -> Resolved:
    info = ref.CONSTITUTIONS.get(a.client.constitution or "")
    label = getattr(info, "label", None) or getattr(info, "name", None) or a.client.constitution
    return Resolved({"code": a.client.constitution, "label": label}, "auto" if a.client.constitution else "needs_input", None if a.client.constitution else "the client's constitution is not recorded",
                    {"source": "client.constitution"})


@provider("identity.previous_year")
async def identity_previous_year(a: Assembly, c: Clause) -> Resolved:
    return Resolved({"from": a.engagement.fy_start.isoformat(), "to": a.engagement.fy_end.isoformat()}, "auto", lineage={"source": "engagement"})


@provider("identity.assessment_year")
async def identity_assessment_year(a: Assembly, c: Clause) -> Resolved:
    return Resolved(a.engagement.assessment_year, "auto", lineage={"source": "engagement.assessment_year"})


# ----------------------------------------------------------------------------------- clause 9(a): partners from M2
@provider("m11.partners")
async def partners(a: Assembly, c: Clause) -> Resolved:
    members = (await a.db.execute(select(EngagementMember).where(EngagementMember.engagement_id == a.engagement.id).order_by(EngagementMember.created_at, EngagementMember.id))).scalars().all()
    rows = [{"name": m.name, "pan": m.pan, "role": m.role, "profit_share_pct": money(m.profit_share_pct)} for m in members]
    total = sum((m.profit_share_pct or ZERO for m in members), ZERO)
    if not rows:
        return Resolved(None, "needs_input", "no partners or members are recorded for the engagement", {"source": "engagement_member"})
    note = None if total == 100 else f"the profit-sharing ratios add up to {total}, not 100"
    return Resolved({"partners": rows, "total_ratio": str(total)}, "auto" if total == 100 else "needs_input", note, {"source": "engagement_member", "members": len(rows)})


# ----------------------------------------------------------------------------------- imports: M8, M9, M10, M4
async def m8_lines(a: Assembly) -> dict[str, M8StatementLine] | None:
    head = a.head("m8.statements")
    if head is None:
        return None
    if "m8" not in a.cache:
        rows = (await a.db.execute(select(M8StatementLine).where(M8StatementLine.audit_run_id == head.audit_run_id))).scalars()
        a.cache["m8"] = {r.line_code: r for r in rows}
    return a.cache["m8"]


def _ratio(num: Decimal | None, den: Decimal | None) -> str | None:
    if num is None or den is None or den == 0:
        return None
    return str((num / den * 100).quantize(Decimal("0.01")))


@provider("m11.ratios")
async def ratios(a: Assembly, c: Clause) -> Resolved:
    lines = await m8_lines(a)
    if lines is None:
        return missing("m8.statements")
    g = lambda code, cur=True: (getattr(lines.get(code), "current_amount" if cur else "previous_amount", None) if lines.get(code) else (ZERO if cur else None))  # noqa: E731

    def year(cur: bool) -> dict[str, Any]:
        turnover = g("PL.REV_OPS", cur)
        if turnover is None:
            return {}
        cost = sum(((g(k, cur) or ZERO) for k in ("PL.MATERIALS", "PL.PURCHASES", "PL.INV_CHANGE")), ZERO)
        stock = g("BS.CA.INVENTORIES", cur) or ZERO
        pat = g("PL.PAT", cur)
        return {"turnover": turnover, "gross_profit": turnover - cost, "net_profit": pat, "stock": stock, "materials": g("PL.MATERIALS", cur) or ZERO}

    now, before = year(True), year(False)
    rows = [{"serial": 1, "particulars": "Total turnover of the assessee", "previous_year": money(now.get("turnover")), "preceding_previous_year": money(before.get("turnover"))},
            {"serial": 2, "particulars": "Gross profit / turnover (per cent)", "previous_year": _ratio(now.get("gross_profit"), now.get("turnover")), "preceding_previous_year": _ratio(before.get("gross_profit"), before.get("turnover")),
             "basis": "gross profit = turnover less purchases, materials consumed and change in inventories [VERIFY Guidance Note]"},
            {"serial": 3, "particulars": "Net profit / turnover (per cent)", "previous_year": _ratio(now.get("net_profit"), now.get("turnover")), "preceding_previous_year": _ratio(before.get("net_profit"), before.get("turnover"))},
            {"serial": 4, "particulars": "Stock-in-trade / turnover (per cent)", "previous_year": _ratio(now.get("stock"), now.get("turnover")), "preceding_previous_year": _ratio(before.get("stock"), before.get("turnover"))},
            {"serial": 5, "particulars": "Material consumed / finished goods produced", "previous_year": None, "preceding_previous_year": None,
             "basis": "finished goods produced is not in the books' statements; enter it for a manufacturing concern"}]
    return Resolved({"rows": rows}, "needs_input" if not before else "auto", None if before else "no preceding-year figures: upload the prior-year books or enter the column", {"source": "m8.statements", "lines": sorted(lines)[:0]}, a.used("m8.statements"))


@provider("m9.clause44")
async def clause44(a: Assembly, c: Clause) -> Resolved:
    head = a.head("m9.gst")
    if head is None:
        return missing("m9.gst")
    rows = (await a.db.execute(select(M9Clause44).where(M9Clause44.audit_run_id == head.audit_run_id))).scalars().all()
    table = next((r.data for r in rows if r.row_type == "table"), None)
    if table is None:
        return missing("m9.gst")
    value = {"rows": [{"sl_no": 1, "total_expenditure": table["total"], "exempt_goods_services": table["exempt_nil"], "composition": table["composition"], "other_registered": table["other_registered"],
                       "total_registered": table["total_registered"], "not_registered": table["unregistered"]}], "memo": {"registered_no_gst_unclassified": table.get("registered_no_gst_unclassified"),
                                                                                                                          "unregistered_unknown": table.get("unregistered_unknown")}}
    unclassified = Decimal(table.get("registered_no_gst_unclassified") or "0")
    return Resolved(value, "needs_input" if unclassified else "auto", f"{unclassified} of registered suppliers' expenditure has no GST on the voucher and is not listed as exempt: classify it" if unclassified else None,
                    {"source": "m9_clause44", "parties": sum(1 for r in rows if r.row_type == "party")}, a.used("m9.gst"))


@provider("m10.34a", "m10.34b", "m10.34c")
async def clause34(a: Assembly, c: Clause) -> Resolved:
    head = a.head("m10.tds")
    if head is None:
        return missing("m10.tds")
    want = "34" + c.clause[-2]  # "34(a)" -> "34a"
    rows = (await a.db.execute(select(M10Clause34).where(M10Clause34.audit_run_id == head.audit_run_id, M10Clause34.row_type == want).order_by(M10Clause34.key))).scalars().all()
    value = {"rows": [r.data for r in rows]}
    note = {"34a": "the columns follow the plan and must be mapped to the notified form", "34b": None, "34c": "interest is an ESTIMATE"}[want]
    if want == "34b" and any(not r.data.get("entered") and Decimal(r.data.get("tds_per_books", "0")) > 0 for r in rows):
        return Resolved(value, "needs_input", "a quarter with tax deducted in the books has no statement entered", {"source": "m10_clause34"}, a.used("m10.tds"))
    return Resolved(value, "auto", note, {"source": "m10_clause34"}, a.used("m10.tds"))


@provider("m4.35a")
async def quantitative(a: Assembly, c: Clause) -> Resolved:
    head = a.head("m4.inventory")
    if head is None:
        return missing("m4.inventory")
    rows = (await a.db.execute(select(M4StockSummary).where(M4StockSummary.audit_run_id == head.audit_run_id).order_by(M4StockSummary.item_name))).scalars().all()
    if not rows:
        return Resolved(c.default, "auto", "no stock items in the books", {"source": "m4_stock_summary"}, a.used("m4.inventory"))
    items = []
    for r in rows:
        closing = r.export_closing_qty if r.export_closing_qty is not None else r.computed_closing_qty
        items.append({"item": r.item_name, "unit": r.unit, "opening": str(r.opening_qty), "purchases": str(r.inward_qty), "sales": str(r.outward_qty), "closing": str(closing),
                      "shortage_excess": str(r.export_closing_qty - r.computed_closing_qty) if r.export_closing_qty is not None else None})
    return Resolved({"items": items}, "needs_input", "all stock items are listed; choose the principal items and confirm that the concern trades rather than manufactures", {"source": "m4_stock_summary", "items": len(items)}, a.used("m4.inventory"))


# ----------------------------------------------------------------------------------- findings-based clauses (21, 31): only what the auditor concluded
def _findings_provider(stage_key: str):
    async def run(a: Assembly, c: Clause) -> Resolved:
        head = a.head(stage_key)
        if head is None:
            return missing(stage_key)
        key = c.clause
        rows = (await a.db.execute(select(Finding).where(Finding.audit_run_id == head.audit_run_id, Finding.stage_key == stage_key).order_by(Finding.rule_id, Finding.amount, Finding.fingerprint))).scalars().all()
        mine = [f for f in rows if (f.extra or {}).get("clause_candidate") in (key, _group(key))]
        concluded = [f for f in mine if f.conclusion == "exception_reportable"]
        pending = [f for f in mine if f.conclusion is None]
        value = {"findings": [{"finding_id": str(f.id), "title": f.title, "amount": money(f.amount), "rule_id": f.rule_id} for f in concluded]} if concluded else c.default
        lineage = {"source": f"{stage_key} findings", "concluded": [str(f.id) for f in concluded], "pending_findings": [str(f.id) for f in pending]}
        if pending:
            return Resolved(value, "needs_input", f"{len(pending)} finding(s) for this clause have no conclusion yet", lineage, a.used(stage_key))
        return Resolved(value, "auto", None, lineage, a.used(stage_key))

    return run


def _group(clause: str) -> str:
    return "31(ba-bd)" if clause in ("31(ba)", "31(bb)", "31(bc)", "31(bd)") else clause


for _ref, _stage in (("m6.21a", "m6.scrutiny"), ("m6.21d", "m6.scrutiny"), ("m6.31ba", "m6.scrutiny"), ("m6.31bb", "m6.scrutiny"), ("m6.31bc", "m6.scrutiny"), ("m6.31bd", "m6.scrutiny"),
                     ("m6.31d", "m6.scrutiny"), ("m6.31e", "m6.scrutiny"), ("m10.21b", "m10.tds")):
    PROVIDERS[_ref] = _findings_provider(_stage)


# ----------------------------------------------------------------------------------- computations not available yet
def _not_built(a_ref: str):
    async def run(a: Assembly, c: Clause) -> Resolved:
        return Resolved(None, "source_missing", NOT_BUILT, {"source": a_ref})

    return run


# the computed clauses are registered by app.m11.computed; a reference with no provider there falls back to this
for _ref in ():
    PROVIDERS.setdefault(_ref, _not_built(_ref))


# ----------------------------------------------------------------------------------- clause 8: Sec 44AB applicability (computed, auditor-confirmed)
@provider("m11.applicability")
async def applicability(a: Assembly, c: Clause) -> Resolved:
    lines = await m8_lines(a)
    if lines is None:
        return missing("m8.statements")
    p = a.ctx.params
    business_limit, low_cash_limit = p.get("sec44ab.business_turnover_limit"), p.get("sec44ab.business_turnover_limit_low_cash")
    cash_pct, prof_limit = p.get("sec44ab.cash_ratio_limit_pct"), p.get("sec44ab.profession_receipts_limit")
    turnover = lines["PL.REV_OPS"].current_amount if "PL.REV_OPS" in lines else ZERO
    total_exp = lines["PL.TOTAL_EXP"].current_amount if "PL.TOTAL_EXP" in lines else ZERO
    profile = a.ctx.engagement.profile or {}
    activity = profile.get("activity_type", "unknown")
    figures: dict[str, Any] = {"turnover_per_books": str(turnover), "business_limit": str(business_limit), "business_limit_when_cash_within": str(low_cash_limit), "profession_limit": str(prof_limit)}
    reasons: list[str] = []
    clauses: list[str] = []
    cash = a.head("m6.scrutiny")
    limit = business_limit
    if cash is not None:
        from app.models.m6 import M6CashSummary  # noqa: PLC0415

        rows = (await a.db.execute(select(M6CashSummary).where(M6CashSummary.audit_run_id == cash.audit_run_id))).scalars().all()
        receipts, payments = sum((r.cash_receipts for r in rows), ZERO), sum((r.cash_payments for r in rows), ZERO)
        r_pct = (receipts / turnover * 100) if turnover else ZERO
        p_pct = (payments / total_exp * 100) if total_exp else ZERO
        figures |= {"cash_receipts": str(receipts), "cash_receipts_pct_of_turnover": str(r_pct.quantize(Decimal("0.01"))), "cash_payments": str(payments), "cash_payments_pct_of_expenses": str(p_pct.quantize(Decimal("0.01"))),
                    "cash_ratio_limit_pct": str(cash_pct), "denominators": "turnover per books and total expenses per books (proxies for total receipts and total payments) [VERIFY Guidance Note]"}
        if r_pct <= cash_pct and p_pct <= cash_pct:
            limit = low_cash_limit
            reasons.append(f"cash receipts ({r_pct.quantize(Decimal('0.01'))}%) and cash payments ({p_pct.quantize(Decimal('0.01'))}%) do not exceed {cash_pct}%, so the higher limit applies")
    else:
        reasons.append("the cash test was not evaluated (stage m6.scrutiny has not run); the lower limit is used")
    figures["business_limit_used"] = str(limit)
    if activity in ("business", "both", "unknown") and turnover > limit:
        clauses.append("44AB(a)")
        reasons.append(f"business turnover {turnover} exceeds {limit}")
    if activity in ("profession", "both") and turnover > prof_limit:
        clauses.append("44AB(b)")
        reasons.append(f"professional receipts {turnover} exceed {prof_limit}")
    if profile.get("sec_44ad4_applicable") == "yes":
        clauses.append("44AB(e)")
        reasons.append("the presumptive provisions are not applicable to the assessee under section 44AD(4) [VERIFY]")
    if profile.get("declared_profit_below_presumptive") == "yes" and profile.get("income_exceeds_basic_exemption") == "yes":
        clauses.append("44AB(d)")
        reasons.append("profits are declared below the presumptive level and income exceeds the basic exemption limit [VERIFY]")
    value = {"clauses": sorted(set(clauses)), "reasons": reasons, "figures": figures}
    if not clauses:
        return Resolved(value, "needs_input", "no limb of section 44AB is indicated by the books and the profile: the audit may be voluntary or under another law; the auditor decides", {"source": "m8.statements"}, a.used("m8.statements", "m6.scrutiny"))
    return Resolved(value, "auto", "computed; the auditor confirms", {"source": "m8.statements, engagement profile"}, a.used("m8.statements", "m6.scrutiny"))


# ----------------------------------------------------------------------------------- clause 23: related parties (a listing, no judgement)
@provider("m11.related_parties")
async def related_parties(a: Assembly, c: Clause) -> Resolved:
    from app.m6 import helpers  # noqa: PLC0415

    books = getattr(a.ctx.population, "_m6_books", None)
    if books is None:
        books = await helpers.load_books(a.db, a.ctx.snapshot_id, await a.ctx.mapping.entries(), a.engagement.fy_start)
        a.ctx.population._m6_books = books  # type: ignore[attr-defined]
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for v in books.vouchers:
        person = helpers.counterparty(v, books.ledgers)
        for ln in v.lines:
            head = ln.ledger.head or ""
            if ln.debit <= 0 or not head.startswith("PL.EXP."):
                continue
            payees = []
            if person is not None and ((person.ledger.party or {}).get("related_party") or {}).get("is_related"):
                payees.append((person.ledger, "related party", ln.debit))
            elif head in ("PL.EXP.PARTNER_REMUNERATION",) or (ln.ledger.subhead or "").startswith("PL.EXP.FINANCE.PARTNER_INTEREST"):
                credited = [x for x in v.lines if x.credit > 0 and (x.ledger.head in ("BS.OF.CAPITAL", "BS.OF.CURRENT") or x.ledger.tags & {"partner_capital", "partner_current"})]
                total = sum((x.credit for x in credited), ZERO)
                payees += [(x.ledger, "partner", ln.debit * x.credit / total) for x in credited] if total else []
            for ledger, relation, amount in payees:
                r = rows.setdefault((ledger.key, ln.ledger.subhead or head), {"name": ledger.name, "pan": (ledger.party or {}).get("pan"), "relationship": relation if relation == "partner" else
                                                                                ((ledger.party or {}).get("related_party") or {}).get("relationship") or relation, "nature": ln.ledger.subhead or head, "amount": ZERO})
                r["amount"] += amount
    table = [{**r, "amount": str(r["amount"].quantize(Decimal("0.01")))} for r in sorted(rows.values(), key=lambda r: (r["name"], r["nature"]))]
    if not table:
        return Resolved(c.default, "auto", "no payments to related parties or partners were found; the auditor confirms the list of related parties", {"source": "books"}, {})
    no_pan = sorted({r["name"] for r in table if not r["pan"]})
    return Resolved({"rows": table}, "needs_input" if no_pan else "auto", f"PAN missing for: {', '.join(no_pan)}" if no_pan else "a listing only; reasonableness is the auditor's judgement", {"source": "books and mapping party attributes"}, {})
