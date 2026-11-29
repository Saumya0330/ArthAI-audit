"""Read-only library: stages, rules, rule packs/parameters, law references (M3 §10)."""
from __future__ import annotations

import uuid  # noqa: F401
from typing import Any

from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import registry
from app.models.audit_framework import LawReference, RulePack, RuleParam
from app.services.errors import NotFoundError


def list_stages() -> list[registry.StageDef]:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    return registry.all_stages()


def list_rules(stage: str | None, module: str | None) -> list[registry.RuleDef]:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    return registry.all_rules(stage=stage, module=module)


async def list_rule_packs(db: AsyncSession) -> list[RulePack]:
    return list((await db.execute(select(RulePack).order_by(RulePack.pack_id, RulePack.loaded_at))).scalars())


async def pack_params(db: AsyncSession, pack_id: str, version: str, prefix: str | None) -> list[dict[str, Any]]:
    pack = (await db.execute(select(RulePack).where(RulePack.pack_id == pack_id, RulePack.version == version))).scalar_one_or_none()
    if pack is None:
        raise NotFoundError("Rule pack not found")
    stmt = select(RuleParam).where(RuleParam.rule_pack_id == pack.id)
    if prefix:
        stmt = stmt.where(RuleParam.key.like(prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"))
    rows = (await db.execute(stmt.order_by(RuleParam.key, RuleParam.effective_from))).scalars().all()
    grouped: dict[str, dict[str, Any]] = {}
    for r in rows:
        g = grouped.setdefault(r.key, {
            "key": r.key, "type": r.type, "scope": r.scope, "description": r.description,
            "verify_status": r.verify_status, "citations": [], "windows": []})
        g["windows"].append({"value": r.value, "effective_from": r.effective_from.isoformat(),
                             "effective_to": r.effective_to.isoformat() if r.effective_to else None})
        for c in r.citations:
            if c not in g["citations"]:
                g["citations"].append(c)
    return list(grouped.values())


async def search_law(
    db: AsyncSession, search: str | None, source_type: str | None, limit: int, offset: int
) -> tuple[list[LawReference], int]:
    cond = []
    if source_type:
        cond.append(LawReference.source_type == source_type)
    order = [LawReference.authority_level, LawReference.ref_id, LawReference.version]
    if search and search.strip():
        query = func.plainto_tsquery(cast("english", REGCONFIG), search.strip())
        cond.append(LawReference.search_tsv.op("@@")(query))
        order = [func.ts_rank(LawReference.search_tsv, query).desc(), *order]
    total = (await db.execute(select(func.count()).select_from(LawReference).where(*cond))).scalar_one()
    rows = (await db.execute(select(LawReference).where(*cond).order_by(*order).limit(limit).offset(offset))).scalars().all()
    return list(rows), total


async def get_law_reference(db: AsyncSession, ref_id: str) -> LawReference:
    row = (await db.execute(
        select(LawReference).where(LawReference.ref_id == ref_id).order_by(LawReference.version.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Law reference not found")
    return row
