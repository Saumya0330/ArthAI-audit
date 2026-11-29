"""Clients and their GST registrations (M2 §5.1, §5.2, §7). Firm-scoped; PAN/GSTIN are masked
in audit detail and never logged."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.onboarding import ClientGstRegistration
from app.models.tenancy import Client, Engagement
from app.onboarding import reference_data as ref
from app.onboarding.validators import (
    Problem,
    mask_id,
    normalize_id,
    validate_gstin,
    validate_llpin,
    validate_pan,
)
from app.schemas.client import (
    ClientCreate,
    ClientDetailResponse,
    ClientResponse,
    ClientUpdate,
    EngagementSummary,
    GstRegistrationCreate,
    GstRegistrationResponse,
    GstRegistrationUpdate,
)
from app.schemas.common import Page
from app.services import scope
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, ValidationFailedError


def _now() -> datetime:
    return datetime.now(timezone.utc)


def errors_payload(problems: list[Problem]) -> list[dict[str, Any]]:
    return [{"code": p.code, "field": p.field, "message": p.message} for p in problems]


def to_response(client: Client) -> ClientResponse:
    resp = ClientResponse.model_validate(client)
    resp.needs_revalidation = client.onboarding_status == "legacy"
    return resp


# ------------------------------------------------------------------------------ validation
def validate_client_fields(
    *, pan: str | None, constitution: str | None, llpin: str | None,
    state_code: str | None, is_registered_12ab: bool | None,
) -> tuple[list[Problem], dict[str, Any]]:
    """Run every client-level validator and return ALL problems at once (M2 §9 DO 5)."""
    problems: list[Problem] = []
    pan_res = validate_pan(pan, constitution, is_registered_12ab=is_registered_12ab)
    problems += pan_res.errors
    if constitution is not None and constitution not in ref.CONSTITUTIONS:
        problems.append(Problem("CONSTITUTION_PAN_MISMATCH", f"Unknown constitution '{constitution}'.", "constitution"))
    if constitution == "llp":
        if llpin:
            problems += validate_llpin(llpin).errors
        else:
            problems.append(Problem("LLPIN_FORMAT", "LLPIN is required for an LLP.", "llpin"))
    elif llpin:
        problems += validate_llpin(llpin).errors
    if state_code and state_code not in ref.GST_STATES:
        problems.append(Problem("GSTIN_STATE_CODE", f"'{state_code}' is not a valid GST state code.", "state_code"))
    return problems, {"pan": pan_res.normalized, "holder_type": pan_res.derived.get("holder_type")}


def compute_onboarding_status(client: Client) -> str:
    """``complete`` = validated identity (PAN + constitution [+ LLPIN]) + name + principal state.
    Anything less is ``draft`` (can still receive uploads; readiness shows what is missing)."""
    if client.archived_at is not None:
        return "archived"
    problems, _ = validate_client_fields(
        pan=client.pan, constitution=client.constitution, llpin=client.llpin,
        state_code=client.state_code, is_registered_12ab=client.is_registered_12ab,
    )
    if problems or not client.name or not client.state_code:
        return "draft"
    return "complete"


# ------------------------------------------------------------------------------ clients
async def _assert_pan_free(db: AsyncSession, firm_id: uuid.UUID, pan: str, exclude: uuid.UUID | None = None) -> None:
    q = select(Client.id).where(
        Client.firm_id == firm_id, Client.pan == pan, Client.onboarding_status != "archived"
    )
    if exclude:
        q = q.where(Client.id != exclude)
    if (await db.execute(q)).first() is not None:
        raise ConflictError("A client with this PAN already exists in your firm")


async def create_client(
    db: AsyncSession, firm_id: uuid.UUID, body: ClientCreate, actor_id: uuid.UUID | None = None
) -> Client:
    problems, derived = validate_client_fields(
        pan=body.pan, constitution=body.constitution, llpin=body.llpin,
        state_code=body.state_code, is_registered_12ab=body.is_registered_12ab,
    )
    if problems:
        raise ValidationFailedError("Client validation failed", errors_payload(problems))
    await _assert_pan_free(db, firm_id, derived["pan"])

    client = Client(
        firm_id=firm_id, name=body.name.strip(), pan=derived["pan"], pan_holder_type=derived["holder_type"],
        constitution=body.constitution, trade_name=body.trade_name,
        llpin=normalize_id(body.llpin) or None, commencement_date=body.commencement_date,
        address=body.address.model_dump() if body.address else None, state_code=body.state_code,
        nature_of_business=body.nature_of_business, business_codes=body.business_codes,
        gst_registration_status=body.gst_registration_status,
        is_registered_12ab=body.is_registered_12ab, lookup_source=body.lookup_source,
    )
    client.onboarding_status = compute_onboarding_status(client)
    db.add(client)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("A client with this PAN already exists in your firm") from None
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="client.created", object_type="client",
        object_id=client.id, detail={"pan": mask_id(client.pan), "constitution": client.constitution},
    )
    await db.commit()
    await db.refresh(client)
    return client


async def list_clients(
    db: AsyncSession, firm_id: uuid.UUID, *, search: str | None, status: str | None, limit: int, offset: int
) -> Page[ClientResponse]:
    cond = [Client.firm_id == firm_id]
    if status:
        cond.append(Client.onboarding_status == status)
    if search and search.strip():
        term = search.strip()
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        cond.append(or_(Client.name.ilike(f"%{escaped}%"), Client.pan.like(f"{escaped.upper()}%")))
    total = (await db.execute(select(func.count()).select_from(Client).where(*cond))).scalar_one()
    rows = (
        await db.execute(select(Client).where(*cond).order_by(Client.name, Client.id).limit(limit).offset(offset))
    ).scalars().all()
    return Page[ClientResponse](items=[to_response(c) for c in rows], total=total, limit=limit, offset=offset)


async def get_client_detail(db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID) -> ClientDetailResponse:
    client = await scope.get_client(db, client_id, firm_id)
    regs = (
        await db.execute(
            select(ClientGstRegistration).where(ClientGstRegistration.client_id == client_id)
            .order_by(ClientGstRegistration.gstin)
        )
    ).scalars().all()
    engs = (
        await db.execute(
            select(Engagement).where(Engagement.client_id == client_id).order_by(Engagement.fy_start.desc())
        )
    ).scalars().all()
    return ClientDetailResponse(
        **to_response(client).model_dump(),
        gst_registrations=[GstRegistrationResponse.model_validate(r) for r in regs],
        engagements=[EngagementSummary.model_validate(e) for e in engs],
    )


async def update_client(
    db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID, body: ClientUpdate,
    actor_id: uuid.UUID | None = None,
) -> Client:
    client = await scope.get_client(db, client_id, firm_id)
    if client.archived_at is not None:
        raise ConflictError("Archived clients cannot be edited")
    changes = body.model_dump(exclude_unset=True)
    if "address" in changes and changes["address"] is not None:
        changes["address"] = body.address.model_dump()  # type: ignore[union-attr]

    new_pan = normalize_id(changes["pan"]) if "pan" in changes and changes["pan"] is not None else client.pan
    if "pan" in changes and new_pan != client.pan:
        has_engagement = (
            await db.execute(select(Engagement.id).where(Engagement.client_id == client_id).limit(1))
        ).first() is not None
        if has_engagement:
            raise ConflictError("PAN cannot be changed once an engagement exists")

    merged = {
        "pan": new_pan,
        "constitution": changes.get("constitution", client.constitution),
        "llpin": changes.get("llpin", client.llpin),
        "state_code": changes.get("state_code", client.state_code),
        "is_registered_12ab": changes.get("is_registered_12ab", client.is_registered_12ab),
    }
    problems, derived = validate_client_fields(**merged)
    # A partial update must not be blocked by an unrelated, still-missing identity field of a
    # legacy/draft client; but anything the caller *touched* must be valid.
    touched = {"pan", "constitution", "llpin", "state_code", "is_registered_12ab"} & changes.keys()
    blocking = [p for p in problems if (p.field or "pan") in touched or p.code.startswith("PAN_")]
    if client.onboarding_status in ("legacy", "draft") and not touched:
        blocking = []
    if blocking:
        raise ValidationFailedError("Client validation failed", errors_payload(blocking))
    if new_pan and new_pan != client.pan:
        await _assert_pan_free(db, firm_id, new_pan, exclude=client.id)

    for key, value in changes.items():
        if key == "pan":
            continue
        if key == "name" and value is not None:
            value = value.strip()
        if key == "llpin":
            value = normalize_id(value) or None
        setattr(client, key, value)
    if "pan" in changes and new_pan:
        client.pan = new_pan
    if client.pan and not [p for p in problems if p.code.startswith("PAN_")]:
        client.pan_holder_type = derived["holder_type"]
    client.onboarding_status = compute_onboarding_status(client)
    client.updated_at = _now()
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("A client with this PAN already exists in your firm") from None
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="client.updated", object_type="client",
        object_id=client.id, detail={"fields": sorted(changes), "onboarding_status": client.onboarding_status},
    )
    await db.commit()
    await db.refresh(client)
    return client


async def archive_client(
    db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID, actor_id: uuid.UUID | None = None
) -> Client:
    client = await scope.get_client(db, client_id, firm_id)
    if client.archived_at is None:
        client.archived_at = _now()
        client.onboarding_status = "archived"
        client.updated_at = client.archived_at
        record_audit(
            db, firm_id=firm_id, actor_id=actor_id, action="client.archived", object_type="client",
            object_id=client.id,
        )
        await db.commit()
        await db.refresh(client)
    return client


# ------------------------------------------------------------------------------ GST registrations
async def list_gst_registrations(
    db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID
) -> list[ClientGstRegistration]:
    await scope.get_client(db, client_id, firm_id)
    return list(
        (
            await db.execute(
                select(ClientGstRegistration).where(ClientGstRegistration.client_id == client_id)
                .order_by(ClientGstRegistration.gstin)
            )
        ).scalars()
    )


async def add_gst_registration(
    db: AsyncSession, firm_id: uuid.UUID, client_id: uuid.UUID, body: GstRegistrationCreate,
    actor_id: uuid.UUID | None = None,
) -> ClientGstRegistration:
    client = await scope.get_client(db, client_id, firm_id)
    if client.archived_at is not None:
        raise ConflictError("Archived clients cannot be edited")
    res = validate_gstin(body.gstin, pan=client.pan)
    if not res.valid:
        raise ValidationFailedError("GSTIN validation failed", errors_payload(res.errors))
    gstin = res.normalized
    exists = (
        await db.execute(
            select(ClientGstRegistration.id).where(
                ClientGstRegistration.client_id == client_id, ClientGstRegistration.gstin == gstin
            )
        )
    ).first()
    if exists:
        raise ConflictError("This GSTIN is already registered for the client")

    if body.is_primary:
        await db.execute(
            update(ClientGstRegistration).where(ClientGstRegistration.client_id == client_id)
            .values(is_primary=False)
        )
    reg = ClientGstRegistration(
        firm_id=firm_id, client_id=client_id, gstin=gstin, state_code=gstin[:2],
        registration_type=body.registration_type, status=body.status,
        effective_from=body.effective_from, cancelled_from=body.cancelled_from,
        trade_name=body.trade_name,
        principal_place=body.principal_place.model_dump() if body.principal_place else None,
        is_primary=body.is_primary,
    )
    db.add(reg)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ConflictError("This GSTIN is already registered for the client") from None
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="gst_registration.added",
        object_type="client_gst_registration", object_id=reg.id,
        detail={"gstin": mask_id(gstin), "client_id": str(client_id)},
    )
    await db.commit()
    await db.refresh(reg)
    return reg


async def update_gst_registration(
    db: AsyncSession, firm_id: uuid.UUID, reg_id: uuid.UUID, body: GstRegistrationUpdate,
    actor_id: uuid.UUID | None = None,
) -> ClientGstRegistration:
    reg = await scope.get_gst_registration(db, reg_id, firm_id)
    changes = body.model_dump(exclude_unset=True)
    if "principal_place" in changes and body.principal_place is not None:
        changes["principal_place"] = body.principal_place.model_dump()
    status = changes.get("status", reg.status)
    cancelled_from = changes.get("cancelled_from", reg.cancelled_from)
    if status == "cancelled" and cancelled_from is None:
        raise ValidationFailedError(
            "GST registration validation failed",
            [{"code": "FIELD_REQUIRED", "field": "cancelled_from", "message": "cancelled_from is required when status is 'cancelled'."}],
        )
    if changes.get("is_primary"):
        await db.execute(
            update(ClientGstRegistration)
            .where(ClientGstRegistration.client_id == reg.client_id, ClientGstRegistration.id != reg.id)
            .values(is_primary=False)
        )
    for key, value in changes.items():
        if key in ("registration_type", "status", "is_primary") and value is None:
            continue
        setattr(reg, key, value)
    reg.updated_at = _now()
    record_audit(
        db, firm_id=firm_id, actor_id=actor_id, action="gst_registration.updated",
        object_type="client_gst_registration", object_id=reg.id,
        detail={"fields": sorted(changes), "gstin": mask_id(reg.gstin)},
    )
    await db.commit()
    await db.refresh(reg)
    return reg
