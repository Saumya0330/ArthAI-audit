"""M10 extension points of M3: the derived return due date and the requirement for the preceding-year turnover."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.inputs import register_digest_provider, register_input_default
from app.audit.requirements import RequirementEnv, register_requirement
from app.audit.staleness import current_mapping_version_id
from app.m10.keys import CREDITS_STAGE, TDS_FILES_PROVIDER, TURNOVER_INPUT
from app.models.m10 import TdsPortalFile
from app.models.audit_framework import RuleParam, RulePack
from app.models.mapping import MappingEntry
from app.models.tenancy import Client, Engagement

INDIVIDUAL_LIKE = ("individual", "huf")


@register_input_default("tds.return_due_date")
async def return_due_default(db: AsyncSession, engagement: Engagement) -> Any:
    """The pack parameter ``itr.due_date_audit_cases`` of the newest loaded pack version of the engagement's rule pack."""
    row = (await db.execute(
        select(RuleParam.value).join(RulePack, RulePack.id == RuleParam.rule_pack_id)
        .where(RulePack.pack_id == engagement.rule_pack, RuleParam.key == "itr.due_date_audit_cases", RuleParam.effective_from <= engagement.fy_end)
        .order_by(RulePack.loaded_at.desc(), RuleParam.effective_from.desc()).limit(1))).scalar_one_or_none()
    return row if isinstance(row, str) else (row.isoformat() if isinstance(row, date) else None)


@register_requirement("tds_turnover")
async def turnover_checker(env: RequirementEnv, wanted: Any) -> list[Any]:
    """The preceding-year turnover is needed for an individual or HUF client (does the client have to deduct?) and when a ledger is tagged 194Q (buyer test)."""
    value = env.frozen_inputs["values"].get(TURNOVER_INPUT)
    if value is not None and value.get("value") not in (None, ""):
        return []
    client = await env.db.get(Client, env.engagement.client_id)
    needed = client is not None and client.constitution in INDIVIDUAL_LIKE
    if not needed:
        version_id = await current_mapping_version_id(env.db, env.engagement)
        if version_id is not None:
            needed = bool((await env.db.execute(select(MappingEntry.id).where(MappingEntry.mapping_version_id == version_id, MappingEntry.tags.any("tds:194Q")).limit(1))).first())
    return [("INPUT", f"input '{TURNOVER_INPUT}' has no value; it is needed for an individual or HUF client and for the Sec 194Q buyer test")] if needed else []


@register_digest_provider(TDS_FILES_PROVIDER, [CREDITS_STAGE])
async def tds_files_provider(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    """The CURRENT parsed 26AS / AIS files; a newer upload of the same kind supersedes the older one and so changes this digest."""
    rows = (await db.execute(select(TdsPortalFile).where(TdsPortalFile.engagement_id == engagement.id, TdsPortalFile.is_current.is_(True), TdsPortalFile.status == "parsed")
                             .order_by(TdsPortalFile.kind, TdsPortalFile.id))).scalars().all()
    return {"files": [{"id": str(r.id), "kind": r.kind, "source_file_id": str(r.source_file_id)} for r in rows]}
