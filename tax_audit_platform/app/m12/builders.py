"""Document builders (M12 section 6.1): workpapers (SA 230), financial statements, Form 3CA/3CB + 3CD, findings register. Each reads only the pinned run heads and the engagement-level
overlays (clause edits, report particulars, adjustments, review notes) and returns a neutral ``Doc``."""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit import registry
from app.audit.staleness import StageStatus, current_mapping_version_id
from app.m12 import report_text
from app.m12.doc import Doc, Sheet, money
from app.models.audit_framework import AuditRun, Finding, FindingEvidence
from app.models.mapping import MappingEntry
from app.models.m11 import FirmMember
from app.models.m12 import ReviewSignoff
from app.models.tenancy import Client, Engagement
from app.services import form3cd_service, fs_adjustment_service, review_service, statements_service

ZERO = Decimal("0")


@dataclass
class ExportContext:
    db: AsyncSession
    firm_id: uuid.UUID
    engagement: Engagement
    statuses: dict[str, StageStatus]
    options: dict[str, Any] = field(default_factory=dict)
    draft_note: str | None = None

    @property
    def heads(self) -> dict[str, Any]:
        return {k: s.head for k, s in self.statuses.items() if s.head is not None}


def jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return v
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True, default=str, ensure_ascii=False)
    if isinstance(v, datetime):
        return v.isoformat()
    return v


async def client_of(ctx: ExportContext) -> Client:
    return await ctx.db.get(Client, ctx.engagement.client_id)


async def cover(ctx: ExportContext, what: str) -> Sheet:
    c = await client_of(ctx)
    e = ctx.engagement
    return Sheet("Cover", ["Item", "Value"], [["Document", what], ["Client", c.name], ["PAN", c.pan], ["Constitution", c.constitution], ["Financial year", f"{e.fy_start.isoformat()} to {e.fy_end.isoformat()}"],
                                               ["Assessment year", e.assessment_year], ["Engagement status", e.status]])


# ----------------------------------------------------------------------------------- findings
async def finding_rows(ctx: ExportContext, stages: list[str] | None = None, severity: list[str] | None = None, status: list[str] | None = None) -> list[Finding]:
    runs = {k: h.audit_run_id for k, h in ctx.heads.items() if not stages or k in stages}
    out: list[Finding] = []
    for key in sorted(runs):
        q = select(Finding).where(Finding.audit_run_id == runs[key], Finding.stage_key == key)
        if severity:
            q = q.where(Finding.severity.in_(severity))
        if status:
            q = q.where(Finding.status.in_(status))
        out += list((await ctx.db.execute(q.order_by(Finding.rule_id, Finding.amount, Finding.fingerprint))).scalars())
    return out


FINDING_HEADERS = ["Stage", "Rule", "Rule version", "Severity", "Title", "Detail", "Amount", "Status", "Conclusion", "Needs reconfirmation", "Evidence rows", "Citations", "Preparer", "Reviewer"]


def finding_sheet(rows: list[Finding], signoffs: dict[tuple[str, str], ReviewSignoff], name: str = "Findings") -> Sheet:
    def who(key: str, attr: str):
        s = signoffs.get(("stage", key))
        v = getattr(s, attr, None) if s is not None else None
        return str(v) if v else None

    return Sheet(name, FINDING_HEADERS, [[f.stage_key, f.rule_id, f.rule_version, f.severity, f.title, f.detail, money(f.amount), f.status, f.conclusion, f.needs_reconfirmation, f.evidence_count,
                                          ", ".join(f.citations or []), who(f.stage_key, "prepared_by"), who(f.stage_key, "reviewed_by")] for f in rows])


async def findings_doc(ctx: ExportContext) -> Doc:
    o = ctx.options
    rows = await finding_rows(ctx, o.get("stages"), o.get("severity"), o.get("status"))
    signoffs = await review_service._current_signoffs(ctx.db, ctx.engagement.id)  # noqa: SLF001
    return Doc("Findings register", [await cover(ctx, "Findings register"), finding_sheet(rows, signoffs)], draft_note=ctx.draft_note)


# ----------------------------------------------------------------------------------- workpapers
async def evidence_sheet(ctx: ExportContext, findings: list[Finding]) -> Sheet:
    by_id = {f.id: f for f in findings}
    rows: list[list[Any]] = []
    for ids in [list(by_id)[i:i + 500] for i in range(0, len(by_id), 500)]:
        q = select(FindingEvidence).where(FindingEvidence.finding_id.in_(ids)).order_by(FindingEvidence.finding_id, FindingEvidence.seq)
        for ev in (await ctx.db.execute(q)).scalars():
            f, d = by_id[ev.finding_id], ev.display or {}
            rows.append([f.rule_id, f.title, ev.seq, ev.evidence_type, ev.role, ev.natural_key, d.get("date"), d.get("voucher_type"), d.get("number"), d.get("party") or d.get("name"), money(d.get("debit")),
                         money(d.get("credit")), d.get("narration"), money(ev.amount), str(ev.ref_id) if ev.ref_id else None])
    rows.sort(key=lambda r: (r[0], str(r[1]), r[2]))
    return Sheet("Evidence", ["Rule", "Finding", "Seq", "Type", "Role", "Natural key", "Date", "Voucher type", "Voucher no.", "Party / ledger", "Debit", "Credit", "Narration", "Amount", "Source record id"], rows)


async def stage_summary(ctx: ExportContext, key: str, signoffs: dict[tuple[str, str], ReviewSignoff]) -> Sheet:
    st = ctx.statuses[key]
    run = await ctx.db.get(AuditRun, st.head.audit_run_id)
    s = signoffs.get(("stage", key))
    rows: list[list[Any]] = [["Stage", key], ["Title", st.title], ["Procedure", registry.get_stage(key).description or st.title], ["Audit run", str(run.id)], ["Run checksum", run.checksum],
                             ["Finished", run.finished_at.isoformat() if run.finished_at else None], ["Code version", run.code_version],
                             ["Rule packs", ", ".join(f"{p['pack_id']}@{p['version']}" for p in run.params_resolved.get("packs", []))], ["Parameters resolved", len(run.params_resolved.get("params", {}))],
                             ["Inputs digest", run.inputs_digest], ["Stale", st.stale], ["Prepared by", str(s.prepared_by) if s and s.prepared_by else None], ["Prepared at", s.prepared_at.isoformat() if s and s.prepared_at else None],
                             ["Reviewed by", str(s.reviewed_by) if s and s.reviewed_by else None], ["Reviewed at", s.reviewed_at.isoformat() if s and s.reviewed_at else None], ["Sign-off", s.status if s else "none"]]
    counts: dict[str, dict[str, int]] = {}
    for f in (await ctx.db.execute(select(Finding.rule_id, Finding.severity).where(Finding.audit_run_id == run.id, Finding.stage_key == key))).all():
        counts.setdefault(f[0], {}).setdefault(f[1], 0)
        counts[f[0]][f[1]] += 1
    for r in registry.rules_for_stage(key):
        c = counts.get(r.rule_id, {})
        rows.append([f"Rule {r.rule_id} v{r.version}", f"{r.title} | citations: {', '.join(r.citations)} | params: {', '.join(r.params)} | findings: {sum(c.values())} ({', '.join(f'{k} {v}' for k, v in sorted(c.items()))})"])
    return Sheet(f"Stage {key}"[:31], ["Item", "Value"], rows)


async def output_sheets(ctx: ExportContext, key: str) -> list[Sheet]:
    stage = registry.get_stage(key)
    if stage.serialize_outputs is None:
        return []
    tables = await stage.serialize_outputs(ctx.db, ctx.heads[key].audit_run_id)
    out = []
    for table, rows in sorted(tables.items()):
        if not rows:
            continue
        headers = sorted({k for r in rows for k in r})
        out.append(Sheet(f"{key.split('.')[0]} {table}"[:31], headers, [[jsonable(money_if_decimal(r.get(h))) for h in headers] for r in rows]))
    return out


def money_if_decimal(v: Any) -> Any:
    return v


async def workpapers_doc(ctx: ExportContext) -> Doc:
    db, e = ctx.db, ctx.engagement
    signoffs = await review_service._current_signoffs(db, e.id)  # noqa: SLF001
    keys = sorted(ctx.heads)
    index_rows = []
    for k in keys:
        run = await db.get(AuditRun, ctx.heads[k].audit_run_id)
        s = signoffs.get(("stage", k))
        index_rows.append([k, str(run.id), run.checksum, run.finished_at.isoformat() if run.finished_at else None, ctx.statuses[k].stale, s.status if s else "none"])
    sheets = [await cover(ctx, "Audit workpapers (SA 230)"), Sheet("Index", ["Stage", "Audit run", "Run checksum", "Finished", "Stale", "Sign-off"], index_rows)]
    for k in keys:
        sheets.append(await stage_summary(ctx, k, signoffs))
    findings = await finding_rows(ctx)
    sheets.append(finding_sheet(findings, signoffs))
    sheets.append(await evidence_sheet(ctx, findings))
    for k in keys:
        sheets += await output_sheets(ctx, k)
    version_id = await current_mapping_version_id(db, e)
    if version_id is not None:
        entries = (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version_id).order_by(MappingEntry.ledger_key))).scalars().all()
        sheets.append(Sheet("Mapping schedule", ["Ledger key", "Ledger", "Head", "Subhead", "Tags"], [[m.ledger_key, m.ledger_name, m.head_code, m.subhead_code, ", ".join(sorted(m.tags or []))] for m in entries]))
    adjustments = await fs_adjustment_service.list_adjustments(db, e.firm_id, e.id)
    sheets.append(Sheet("Audit adjustments", ["No.", "Version", "Type", "Description", "Status", "Reason", "Decision note"], [[a["adj_no"], a["version"], a["type"], a["description"], a["status"], a["reason"], a["decision_note"]] for a in adjustments]))
    notes = await review_service.list_notes(db, e.firm_id, e.id)
    sheets.append(Sheet("Review notes", ["Object", "Id", "Status", "Note", "Replies"], [[n["object_type"], n["object_id"], n["status"], n["text"], " | ".join(r["text"] for r in n["replies"])] for n in notes]))
    return Doc("Audit workpapers", sheets, draft_note=ctx.draft_note)


# ----------------------------------------------------------------------------------- financial statements
async def fs_doc(ctx: ExportContext) -> Doc:
    db, e = ctx.db, ctx.engagement
    run_id = ctx.heads["m8.statements"].audit_run_id
    st = await statements_service.statements(db, e.firm_id, run_id)
    sheets = [await cover(ctx, "Financial statements"), Sheet("Notice", ["Item", "Value"], [["Status", "PROVISIONAL" if st["provisional"] else "Final"], ["Reason", st["provisional_reason"]], ["Tie-outs agree", st["tie_outs_ok"]]])]

    def lines(name: str, rows: list[dict[str, Any]]) -> Sheet:
        return Sheet(name, ["Particulars", "Note", "Current year", "Previous year"], [[("  " * (r["level"] or 0)) + r["label"], r["note_no"], money(r["current"]), money(r["previous"])] for r in rows])

    sheets += [lines("Balance Sheet", st["balance_sheet"]), lines("Profit and Loss", st["profit_and_loss"])]
    notes = await statements_service.notes(db, e.firm_id, run_id)
    sheets.append(Sheet("Notes", ["Note", "Title", "Text"], [[n["note_no"], n["title"], n["text"]] for n in notes]))
    adjustments = await fs_adjustment_service.list_adjustments(db, e.firm_id, e.id, status="accepted")
    sheets.append(Sheet("Audit adjustments", ["No.", "Type", "Description", "Reason"], [[a["adj_no"], a["type"], a["description"], a["reason"]] for a in adjustments]))
    signatories = (await inputs_mod.current_values(db, e.id)).get("fs.signatories")
    if signatories is not None:
        cols = [c["name"] for c in signatories.value["columns"]]
        sheets.append(Sheet("Signatures", cols, [list(r.values()) if isinstance(r, dict) else list(r) for r in signatories.value["rows"]]))
    return Doc("Financial statements", sheets, draft_note=ctx.draft_note)


# ----------------------------------------------------------------------------------- Form 3CA / 3CB and 3CD
def value_text(v: Any) -> str:
    if v is None:
        return ""
    return v if isinstance(v, str) else json.dumps(v, sort_keys=True, default=str, ensure_ascii=False)


async def report_facts(db: AsyncSession, e: Engagement, client: Client, form: str, particulars: dict[str, Any], heads: dict[str, Any]) -> report_text.Facts:
    """Everything the 3CA / 3CB wording and the Declaration need; the profit or loss is read from the M8 statements run of the pinned heads (None when there is none)."""
    member = await db.get(FirmMember, uuid.UUID(particulars["signing_member_id"])) if particulars.get("signing_member_id") else None
    partners = (await db.execute(select(func.count()).select_from(FirmMember).where(FirmMember.firm_id == e.firm_id, FirmMember.is_partner.is_(True)))).scalar_one()
    pat = None
    head = heads.get("m8.statements")
    if head is not None:
        raw = (await statements_service.get_figures(db, e.firm_id, head.audit_run_id)).get("PL.PAT")
        pat = Decimal(raw["current"]) if raw else None
    profile = await form3cd_service.get_firm_profile(db, e.firm_id)
    return report_text.make_facts(form, client, e, particulars, member, partners, pat, profile)


async def form3cd_doc(ctx: ExportContext) -> Doc:
    db, e = ctx.db, ctx.engagement
    view = await form3cd_service.final_view(db, e.firm_id, e.id)
    particulars = await form3cd_service.get_particulars(db, e.firm_id, e.id)
    profile = await form3cd_service.get_firm_profile(db, e.firm_id)
    member = await db.get(FirmMember, uuid.UUID(particulars["signing_member_id"])) if particulars.get("signing_member_id") else None
    form = particulars.get("form") or view["form"] or "3CB"
    cov = await cover(ctx, f"Form {form} and Form 3CD")
    cov.rows += [["Form", form], ["Form version (Form 3CD)", view["form_version"]], ["Firm", profile.get("firm_name")], ["Firm registration no.", profile.get("frn")],
                 ["Signing member", member.name if member else None], ["Membership no.", member.membership_no if member else None], ["Place", particulars.get("place")], ["Report date", particulars.get("report_date")],
                 ["UDIN", particulars.get("udin")]]
    obs = Sheet("Observations", ["No.", "Observation or qualification"], [[i, o.get("text")] for i, o in enumerate(particulars.get("observations") or [], start=1)])
    clauses = Sheet("Form 3CD", ["Clause", "Particulars", "Status", "Edited by auditor", "Value", "Remarks"], [[c["clause"], c["title"], c["status"], c["edited"], value_text(c["value"]), c["remarks"]] for c in view["clauses"]])
    flat: list[list[Any]] = []
    for c in view["clauses"]:
        v = c["value"]
        rows = v.get("rows") if isinstance(v, dict) else None
        for i, r in enumerate(rows or [], start=1):
            for k in sorted(r):
                x = r[k]
                flat.append([c["clause"], i, k, money(x) if isinstance(x, str) and _is_amount(x) else value_text(x)])
    facts = await report_facts(db, e, await client_of(ctx), form, particulars, ctx.heads)
    notes = [["Wording", "Form 3CB: Notification S.O. 1902(E) of 25 July 2014 (verify it has not been amended); Form 3CA: current form of the Income Tax Department"],
             ["Style", f"{facts.style} ({'pre-filled, change it in the report options' if facts.style_defaulted else 'chosen by the CA'})"],
             ["Account type", f"{report_text.ACCOUNT_TEXT[facts.account_type]} ({'default for the constitution, the CA can override' if facts.account_defaulted else 'chosen by the CA'})"],
             ["Profit / loss", f"{facts.result or 'not available (M8 not run)'} (from the M8 financial statements, which stay provisional until sign-off)"],
             ["Still to be entered", "; ".join(facts.missing) or "nothing"]]
    report = Sheet("Report", ["Paragraph", "Text"], [[a, b] for a, b in report_text.paragraphs(facts)] + [["", ""]] + notes)
    return Doc(f"Form {form} and Form 3CD", [cov, report, obs, clauses, Sheet("Clause tables", ["Clause", "Row", "Field", "Value"], flat)], draft_note=ctx.draft_note)


def _is_amount(x: str) -> bool:
    try:
        Decimal(x)
    except Exception:  # noqa: BLE001
        return False
    return "." in x
