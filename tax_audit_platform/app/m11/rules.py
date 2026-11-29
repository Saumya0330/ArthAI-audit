"""Rules of stage ``m11.form3cd`` (M11 section 6.11). They state what the assembly found and never conclude: "Requires auditor review"."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.audit.context import FindingDraft, PopulationInfo, RuleContext
from app.audit.registry import register_rule
from app.m11.keys import STAGE
from app.m11.stage import M11Result

REVIEW = "Requires auditor review."


def m11(ctx: RuleContext) -> M11Result:
    return ctx.population._m11  # type: ignore[attr-defined]  # set by the stage runner


def _pop(run: M11Result) -> PopulationInfo:
    return PopulationInfo(description="clauses of Form 3CD", count=len(run.catalogue.clauses))


def _rule(rule_id: str, title: str, description: str, severity: str):
    return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=("ITA1961:S44AB", "ITR1962:R6G"), inputs=(), default_severity=severity, title=title, description=description)


@_rule("M11.APPLICABILITY.NOT_INDICATED", "Section 44AB is not indicated", "Neither the books nor the profile indicate a limb of section 44AB; the audit may be voluntary or under another law.", "medium")
async def not_indicated(ctx: RuleContext) -> list[FindingDraft]:
    run = m11(ctx)
    r = run.resolved.get("8")
    if r is None or r.status == "source_missing" or (r.value or {}).get("clauses"):
        return []
    return [FindingDraft(title="No limb of section 44AB is indicated", detail=(f"{r.note}. Reasons considered: {'; '.join((r.value or {}).get('reasons') or ['none'])}. {REVIEW}"),
                         natural_keys=["m11:applicability"], amount=None, category="applicability", extra=r.value, population=_pop(run))]


@_rule("M11.FORM.SELECTION_UNKNOWN", "Form 3CA or 3CB cannot be selected", "Whether the accounts are audited under any other law is not recorded, so the report form is not selected.", "medium")
async def form_unknown(ctx: RuleContext) -> list[FindingDraft]:
    run = m11(ctx)
    if run.form != "unknown":
        return []
    return [FindingDraft(title="Report form (3CA or 3CB) is not selected", detail=f"{run.form_reason}; record it in the engagement profile. {REVIEW}", natural_keys=["m11:form_selection"], amount=None,
                         category="form_selection", population=_pop(run))]


@_rule("M11.CLAUSE.NEEDS_INPUT", "Clause needs input", "A clause of Form 3CD that only the auditor can supply, or that was computed but needs confirmation.", "info")
async def needs_input(ctx: RuleContext) -> list[FindingDraft]:
    run = m11(ctx)
    out = []
    for c in run.catalogue.clauses:
        r = run.resolved[c.clause]
        if r.status != "needs_input":
            continue
        pending = (r.lineage or {}).get("pending_findings")
        out.append(FindingDraft(title=f"Clause {c.clause} needs input" + (" (findings without a conclusion)" if pending else ""), severity="info",
                                detail=f"Clause {c.clause} - {c.title}: {r.note}. {REVIEW}", natural_keys=[f"clause:{c.clause}"], amount=None, category="needs_input",
                                extra={"clause": c.clause, "pending_findings": pending or []}, population=_pop(run)))
    return out


@_rule("M11.CLAUSE.SOURCE_MISSING", "Clause source not available", "A clause whose source stage has not run, or whose computation is not available in this version.", "info")
async def source_missing(ctx: RuleContext) -> list[FindingDraft]:
    run = m11(ctx)
    out: list[dict[str, Any]] = [{"clause": c.clause, "title": c.title, "note": run.resolved[c.clause].note} for c in run.catalogue.clauses if run.resolved[c.clause].status == "source_missing"]
    return [FindingDraft(title=f"Clause {o['clause']}: source not available", severity="info", detail=f"Clause {o['clause']} - {o['title']}: {o['note']}.", natural_keys=[f"clause:{o['clause']}|source"], amount=None,
                         category="source_missing", extra=o, population=_pop(run)) for o in out]


# ----------------------------------------------------------------------------------- rules of the computed clauses: each reads the issues a provider recorded in its lineage
def _issue_rule(rule_id: str, title: str, description: str, severity: str, citations: tuple[str, ...]):
    def deco(fn):
        return register_rule(rule_id=rule_id, version="1.0.0", stage=STAGE, citations=citations, inputs=(), default_severity=severity, title=title, description=description)(fn)

    return deco


def _issues(rule_id: str, citations: tuple[str, ...]):
    async def run(ctx: RuleContext) -> list[FindingDraft]:
        res = m11(ctx)
        out = []
        for clause, r in res.resolved.items():
            for i in (r.lineage or {}).get("issues", []):
                if i["rule"] != rule_id:
                    continue
                out.append(FindingDraft(title=i["title"], severity=i["severity"], detail=i["detail"], natural_keys=[f"{i['key']}"], amount=Decimal(i["amount"]) if i["amount"] is not None else None,
                                        category=rule_id.split(".")[1].lower(), extra={"clause_candidate": clause}, population=_pop(res)))
        return out

    return run


for _id, _title, _sev, _cites in (
    ("M11.DEP.NEGATIVE_BLOCK", "Deductions exceed a depreciation block", "medium", ("ITA1961:S32", "ITR1962:APPENDIX_I")),
    ("M11.36_1_VA.LATE_DEPOSIT", "Employee contribution not deposited by the due date", "high", ("ITA1961:S36_1_va",)),
    ("M11.43BH.UNPAID_BEYOND_LIMIT", "Payable to a micro or small enterprise outstanding beyond the limit", "high", ("ITA1961:S43B", "MSMED2006:S15")),
    ("M11.43B.NOT_PAID", "Sec 43B sum not paid by the return due date", "high", ("ITA1961:S43B",)),
    ("M11.40B.INADMISSIBLE", "Partners remuneration or interest above the Sec 40(b) limit", "high", ("ITA1961:S40b",)),
    ("M11.43BH.OPENING_DATE_UNKNOWN", "Opening payable to a micro or small enterprise: bill date unknown", "medium", ("ITA1961:S43B", "MSMED2006:S15")),
    ("M11.41_1.ITEM", "Amount chargeable under Sec 41(1)", "medium", ("ITA1961:S41_1",)),
):
    _issue_rule(_id, _title, _title + " (an estimate to be confirmed).", _sev, _cites)(_issues(_id, _cites))
