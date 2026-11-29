"""Read-only rule library: stages, rules, packs, parameters, law references (M3 §10)."""
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id
from app.schemas.audit import LawReferenceOut, ParamOut, RuleOut, RulePackOut, StageOut
from app.schemas.common import Page
from app.services import library_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
_auth = [Depends(get_current_firm_id)]  # identity headers are required on every call

stages_router = APIRouter(dependencies=_auth)  # /stages
rules_router = APIRouter(dependencies=_auth)  # /rules
packs_router = APIRouter(dependencies=_auth)  # /rule-packs
law_router = APIRouter(dependencies=_auth)  # /law-references


@stages_router.get("", response_model=list[StageOut])
async def stages():
    return [
        StageOut(key=s.key, module=s.module, title=s.title, description=s.description, depends_on=list(s.depends_on),
                 optional_depends_on=list(s.optional_depends_on), requires=dict(s.requires))
        for s in library_service.list_stages()
    ]


@rules_router.get("", response_model=list[RuleOut])
async def rules(stage: str | None = None, module: str | None = None):
    return [
        RuleOut(rule_id=r.rule_id, version=r.version, stage=r.stage, title=r.title, description=r.description,
                citations=list(r.citations), params=list(r.params), inputs=list(r.inputs),
                review_status=r.review_status, default_severity=r.default_severity)
        for r in library_service.list_rules(stage, module)
    ]


@rules_router.get("/{rule_id}/metrics")
async def rule_metrics(rule_id: str, db: Db, firm_id: Annotated[uuid.UUID, Depends(get_current_firm_id)],
                       date_from: Annotated[date | None, Query(alias="from")] = None, date_to: Annotated[date | None, Query(alias="to")] = None):
    """Precision metrics of one rule across this firm's engagements (M6 section 8)."""
    from app.audit import registry
    from app.audit.metrics import rule_metrics as compute
    from app.audit.registry_loader import ensure_loaded
    from app.services.errors import NotFoundError

    ensure_loaded()
    if rule_id not in {r.rule_id for r in registry.all_rules()}:
        raise NotFoundError("Rule not found")
    return await compute(db, firm_id, rule_id, date_from, date_to)


@packs_router.get("", response_model=list[RulePackOut])
async def rule_packs(db: Db):
    return await library_service.list_rule_packs(db)


@packs_router.get("/{pack_id}/{version}/params", response_model=list[ParamOut])
async def params(pack_id: str, version: str, db: Db, prefix: str | None = None):
    return await library_service.pack_params(db, pack_id, version, prefix)


@law_router.get("", response_model=Page[LawReferenceOut])
async def law_references(
    db: Db, search: str | None = None, source_type: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await library_service.search_law(db, search, source_type, limit, offset)
    return Page[LawReferenceOut](items=[LawReferenceOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@law_router.get("/{ref_id}", response_model=LawReferenceOut)
async def law_reference(ref_id: str, db: Db):
    return await library_service.get_law_reference(db, ref_id)
