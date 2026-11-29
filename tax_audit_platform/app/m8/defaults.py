"""M8 extension points of M3: derived input defaults, the digest provider for audit adjustments and the closing-stock requirement."""
from __future__ import annotations

from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.inputs import register_digest_provider, register_input_default
from app.audit.requirements import RequirementEnv, register_requirement
from app.audit.staleness import current_mapping_version_id
from app.m8.keys import CLOSING_STOCK_INPUT, PROVIDER, STAGE
from app.models.m8 import FsAdjustment
from app.models.mapping import MappingEntry
from app.models.onboarding import EngagementMember
from app.models.tenancy import Client, Engagement
from app.services import snapshot_service

INVENTORY_HEAD = "BS.CA.INVENTORIES"
FIRM_CONSTITUTIONS = ("partnership_firm", "llp")


# ----------------------------------------------------------------------------------- audit adjustments (digest provider)
def adjustment_payload(row: FsAdjustment) -> dict[str, Any]:
    return {"adj_no": row.adj_no, "version": row.version, "type": row.type, "status": row.status, "lines": row.lines, "description": row.description}


@register_digest_provider(PROVIDER, [STAGE])
async def adjustments_provider(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    """Accepted adjustments change the statements; the proposed ones only drive the open-adjustment finding, so both are frozen."""
    rows = (await db.execute(select(FsAdjustment).where(FsAdjustment.engagement_id == engagement.id, FsAdjustment.is_current.is_(True))
                             .order_by(FsAdjustment.adj_no))).scalars().all()
    return {"accepted": [adjustment_payload(r) for r in rows if r.status == "accepted"],
            "proposed": [{"adj_no": r.adj_no, "description": r.description} for r in rows if r.status == "proposed"]}


# ----------------------------------------------------------------------------------- derived defaults
async def _mapped_heads(db: AsyncSession, engagement: Engagement) -> set[str]:
    version_id = await current_mapping_version_id(db, engagement)
    if version_id is None:
        return set()
    return {h for h in (await db.execute(select(MappingEntry.head_code).where(MappingEntry.mapping_version_id == version_id).distinct())).scalars() if h}


@register_input_default("fs.business_type")
async def business_type_default(db: AsyncSession, engagement: Engagement) -> Any:
    heads = await _mapped_heads(db, engagement)
    materials, purchases = "PL.EXP.MATERIALS" in heads, "PL.EXP.PURCHASES" in heads
    return "mixed" if materials and purchases else "manufacturing" if materials else "trading" if purchases else "service"


@register_input_default("fs.profit_appropriation_mode")
async def appropriation_default(db: AsyncSession, engagement: Engagement) -> Any:
    """A firm shares its profit by the deed ratio; any other constitution carries the profit to the owner's capital as booked."""
    client = await db.get(Client, engagement.client_id)
    return "by_ratio" if client is not None and (client.constitution or "").lower() in FIRM_CONSTITUTIONS else "as_booked"


@register_input_default("fs.signatories")
async def signatories_default(db: AsyncSession, engagement: Engagement) -> Any:
    members = (await db.execute(select(EngagementMember).where(EngagementMember.engagement_id == engagement.id)
                                .order_by(EngagementMember.created_at, EngagementMember.id))).scalars().all()
    return [{"name": m.name, "designation": m.role} for m in members]


# ----------------------------------------------------------------------------------- closing stock requirement
@register_requirement("fs_closing_stock")
async def closing_stock_checker(env: RequirementEnv, wanted: Any) -> list[Any]:
    """M8 section 6.1 step 3: stock ledgers that did NOT move in the year need the certified closing stock (input) -> STAGE_REQUIREMENT_INPUT."""
    value = env.frozen_inputs["values"].get(CLOSING_STOCK_INPUT)
    if value is not None and value.get("value") not in (None, ""):
        return []
    version_id = await current_mapping_version_id(env.db, env.engagement)
    snapshot = await snapshot_service.get_active_snapshot(env.db, env.engagement.id)
    if version_id is None or snapshot is None:
        return []
    keys = list((await env.db.execute(select(MappingEntry.ledger_key).where(MappingEntry.mapping_version_id == version_id, MappingEntry.head_code == INVENTORY_HEAD))).scalars())
    if not keys:
        return []
    moved = (await env.db.execute(text(
        "SELECT count(*) FROM voucher_line vl JOIN voucher v ON v.id = vl.voucher_id JOIN ledger l ON l.id = vl.ledger_id "
        "WHERE v.snapshot_id = :s AND v.in_period = true AND v.is_cancelled = false AND v.is_optional = false AND l.name_key = ANY(:keys)"),
        {"s": snapshot.id, "keys": keys})).scalar_one()
    if moved:
        return []
    return [("INPUT", f"input '{CLOSING_STOCK_INPUT}' has no value and the inventory ledgers carry no entries in the year; enter the certified closing stock")]
