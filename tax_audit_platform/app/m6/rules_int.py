"""Entry-integrity rules of stage ``m6.scrutiny`` (M6 section 6.4).

The creation sequence is the numeric Tally ``MASTERID`` and the edit sequence ``ALTERID`` ([VERIFY] per company);
vouchers without a numeric id are left out of the two rules that need them and counted in the population note.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import register_rule
from app.m6 import helpers
from app.m6.common import MATERIALITY, REVIEW, books, fmt, lead_severity, population, voucher_ev
from app.m6.helpers import Voucher
from app.m6.keys import STAGE

ZERO = Decimal("0")


_numeric_master = helpers.numeric_master


@register_rule(rule_id="M6.INT.BACKDATED_CREATION", version="1.0.0", stage=STAGE, citations=("SA240",), inputs=("m6.backdate_days", *MATERIALITY),
               default_severity="medium", title="Voucher dated well before vouchers created earlier",
               description="Vouchers ordered by creation id; one whose date is more than the tolerance earlier than the latest date among vouchers created before it.")
async def backdated(ctx: RuleContext) -> list[FindingDraft]:
    tolerance = int(ctx.inputs.get("m6.backdate_days", 30))
    b = await books(ctx)
    ordered = sorted((v for v in b.vouchers if _numeric_master(v) is not None), key=lambda v: (_numeric_master(v), v.seq))
    skipped = len(b.vouchers) - len(ordered)
    drafts = []
    frontier = None
    for v in ordered:
        if frontier is not None and (frontier - v.day).days > tolerance:
            drafts.append(FindingDraft(
                title="A voucher was created long after its date", severity=lead_severity(ctx, v.amount, "medium"),
                detail=(f"{v.type_name} voucher {v.number} is dated {v.day.isoformat()}, {(frontier - v.day).days} days before {frontier.isoformat()}, the latest date among "
                        f"vouchers created before it (tolerance {tolerance} days). {REVIEW}"),
                natural_keys=[f"voucher:{v.key}"], amount=v.amount, category="backdated", evidence=[voucher_ev(ctx, v)],
                extra={"frontier": frontier.isoformat(), "days_before_frontier": (frontier - v.day).days, "tolerance_days": tolerance},
                population=population(ctx, f"vouchers with a numeric creation id ({skipped} without one left out)", len(ordered), None, skipped_without_id=skipped)))
        frontier = v.day if frontier is None or v.day > frontier else frontier
    return drafts


_Fenwick = helpers.Fenwick  # kept under its old name for the tests; the algorithm now lives in helpers (M7 reuses it)


@register_rule(rule_id="M6.INT.ALTERED_LATER", version="1.0.0", stage=STAGE, citations=("SA240",), inputs=MATERIALITY, default_severity="low",
               title="Voucher edited long after it was created",
               description="A voucher whose last edit came after at least max(100, 5%) of the vouchers created later than it - a lead to inspect the edit.")
async def altered_later(ctx: RuleContext) -> list[FindingDraft]:
    b = await books(ctx)
    counts, threshold, n = helpers.altered_later(b.vouchers)
    skipped = len(b.vouchers) - n
    by_id = {v.id: v for v in b.vouchers}
    drafts = []
    for vid, later in counts.items():
        if later < threshold:
            continue
        v = by_id[vid]
        drafts.append(FindingDraft(
            title="A voucher was edited long after it was created", severity=lead_severity(ctx, v.amount, "low"),
            detail=(f"{v.type_name} voucher {v.number} dated {v.day.isoformat()} was last edited after {later} vouchers created later than it "
                    f"(threshold {threshold}). Inspect the edit if the Tally edit log is available. {REVIEW}"),
            natural_keys=[f"voucher:{v.key}"], amount=v.amount, category="altered_later", evidence=[voucher_ev(ctx, v)],
            extra={"later_vouchers_created_before_edit": later, "threshold": threshold},
            population=population(ctx, f"vouchers with numeric creation and edit ids ({skipped} without them left out)", n, None, skipped_without_id=skipped)))
    return sorted(drafts, key=lambda d: d.natural_keys)


@register_rule(rule_id="M6.INT.POST_DATED", version="1.0.0", stage=STAGE, citations=("SA240",), default_severity="info",
               title="Post-dated vouchers", description="Vouchers flagged post-dated in the books and present in the audit population.")
async def post_dated(ctx: RuleContext) -> list[FindingDraft]:
    vs = [v for v in (await books(ctx)).vouchers if v.is_post_dated]
    if not vs:
        return []
    total = sum((v.amount for v in vs), ZERO)
    return [FindingDraft(
        title="Post-dated vouchers are present", detail=f"{len(vs)} voucher(s) totalling {fmt(total)} are marked post-dated. {REVIEW}",
        natural_keys=["m6:post_dated"], amount=total, category="post_dated", severity="info", evidence=[voucher_ev(ctx, v) for v in vs],
        population=population(ctx, "post-dated vouchers", len(vs), total))]


def _per_type(ctx: RuleContext, vs: list[Voucher], title: str, text: str, category: str) -> list[FindingDraft]:
    by_type: dict[str, list[Voucher]] = defaultdict(list)
    for v in vs:
        by_type[v.type_name].append(v)
    out = []
    for type_name, group in sorted(by_type.items()):
        total = sum((v.amount for v in group), ZERO)
        out.append(FindingDraft(
            title=title, detail=f"{len(group)} {type_name} voucher(s) totalling {fmt(total)} {text} {REVIEW}", natural_keys=[f"vtype:{type_name.lower()}"], amount=total,
            category=category, evidence=[voucher_ev(ctx, v) for v in group], extra={"voucher_type": type_name, "voucher_count": len(group)},
            population=population(ctx, f"{type_name} vouchers", len(group), total)))
    return out


@register_rule(rule_id="M6.INT.NARRATION_MISSING", version="1.0.0", stage=STAGE, citations=("SA500",), inputs=("m6.round_amount_min", *MATERIALITY), default_severity="low",
               title="Vouchers without a narration", description="Payment, Receipt, Journal and Contra vouchers of at least the minimum amount with a blank narration; one finding per voucher type.")
async def narration_missing(ctx: RuleContext) -> list[FindingDraft]:
    minimum = ctx.inputs.get("m6.round_amount_min", Decimal("50000.00"))
    vs = [v for v in (await books(ctx)).vouchers if v.base_type in ("Payment", "Receipt", "Journal", "Contra") and not (v.narration or "").strip() and v.amount >= minimum]
    drafts = _per_type(ctx, vs, "Vouchers have no narration", f"of {fmt(minimum)} or more have a blank narration.", "narration_missing")
    for d in drafts:
        d.severity = lead_severity(ctx, d.amount, "low")
    return drafts


@register_rule(rule_id="M6.INT.NARRATION_GENERIC", version="1.0.0", stage=STAGE, citations=("SA500",), inputs=("m6.generic_narrations",), default_severity="info",
               title="Generic narrations", description="Vouchers whose whole narration is one of the generic phrases; one finding per voucher type.")
async def narration_generic(ctx: RuleContext) -> list[FindingDraft]:
    phrases = {helpers.narration_key(r["phrase"]) for r in ctx.inputs.get("m6.generic_narrations", [])}
    vs = [v for v in (await books(ctx)).vouchers if (v.narration or "").strip() and helpers.narration_key(v.narration) in phrases]
    drafts = _per_type(ctx, vs, "Vouchers have a generic narration", "carry a narration that says nothing specific.", "narration_generic")
    for d in drafts:
        d.severity = "info"
    return drafts
