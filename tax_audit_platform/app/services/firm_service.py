"""Frontend prerequisites (FRONTEND_PLAN §3, contract §6L): dev login, current user, firm users,
firm-wide engagement list and the home dashboard. Firm-scoped; no migration."""
from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.registry_loader import ensure_loaded
from app.audit.staleness import stage_heads, stage_statuses
from app.models.audit import AuditEvent
from app.models.audit_framework import Finding
from app.models.m12 import ReviewNote
from app.models.mapping import MappingVersion
from app.models.source import DataSnapshot
from app.models.tenancy import AppUser, Client, Engagement, Firm
from app.services import onboarding_service
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, NotFoundError, UnauthorizedError, ValidationFailedError
from app.services.review_service import OPEN_FINDING_STATUSES

DEFAULT_ROLE = "auditor"
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ATTENTION_LIMIT = 20
ACTIVITY_LIMIT = 20
# engagements scanned for the dashboard (newest updated first); locked ones need no attention
_DASHBOARD_SCAN_LIMIT = 50
_LOCKED = ("signed_off", "archived")


def _user_view(user: AppUser) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "role": user.role}


async def _session_view(db: AsyncSession, user: AppUser) -> dict[str, Any]:
    firm = await db.get(Firm, user.firm_id)
    return {"user": _user_view(user), "firm": {"id": firm.id, "name": firm.name}}


# ----------------------------------------------------------------------------- B1 / B2
async def dev_login(db: AsyncSession, email: str) -> dict[str, Any]:
    needle = (email or "").strip().lower()
    user = (
        await db.execute(select(AppUser).where(func.lower(AppUser.email) == needle).order_by(AppUser.created_at))
    ).scalars().first()
    if user is None:
        raise NotFoundError("No user with this e-mail")
    record_audit(db, firm_id=user.firm_id, action="session.dev_login", object_type="app_user",
                 object_id=user.id, actor_id=user.id)
    await db.commit()
    return await _session_view(db, user)


async def me(db: AsyncSession, actor_id: uuid.UUID | None) -> dict[str, Any]:
    user = await db.get(AppUser, actor_id) if actor_id else None
    if user is None:
        raise UnauthorizedError("No user context: send X-User-Id.")
    return await _session_view(db, user)


# ----------------------------------------------------------------------------- B3
async def list_users(db: AsyncSession, firm_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await db.execute(select(AppUser).where(AppUser.firm_id == firm_id).order_by(AppUser.email))
    ).scalars().all()
    return [{**_user_view(u), "created_at": u.created_at} for u in rows]


async def allowed_roles(db: AsyncSession) -> set[str]:
    """Roles are the values already used in ``app_user.role`` (plus the default)."""
    rows = (await db.execute(select(AppUser.role).distinct())).scalars().all()
    return {DEFAULT_ROLE, *[r for r in rows if r]}


async def create_user(
    db: AsyncSession, firm_id: uuid.UUID, email: str, role: str | None, actor_id: uuid.UUID | None
) -> dict[str, Any]:
    clean = (email or "").strip()
    if not _EMAIL_RE.match(clean):
        raise ValidationFailedError("User validation failed",
                                    [{"code": "EMAIL_FORMAT", "field": "email", "message": "Enter a valid e-mail address."}])
    role = (role or DEFAULT_ROLE).strip()
    roles = await allowed_roles(db)
    if role not in roles:
        raise ValidationFailedError("User validation failed", [{
            "code": "ROLE_UNKNOWN", "field": "role",
            "message": f"Role must be one of: {', '.join(sorted(roles))}."}])
    duplicate = (
        await db.execute(select(AppUser.id).where(AppUser.firm_id == firm_id, func.lower(AppUser.email) == clean.lower()))
    ).first()
    if duplicate:
        raise ConflictError("A user with this e-mail already exists in the firm")
    user = AppUser(firm_id=firm_id, email=clean, role=role)
    db.add(user)
    await db.flush()
    record_audit(db, firm_id=firm_id, action="firm.user_created", object_type="app_user",
                 object_id=user.id, actor_id=actor_id)
    await db.commit()
    return {**_user_view(user), "created_at": user.created_at}


# ----------------------------------------------------------------------------- B4
async def list_engagements(
    db: AsyncSession, firm_id: uuid.UUID, *, search: str | None, status: str | None, fy_label: str | None,
    limit: int, offset: int,
) -> dict[str, Any]:
    cond = [Engagement.firm_id == firm_id]
    if status:
        cond.append(Engagement.status == status)
    if fy_label:
        cond.append(Engagement.fy_label == fy_label)
    if search and search.strip():
        term = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        cond.append(or_(Client.name.ilike(f"%{term}%"), Client.pan.ilike(f"{term.upper()}%")))
    base = select(Engagement, Client).join(Client, Client.id == Engagement.client_id).where(*cond)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    updated = func.coalesce(Engagement.updated_at, Engagement.created_at)
    rows = (await db.execute(base.order_by(updated.desc(), Engagement.id).limit(limit).offset(offset))).all()

    ids = [e.id for e, _ in rows]
    snaps: dict[uuid.UUID, DataSnapshot] = {}
    if ids:
        for s in (await db.execute(
            select(DataSnapshot).where(DataSnapshot.engagement_id.in_(ids), DataSnapshot.is_active.is_(True))
        )).scalars():
            snaps[s.engagement_id] = s
    items = []
    for e, c in rows:
        snap = snaps.get(e.id)
        items.append({
            "id": e.id, "client_id": c.id, "client_name": c.name, "client_pan": c.pan,
            "constitution": c.constitution, "fy_label": e.fy_label, "assessment_year": e.assessment_year,
            "status": e.status, "rule_pack": e.rule_pack,
            "active_snapshot": {"id": snap.id, "status": snap.status} if snap else None,
            "updated_at": e.updated_at or e.created_at,
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# ----------------------------------------------------------------------------- B5
async def dashboard(db: AsyncSession, firm_id: uuid.UUID) -> dict[str, Any]:
    clients = (
        await db.execute(select(func.count()).select_from(Client).where(
            Client.firm_id == firm_id, Client.onboarding_status != "archived"))
    ).scalar_one()
    by_status = dict((await db.execute(
        select(Engagement.status, func.count()).where(Engagement.firm_id == firm_id).group_by(Engagement.status)
    )).all())

    updated = func.coalesce(Engagement.updated_at, Engagement.created_at)
    rows = (await db.execute(
        select(Engagement, Client).join(Client, Client.id == Engagement.client_id)
        .where(Engagement.firm_id == firm_id, Engagement.status.notin_(_LOCKED))
        .order_by(updated.desc()).limit(_DASHBOARD_SCAN_LIMIT)
    )).all()

    severity = {"high": 0, "medium": 0, "low": 0, "info": 0}
    attention: list[dict[str, Any]] = []
    ensure_loaded()

    def add(e: Engagement, c: Client, code: str, message: str) -> None:
        if len(attention) < ATTENTION_LIMIT:
            attention.append({"engagement_id": e.id, "client_name": c.name, "fy_label": e.fy_label,
                              "reason_code": code, "message": message})

    for e, c in rows:
        heads = await stage_heads(db, e.id)
        pairs = [(h.audit_run_id, h.stage_key) for h in heads.values()]
        fcond = [Finding.engagement_id == e.id, Finding.status.in_(OPEN_FINDING_STATUSES)]
        if pairs:
            from sqlalchemy import tuple_
            fcond.append(or_(Finding.module == "MANUAL", tuple_(Finding.audit_run_id, Finding.stage_key).in_(pairs)))
        else:
            fcond.append(Finding.module == "MANUAL")
        for sev, n in (await db.execute(
            select(Finding.severity, func.count()).where(*fcond).group_by(Finding.severity)
        )).all():
            if sev in severity:
                severity[sev] += n

        if len(attention) >= ATTENTION_LIMIT:
            continue
        ready = await onboarding_service.readiness(db, e.id, firm_id)
        blocked = [i for i in ready.items if i.blocking and i.status != "ok" and i.key != "warnings_dispositioned"]
        if blocked:
            add(e, c, "READINESS_BLOCKED", blocked[0].message)
        warn = next((i for i in ready.items if i.key == "warnings_dispositioned" and i.status != "ok"), None)
        if warn is not None:
            add(e, c, "SNAPSHOT_WARNINGS_OPEN", warn.message)
        stale = [s for s in await stage_statuses(db, e) if s.head is not None and s.stale]
        if stale:
            add(e, c, "STAGES_STALE", f"{len(stale)} procedure(s) need a re-run.")
        draft = (await db.execute(select(MappingVersion.id).where(
            MappingVersion.engagement_id == e.id, MappingVersion.status == "draft"))).first()
        if draft:
            add(e, c, "MAPPING_DRAFT_PENDING", "A ledger mapping draft is waiting for approval.")
        notes = (await db.execute(select(func.count()).select_from(ReviewNote).where(
            ReviewNote.engagement_id == e.id, ReviewNote.status == "open"))).scalar_one()
        if notes:
            add(e, c, "REVIEW_NOTES_OPEN", f"{notes} review note(s) are open.")

    events = (await db.execute(
        select(AuditEvent, AppUser.email).outerjoin(AppUser, AppUser.id == AuditEvent.actor_id)
        .where(AuditEvent.firm_id == firm_id).order_by(AuditEvent.at.desc()).limit(ACTIVITY_LIMIT)
    )).all()
    activity = []
    for ev, email in events:
        eng_id = ev.object_id if ev.object_type == "engagement" else None
        if eng_id is None and isinstance(ev.detail, dict):
            raw = ev.detail.get("engagement_id")
            try:
                eng_id = uuid.UUID(str(raw)) if raw else None
            except ValueError:
                eng_id = None
        activity.append({"action": ev.action, "object_type": ev.object_type, "object_id": ev.object_id,
                         "engagement_id": eng_id, "actor_email": email, "at": ev.at})

    return {
        "counts": {"clients": clients, "engagements_by_status": by_status},
        "open_findings_by_severity": severity,
        "attention": attention,
        "recent_activity": activity,
    }
