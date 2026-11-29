"""Stage ``m11.form3cd`` runner (M11 section 6.1): for each clause of the catalogue that applies to the client's constitution, run its provider and store the BASELINE value,
status and lineage; select the report form (3CA / 3CB); assemble the baseline document. Auditor edits are an overlay applied on read (``app.services.form3cd_service``)."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.audit.context import StageContext
from app.audit.registry import define_stage
from app.audit.stage_helpers import run_stage_rules
from app.audit.staleness import stage_heads
from app.db.bulk import bulk_insert
from app.m4.keys import INVENTORY, PARTY_BALANCES, TRIAL_BALANCE
from app.m4.outputs import serialize_tables
from app.m11 import providers
from app.m11.catalogue import Catalogue, load_catalogue
from app.m11.keys import MODULE, STAGE
from app.m11.providers import Assembly, Resolved
from app.models.m11 import WORK_TABLES, Form3cdClauseValue, Form3cdDocument
from app.models import m11 as m11_models
from app.models.tenancy import Client, Engagement

WORK_MODELS = {"m11_depreciation_block": m11_models.M11DepreciationBlock, "m11_partner_40b": m11_models.M11Partner40b, "m11_43b_item": m11_models.M1143bItem, "m11_43bh_item": m11_models.M1143bhItem,
               "m11_36_1_va_item": m11_models.M11361VaItem, "m11_related_party_txn": m11_models.M11RelatedPartyTxn, "m11_loan_listing": m11_models.M11LoanListing, "m11_ratio": m11_models.M11Ratio}
INPUT_NOTE = "a fact only the auditor can supply: enter it in the clause editor"


def value_checksum(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()


@dataclass
class M11Result:
    catalogue: Catalogue
    resolved: dict[str, Resolved]
    statuses: dict[str, str]
    form: str
    form_reason: str
    notes: list[str] = field(default_factory=list)


def select_form(profile: dict[str, Any]) -> tuple[str, str]:
    """Rule 6G: 3CA when the accounts are audited under any other law, else 3CB (section 6.3)."""
    other = profile.get("audited_under_other_law", "unknown")
    if other == "yes":
        return "3CA", f"audited under {profile.get('other_law_name') or 'another law'}"
    if other == "no":
        return "3CB", "the accounts are not audited under any other law"
    return "unknown", "whether the accounts are audited under any other law is not recorded"


async def resolve_all(ctx: StageContext, a: Assembly, catalogue: Catalogue) -> dict[str, Resolved]:
    out: dict[str, Resolved] = {}
    constitution = a.client.constitution
    for c in catalogue.clauses:
        if not c.applies(constitution):
            out[c.clause] = Resolved(None, "not_applicable", f"the clause does not apply to a client of constitution '{constitution}'")
            continue
        fn = providers.PROVIDERS.get(c.source_ref)
        if fn is not None:
            out[c.clause] = await fn(a, c)
        elif c.source in ("input", "mixed"):
            out[c.clause] = Resolved(c.default, "needs_input", INPUT_NOTE + (f" (default if nothing to report: {c.default})" if c.default else ""), {"source": "input", "default": c.default})
        else:
            out[c.clause] = Resolved(None, "source_missing", f"no provider is registered for '{c.source_ref}'")
    return out


async def form3cd_runner(ctx: StageContext) -> None:
    firm_id, run_id = ctx.engagement.firm_id, ctx.audit_run_id
    engagement = await ctx.db.get(Engagement, ctx.engagement.engagement_id)
    client = await ctx.db.get(Client, engagement.client_id)
    catalogue = load_catalogue()
    heads = await stage_heads(ctx.db, engagement.id)
    a = Assembly(ctx, engagement, client, heads)
    resolved = await resolve_all(ctx, a, catalogue)
    form, reason = select_form(ctx.engagement.profile or {})
    result = M11Result(catalogue, resolved, {k: r.status for k, r in resolved.items()}, form, reason)
    ctx.population._m11 = result  # type: ignore[attr-defined]

    rows = [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "clause": c.clause, "sort": c.sort, "value": resolved[c.clause].value, "status": resolved[c.clause].status,
             "note": resolved[c.clause].note, "lineage": {**resolved[c.clause].lineage, "baseline_checksum": value_checksum(resolved[c.clause].value)}, "used_heads": resolved[c.clause].used_heads}
            for c in catalogue.clauses]
    await bulk_insert(ctx.write_db, Form3cdClauseValue, rows)
    for table, items in (a.cache.get("work") or {}).items():  # work tables of the computed clauses
        model = {t: m for t, m in WORK_MODELS.items()}[table]
        await bulk_insert(ctx.write_db, model, [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "key": str(i), "data": json.loads(json.dumps(item, default=str))} for i, item in enumerate(items)])
    document = {"form_version": catalogue.form_version, "catalogue_checksum": catalogue.checksum, "form": form, "form_reason": reason,
                "clauses": {c.clause: {"title": c.title, "status": resolved[c.clause].status, "value": resolved[c.clause].value, "utility_sections": list(c.utility_sections)} for c in catalogue.clauses}}
    await bulk_insert(ctx.write_db, Form3cdDocument, [{"id": uuid.uuid4(), "firm_id": firm_id, "audit_run_id": run_id, "form_version": catalogue.form_version, "form": form, "document": document,
                                                      "checksum": value_checksum(document)}])
    await ctx.write_db.commit()
    await run_stage_rules(ctx)


async def serialize_form3cd(db, run_id):
    return await serialize_tables(db, run_id, [(Form3cdClauseValue, ["sort"]), (Form3cdDocument, []), *[(m, ["key"]) for m in WORK_MODELS.values()]])


define_stage(
    key=STAGE, module=MODULE, title="Form 3CD", depends_on=[TRIAL_BALANCE, INVENTORY, PARTY_BALANCES, "m8.statements"], optional_depends_on=["m6.scrutiny", "m9.gst", "m10.tds"],
    requires={"mapping_version": True}, runner=form3cd_runner, serialize_outputs=serialize_form3cd, output_tables=("form3cd_clause_value", "form3cd_document", *WORK_TABLES),
    description="Assembles the statement of particulars (Form 3CD) clause by clause: identity, computed clauses, figures imported from the other stages, and the clauses only the auditor can "
                "supply; selects Form 3CA or 3CB. Findings-based clauses include only what the auditor concluded.",
)
