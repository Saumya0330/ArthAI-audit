"""``framework.selftest`` stage (M3 §9.9). Dev/test only: registered when AUDIT_ENABLE_SELFTEST=true.

It exists to prove the machinery end to end (params, population, evidence, fingerprints, checksums)
and is the template later modules copy. Its findings carry NO legal meaning.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text

from app.audit import registry
from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import define_stage, register_rule

STAGE_KEY = "framework.selftest"


def register_selftest() -> None:
    """Idempotent registration (the registry rejects duplicates, so guard)."""
    try:
        registry.get_stage(STAGE_KEY)
        return
    except registry.UnknownStage:
        pass

    define_stage(
        key=STAGE_KEY, module="framework", title="Framework self-test",
        description="Re-checks the trial balance and lists large vouchers to prove the run machinery.",
        extra_packs=("selftest",),
    )

    @register_rule(
        rule_id="SELFTEST.TB_NET_ZERO", version="1.0.0", stage=STAGE_KEY, title="Trial balance nets to zero",
        description="Re-checks that FY closing debits equal closing credits.", citations=("SA500",),
        default_severity="high",
    )
    async def tb_net_zero(ctx: RuleContext) -> list[FindingDraft]:
        row = (await ctx.db.execute(
            text("""SELECT COALESCE(SUM(closing_debit), 0) AS d, COALESCE(SUM(closing_credit), 0) AS c
                    FROM ledger_period_balance WHERE snapshot_id = :snapshot_id AND period_key = 'FY'"""),
            {"snapshot_id": ctx.snapshot_id},
        )).one()
        net: Decimal = row.d - row.c
        if net == 0:
            return []
        return [FindingDraft(
            title="Trial balance does not net to zero",
            detail=f"FY closing debits {row.d} and credits {row.c} differ by {net}. Requires auditor review.",
            natural_keys=["selftest:tb_net"], amount=abs(net), category="tb",
            population=PopulationInfo("FY annual ledger balances", count=1, amount=row.d),
        )]

    @register_rule(
        rule_id="SELFTEST.LARGE_VOUCHER", version="1.0.0", stage=STAGE_KEY,
        title="Vouchers above the test threshold",
        description="Lists population vouchers whose debit total exceeds selftest.large_voucher_threshold on the voucher date.",
        citations=("SA500",), params=("selftest.large_voucher_threshold",), default_severity="info",
    )
    async def large_voucher(ctx: RuleContext) -> list[FindingDraft]:
        rows = (await ctx.db.execute(
            text(f"""SELECT v.id, v.tally_guid, vt.name AS vtype, v.voucher_number AS number,
                            v.voucher_date AS on_date, v.narration, SUM(vl.debit) AS total
                     FROM voucher v
                     JOIN voucher_type vt ON vt.id = v.voucher_type_id
                     JOIN voucher_line vl ON vl.voucher_id = v.id
                     WHERE {ctx.population.voucher_filter_sql('v')}
                     GROUP BY v.id, vt.name
                     ORDER BY v.tally_guid NULLS LAST, vt.name, v.voucher_number, v.voucher_date"""),
            ctx.population.params,
        )).all()

        flagged = []
        for r in rows:
            threshold = ctx.params.get_on("selftest.large_voucher_threshold", r.on_date)
            if r.total > threshold:
                flagged.append((r, threshold))
        population = PopulationInfo(
            ctx.population.description, count=len(rows), amount=sum((r.total for r in rows), Decimal("0")),
            filters={"in_period": True, "is_cancelled": False, "is_optional": False},
        )
        drafts: list[FindingDraft] = []
        for r, threshold in flagged:
            ev = ctx.evidence.voucher(
                id=r.id, tally_guid=r.tally_guid, voucher_type=r.vtype, number=r.number, on=r.on_date,
                debit=r.total, narration=r.narration, amount=r.total,
            )
            drafts.append(FindingDraft(
                title="Voucher above the test threshold",
                detail=f"{r.vtype} voucher {r.number} dated {r.on_date} totals {r.total}, above the test threshold {threshold}.",
                natural_keys=[ev.natural_key], amount=r.total, category="large_voucher", population=population,
                evidence=[ev],
            ))
        return drafts
