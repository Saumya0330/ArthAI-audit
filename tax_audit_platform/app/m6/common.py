"""Helpers shared by the M6 rule modules: the cached books, evidence, population text, severity."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.audit.context import EvidenceRef, PopulationInfo, RuleContext
from app.m4.common import money as fmt
from app.m4.common import severity_by_materiality
from app.m6 import helpers
from app.m6.helpers import Books, Voucher

ZERO = Decimal("0")
REVIEW = "Requires auditor review."
MODE_LIMITATION = ("Tally shows the ledger used for a payment, not whether a cheque was account payee or bearer; bank payments are "
                   "presumed compliant unless a bank allocation says otherwise.")
MATERIALITY = ("materiality.performance",)


async def books(ctx: RuleContext) -> Books:
    """The audit population loaded once per stage run (cached on the stage-wide population helper)."""
    cached = getattr(ctx.population, "_m6_books", None)
    if cached is None:
        cached = await helpers.load_books(ctx.db, ctx.snapshot_id, await ctx.mapping.entries(), ctx.engagement.fy_start)
        ctx.population._m6_books = cached  # type: ignore[attr-defined]
    return cached


def voucher_ev(ctx: RuleContext, v: Voucher, *, role: str = "primary", amount: Decimal | None = None) -> EvidenceRef:
    party = None
    return ctx.evidence.voucher(
        id=v.id, tally_guid=v.guid, voucher_type=v.type_name, number=v.number, on=v.day, party=party, debit=v.total_debit, credit=v.total_credit,
        narration=v.narration, role=role, amount=amount if amount is not None else v.amount)


def population(ctx: RuleContext, what: str, count: int, amount: Decimal | None = None, **filters: Any) -> PopulationInfo:
    return PopulationInfo(description=f"{what}; vouchers: {ctx.population.description}", count=count, amount=amount,
                          filters={"in_period": True, "is_cancelled": False, "is_optional": False, **filters})


def statutory_population(ctx: RuleContext, what: str, count: int, amount: Decimal | None, identified: bool, **filters: Any) -> PopulationInfo:
    """Population text of a statutory finding: payee method and the mode-of-payment limitation (M6 section 5)."""
    method = ("payee identified from the voucher's party ledger or its single counter ledger" if identified
              else "payee not identifiable from the books; aggregated by the counter ledger")
    p = population(ctx, f"{what}; {method}; {MODE_LIMITATION}", count, amount, **filters)
    return p


def lead_severity(ctx: RuleContext, amount: Decimal, floor: str) -> str:
    """Scrutiny leads: by materiality (M4 scheme) with the rule's floor; no materiality -> the floor itself."""
    return severity_by_materiality(ctx, amount, floor, minimum=floor)


__all__ = ["REVIEW", "MODE_LIMITATION", "MATERIALITY", "books", "voucher_ev", "population", "statutory_population", "lead_severity", "fmt"]
