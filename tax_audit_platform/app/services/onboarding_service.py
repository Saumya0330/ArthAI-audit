"""Engagement profile, members and readiness (M2 §5.4-5.6, §6.6)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_framework import AuditRun
from app.models.onboarding import ClientGstRegistration, EngagementMember, EngagementProfile
from app.models.staging import IngestionIssue
from app.models.tenancy import Engagement
from app.onboarding import readiness as readiness_logic
from app.onboarding.validators import mask_id, validate_pan_format
from app.schemas.common import Page
from app.schemas.onboarding import (
    MemberCreate,
    MemberUpdate,
    ProfileBody,
    ProfileResponse,
    ReadinessResponse,
)
from app.services import lifecycle, scope, snapshot_service
from app.services.audit_service import record_audit
from app.services.client_service import errors_payload, validate_client_fields
from app.services.errors import ConflictError, ValidationFailedError


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------------------ profile
async def get_profile(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> ProfileResponse:
    await scope.get_engagement(db, engagement_id, firm_id)
    row = await db.get(EngagementProfile, engagement_id)
    if row is None:  # never saved: all 'unknown' defaults
        return ProfileResponse(engagement_id=engagement_id)
    return ProfileResponse.model_validate(row)


async def put_profile(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, body: ProfileBody,
    actor_id: uuid.UUID | None = None,
) -> ProfileResponse:
    lifecycle.assert_engagement_editable(await scope.get_engagement(db, engagement_id, firm_id))
    if body.audited_under_other_law == "yes" and not (body.other_law_name or "").strip():
        raise ValidationFailedError(
            "Profile validation failed",
            [{"code": "FIELD_REQUIRED", "field": "other_law_name",
              "message": "other_law_name is required when the accounts are audited under another law."}],
        )
    values = body.model_dump()
    row = await db.get(EngagementProfile, engagement_id)
    if row is None:
        row = EngagementProfile(engagement_id=engagement_id, firm_id=firm_id)
        db.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    row.updated_by = actor_id
    row.updated_at = _now()
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="engagement_profile.saved",
        object_type="engagement", object_id=engagement_id,
    )
    await db.commit()
    await db.refresh(row)
    return ProfileResponse.model_validate(row)


# ------------------------------------------------------------------------------ members
async def has_audit_runs(db: AsyncSession, engagement_id: uuid.UUID) -> bool:
    """True once any audit run exists for the engagement (members may then no longer be removed)."""
    return (
        await db.execute(select(AuditRun.id).where(AuditRun.engagement_id == engagement_id).limit(1))
    ).first() is not None


def _member_pan_errors(pan: str | None):
    if pan is None or not pan.strip():
        return None, []
    res = validate_pan_format(pan)
    return res.normalized, res.errors


async def list_members(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> list[EngagementMember]:
    await scope.get_engagement(db, engagement_id, firm_id)
    return list(
        (
            await db.execute(
                select(EngagementMember).where(EngagementMember.engagement_id == engagement_id)
                .order_by(EngagementMember.created_at, EngagementMember.id)
            )
        ).scalars()
    )


async def add_member(
    db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, body: MemberCreate,
    actor_id: uuid.UUID | None = None,
) -> EngagementMember:
    lifecycle.assert_engagement_editable(await scope.get_engagement(db, engagement_id, firm_id))
    pan, errs = _member_pan_errors(body.pan)
    if errs:
        raise ValidationFailedError("Member validation failed", errors_payload(errs))
    data = body.model_dump()
    data["pan"] = pan
    member = EngagementMember(firm_id=firm_id, engagement_id=engagement_id, **data)
    db.add(member)
    await db.flush()
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="member.added", object_type="engagement_member",
        object_id=member.id, detail={"role": member.role, "pan": mask_id(pan)},
    )
    await db.commit()
    await db.refresh(member)
    return member


async def update_member(
    db: AsyncSession, firm_id: uuid.UUID, member_id: uuid.UUID, body: MemberUpdate,
    actor_id: uuid.UUID | None = None,
) -> EngagementMember:
    member = await scope.get_member(db, member_id, firm_id)
    lifecycle.assert_engagement_editable(await db.get(Engagement, member.engagement_id))
    changes = body.model_dump(exclude_unset=True)
    if "pan" in changes:
        pan, errs = _member_pan_errors(changes["pan"])
        if errs:
            raise ValidationFailedError("Member validation failed", errors_payload(errs))
        changes["pan"] = pan
    for key, value in changes.items():
        if key in ("name", "role") and value is None:
            continue
        setattr(member, key, value)
    member.updated_at = _now()
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="member.updated", object_type="engagement_member",
        object_id=member.id, detail={"fields": sorted(changes)},
    )
    await db.commit()
    await db.refresh(member)
    return member


async def delete_member(
    db: AsyncSession, firm_id: uuid.UUID, member_id: uuid.UUID, actor_id: uuid.UUID | None = None
) -> None:
    member = await scope.get_member(db, member_id, firm_id)
    lifecycle.assert_engagement_editable(await db.get(Engagement, member.engagement_id))
    if await has_audit_runs(db, member.engagement_id):
        raise ConflictError("Members cannot be removed once an audit run exists for the engagement")
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="member.removed", object_type="engagement_member",
        object_id=member.id, detail={"role": member.role},
    )
    await db.delete(member)
    await db.commit()


# ------------------------------------------------------------------------------ readiness
async def readiness(db: AsyncSession, engagement_id: uuid.UUID, firm_id: uuid.UUID) -> ReadinessResponse:
    """M3 calls this function (not the HTTP endpoint) before starting an audit run."""
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    client = await scope.get_client(db, engagement.client_id, firm_id)

    problems, _ = validate_client_fields(
        pan=client.pan, constitution=client.constitution, llpin=client.llpin,
        state_code=client.state_code, is_registered_12ab=client.is_registered_12ab,
    )
    gstin_count = (
        await db.execute(
            select(func.count()).select_from(ClientGstRegistration)
            .where(ClientGstRegistration.client_id == client.id)
        )
    ).scalar_one()
    members = await list_members(db, firm_id, engagement_id)
    profile_row = await db.get(EngagementProfile, engagement_id)

    snapshot = await snapshot_service.get_active_snapshot(db, engagement_id)
    open_warnings = 0
    if snapshot is not None:
        open_warnings = (
            await db.execute(
                select(func.count()).select_from(IngestionIssue).where(
                    IngestionIssue.job_id == snapshot.job_id,
                    IngestionIssue.severity == "warning",
                    IngestionIssue.disposition.is_(None),
                )
            )
        ).scalar_one()

    facts = readiness_logic.ReadinessFacts(
        constitution=client.constitution,
        client_status=client.onboarding_status,
        client_problems=[p.message for p in problems],
        is_registered_12ab=client.is_registered_12ab,
        gst_registration_status=client.gst_registration_status,
        gstin_count=gstin_count,
        member_roles=[m.role for m in members],
        member_shares=[m.profit_share_pct for m in members],
        profile=(
            None if profile_row is None else
            {"activity_type": profile_row.activity_type, "audited_under_other_law": profile_row.audited_under_other_law}
        ),
        has_active_snapshot=snapshot is not None,
        undispositioned_warnings=open_warnings,
    )
    items = readiness_logic.evaluate(facts)
    return ReadinessResponse(
        engagement_id=engagement_id, ready_for_audit=readiness_logic.is_ready(items), items=items
    )


def _unused(_: Page) -> None:  # keep import used by type checkers; Page is returned by list endpoints
    return None
