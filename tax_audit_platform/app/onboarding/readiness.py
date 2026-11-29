"""Readiness checklist (M2 §5.6, §6.6) as a PURE function: callers gather the facts, this module
decides. M3 calls ``onboarding_service.readiness`` (same logic) before starting an audit run."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.onboarding import reference_data as ref

SHARE_TOTAL = Decimal("100")
_SHARE_CONSTITUTIONS = ("partnership_firm", "llp", "aop")  # shares are meaningful here (§5.6)

_ROLE_LABEL = {
    "partner": "partner", "designated_partner": "designated partner", "member": "member",
    "trustee": "trustee", "karta": "karta",
}
_CONSTITUTION_NOUN = {
    "partnership_firm": "A partnership firm", "llp": "An LLP", "huf": "A HUF", "aop": "An AOP",
    "boi": "A BOI", "trust": "A trust",
}


@dataclass(frozen=True)
class ReadinessFacts:
    """Everything the checklist needs, already loaded."""

    constitution: str | None
    client_status: str  # client.onboarding_status
    client_problems: list[str]  # messages from client-level validation (empty = valid)
    is_registered_12ab: bool | None
    gst_registration_status: str
    gstin_count: int
    member_roles: list[str]
    member_shares: list[Decimal | None]
    profile: dict[str, Any] | None  # None = never saved
    has_active_snapshot: bool
    undispositioned_warnings: int


def _item(key: str, status: str, blocking: bool, message: str) -> dict[str, Any]:
    return {"key": key, "status": status, "blocking": blocking, "message": message}


def _members_item(f: ReadinessFacts) -> dict[str, Any]:
    info = ref.CONSTITUTIONS.get(f.constitution or "")
    if info is None or not info.required_member_roles:
        return _item("members", "ok", True, "No members are required for this constitution.")
    counts = Counter(f.member_roles)
    noun = _CONSTITUTION_NOUN.get(info.code, "This entity")
    for role, minimum in info.required_member_roles.items():
        have = counts.get(role, 0)
        label = _ROLE_LABEL.get(role, role)
        if role in info.exact_roles and have != minimum:
            return _item("members", "missing", True, f"{noun} needs exactly {minimum} {label} (found {have}).")
        if have < minimum:
            plural = label if minimum == 1 else label + "s"
            return _item("members", "missing", True, f"{noun} needs at least {minimum} {plural} (found {have}).")
    return _item("members", "ok", True, "Required members are recorded.")


def evaluate(f: ReadinessFacts) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    # client_valid
    if f.client_status == "legacy":
        items.append(_item("client_valid", "missing", True,
                           "This client was created before validation existed; re-validate PAN and constitution."))
    elif f.client_problems:
        items.append(_item("client_valid", "missing", True, "; ".join(f.client_problems)))
    else:
        items.append(_item("client_valid", "ok", True, "Client PAN and constitution are valid."))

    # client_scope
    if f.constitution == "trust" and f.is_registered_12ab:
        items.append(_item("client_scope", "missing", True,
                           "Trusts registered u/s 12AB are audited in Form 10B; this is not supported."))
    else:
        items.append(_item("client_scope", "ok", True, "Client is within the supported scope."))

    # gst_status
    if f.gst_registration_status == "unknown":
        items.append(_item("gst_status", "warning", False, "GST registration status not stated."))
    elif f.gst_registration_status == "registered" and f.gstin_count == 0:
        items.append(_item("gst_status", "warning", False, "Client is GST-registered but no GSTIN is recorded."))
    else:
        items.append(_item("gst_status", "ok", False, "GST registration details are recorded."))

    # members / member_shares
    items.append(_members_item(f))
    if f.constitution in _SHARE_CONSTITUTIONS:
        given = [s for s in f.member_shares if s is not None]
        if given and sum(given, Decimal("0")) != SHARE_TOTAL:
            total = sum(given, Decimal("0")).normalize()
            items.append(_item("member_shares", "warning", False, f"Profit shares total {format(total, 'f')}%."))
        else:
            items.append(_item("member_shares", "ok", False,
                               "Profit shares total 100%." if given else "Profit shares not stated."))
    else:
        items.append(_item("member_shares", "ok", False, "Profit shares are not applicable."))

    # profile
    p = f.profile
    if p is None or p.get("activity_type") in (None, "unknown") or p.get("audited_under_other_law") in (None, "unknown"):
        items.append(_item("profile", "missing", True, "Answer activity type and other-law audit questions."))
    else:
        items.append(_item("profile", "ok", True, "Engagement profile is complete."))

    # snapshot_active / warnings_dispositioned
    if f.has_active_snapshot:
        items.append(_item("snapshot_active", "ok", True, "An active Tally data snapshot exists."))
    else:
        items.append(_item("snapshot_active", "missing", True, "Upload and activate Tally data."))
    if f.undispositioned_warnings:
        items.append(_item("warnings_dispositioned", "missing", True,
                           f"{f.undispositioned_warnings} ingestion warning(s) still need a disposition."))
    else:
        items.append(_item("warnings_dispositioned", "ok", True, "All ingestion warnings have a disposition."))
    return items


def is_ready(items: list[dict[str, Any]]) -> bool:
    return all(not (i["blocking"] and i["status"] != "ok") for i in items)
