"""Suggestion appliers (M3 §9.7). A module registers ONE applier per suggestion ``kind`` it owns
(M5: ``ledger_mapping``, ``tax_tag``; M3 core: ``finding_lead``). Nothing else may turn a suggestion
into data (master C8): the human accepts, the owning module applies through its normal service."""
from __future__ import annotations

import hashlib
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import enums
from app.models.audit_framework import AuditRun, Finding, FindingEvent, Suggestion


class Applier(Protocol):
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        """Return ``[{code, field, message}]`` problems (empty = valid)."""

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        """Create the real data through the owner's normal logic. Returns ``applied_ref``."""


_APPLIERS: dict[str, Applier] = {}


def register_applier(kind: str):
    """Class decorator: ``@register_applier("ledger_mapping") class MappingApplier: ...``."""

    def deco(cls):
        _APPLIERS[kind] = cls()
        return cls

    return deco


def get_applier(kind: str) -> Applier | None:
    return _APPLIERS.get(kind)


def clear_appliers_for_tests() -> dict[str, Applier]:
    saved = dict(_APPLIERS)
    _APPLIERS.clear()
    return saved


def restore_appliers(saved: dict[str, Applier]) -> None:
    _APPLIERS.clear()
    _APPLIERS.update(saved)


# ---------------------------------------------------------------------------------------------
# M3 core applier: finding_lead -> a MANUAL finding (never a conclusion; severity defaults to info)
# ---------------------------------------------------------------------------------------------
MANUAL_RULE_ID = "MANUAL.FINDING_LEAD"
MANUAL_STAGE = "manual.leads"
MANUAL_MODULE = "MANUAL"


@register_applier("finding_lead")
class FindingLeadApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        problems: list[dict[str, str]] = []
        for key in ("title", "detail"):
            if not isinstance(payload.get(key), str) or not payload[key].strip():
                problems.append({"code": "FIELD_REQUIRED", "field": key, "message": f"'{key}' is required."})
        if payload.get("rule_id") is not None and not (isinstance(payload["rule_id"], str) and payload["rule_id"].startswith("AI.NARRATION.")):
            problems.append({"code": "FIELD_INVALID", "field": "rule_id", "message": "rule_id of a lead must start with AI.NARRATION."})
        if payload.get("severity") is not None and payload["severity"] not in enums.SEVERITIES:
            problems.append({"code": "FIELD_INVALID", "field": "severity", "message": f"severity must be one of {enums.SEVERITIES}."})
        if payload.get("amount") is not None:
            try:
                if isinstance(payload["amount"], float):
                    raise InvalidOperation
                Decimal(str(payload["amount"]))
            except InvalidOperation:
                problems.append({"code": "FIELD_INVALID", "field": "amount", "message": "amount must be a decimal string."})
        return problems

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        run_id = suggestion.audit_run_id
        if run_id is None:  # attach to the engagement's most recent finished run
            run_id = (await db.execute(
                select(AuditRun.id).where(AuditRun.engagement_id == suggestion.engagement_id,
                                          AuditRun.status.in_(("completed", "partial")))
                .order_by(AuditRun.queued_at.desc()).limit(1))).scalar_one_or_none()
        if run_id is None:
            raise LookupError("a finding lead needs a finished audit run to attach to")
        title, detail = payload["title"].strip(), payload["detail"].strip()
        key = hashlib.sha256(" ".join(title.lower().split()).encode()).hexdigest()[:16]
        fid = uuid.uuid4()
        finding = Finding(
            id=fid, firm_id=suggestion.firm_id, engagement_id=suggestion.engagement_id, audit_run_id=run_id,
            stage_key=MANUAL_STAGE, module=MANUAL_MODULE, rule_id=payload.get("rule_id") or MANUAL_RULE_ID, rule_version="1.0.0",
            rule_review_status="draft", fingerprint=_fingerprint(key), category=payload.get("category") or "lead",
            severity=payload.get("severity") or "info", title=title, detail=detail,
            amount=Decimal(str(payload["amount"])) if payload.get("amount") is not None else None,
            citations=[], extra={"suggestion_id": str(suggestion.id)}, status="open",
        )
        db.add(finding)
        await db.flush()
        db.add(FindingEvent(firm_id=suggestion.firm_id, finding_id=fid, event_type="created", to_status="open",
                            note="Created from an accepted suggestion."))
        return f"finding:{fid}"


def _fingerprint(key: str) -> str:
    from app.audit.findings import fingerprint

    return fingerprint(MANUAL_RULE_ID, [f"lead:{key}"])
