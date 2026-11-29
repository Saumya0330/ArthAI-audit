"""Engagement profile, members and readiness (M2 §7). HTTP only."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.schemas.onboarding import (
    MemberCreate,
    MemberResponse,
    MemberUpdate,
    ProfileBody,
    ProfileResponse,
    ReadinessResponse,
)
from app.services import onboarding_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]

router = APIRouter()  # mounted at /engagements
members_router = APIRouter()  # mounted at /engagement-members


@router.get("/{engagement_id}/profile", response_model=ProfileResponse)
async def get_profile(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await onboarding_service.get_profile(db, firm_id, engagement_id)


@router.put("/{engagement_id}/profile", response_model=ProfileResponse)
async def put_profile(engagement_id: uuid.UUID, body: ProfileBody, db: Db, firm_id: Firm, actor: Actor):
    return await onboarding_service.put_profile(db, firm_id, engagement_id, body, actor)


@router.get("/{engagement_id}/members", response_model=list[MemberResponse])
async def list_members(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await onboarding_service.list_members(db, firm_id, engagement_id)


@router.post("/{engagement_id}/members", response_model=MemberResponse, status_code=201)
async def add_member(engagement_id: uuid.UUID, body: MemberCreate, db: Db, firm_id: Firm, actor: Actor):
    return await onboarding_service.add_member(db, firm_id, engagement_id, body, actor)


@router.get("/{engagement_id}/readiness", response_model=ReadinessResponse)
async def get_readiness(engagement_id: uuid.UUID, db: Db, firm_id: Firm):
    return await onboarding_service.readiness(db, engagement_id, firm_id)


@members_router.patch("/{member_id}", response_model=MemberResponse)
async def update_member(member_id: uuid.UUID, body: MemberUpdate, db: Db, firm_id: Firm, actor: Actor):
    return await onboarding_service.update_member(db, firm_id, member_id, body, actor)


@members_router.delete("/{member_id}", status_code=204)
async def delete_member(member_id: uuid.UUID, db: Db, firm_id: Firm, actor: Actor):
    await onboarding_service.delete_member(db, firm_id, member_id, actor)
    return Response(status_code=204)
