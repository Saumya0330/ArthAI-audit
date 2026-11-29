"""Rules of stage ``m8.statements`` (M8 section 6.4, ``M8.FS.*``). They read the computed statements from the stage-wide cache
(``ctx.population._m8``); they state facts about the presentation and never conclude - "Requires auditor review"."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m4.common import severity_by_materiality
from app.m8.keys import STAGE

ZERO = Decimal("0")
REVIEW = "Requires auditor review."
INPUTS = ("materiality.performance", "fs.entity_level", "fs.rounding", "fs.current_tax", "fs.business_type", "fs.profit_appropriation_mode", "inventory.closing_stock_value")
REFS = ("head:BS.*", "head:PL.*", "tag:partner_capital", "tag:partner_current", "tag:drawings", "tag:suspense")
CIT = ("ICAI:GN_FS_NON_CORPORATE",)
# a negative cash, fixed-asset or capital line points to a posting or classification error (CA reviewer, M8 answer 5): medium, not low
ABNORMAL_NEGATIVE = ("BS.CA.CASH_BANK", "BS.NCA.PPE", "BS.NCA.INTANGIBLES", "BS.NCA.CWIP", "BS.OF.CAPITAL")


def m8(ctx: RuleContext):
    return ctx.population._m8  # type: ignore[attr-defined]  # set by the stage runner


def pop(what: str, count: int, amount: Decimal | None = None) -> PopulationInfo:
    return PopulationInfo(description=what, count=count, amount=amount)


def _amount(items: list[dict[str, Any]]) -> Decimal:
    return sum((abs(Decimal(i["amount"])) for i in items), ZERO)


def _rule(rule_id: str, title: str, description: str, severity: str, citations=CIT):
    return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=citations, inputs=INPUTS, mapping_refs=REFS, default_severity=severity,
                         title=title, description=description)


def _tie_finding(ctx: RuleContext, code: str, title: str, why: str) -> list[FindingDraft]:
    t = next(t for t in m8(ctx).tie_outs if t["check_code"] == code)
    if t["ok"]:
        return []
    return [FindingDraft(
        title=title, severity="high" if code == "BS_BALANCE" else severity_by_materiality(ctx, abs(t["difference"]), "high"),
        detail=f"{why} Expected {t['expected']}, found {t['actual']}, difference {t['difference']}. {REVIEW}",
        natural_keys=[f"m8:{code}"], amount=abs(t["difference"]), category="tie_out", extra=t["detail"] | {"check": code},
        population=pop("whole financial statements", 1, abs(t["difference"])))]


@_rule("M8.FS.BS_DOES_NOT_BALANCE", "Balance Sheet does not balance", "Total equity and liabilities differ from total assets after presentation.", "high")
async def bs_does_not_balance(ctx: RuleContext) -> list[FindingDraft]:
    return _tie_finding(ctx, "BS_BALANCE", "Total equity and liabilities differ from total assets", "The Balance Sheet does not balance.")


@_rule("M8.FS.TB_TIE", "Statements do not tie to the trial balance", "The ledger balances used differ from the M4 trial balance closing net.", "high")
async def tb_tie(ctx: RuleContext) -> list[FindingDraft]:
    return _tie_finding(ctx, "TB_TIE", "The statements do not agree to the trial balance", "The ledger balances used for the statements differ from the trial balance.")


@_rule("M8.FS.PROFIT_TO_CAPITAL_TIE", "Profit does not carry to the owners' funds", "The profit for the year shown in the Profit and Loss differs from the figure carried to owners' funds.", "high")
async def profit_to_capital(ctx: RuleContext) -> list[FindingDraft]:
    return _tie_finding(ctx, "PROFIT_TO_CAPITAL_TIE", "Profit for the year does not carry to the owners' funds", "The profit differs between the two statements.")


@_rule("M8.FS.UNMAPPED_OR_SUSPENSE", "Balances in suspense or without a mapping", "Ledgers with a balance that have no head (or sit in suspense) are shown separately and must be cleared before finalising.", "high")
async def unmapped_or_suspense(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).unmapped
    if not items:
        return []
    return [FindingDraft(
        title="Balances shown in suspense or without a head", severity="high",
        detail=f"{len(items)} ledger(s) with balances are not classified: " + "; ".join(f"{i['ledger']} {i['amount']}" for i in items[:10]) + f". They appear under 'Suspense and unmapped balances'. {REVIEW}",
        natural_keys=["m8:unmapped_or_suspense"], amount=_amount(items), category="classification", extra={"ledgers": items}, population=pop("ledgers with a balance", len(items), _amount(items)))]


@_rule("M8.FS.MSE_STATUS_UNKNOWN", "Creditors without an MSE status", "Trade payables whose party status is unknown are shown under 'others' until the status is recorded.", "medium", CIT + ("MSMED2006:S22",))
async def mse_status_unknown(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).current.mse_unknown
    if not items:
        return []
    return [FindingDraft(
        title="Creditors with unknown micro / small enterprise status", severity="medium",
        detail=(f"{len(items)} creditor(s) totalling {_amount(items)} have no recorded MSE status and are presented under 'creditors other than micro and small enterprises'. "
                f"Record the status in the mapping to present them correctly. {REVIEW}"),
        natural_keys=["m8:mse_status_unknown"], amount=_amount(items), category="presentation", extra={"ledgers": items}, population=pop("trade payables", len(items), _amount(items)))]


@_rule("M8.FS.MATURITY_BASIS_MISSING", "Loans and investments without a maturity basis", "Heads that split into current and non-current need a classification basis on the ledger.", "medium")
async def maturity_basis_missing(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).current.basis_missing
    if not items:
        return []
    return [FindingDraft(
        title="Maturity basis missing for loans, advances or investments", severity="medium",
        detail=(f"{len(items)} ledger(s) totalling {_amount(items)} have no current / non-current basis; they are left under their mapped head. {REVIEW}"),
        natural_keys=["m8:maturity_basis_missing"], amount=_amount(items), category="presentation", extra={"ledgers": items}, population=pop("split-basis ledgers", len(items), _amount(items)))]


@_rule("M8.FS.CAPITAL_MOVEMENT_UNCLASSIFIED", "Capital ledgers not linked to a partner", "Capital and current account ledgers with balances but no member link cannot be shown per partner.", "low")
async def capital_unclassified(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).capital_unlinked
    if not items or not m8(ctx).members:
        return []
    return [FindingDraft(
        title="Capital or current account ledgers not linked to a partner", severity="low",
        detail=f"{len(items)} ledger(s) totalling {_amount(items)} are not linked to a partner, so the capital note shows them separately. {REVIEW}",
        natural_keys=["m8:capital_movement_unclassified"], amount=_amount(items), category="presentation", extra={"ledgers": items}, population=pop("capital ledgers", len(items), _amount(items)))]


@_rule("M8.FS.RATIOS_TOTAL_NOT_100", "Profit-sharing ratios do not add to 100", "The partners' profit-sharing ratios on the engagement do not total 100.", "medium", CIT + ("PARTNERSHIP1932", "LLP2008"))
async def ratios_total(ctx: RuleContext) -> list[FindingDraft]:
    ap = m8(ctx).appropriation
    if ap.get("mode") != "by_ratio" or ap.get("total_ratio") is None or Decimal(ap["total_ratio"]) == 100:
        return []
    return [FindingDraft(
        title="Profit-sharing ratios do not add up to 100", severity="medium",
        detail=f"The ratios of the partners add up to {ap['total_ratio']}, so profit allocated by the ratio does not equal the profit. {REVIEW}",
        natural_keys=["m8:ratios_total_not_100"], amount=abs(Decimal(ap["total_ratio"]) - 100), category="presentation", extra=ap, population=pop("partners", len(ap["rows"])))]


@_rule("M8.FS.PY_UNCLASSIFIED", "Previous-year ledgers not classified", "Prior-year ledgers with balances that could not be linked to a mapped current ledger are left out of the comparatives' classification.", "medium")
async def py_unclassified(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).py_unclassified
    if not items:
        return []
    return [FindingDraft(
        title="Previous-year balances that could not be classified", severity="medium",
        detail=f"{len(items)} previous-year ledger(s) totalling {_amount(items)} are not linked to a current ledger and are shown under 'unmapped' in the comparatives. Link them in the opening-balance step. {REVIEW}",
        natural_keys=["m8:py_unclassified"], amount=_amount(items), category="comparatives", extra={"ledgers": items}, population=pop("previous-year ledgers", len(items), _amount(items)))]


@_rule("M8.FS.PROPOSED_ADJUSTMENTS_OPEN", "Proposed adjustments not decided", "Proposed audit adjustments are not in the statements until accepted or rejected.", "medium")
async def proposed_open(ctx: RuleContext) -> list[FindingDraft]:
    items = m8(ctx).proposed
    if not items:
        return []
    return [FindingDraft(
        title="Proposed adjustments are still undecided", severity="medium",
        detail=f"{len(items)} proposed adjustment(s) are not in these statements: " + "; ".join(f"No. {i['adj_no']} {i['description']}" for i in items[:10]) + f". {REVIEW}",
        natural_keys=["m8:proposed_adjustments_open"], amount=None, category="adjustments", extra={"adjustments": items}, population=pop("proposed adjustments", len(items)))]


@_rule("M8.FS.NEGATIVE_ASSET_OR_LIABILITY_LINE", "Presented line with the opposite sign", "A balance sheet line that nets to the opposite of its natural direction is shown as is (not netted) and flagged.", "low")
async def negative_lines(ctx: RuleContext) -> list[FindingDraft]:
    out = []
    for statement, v in m8(ctx).statements.lines:
        d = v.line
        if statement == "BS" and d.kind == "head" and d.code not in ("EQ.DRAWINGS", "BS.OF.RESERVES", "BS.OF.CURRENT") and v.amount < 0:
            out.append({"line_code": d.code, "label": d.label, "amount": str(v.amount), "abnormal": d.code in ABNORMAL_NEGATIVE})
    if not out:
        return []
    return [FindingDraft(
        title="Balance sheet lines with a negative amount", severity="medium" if any(i["abnormal"] for i in out) else "low",
        detail=("The following lines show a negative amount: " + "; ".join(f"{i['label']} {i['amount']}" for i in out[:10]) + f". They are presented as they stand (not netted against another line). {REVIEW}"),
        natural_keys=["m8:negative_lines"], amount=_amount(out), category="presentation", extra={"lines": out}, population=pop("balance sheet lines", len(out), _amount(out)))]


@_rule("M8.FS.CASH_FLOW_STATEMENT_LEVEL_I", "Cash flow statement required for a Level I entity", "This product does not produce a Cash Flow Statement; a Level I entity must prepare one where AS 3 applies.", "medium", CIT + ("ICAI:LEVELS",))
async def cash_flow_level_one(ctx: RuleContext) -> list[FindingDraft]:
    if ctx.inputs.get("fs.entity_level") != "I":
        return []
    return [FindingDraft(
        title="A Cash Flow Statement is required for a Level I entity",
        detail=f"The entity level is I. A Cash Flow Statement (AS 3) is not produced here; prepare it separately where the Standard applies. {REVIEW}",
        natural_keys=["m8:cash_flow_level_i"], amount=None, category="presentation", population=pop("entity level", 1))]


@_rule("M8.FS.PROVISIONAL_DEPRECIATION", "Statements are provisional until depreciation is complete", "Depreciation computed by M11 is not in these statements; the profit and the fixed-asset note are provisional.", "info")
async def provisional_depreciation(ctx: RuleContext) -> list[FindingDraft]:
    return [FindingDraft(
        title="Provisional statements: depreciation roll-forward pending",
        detail=("Depreciation as computed by the depreciation work table (M11) is not part of these statements; the depreciation charge, the profit and the fixed-asset "
                f"note are those of the books and are provisional until it is complete. {REVIEW}"),
        natural_keys=["m8:provisional_depreciation"], amount=None, category="presentation", population=pop("financial statements", 1))]
