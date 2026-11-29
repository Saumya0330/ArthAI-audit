"""Snapshot listing, activation and diff."""
from __future__ import annotations

import uuid

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import DataSnapshot
from app.models.tenancy import Engagement
from app.schemas.snapshot import SnapshotDiffResponse, VoucherChange
from app.services.audit_service import record_audit
from app.services import scope
from app.services.errors import ConflictError, InvalidRequestError

ACTIVATABLE_STATUSES = ("ready", "ready_with_warnings")
DIFF_LIST_LIMIT = 200


async def list_snapshots(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> list[DataSnapshot]:
    await scope.get_engagement(db, engagement_id, firm_id)
    result = await db.execute(
        select(DataSnapshot)
        .where(DataSnapshot.engagement_id == engagement_id)
        .order_by(DataSnapshot.snapshot_no.desc())
    )
    return list(result.scalars().all())


async def get_snapshot(db: AsyncSession, firm_id: uuid.UUID, snapshot_id: uuid.UUID) -> DataSnapshot:
    return await scope.get_snapshot(db, snapshot_id, firm_id)


async def get_active_snapshot(db: AsyncSession, engagement_id: uuid.UUID) -> DataSnapshot | None:
    """The engagement's single active snapshot (master C2: never pick 'latest')."""
    return (
        await db.execute(
            select(DataSnapshot).where(
                DataSnapshot.engagement_id == engagement_id, DataSnapshot.is_active.is_(True)
            )
        )
    ).scalar_one_or_none()


async def activate_snapshot(
    db: AsyncSession, firm_id: uuid.UUID, snapshot_id: uuid.UUID, actor_id: uuid.UUID | None = None
) -> DataSnapshot:
    """Make ``snapshot_id`` the engagement's active snapshot (deactivating the previous one).
    Only snapshots that passed the data-quality gate can be activated."""
    snap = await get_snapshot(db, firm_id, snapshot_id)
    if snap.status not in ACTIVATABLE_STATUSES:
        raise ConflictError(
            f"Snapshot status is '{snap.status}'; only {', '.join(ACTIVATABLE_STATUSES)} can be activated"
        )
    if snap.is_active:
        return snap

    engagement = await db.get(Engagement, snap.engagement_id)
    # Two statements on purpose: a partial unique index allows one active row per engagement.
    await db.execute(
        update(DataSnapshot)
        .where(DataSnapshot.engagement_id == snap.engagement_id, DataSnapshot.is_active.is_(True))
        .values(is_active=False)
    )
    snap.is_active = True
    record_audit(
        db, firm_id=engagement.firm_id, actor_id=actor_id, action="snapshot.activated",
        object_type="data_snapshot", object_id=snap.id,
        detail={"snapshot_no": snap.snapshot_no, "status": snap.status},
    )
    await db.commit()
    await db.refresh(snap)
    return snap


_DIFF_SQL = text(
    """
    SELECT COALESCE(a.tally_guid, b.tally_guid) AS guid,
           a.tally_guid IS NOT NULL AS in_a, b.tally_guid IS NOT NULL AS in_b,
           a.tally_alter_id AS alter_a, b.tally_alter_id AS alter_b
    FROM (SELECT tally_guid, tally_alter_id FROM voucher
          WHERE snapshot_id = :a AND tally_guid IS NOT NULL) a
    FULL OUTER JOIN
         (SELECT tally_guid, tally_alter_id FROM voucher
          WHERE snapshot_id = :b AND tally_guid IS NOT NULL) b
      ON a.tally_guid = b.tally_guid
    WHERE a.tally_guid IS NULL OR b.tally_guid IS NULL
       OR a.tally_alter_id IS DISTINCT FROM b.tally_alter_id
    ORDER BY guid
    """
)


async def diff_snapshots(db: AsyncSession, firm_id: uuid.UUID, a: uuid.UUID, b: uuid.UUID) -> SnapshotDiffResponse:
    """Compare two snapshots of the same engagement by voucher ``tally_guid`` + ``tally_alter_id``
    (Tally bumps ALTERID on every edit)."""
    snap_a, snap_b = await get_snapshot(db, firm_id, a), await get_snapshot(db, firm_id, b)
    if snap_a.engagement_id != snap_b.engagement_id:
        raise InvalidRequestError("Snapshots belong to different engagements")

    added: list[VoucherChange] = []
    removed: list[VoucherChange] = []
    changed: list[VoucherChange] = []
    counts = {"added": 0, "removed": 0, "changed": 0}

    for r in (await db.execute(_DIFF_SQL, {"a": a, "b": b})).all():
        change = VoucherChange(tally_guid=r.guid, alter_id_a=r.alter_a, alter_id_b=r.alter_b)
        if r.in_a and r.in_b:
            kind, bucket = "changed", changed
        elif r.in_b:
            kind, bucket = "added", added
        else:
            kind, bucket = "removed", removed
        counts[kind] += 1
        if len(bucket) < DIFF_LIST_LIMIT:
            bucket.append(change)

    no_guid = {}
    for label, sid in (("a", a), ("b", b)):
        no_guid[label] = (
            await db.execute(
                text("SELECT COUNT(*) FROM voucher WHERE snapshot_id = :sid AND tally_guid IS NULL"),
                {"sid": sid},
            )
        ).scalar_one()

    return SnapshotDiffResponse(
        snapshot_a=a, snapshot_b=b,
        added_count=counts["added"], removed_count=counts["removed"], changed_count=counts["changed"],
        added=added, removed=removed, changed=changed, list_limit=DIFF_LIST_LIMIT,
        vouchers_without_guid_a=no_guid["a"], vouchers_without_guid_b=no_guid["b"],
    )
