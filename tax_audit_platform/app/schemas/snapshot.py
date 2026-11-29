"""Snapshot schemas."""
import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    engagement_id: uuid.UUID
    job_id: uuid.UUID
    snapshot_no: int
    is_active: bool
    status: str
    created_at: datetime


class VoucherChange(BaseModel):
    tally_guid: str
    alter_id_a: int | None = None
    alter_id_b: int | None = None


class SnapshotDiffResponse(BaseModel):
    snapshot_a: uuid.UUID
    snapshot_b: uuid.UUID
    added_count: int  # in b, not in a
    removed_count: int  # in a, not in b
    changed_count: int  # in both, ALTERID differs
    added: list[VoucherChange]  # lists are truncated to `list_limit`
    removed: list[VoucherChange]
    changed: list[VoucherChange]
    list_limit: int
    vouchers_without_guid_a: int  # cannot be diffed
    vouchers_without_guid_b: int
