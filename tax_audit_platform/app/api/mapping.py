"""M5 mapping endpoints (M5 section 8). Firm-scoped like every other router; all writes need a DRAFT."""
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.mapping.edit import EntryChanges
from app.models.audit_framework import RulePack
from app.models.mapping import FsHead, FsTaxonomy, TaxTag
from app.services import mapping_csv, mapping_service, mapping_views
from app.services.errors import NotFoundError

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

taxonomy_router = APIRouter()
tags_router = APIRouter()
engagement_router = APIRouter()
versions_router = APIRouter()
entries_router = APIRouter()


class CreateDraftRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    source: Literal["latest_approved", "scratch"] = Field("latest_approved", alias="from")


class BulkRequest(BaseModel):
    entry_ids: list[uuid.UUID] = Field(min_length=1, max_length=2000)
    changes: EntryChanges


class PreviewRequest(BaseModel):
    changes: list[mapping_views.PreviewChange] = Field(max_length=2000)


class AutoMapRequest(BaseModel):
    scope: Literal["unmapped", "auto_unreviewed"] = "unmapped"


class ApproveRequest(BaseModel):
    note: str | None = None


# ------------------------------------------------------------------------------ reference data
@taxonomy_router.get("")
async def list_taxonomies(db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    rows = (await db.execute(select(FsTaxonomy).order_by(FsTaxonomy.code, FsTaxonomy.version))).scalars()
    return [{"code": t.code, "version": t.version, "title": t.title, "review_status": t.review_status} for t in rows]


@taxonomy_router.get("/{code}/{version}/heads")
async def taxonomy_heads(code: str, version: str, db: Db, firm_id: Firm) -> dict[str, Any]:
    tax = (await db.execute(select(FsTaxonomy).where(FsTaxonomy.code == code, FsTaxonomy.version == version))).scalar_one_or_none()
    if tax is None:
        raise NotFoundError("Taxonomy not found")
    heads = list((await db.execute(select(FsHead).where(FsHead.taxonomy_id == tax.id).order_by(FsHead.sort, FsHead.code))).scalars())

    def node(h: FsHead) -> dict[str, Any]:
        return {"code": h.code, "label": h.label, "statement": h.statement, "nature": h.nature, "mappable": h.mappable, "sort": h.sort,
                "split_by": h.split_by, "note": h.note, "sub_heads": [node(c) for c in heads if c.parent_code == h.code]}

    return {"code": tax.code, "version": tax.version, "heads": [node(h) for h in heads if h.parent_code is None]}


@tags_router.get("")
async def list_tags(db: Db, firm_id: Firm, category: str | None = None, pack_version: str | None = None) -> list[dict[str, Any]]:
    q = select(TaxTag, RulePack).join(RulePack, RulePack.id == TaxTag.rule_pack_id)
    if pack_version:
        q = q.where(RulePack.version == pack_version)
    else:  # latest pack version that has tags
        latest = (await db.execute(select(RulePack.id).join(TaxTag, TaxTag.rule_pack_id == RulePack.id).order_by(RulePack.loaded_at.desc()).limit(1))).scalar_one_or_none()
        q = q.where(RulePack.id == latest)
    if category:
        q = q.where(TaxTag.category == category)
    rows = (await db.execute(q.order_by(TaxTag.category, TaxTag.code))).all()
    return [{"code": t.code, "label": t.label, "category": t.category, "applies_to": t.applies_to, "exclusive_group": t.exclusive_group,
             "used_by": list(t.used_by or []), "citations": t.citations or [], "description": t.description, "pack": {"pack_id": p.pack_id, "version": p.version}}
            for t, p in rows]


# ------------------------------------------------------------------------------ engagement level
@engagement_router.get("/{engagement_id}/mapping")
async def mapping_summary(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_service.summary(db, firm_id, engagement_id)


@engagement_router.post("/{engagement_id}/mapping-versions", status_code=201)
async def create_draft(engagement_id: uuid.UUID, body: CreateDraftRequest, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, Any]:
    v = await mapping_service.create_draft(db, firm_id, engagement_id, body.source, actor_id)
    return await mapping_service.version_out(db, v)


@engagement_router.get("/{engagement_id}/mapping-versions")
async def list_versions(engagement_id: uuid.UUID, db: Db, firm_id: Firm) -> list[dict[str, Any]]:
    from app.models.mapping import MappingVersion
    from app.services import scope

    await scope.get_engagement(db, engagement_id, firm_id)
    rows = (await db.execute(select(MappingVersion).where(MappingVersion.engagement_id == engagement_id).order_by(MappingVersion.version_no.desc()))).scalars()
    return [await mapping_service.version_out(db, v) for v in rows]


# ------------------------------------------------------------------------------ one version
@versions_router.get("/{version_id}")
async def get_version(version_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_service.version_out(db, await mapping_service.get_version(db, firm_id, version_id))


@versions_router.get("/{version_id}/entries")
async def list_entries(
    version_id: uuid.UUID, db: Db, firm_id: Firm, filter: Annotated[str, Query()] = "all", head: str | None = None, tag: str | None = None,
    group_id: uuid.UUID | None = None, provenance: str | None = None, search: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    return await mapping_views.list_entries(db, firm_id, version_id, filter_=filter, head=head, tag=tag, group_id=group_id, provenance=provenance,
                                            search=search, limit=limit, offset=offset)


@versions_router.post("/{version_id}/entries/bulk")
async def bulk_edit(version_id: uuid.UUID, body: BulkRequest, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, Any]:
    return {"results": await mapping_service.bulk_edit(db, firm_id, version_id, body.entry_ids, body.changes, actor_id)}


@versions_router.post("/{version_id}/auto-map")
async def auto_map(version_id: uuid.UUID, body: AutoMapRequest, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, int]:
    return await mapping_service.auto_map(db, firm_id, version_id, body.scope, actor_id)


@versions_router.post("/{version_id}/preview")
async def preview(version_id: uuid.UUID, body: PreviewRequest, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_views.preview(db, firm_id, version_id, body.changes)


@versions_router.post("/{version_id}/validate")
async def validate(version_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_service.validate(db, firm_id, version_id)


@versions_router.post("/{version_id}/approve")
async def approve(version_id: uuid.UUID, body: ApproveRequest, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, Any]:
    return await mapping_service.version_out(db, await mapping_service.approve(db, firm_id, version_id, body.note, actor_id))


@versions_router.post("/{version_id}/discard")
async def discard(version_id: uuid.UUID, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, Any]:
    return await mapping_service.version_out(db, await mapping_service.discard(db, firm_id, version_id, actor_id))


@versions_router.get("/{a}/diff/{b}")
async def diff(a: uuid.UUID, b: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_views.diff(db, firm_id, a, b)


@versions_router.get("/{version_id}/head-totals")
async def head_totals(version_id: uuid.UUID, db: Db, firm_id: Firm) -> dict[str, Any]:
    return await mapping_views.head_totals(db, firm_id, version_id)


@versions_router.get("/{version_id}/changes")
async def changes(version_id: uuid.UUID, db: Db, firm_id: Firm, ledger_key: str | None = None, limit: Annotated[int, Query(ge=1, le=1000)] = 200,
                  offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    return await mapping_views.change_log(db, firm_id, version_id, ledger_key, limit, offset)


@versions_router.get("/{version_id}/export.csv")
async def export_csv(version_id: uuid.UUID, db: Db, firm_id: Firm) -> Response:
    data = await mapping_csv.export_csv(db, firm_id, version_id)
    return Response(data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="mapping.csv"'})


@versions_router.post("/{version_id}/import")
async def import_csv(version_id: uuid.UUID, db: Db, firm_id: Firm, actor_id: Actor, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    return await mapping_csv.import_csv(db, firm_id, version_id, await file.read(), actor_id)


# ------------------------------------------------------------------------------ one entry
@entries_router.patch("/{entry_id}")
async def patch_entry(entry_id: uuid.UUID, body: EntryChanges, db: Db, firm_id: Firm, actor_id: Actor) -> dict[str, Any]:
    entry = await mapping_service.edit_entry(db, firm_id, entry_id, body, source="manual", actor_id=actor_id)
    return await mapping_views.entry_detail(db, firm_id, entry.id)
