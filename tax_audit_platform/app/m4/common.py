"""Helpers shared by the M4 rules and stages."""
from __future__ import annotations

import uuid
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.context import EvidenceRef, PopulationInfo, RuleContext, voucher_natural_key
from app.audit.enums import SEVERITY_RANK

CENT = Decimal("0.01")
MATERIALITY_FLOOR_FACTOR = Decimal("0.10")  # framework constant (M4 section 8): 10% of performance materiality


def money(x: Decimal | None) -> str:
    """Plain decimal text with 2 places (never a float, never grouped)."""
    return format((x or Decimal("0")).quantize(CENT, rounding=ROUND_HALF_UP), "f")


def severity_by_materiality(ctx: RuleContext, amount: Decimal, default: str, *, minimum: str | None = None) -> str:
    """>= performance materiality -> high; >= 10% of it -> medium; else low. No materiality entered ->
    the rule's default severity. ``minimum`` is a floor (e.g. suspense balances are at least medium).
    The rule MUST declare ``materiality.performance`` in its inputs."""
    perf = ctx.inputs.get("materiality.performance")
    if perf is None or perf <= 0:
        sev = default
    else:
        a = abs(amount)
        sev = "high" if a >= perf else "medium" if a >= perf * MATERIALITY_FLOOR_FACTOR else "low"
    if minimum is not None and SEVERITY_RANK[sev] > SEVERITY_RANK[minimum]:
        sev = minimum
    return sev


def tb_population(ctx: RuleContext, count: int, amount: Decimal | None = None, *, what: str = "ledgers in the trial balance") -> PopulationInfo:
    return PopulationInfo(
        description=f"{what}; vouchers: {ctx.population.description}", count=count, amount=amount,
        filters={"in_period": True, "is_cancelled": False, "is_optional": False},
    )


def voucher_evidence(ctx: RuleContext, r: Any, *, role: str = "primary", amount: Decimal | None = None) -> EvidenceRef:
    """Evidence for a voucher row with attributes id, tally_guid, vtype, number, on_date, narration, debit, credit."""
    return ctx.evidence.voucher(
        id=r.id, tally_guid=r.tally_guid, voucher_type=r.vtype, number=r.number, on=r.on_date,
        debit=r.debit, credit=r.credit, narration=r.narration, role=role,
        amount=amount if amount is not None else max(r.debit, r.credit),
    )


def voucher_key(r: Any) -> str:
    return voucher_natural_key(r.tally_guid, r.vtype, r.number, r.on_date)


async def vouchers_by_ids(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
    """Header + total debit/credit for the given vouchers (display fields for evidence)."""
    if not ids:
        return {}
    from sqlalchemy import bindparam

    rows = (await db.execute(
        text("""SELECT v.id, v.tally_guid, vt.name AS vtype, v.voucher_number AS number, v.voucher_date AS on_date,
                       v.narration, COALESCE(SUM(vl.debit), 0) AS debit, COALESCE(SUM(vl.credit), 0) AS credit
                FROM voucher v JOIN voucher_type vt ON vt.id = v.voucher_type_id
                LEFT JOIN voucher_line vl ON vl.voucher_id = v.id
                WHERE v.id IN :ids GROUP BY v.id, vt.name""").bindparams(bindparam("ids", expanding=True)),
        {"ids": ids})).all()
    return {r.id: r for r in rows}


def as_date(value: Any) -> date | None:
    return value if isinstance(value, date) else None
