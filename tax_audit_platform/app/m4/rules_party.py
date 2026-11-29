"""Rules of stage ``m4.party_balances`` (M4 section 8.4)."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4.bills import old_threshold_days
from app.m4.common import money, severity_by_materiality
from app.m4.keys import PARTY_BALANCES as STAGE
from app.models.m4 import M4OpenBill, M4PartyBalance

ZERO = Decimal("0")
REVIEW = "Requires auditor review."
MAT = ("materiality.performance", "m4.ageing_buckets")


async def _parties(ctx: RuleContext) -> list[M4PartyBalance]:
    return list((await ctx.db.execute(
        select(M4PartyBalance).where(M4PartyBalance.audit_run_id == ctx.audit_run_id).order_by(M4PartyBalance.party_side, M4PartyBalance.ledger_key))).scalars())


def _pop(parties: list[M4PartyBalance]) -> PopulationInfo:
    return PopulationInfo(description="sundry debtor and creditor ledgers with their open bills at the financial year end",
                          count=len(parties), amount=sum((abs(p.closing_net) for p in parties), ZERO))


def _ev(ctx: RuleContext, p: M4PartyBalance, amount: Decimal):
    return ctx.evidence.ledger(id=p.ledger_id, name_key=p.ledger_key, name=p.ledger_name, amount=abs(amount))


@register_rule(rule_id="M4.PARTY.BILLWISE_NOT_TIED", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="Bill-wise outstanding does not tie to the ledger balance", default_severity="low",
               description="Σ outstanding bills + advances + on-account differs from the closing balance.")
async def billwise_not_tied(ctx: RuleContext) -> list[FindingDraft]:
    parties = await _parties(ctx)
    return [FindingDraft(
        title="Bill-wise balances do not agree to the ledger balance",
        detail=(f"Ledger '{p.ledger_name}': outstanding bills {money(p.billwise_outstanding_net)} + advances {money(p.advance_net)} + "
                f"on-account {money(p.on_account_net)} leave {money(p.unallocated_net)} unexplained against the closing balance "
                f"{money(p.closing_net)} (Dr positive). {REVIEW}"),
        natural_keys=[f"ledger:{p.ledger_key}"], amount=abs(p.unallocated_net), category="billwise_not_tied",
        evidence=[_ev(ctx, p, p.unallocated_net)], population=_pop(parties))
        for p in parties if p.is_bill_wise and p.unallocated_net != 0]


async def _old(ctx: RuleContext, side: str, bill_side: str, title: str, what: str, lead: str) -> list[FindingDraft]:
    parties = [p for p in await _parties(ctx) if p.party_side == side]
    threshold = old_threshold_days(ctx.inputs.get("m4.ageing_buckets"))
    bills = list((await ctx.db.execute(
        select(M4OpenBill).where(M4OpenBill.audit_run_id == ctx.audit_run_id, M4OpenBill.side == bill_side,
                                 M4OpenBill.age_days >= threshold).order_by(M4OpenBill.ledger_id, M4OpenBill.bill_date))).scalars())
    drafts = []
    for p in parties:
        mine = [b for b in bills if b.ledger_id == p.ledger_id]
        if not mine:
            continue
        total = sum((b.outstanding_amount for b in mine), ZERO)
        oldest = max(b.age_days for b in mine)
        drafts.append(FindingDraft(
            title=title, severity=severity_by_materiality(ctx, total, "medium"),
            detail=(f"Ledger '{p.ledger_name}' has {len(mine)} {what} bill(s) aged {threshold} days or more at the year end, totalling "
                    f"{money(total)}; the oldest is {oldest} days. {lead} {REVIEW}"),
            natural_keys=[f"ledger:{p.ledger_key}"], amount=total, category="old_" + side,
            evidence=[_ev(ctx, p, total)], extra={"bill_names": sorted(b.bill_name for b in mine), "oldest_age_days": oldest},
            population=_pop(parties)))
    return drafts


@register_rule(rule_id="M4.PARTY.OLD_RECEIVABLES", version="1.0.0", stage=STAGE, citations=("SA500",), inputs=MAT,
               title="Old receivable bills", default_severity="medium",
               description="Receivable bills older than the last ageing bucket's from_days. One finding per party.")
async def old_receivables(ctx: RuleContext) -> list[FindingDraft]:
    return await _old(ctx, "receivable", "dr", "Old receivable bills", "receivable",
                      "Consider recoverability and any provision for doubtful debts.")


@register_rule(rule_id="M4.PARTY.OLD_PAYABLES", version="1.0.0", stage=STAGE, citations=("SA500",), inputs=MAT,
               title="Old payable bills", default_severity="medium",
               description="Payable bills older than the same threshold; only a lead (Sec 41(1) is judged in M11).")
async def old_payables(ctx: RuleContext) -> list[FindingDraft]:
    return await _old(ctx, "payable", "cr", "Old payable bills", "payable",
                      "This is only a lead on a possible cessation of liability; no conclusion is drawn here.")


@register_rule(rule_id="M4.PARTY.ON_ACCOUNT_UNADJUSTED", version="1.0.0", stage=STAGE, citations=("SA500",),
               title="On-account amounts not adjusted against bills", default_severity="low",
               description="Bill-wise party with a non-zero on-account amount at year end.")
async def on_account_unadjusted(ctx: RuleContext) -> list[FindingDraft]:
    parties = await _parties(ctx)
    return [FindingDraft(
        title="On-account amount remains unadjusted",
        detail=f"Ledger '{p.ledger_name}' carries an on-account amount of {money(p.on_account_net)} (Dr positive) that is not adjusted against any bill. {REVIEW}",
        natural_keys=[f"ledger:{p.ledger_key}"], amount=abs(p.on_account_net), category="on_account",
        evidence=[_ev(ctx, p, p.on_account_net)], population=_pop(parties))
        for p in parties if p.is_bill_wise and p.on_account_net != 0]
