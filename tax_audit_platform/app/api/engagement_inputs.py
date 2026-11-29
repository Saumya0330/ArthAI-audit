"""Engagement inputs (M3 §9.6, §10). HTTP only."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id, get_file_store
from app.schemas.audit import InputDefinitionOut, InputItemOut, InputPut, InputsOut, InputValueOut
from app.schemas.upload import UploadResponse
from app.services import input_service, upload_service
from app.storage.base import FileStore

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

router = APIRouter()  # mounted at /engagements


@router.get("/{engagement_id}/input-definitions", response_model=list[InputDefinitionOut])
async def input_definitions(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await input_service.list_definitions(db, firm_id, engagement_id)


@router.get("/{engagement_id}/inputs", response_model=InputsOut)
async def inputs(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    data = await input_service.list_inputs(db, firm_id, engagement_id)
    return InputsOut(items=[InputItemOut(**i) for i in data["items"]], missing_required=data["missing_required"])


@router.put("/{engagement_id}/inputs/{key}", response_model=InputValueOut)
async def put_input(engagement_id: uuid.UUID, key: str, body: InputPut, db: Db, firm_id: Firm, actor: Actor):
    return await input_service.put_input(
        db, firm_id, engagement_id, key, value=body.value, file_id=body.file_id, note=body.note, actor_id=actor)


@router.get("/{engagement_id}/inputs/{key}/history", response_model=list[InputValueOut])
async def input_history(engagement_id: uuid.UUID, key: str, db: Db, firm_id: Firm):
    return await input_service.history(db, firm_id, engagement_id, key)


@router.post("/{engagement_id}/input-files", response_model=UploadResponse, status_code=201)
async def upload_input_file(
    engagement_id: uuid.UUID, file: UploadFile, db: Db, firm_id: Firm, actor: Actor,
    file_store: FileStore = Depends(get_file_store),
):
    """Upload a document for a ``file``-type input. No ingestion is triggered (M3 §9.6)."""
    sf = await upload_service.receive_upload(db, file_store, firm_id, engagement_id, file, actor, kind="input_document")
    return UploadResponse(file_id=sf.id, sha256=sf.sha256, size_bytes=sf.size_bytes)
