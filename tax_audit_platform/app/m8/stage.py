"""Stage ``m8.statements`` runner (M8 section 6): adjusted trial balance -> presentation rules -> Balance Sheet, Profit and Loss, notes and
tie-outs, written to ``m8_statement_line`` / ``m8_note`` / ``m8_tie_out``; then the ``M8.FS.*`` rules (``app.m8.rules``) read the result
from the stage-wide ``ctx.population._m8`` cache. The books are never changed."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.audit.staleness import stage_heads
from app.db.bulk import bulk_insert
from app.m4.keys import OPENING_BALANCES, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m8 import engine, notes
from app.m8.keys import CLOSING_STOCK_INPUT, MODULE, STAGE
from app.models.m4 import M4OpeningComparison, M4PyBalance, M4TbLine, M4TbSummary
from app.models.m8 import M8Note, M8StatementLine, M8TieOut
from app.models.mapping import FsHead, MappingVersion
from app.models.onboarding import EngagementMember

ZERO = Decimal("0")
BANK_TAGS = frozenset({"bank", "bank_od"})
AUDITOR_SUBHEAD = "PL.EXP.OTHER.AUDITOR_PAYMENTS"


@dataclass
class M8Result:
    """Everything the rules need; cached on ``ctx.population._m8``."""

    statements: engine.Statements
    current: engine.Presented
    previous: engine.Presented | None
    heads: dict[str, engine.HeadInfo]
    tie_outs: list[dict[str, Any]]
    ledgers: list[engine.Led]
    stock: dict[str, Any]
    adjustments_applied: list[dict[str, Any]]
    proposed: list[dict[str, Any]]
    py_unclassified: list[dict[str, Any]] = field(default_factory=list)
    unmapped: list[dict[str, Any]] = field(default_factory=list)
    capital_unlinked: list[dict[str, Any]] = field(default_factory=list)
    members: list[dict[str, Any]] = field(default_factory=list)
    tax: dict[str, Any] = field(default_factory=dict)
    appropriation: dict[str, Any] = field(default_factory=dict)


def table_rows(value: Any) -> list[dict[str, Any]]:
    """Table inputs come back as ``{columns, rows}`` when entered and as a bare list when defaulted."""
    if isinstance(value, dict):
        cols = [c["name"] if isinstance(c, dict) else c for c in value.get("columns", [])]
        return [dict(zip(cols, r)) if not isinstance(r, dict) else r for r in value.get("rows", [])]
    return list(value or [])


async def load_heads(ctx: StageContext) -> dict[str, engine.HeadInfo]:
    version = await ctx.db.get(MappingVersion, ctx.mapping_version_id)
    rows = (await ctx.db.execute(select(FsHead).where(FsHead.taxonomy_id == version.taxonomy_id))).scalars()
    return {h.code: engine.HeadInfo(h.code, h.label, h.statement, h.nature, h.parent_code) for h in rows}


def ledger_from(line_key: str, name: str, entry, net: Decimal, opening: Decimal, moved: bool, ledger_id) -> engine.Led:
    return engine.Led(
        key=line_key, name=name, head=entry.head_code if entry else None, subhead=entry.subhead_code if entry else None,
        tags=frozenset(entry.tags) if entry else frozenset(), party=entry.party if entry else None, member_id=entry.member_id if entry else None,
        basis=entry.classification_basis if entry else None, portion=entry.current_portion_amount if entry else None, net=net, opening_net=opening,
        moved=moved, ledger_id=ledger_id)


async def current_ledgers(ctx: StageContext, entries: dict[str, Any], tb_run) -> list[engine.Led]:
    tb = (await ctx.db.execute(select(M4TbLine).where(M4TbLine.audit_run_id == tb_run).order_by(M4TbLine.ledger_key))).scalars()
    return [ledger_from(r.ledger_key, r.ledger_name, entries.get(r.ledger_key), r.closing_debit - r.closing_credit, r.opening_debit - r.opening_credit,
                        r.voucher_count > 0, r.ledger_id) for r in tb]


async def previous_ledgers(ctx: StageContext, entries: dict[str, Any], ob_run) -> tuple[list[engine.Led], list[dict[str, Any]]]:
    """PY balances placed through the CURRENT mapping by the M4 ledger links; unlinked ledgers with a balance are returned as unclassified."""
    py = list((await ctx.db.execute(select(M4PyBalance).where(M4PyBalance.audit_run_id == ob_run).order_by(M4PyBalance.py_ledger_key))).scalars())
    links = {r.py_ledger_key: r.cy_ledger_key for r in (await ctx.db.execute(
        select(M4OpeningComparison).where(M4OpeningComparison.audit_run_id == ob_run, M4OpeningComparison.py_ledger_key.is_not(None)))).scalars()
        if r.cy_ledger_key}
    leds, unclassified = [], []
    for r in py:
        net = r.closing_debit - r.closing_credit
        cy_key = links.get(r.py_ledger_key)
        entry = entries.get(cy_key) if cy_key else None
        if entry is None and net != 0:
            unclassified.append({"py_ledger_key": r.py_ledger_key, "py_ledger": r.py_ledger_name, "amount": str(net)})
        leds.append(ledger_from(r.py_ledger_key, r.py_ledger_name, entry, net, ZERO, False, None))
    return leds, unclassified


def _tie(code: str, expected: Decimal, actual: Decimal, detail: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"check_code": code, "expected": expected, "actual": actual, "difference": actual - expected, "ok": actual == expected, "detail": detail or {}}


async def statements_runner(ctx: StageContext) -> None:
    inp, firm_id, run_id = ctx.inputs, ctx.engagement.firm_id, ctx.audit_run_id
    heads = await load_heads(ctx)
    entries = {e.ledger_key: e for e in await ctx.mapping.entries()}
    members = list(ctx.engagement.members)
    member_rows = (await ctx.db.execute(select(EngagementMember).where(EngagementMember.engagement_id == ctx.engagement.engagement_id))).scalars().all()
    member_names = {str(m.id): m.name for m in member_rows}

    # M4 outputs live under the run that executed M4 (a fresh M4 is not run again)
    sources = await stage_heads(ctx.db, ctx.engagement.engagement_id)
    tb_run, ob_run = sources[TRIAL_BALANCE].audit_run_id, sources[OPENING_BALANCES].audit_run_id
    leds = await current_ledgers(ctx, entries, tb_run)
    summary = (await ctx.db.execute(select(M4TbSummary).where(M4TbSummary.audit_run_id == tb_run))).scalar_one()
    book_net = sum((l.net for l in leds), ZERO)

    provider = inp.provider("fs_adjustments", {}) or {}
    accepted = [engine.Adj(a["adj_no"], a["type"], a["lines"]) for a in provider.get("accepted", [])]
    leds, applied = engine.apply_adjustments(leds, accepted, heads)
    leds, tax = engine.apply_current_tax(leds, inp.get("fs.current_tax", ZERO) or ZERO)
    closing = inp.get(CLOSING_STOCK_INPUT)
    leds, stock = engine.apply_closing_stock(leds, closing)
    leds = [engine.replace(l, tags=l.tags | {"bank"}) if (l.tags & BANK_TAGS) else l for l in leds]

    current = engine.present(leds)
    prev_leds, py_unclassified = await previous_ledgers(ctx, entries, ob_run)
    previous = engine.present(prev_leds) if prev_leds else None
    business_type = inp.get("fs.business_type", "service")
    statements = engine.build_statements(current, previous, heads, business_type)
    mode = inp.get("fs.rounding", "rupees")
    rounded, rounding_diffs = engine.rounded_lines(statements, mode)

    # ---- notes
    level = inp.get("fs.entity_level")
    appropriation = notes.appropriation(statements.pat, inp.get("fs.profit_appropriation_mode", "as_booked"), members)
    auditor_ledgers = {l.name for l in leds if l.subhead == AUDITOR_SUBHEAD}
    nctx = {"stock": stock, "appropriation": appropriation, "member_names": member_names, "auditor_ledgers": auditor_ledgers}
    text_by_code = {r.get("note_code"): r.get("text") for r in table_rows(inp.get("fs.notes_text", []))}
    note_rows, number = [], 0
    used_notes = {v.line.note for _s, v in statements.lines if v.line.note}
    for sort, nd in enumerate(notes.load_note_defs(), start=1):
        content = notes.build_note(nd, current, previous, heads, nctx)
        empty = not content.get("rows") and not content.get("partners") and nd.code not in used_notes
        suppressed = nd.code not in used_notes and empty or (level in nd.exempt_levels)
        reason = f"Entity level {level}: the note may be left out [VERIFY]" if level in nd.exempt_levels else ("no balance in this note" if suppressed else None)
        if not suppressed:
            number += 1
        note_rows.append({"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "note_code": nd.code, "note_no": None if suppressed else number,
                          "title": nd.title, "content": content, "text": text_by_code.get(nd.code), "suppressed": bool(suppressed), "suppression_reason": reason, "sort": sort})
    number_of = {n["note_code"]: n["note_no"] for n in note_rows}

    # ---- statement lines
    line_rows = []
    for sort, item in enumerate(rounded, start=1):
        v = item["value"]
        d = v.line
        line_rows.append({"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "statement": item["statement"], "line_code": d.code, "label": d.label,
                          "level": d.level, "note_ref": d.note, "current_amount": v.amount, "previous_amount": v.previous, "current_rounded": item["rounded"],
                          "previous_rounded": item["rounded_previous"], "sort": sort, "is_total": d.is_total, "sign": 1 if d.kind != "head" else engine.head_sign(d.heads[0], heads),
                          "components": v.components if d.kind in ("head", "sub") else [{"rounding_difference": str(rounding_diffs.get(d.code, ZERO))}] if d.code in rounding_diffs else []})

    totals = statements.totals
    tie_outs = [
        _tie("BS_BALANCE", totals["BS.TOTAL_EL"], totals["BS.TOTAL_AS"], {"equity_and_liabilities": str(totals["BS.TOTAL_EL"]), "assets": str(totals["BS.TOTAL_AS"])}),
        _tie("TB_TIE", summary.closing_net, book_net, {"trial_balance_net": str(summary.closing_net), "ledger_net_used": str(book_net)}),
        _tie("PROFIT_TO_CAPITAL_TIE", statements.pat, totals["BS.OF.PROFIT"], {"profit_for_the_year": str(statements.pat)}),
    ]
    tie_rows = [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, **t} for t in tie_outs]

    unmapped = [{"ledger_key": l.key, "ledger": l.name, "amount": str(l.net)} for l in leds if l.net != 0 and l.source == "ledger" and (l.head is None or l.head == "SYS.SUSPENSE")]
    capital_unlinked = [{"ledger_key": l.key, "ledger": l.name, "amount": str(l.net)} for l in leds
                        if l.head in ("BS.OF.CAPITAL", "BS.OF.CURRENT") and l.member_id is None and l.net != 0 and l.source == "ledger"]
    ctx.population._m8 = M8Result(statements, current, previous, heads, tie_outs, leds, stock, applied, provider.get("proposed", []), py_unclassified,  # type: ignore[attr-defined]
                                  unmapped, capital_unlinked, members, tax, appropriation)
    for r in line_rows:
        r["note_ref"] = r["note_ref"] if number_of.get(r["note_ref"]) else None
    await bulk_insert(ctx.write_db, M8StatementLine, line_rows)
    await bulk_insert(ctx.write_db, M8Note, note_rows)
    await bulk_insert(ctx.write_db, M8TieOut, tie_rows)
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_statements(db, run_id):
    return await serialize_tables(db, run_id, [(M8StatementLine, ["statement", "sort"]), (M8Note, ["sort"]), (M8TieOut, ["check_code"])])


define_stage(
    key=STAGE, module=MODULE, title="Financial statements", depends_on=[TRIAL_BALANCE, OPENING_BALANCES],
    requires={"mapping_version": True, "fs_closing_stock": True, "inputs": ["fs.entity_level"]},
    runner=statements_runner, serialize_outputs=serialize_statements, output_tables=("m8_statement_line", "m8_note", "m8_tie_out"),
    description="Presents the books as the ICAI format for non-corporate entities: Balance Sheet, Statement of Profit and Loss and notes, with "
                "regrouping, accepted audit adjustments and tie-outs to the trial balance. The books are never changed.",
)
