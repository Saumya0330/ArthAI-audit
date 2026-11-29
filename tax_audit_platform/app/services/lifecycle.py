"""Engagement lifecycle (M3 §9.5): active -> in_audit -> under_review -> signed_off -> archived.

``assert_engagement_editable`` is the edit guard. EVERY write service for engagement-scoped data in
M2-M13 calls it. Client-level data (client profile, GST registrations) is shared across years and is
NOT locked by one engagement's sign-off.
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.audit.enums import LOCKED_ENGAGEMENT_STATUSES
from app.models.tenancy import Engagement
from app.services.errors import ConflictError


def assert_engagement_editable(engagement: Engagement) -> None:
    if engagement.status in LOCKED_ENGAGEMENT_STATUSES:
        raise ConflictError(f"Engagement is {engagement.status} and can no longer be edited")


def set_status(engagement: Engagement, status: str) -> None:
    engagement.status = status
    engagement.status_changed_at = datetime.now(timezone.utc)


def mark_in_audit_on_first_run(engagement: Engagement) -> bool:
    """active -> in_audit (automatic on the first run). Returns True when it changed."""
    if engagement.status == "active":
        set_status(engagement, "in_audit")
        return True
    return False
