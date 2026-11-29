"""M8 suggestion appliers (M13 hook, M8 section 8). An accepted suggestion only creates PROPOSED items a person still decides on:
``fs_adjustment`` -> a proposed audit adjustment; ``draft_text`` -> a row of the engagement input ``fs.notes_text``."""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.appliers import register_applier
from app.models.audit_framework import Suggestion
from app.services import fs_adjustment_service, input_service

NOTES_KEY = "fs.notes_text"


@register_applier("fs_adjustment")
class FsAdjustmentApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        try:
            fs_adjustment_service.normalise_lines(payload.get("lines"))
        except Exception as exc:  # noqa: BLE001
            return [{"code": "FIELD_INVALID", "field": "lines", "message": str(exc)}]
        errors = []
        if payload.get("type") not in ("reclassification", "adjustment"):
            errors.append({"code": "FIELD_INVALID", "field": "type", "message": "type must be 'reclassification' or 'adjustment'."})
        if not isinstance(payload.get("description"), str) or not payload["description"].strip():
            errors.append({"code": "FIELD_REQUIRED", "field": "description", "message": "'description' is required."})
        return errors

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        created = await fs_adjustment_service.create(db, suggestion.firm_id, suggestion.engagement_id, None, payload, commit=False)
        return f"fs_adjustment:{created['id']}"


DRAFT_TARGETS = ("fs_note", "clause_remark", "finding_observation")


@register_applier("draft_text")
class DraftTextApplier:
    """An accepted AI draft (M13 section 6.4). ``target`` says where it goes: ``fs_note`` (a row of ``fs.notes_text``, the default), ``clause_remark`` (the remarks of a Form 3CD clause edit, status
    ``edited``) or ``finding_observation`` (a comment on the finding). The text the person accepted (possibly edited) is what is stored; nothing here concludes anything."""

    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        target = payload.get("target", "fs_note")
        if target not in DRAFT_TARGETS:
            return [{"code": "FIELD_INVALID", "field": "target", "message": f"target must be one of {DRAFT_TARGETS}."}]
        need = {"fs_note": ("note_code", "text"), "clause_remark": ("clause", "text"), "finding_observation": ("finding_id", "text")}[target]
        return [{"code": "FIELD_REQUIRED", "field": f, "message": f"'{f}' is required."} for f in need if not isinstance(payload.get(f), str) or not payload[f].strip()]

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        import uuid  # noqa: PLC0415

        target = payload.get("target", "fs_note")
        if target == "clause_remark":
            from app.services import form3cd_service  # noqa: PLC0415

            await form3cd_service.put_edit(db, suggestion.firm_id, suggestion.engagement_id, payload["clause"], None, {"status": "edited", "remarks": payload["text"].strip(), "source": "suggestion"}, commit=False)
            return f"form3cd_clause:{payload['clause']}"
        if target == "finding_observation":
            from app.models.audit_framework import Finding  # noqa: PLC0415
            from app.services import finding_service  # noqa: PLC0415

            f = await db.get(Finding, uuid.UUID(payload["finding_id"]))
            if f is None or f.engagement_id != suggestion.engagement_id:
                raise LookupError("the finding is not in this engagement")
            db.add(finding_service._event(f, "comment", None, note=payload["text"].strip()))  # noqa: SLF001
            return f"finding:{f.id}"
        from app.m8.stage import table_rows  # noqa: PLC0415

        rows = (await input_service.list_inputs(db, suggestion.firm_id, suggestion.engagement_id))["items"]
        current = table_rows(next((i["value"] for i in rows if i["key"] == NOTES_KEY), None))
        kept = [{"note_code": r.get("note_code"), "text": r.get("text")} for r in current if r.get("note_code") != payload["note_code"]]
        await input_service.put_input(db, suggestion.firm_id, suggestion.engagement_id, NOTES_KEY,
                                      value=[*kept, {"note_code": payload["note_code"].strip(), "text": payload["text"].strip()}],
                                      note="Added from an accepted suggestion.", commit=False)
        return f"input:{NOTES_KEY}"


@register_applier("triage_rank")
class TriageRankApplier:
    """Accepting a triage ranking stores nothing new: the accepted suggestion IS the review order (a view preference, read by ``GET /engagements/{id}/review-order``). Severities and statuses never change."""

    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        order = payload.get("order")
        if not isinstance(order, list) or not order or not all(isinstance(x, str) for x in order) or len(set(order)) != len(order):
            return [{"code": "FIELD_INVALID", "field": "order", "message": "order must be a list of distinct finding ids."}]
        return []

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        return f"review_order:{suggestion.id}"
