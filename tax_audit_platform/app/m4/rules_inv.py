"""Rules of stage ``m4.inventory`` (M4 section 8.3)."""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4.common import money, severity_by_materiality
from app.m4.keys import INVENTORY as STAGE
from app.models.m4 import M4StockSummary, M4StockTotals

ZERO = Decimal("0")
REVIEW = "Requires auditor review."


async def _items(ctx: RuleContext) -> list[M4StockSummary]:
    return list((await ctx.db.execute(
        select(M4StockSummary).where(M4StockSummary.audit_run_id == ctx.audit_run_id).order_by(M4StockSummary.item_key))).scalars())


async def _totals(ctx: RuleContext) -> M4StockTotals:
    return (await ctx.db.execute(select(M4StockTotals).where(M4StockTotals.audit_run_id == ctx.audit_run_id))).scalar_one()


def _pop(count: int, what: str = "stock items") -> PopulationInfo:
    return PopulationInfo(description=f"{what}; quantities rolled forward from voucher inventory lines (audit population)", count=count)


def _evidence(ctx: RuleContext, r: M4StockSummary) -> list:
    """Stock items are not vouchers/ledgers, so they are cited as a stage output row."""
    return [ctx.evidence.make("stage_output", r.id, natural_key=f"item:{r.item_key}", name=r.item_name, table="m4_stock_summary")]


@register_rule(rule_id="M4.INV.NEGATIVE_STOCK", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               title="Negative computed closing quantity", default_severity="medium",
               description="Opening + inward - outward is below zero: more sold/issued than was held.")
async def negative_stock(ctx: RuleContext) -> list[FindingDraft]:
    items = await _items(ctx)
    return [FindingDraft(
        title="Stock item has a negative closing quantity",
        detail=(f"Item '{r.item_name}': opening {r.opening_qty} + inward {r.inward_qty} - outward {r.outward_qty} = "
                f"{r.computed_closing_qty} {r.unit or ''}. Quantities cannot be negative in physical stock; "
                f"check unrecorded purchases or wrong dates. {REVIEW}").replace("  ", " "),
        natural_keys=[f"item:{r.item_key}"], amount=abs(r.computed_closing_qty), category="negative_stock",
        evidence=_evidence(ctx, r), population=_pop(len(items))) for r in items if r.computed_closing_qty < 0]


@register_rule(rule_id="M4.INV.QTY_RECON_MISMATCH", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               title="Computed closing quantity differs from the export", default_severity="medium",
               description="[VERIFY] side convention and export field; stock journals and notes may need review.")
async def qty_recon_mismatch(ctx: RuleContext) -> list[FindingDraft]:
    items = await _items(ctx)
    return [FindingDraft(
        title="Closing quantity differs from the exported closing quantity",
        detail=(f"Item '{r.item_name}': computed closing quantity {r.computed_closing_qty} but the export states "
                f"{r.export_closing_qty}; difference {r.computed_closing_qty - r.export_closing_qty}. {REVIEW}"),
        natural_keys=[f"item:{r.item_key}"], amount=abs(r.computed_closing_qty - r.export_closing_qty), category="qty_recon",
        evidence=_evidence(ctx, r), population=_pop(len(items)))
        for r in items if r.export_closing_qty is not None and r.export_closing_qty != r.computed_closing_qty]


@register_rule(rule_id="M4.INV.OPENING_LEDGER_VS_ITEMS", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               inputs=("materiality.performance", "m4.opening_tolerance"),
               title="Opening stock per items differs from the stock-in-hand ledgers", default_severity="medium",
               description="Σ opening value of stock items vs Σ opening of ledgers in the stock-in-hand subtree.")
async def opening_ledger_vs_items(ctx: RuleContext) -> list[FindingDraft]:
    t = await _totals(ctx)
    if abs(t.opening_difference) <= ctx.inputs.get("m4.opening_tolerance", ZERO):
        return []
    return [FindingDraft(
        title="Opening stock per items differs from the ledger balance",
        severity=severity_by_materiality(ctx, t.opening_difference, "medium"),
        detail=(f"Opening stock per stock items is {money(t.opening_per_items)}; opening per stock-in-hand ledgers is "
                f"{money(t.opening_per_ledgers)}; difference {money(t.opening_difference)}. {REVIEW}"),
        natural_keys=["m4:inv_opening"], amount=abs(t.opening_difference), category="inv_opening", population=_pop(0, "stock totals"))]


@register_rule(rule_id="M4.INV.CLOSING_NOT_PROVIDED", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               inputs=("inventory.closing_stock_value",), title="Closing stock value not entered", default_severity="medium",
               description="M8 needs the certified closing stock value when inventory exists.")
async def closing_not_provided(ctx: RuleContext) -> list[FindingDraft]:
    if ctx.inputs.get("inventory.closing_stock_value") is not None or not await _items(ctx):
        return []
    return [FindingDraft(
        title="Closing stock value has not been provided",
        detail=f"Inventory exists but 'inventory.closing_stock_value' has not been entered; the financial statements stage needs it. {REVIEW}",
        natural_keys=["m4:inv_closing_missing"], category="inv_closing_missing", population=_pop(0, "stock totals"))]


@register_rule(rule_id="M4.INV.CLOSING_INPUT_VS_EXPORT", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               inputs=("materiality.performance", "inventory.closing_stock_value"),
               title="Entered closing stock differs from the exported closing value", default_severity="medium",
               description="Only when both exist.")
async def closing_input_vs_export(ctx: RuleContext) -> list[FindingDraft]:
    t = await _totals(ctx)
    if t.closing_difference is None or t.closing_difference == 0:
        return []
    return [FindingDraft(
        title="Closing stock value differs from the exported value",
        severity=severity_by_materiality(ctx, t.closing_difference, "medium"),
        detail=(f"Closing stock entered is {money(t.closing_per_input)}; the export's stock items total {money(t.closing_per_export)}; "
                f"difference {money(t.closing_difference)}. {REVIEW}"),
        natural_keys=["m4:inv_closing_diff"], amount=abs(t.closing_difference), category="inv_closing_diff", population=_pop(0, "stock totals"))]


@register_rule(rule_id="M4.INV.ITEM_WITHOUT_MOVEMENT_WITH_STOCK", version="1.0.0", stage=STAGE, citations=("ICAI:AS2",),
               title="Stock without movement in the year", default_severity="info",
               description="Opening quantity above zero and no inward or outward movement (slow-moving; NRV review).")
async def item_without_movement(ctx: RuleContext) -> list[FindingDraft]:
    items = await _items(ctx)
    return [FindingDraft(
        title="Stock item with a balance did not move",
        detail=f"Item '{r.item_name}' holds {r.opening_qty} {r.unit or ''} from the opening and has no movement in the year; consider slow-moving stock and net realisable value. {REVIEW}",
        natural_keys=[f"item:{r.item_key}"], amount=r.opening_value, category="no_movement",
        evidence=_evidence(ctx, r), population=_pop(len(items)))
        for r in items if r.opening_qty > 0 and r.inward_qty == 0 and r.outward_qty == 0]
