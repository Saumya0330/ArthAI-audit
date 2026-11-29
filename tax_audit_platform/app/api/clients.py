"""Client, GST-registration and engagement-under-client endpoints (M2 §7). HTTP only."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.client import (
    ClientCreate,
    ClientDetailResponse,
    ClientEngagementCreate,
    ClientResponse,
    ClientUpdate,
    GstRegistrationCreate,
    GstRegistrationResponse,
    GstRegistrationUpdate,
)
from app.schemas.common import Page
from app.schemas.engagement import EngagementResponse
from app.services import client_service, engagement_service, scope

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]

router = APIRouter()  # mounted at /clients
gst_router = APIRouter()  # mounted at /gst-registrations


@router.post("", response_model=ClientResponse, status_code=201)
async def create_client(body: ClientCreate, db: Db, firm_id: Firm, actor: Actor):
    return client_service.to_response(await client_service.create_client(db, firm_id, body, actor))


@router.get("", response_model=Page[ClientResponse])
async def list_clients(
    db: Db,
    firm_id: Firm,
    search: str | None = None,
    status: Annotated[str | None, Query(pattern="^(draft|complete|legacy|archived)$")] = None,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return await client_service.list_clients(db, firm_id, search=search, status=status, limit=limit, offset=offset)


@router.get("/{client_id}", response_model=ClientDetailResponse)
async def get_client(client_id: uuid.UUID, db: Db, firm_id: Firm):
    return await client_service.get_client_detail(db, firm_id, client_id)


@router.patch("/{client_id}", response_model=ClientResponse)
async def update_client(client_id: uuid.UUID, body: ClientUpdate, db: Db, firm_id: Firm, actor: Actor):
    return client_service.to_response(await client_service.update_client(db, firm_id, client_id, body, actor))


@router.post("/{client_id}/archive", response_model=ClientResponse)
async def archive_client(client_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor):
    return client_service.to_response(await client_service.archive_client(db, firm_id, client_id, actor))


@router.get("/{client_id}/gst-registrations", response_model=list[GstRegistrationResponse])
async def list_gst_registrations(client_id: uuid.UUID, db: Db, firm_id: Firm):
    return await client_service.list_gst_registrations(db, firm_id, client_id)


@router.post("/{client_id}/gst-registrations", response_model=GstRegistrationResponse, status_code=201)
async def add_gst_registration(client_id: uuid.UUID, body: GstRegistrationCreate, db: Db, firm_id: Firm, actor: Actor):
    return await client_service.add_gst_registration(db, firm_id, client_id, body, actor)


@router.post("/{client_id}/engagements", response_model=EngagementResponse, status_code=201)
async def create_client_engagement(
    client_id: uuid.UUID, body: ClientEngagementCreate, db: Db, firm_id: Firm, actor: Actor
):
    client = await scope.get_client(db, client_id, firm_id)
    return await engagement_service.create_for_client(
        db, firm_id, client, fy_label=body.fy_label, fy_start=body.fy_start, fy_end=body.fy_end,
        assessment_year=body.assessment_year, actor_id=actor,
    )


@router.get("/{client_id}/engagements", response_model=Page[EngagementResponse])
async def list_client_engagements(client_id: uuid.UUID, db: Db, firm_id: Firm, limit: Limit = 50, offset: Offset = 0):
    return await engagement_service.list_for_client(db, firm_id, client_id, limit, offset)


@gst_router.patch("/{registration_id}", response_model=GstRegistrationResponse)
async def update_gst_registration(
    registration_id: uuid.UUID, body: GstRegistrationUpdate, db: Db, firm_id: Firm, actor: Actor
):
    return await client_service.update_gst_registration(db, firm_id, registration_id, body, actor)
