"""Frontend prerequisites (contract §6L): dev login, me, firm users, firm-wide engagements, dashboard.
HTTP only; logic in ``app.services.firm_service``."""
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.dependencies import get_async_session, get_current_firm_id, get_current_user_id
from app.services import firm_service

Db = Annotated[AsyncSession, Depends(get_async_session)]
Firm = Annotated[uuid.UUID, Depends(get_current_firm_id)]
Actor = Annotated[uuid.UUID | None, Depends(get_current_user_id)]


class DevLoginRequest(BaseModel):
    email: str


class UserCreate(BaseModel):
    email: str
    role: str | None = None


class UserView(BaseModel):
    id: uuid.UUID
    email: str
    role: str


class FirmView(BaseModel):
    id: uuid.UUID
    name: str


class SessionView(BaseModel):
    user: UserView
    firm: FirmView


class FirmUser(UserView):
    created_at: datetime


class SnapshotRef(BaseModel):
    id: uuid.UUID
    status: str


class EngagementListItem(BaseModel):
    id: uuid.UUID
    client_id: uuid.UUID
    client_name: str
    client_pan: str | None
    constitution: str | None
    fy_label: str | None
    assessment_year: str
    status: str
    rule_pack: str
    active_snapshot: SnapshotRef | None
    updated_at: datetime


class EngagementPage(BaseModel):
    items: list[EngagementListItem]
    total: int
    limit: int
    offset: int


class AttentionItem(BaseModel):
    engagement_id: uuid.UUID
    client_name: str
    fy_label: str | None
    reason_code: str
    message: str


class ActivityItem(BaseModel):
    action: str
    object_type: str
    object_id: uuid.UUID | None
    engagement_id: uuid.UUID | None = None
    actor_email: str | None
    at: datetime


class DashboardCounts(BaseModel):
    clients: int
    engagements_by_status: dict[str, int]


class Dashboard(BaseModel):
    counts: DashboardCounts
    open_findings_by_severity: dict[str, int]
    attention: list[AttentionItem]
    recent_activity: list[ActivityItem]


session_router = APIRouter()
me_router = APIRouter()
firm_users_router = APIRouter()
engagement_list_router = APIRouter()
dashboard_router = APIRouter()


@session_router.post("/dev-login", response_model=SessionView)
async def dev_login(body: DevLoginRequest, db: Db) -> Any:
    if not settings.allow_dev_login:
        raise HTTPException(status_code=404, detail="Not Found")
    return await firm_service.dev_login(db, body.email)


@me_router.get("/me", response_model=SessionView)
async def me(db: Db, actor: Actor) -> Any:
    return await firm_service.me(db, actor)


@firm_users_router.get("/users", response_model=list[FirmUser])
async def list_users(db: Db, firm_id: Firm) -> Any:
    return await firm_service.list_users(db, firm_id)


@firm_users_router.post("/users", response_model=FirmUser, status_code=201)
async def create_user(body: UserCreate, db: Db, firm_id: Firm, actor: Actor) -> Any:
    return await firm_service.create_user(db, firm_id, body.email, body.role, actor)


@engagement_list_router.get("", response_model=EngagementPage)
async def list_engagements(
    db: Db, firm_id: Firm, search: str | None = None, status: str | None = None, fy_label: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
) -> Any:
    return await firm_service.list_engagements(
        db, firm_id, search=search, status=status, fy_label=fy_label, limit=limit, offset=offset)


@dashboard_router.get("/dashboard", response_model=Dashboard)
async def dashboard(db: Db, firm_id: Firm) -> Any:
    return await firm_service.dashboard(db, firm_id)
