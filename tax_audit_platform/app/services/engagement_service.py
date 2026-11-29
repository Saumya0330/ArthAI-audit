"""Engagement creation / lookup (M1, extended by M2 §6.4). Firm-scoped."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenancy import Client, Engagement
from app.onboarding.validators import derive_fy
from app.schemas.common import Page
from app.schemas.engagement import EngagementCreate
from app.services import lifecycle, scope
from app.services.audit_service import record_audit
from app.services.client_service import errors_payload
from app.services.errors import ConflictError, ValidationFailedError


async def create_for_client(
    db: AsyncSession,
    firm_id: uuid.UUID,
    client: Client,
    *,
    fy_label: str | None = None,
    fy_start: date | None = None,
    fy_end: date | None = None,
    assessment_year: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> Engagement:
    """M2 §6.4: derive FY/AY/rule pack, reject archived clients and duplicate FYs."""
    if client.archived_at is not None or client.onboarding_status == "archived":
        raise ConflictError("Archived clients cannot receive new engagements")
    fy = derive_fy(
        fy_label=fy_label, fy_start=fy_start, fy_end=fy_end,
        assessment_year=assessment_year, commencement_date=client.commencement_date,
    )
    if not fy.valid:
        raise ValidationFailedError("Engagement validation failed", errors_payload(fy.errors))

    duplicate = (
        await db.execute(
            select(Engagement.id).where(
                Engagement.client_id == client.id, Engagement.fy_start == fy.fy_start,
                Engagement.status != "archived",
            )
        )
    ).first()
    if duplicate:
        raise ConflictError("An active engagement already exists for this client and financial year")

    engagement = Engagement(
        firm_id=firm_id, client_id=client.id, fy_start=fy.fy_start, fy_end=fy.fy_end,
        assessment_year=fy.assessment_year, fy_label=fy.fy_label, rule_pack=fy.rule_pack,
    )
    db.add(engagement)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("An active engagement already exists for this client and financial year") from None
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="engagement.created",
        object_type="engagement", object_id=engagement.id,
        detail={"fy_label": fy.fy_label, "rule_pack": fy.rule_pack},
    )
    await db.commit()
    await db.refresh(engagement)
    return engagement


async def create_engagement(
    db: AsyncSession, firm_id: uuid.UUID, body: EngagementCreate, actor_id: uuid.UUID | None = None
) -> Engagement:
    """M1 endpoint ``POST /engagements`` (kept); now shares the M2 validation steps."""
    client = await scope.get_client(db, body.client_id, firm_id)
    return await create_for_client(
        db, firm_id, client, fy_start=body.fy_start, fy_end=body.fy_end,
        assessment_year=body.assessment_year, actor_id=actor_id,
    )


async def get_engagement(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> Engagement:
    return await scope.get_engagement(db, engagement_id, firm_id)


async def list_for_client(
    db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID, limit: int, offset: int
) -> Page:
    from app.schemas.engagement import EngagementResponse

    await scope.get_client(db, client_id, firm_id)
    cond = [Engagement.client_id == client_id]
    total = (await db.execute(select(func.count()).select_from(Engagement).where(*cond))).scalar_one()
    rows = (
        await db.execute(
            select(Engagement).where(*cond).order_by(Engagement.fy_start.desc(), Engagement.id)
            .limit(limit).offset(offset)
        )
    ).scalars().all()
    return Page[EngagementResponse](
        items=[EngagementResponse.model_validate(e) for e in rows], total=total, limit=limit, offset=offset
    )


def now() -> datetime:
    return datetime.now(timezone.utc)


async def archive_engagement(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, note: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> Engagement:
    """Lifecycle -> archived (M3 §9.5/§10). From ``in_audit``/``under_review`` a note is required."""
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    if engagement.status == "archived":
        return engagement
    if engagement.status in ("in_audit", "under_review") and not (note or "").strip():
        raise ValidationFailedError("A note is required", [{
            "code": "NOTE_REQUIRED", "field": "note",
            "message": f"Say why an engagement that is {engagement.status} is being archived."}])
    previous = engagement.status
    lifecycle.set_status(engagement, "archived")
    engagement.updated_at = engagement.status_changed_at
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="engagement.archived", object_type="engagement",
        object_id=engagement.id, detail={"from": previous, "note": (note or "").strip() or None},
    )
    await db.commit()
    await db.refresh(engagement)
    return engagement
