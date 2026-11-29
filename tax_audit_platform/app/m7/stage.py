"""Stage ``m7.jet`` runner: reconcile the population, compute attributes and scores, write ``m7_entry_score`` and ``m7_profile``,
then run the rules (``app.m7.rules``). The rules reuse the computed analysis through the stage-wide population helper."""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.db.bulk import bulk_insert
from app.m4 import queries
from app.m4.keys import TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m6 import defaults as m6_defaults
from app.m6 import helpers
from app.m6.keys import STAGE as M6_STAGE
from app.m7 import engine
from app.m7.defaults import load_combinations
from app.m7.keys import MODULE, STAGE
from app.models.m7 import M7EntryScore, M7Profile

ZERO = Decimal("0")


@dataclass
class JetRun:
    books: helpers.Books
    analysis: engine.Analysis
    cfg: engine.JetConfig
    reconciliation: dict[str, Any]

    @property
    def population_note(self) -> str:
        r = self.reconciliation
        state = "reconciled to the trial balance" if r["reconciled"] else "NOT reconciled to the trial balance (results are flagged)"
        return f"{r['voucher_count']} vouchers, debits {r['population_debit']}, credits {r['population_credit']}: population {state}"


def build_config(ctx: StageContext) -> engine.JetConfig:
    inp, fy_start, fy_end = ctx.inputs, ctx.engagement.fy_start, ctx.engagement.fy_end
    years = {fy_start.year, fy_end.year, fy_end.year + 1}
    return engine.JetConfig(
        fy_start=fy_start, fy_end=fy_end, period_end_days=int(inp.get("m7.period_end_days", 7)), books_close_date=inp.get("m7.books_close_date"),
        high_value=inp.get("m7.high_value_threshold", Decimal("500000.00")), score_threshold=int(inp.get("m7.score_threshold", 3)),
        seldom_max_entries=int(inp.get("m7.seldom_used_max_entries", 3)), rare_user_max_share_pct=inp.get("m7.rare_user_max_share_pct", Decimal("5.0000")),
        reversal_window_days=int(inp.get("m7.reversal_window_days", 15)), benford_min_population=int(inp.get("m7.benford_min_population", 300)),
        cluster_min_lines=int(inp.get("m7.cluster_min_lines", engine.ENDING_MIN_GROUP)),
        authorised_users=frozenset(r["user_name"] for r in inp.get("m7.authorised_journal_users", [])),
        round_multiple=inp.get("m6.round_amount_multiple", Decimal("1000.00")), round_min=inp.get("m6.round_amount_min", Decimal("50000.00")),
        generic_phrases=frozenset(helpers.narration_key(r["phrase"]) for r in inp.get("m6.generic_narrations", [])),
        weekly_offs=frozenset(r["weekday"] for r in inp.get("m6.weekly_offs", [])),
        holidays=m6_defaults.holiday_map(years, inp.get("m6.additional_holidays", [])))


async def reconcile(ctx: StageContext, books: helpers.Books) -> dict[str, Any]:
    """M7 section 6.1: Sum of debits and credits of the JET population against M4's trial balance, and the voucher count against a
    direct count of the population (M4's summary holds no total voucher count)."""
    tb = await queries.ledger_tb(ctx.db, ctx.snapshot_id)
    tb_debit, tb_credit = sum((r.period_debit for r in tb), ZERO), sum((r.period_credit for r in tb), ZERO)
    pop_debit = sum((v.total_debit for v in books.vouchers), ZERO)
    pop_credit = sum((v.total_credit for v in books.vouchers), ZERO)
    counted = (await ctx.db.execute(text(f"SELECT count(*) FROM voucher v WHERE {queries.population_sql('v')}"), {"snapshot_id": ctx.snapshot_id})).scalar_one()
    reconciled = pop_debit == tb_debit and pop_credit == tb_credit and counted == len(books.vouchers)
    return {"reconciled": reconciled, "population_debit": str(pop_debit), "population_credit": str(pop_credit), "tb_debit": str(tb_debit),
            "tb_credit": str(tb_credit), "difference_debit": str(pop_debit - tb_debit), "difference_credit": str(pop_credit - tb_credit),
            "voucher_count": len(books.vouchers), "counted_vouchers": counted}


def _population_profile(books: helpers.Books) -> dict[str, Any]:
    by_type: dict[str, dict[str, Any]] = defaultdict(lambda: {"vouchers": 0, "debit": ZERO})
    by_month: dict[str, dict[str, Any]] = defaultdict(lambda: {"vouchers": 0, "debit": ZERO})
    by_user: dict[str, dict[str, Any]] = defaultdict(lambda: {"vouchers": 0, "debit": ZERO})
    for v in books.vouchers:
        for bucket, key in ((by_type, v.type_name), (by_month, v.day.strftime("%Y-%m")), (by_user, v.entered_by or "(no user)")):
            bucket[key]["vouchers"] += 1
            bucket[key]["debit"] += v.total_debit
    fmt = lambda d: {k: {"vouchers": x["vouchers"], "debit": str(x["debit"])} for k, x in sorted(d.items())}  # noqa: E731
    return {"by_voucher_type": fmt(by_type), "by_month": fmt(by_month), "by_user": fmt(by_user)}


async def jet_runner(ctx: StageContext) -> None:
    cfg = build_config(ctx)
    entries = await ctx.mapping.entries()
    books = await helpers.load_books(ctx.db, ctx.snapshot_id, entries, ctx.engagement.fy_start)
    ctx.population._m6_books = books  # type: ignore[attr-defined]  # M6 helpers' cache: same population, no second load
    window_end = cfg.fy_end + timedelta(days=cfg.reversal_window_days)
    later = await helpers.load_books(
        ctx.db, ctx.snapshot_id, entries, ctx.engagement.fy_start, params={"fy_end": cfg.fy_end, "window_end": window_end},
        pop_sql="v.snapshot_id = :snapshot_id AND v.voucher_date > :fy_end AND v.voucher_date <= :window_end AND v.is_cancelled = false AND v.is_optional = false")
    min_post = (await ctx.db.execute(text(
        "SELECT MIN(CAST(tally_master_id AS BIGINT)) FROM voucher WHERE snapshot_id = :s AND voucher_date > :fy_end AND is_cancelled = false "
        "AND tally_master_id ~ '^[0-9]+$'"), {"s": ctx.snapshot_id, "fy_end": cfg.fy_end})).scalar_one()
    analysis = engine.analyse(books, cfg, load_combinations(), later.vouchers, min_post)
    recon = await reconcile(ctx, books)
    if not recon["reconciled"]:
        analysis.notes.insert(0, "Population NOT reconciled to the trial balance: every result below is flagged.")
    ctx.population._m7 = JetRun(books, analysis, cfg, recon)  # type: ignore[attr-defined]

    firm_id, run_id = ctx.engagement.firm_id, ctx.audit_run_id
    scored = [v for v in books.vouchers if analysis.attributes[v.id]]
    await bulk_insert(ctx.write_db, M7EntryScore, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "voucher_id": v.id, "voucher_key": v.key, "day": v.day, "voucher_type": v.type_name,
        "amount": max((l.amount for l in v.lines), default=ZERO), "attributes": analysis.attributes[v.id], "score": len(analysis.attributes[v.id]),
        "entered_by": v.entered_by} for v in scored])
    benford = {h: {k: x for k, x in t.items() if k != "voucher_keys"} for h, t in analysis.benford.items()}
    await bulk_insert(ctx.write_db, M7Profile, [{
        "id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "reconciled": recon["reconciled"], "reconciliation": recon,
        "population": _population_profile(books), "attribute_counts": analysis.counts,
        "notes": analysis.notes + ([f"POST_CLOSING method: {analysis.post_closing_method}"] if analysis.post_closing_method else []), "benford": benford}])
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_jet(db, run_id):
    return await serialize_tables(db, run_id, [(M7EntryScore, ["voucher_key"]), (M7Profile, [])])


define_stage(
    key=STAGE, module=MODULE, title="Journal entry testing", depends_on=[TRIAL_BALANCE, M6_STAGE], requires={"mapping_version": True},
    runner=jet_runner, serialize_outputs=serialize_jet, output_tables=("m7_entry_score", "m7_profile"),
    description="SA 240: proves the voucher population is complete, tags every entry with the risk characteristics SA 240 describes "
                "(manual, period-end, post-closing, high value, round, unusual combination, rare user ...), scores and ranks entries, and "
                "runs red-flag tests including Benford first-digit analysis.",
)
