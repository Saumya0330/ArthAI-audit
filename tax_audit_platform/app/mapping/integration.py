"""How M5 plugs into M3: the ``mapping_version`` stage requirement and the three suggestion appliers
(M5 sections 6.8 and 9). Imported once by ``app.mapping.stages`` (which the registry loader imports)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.appliers import register_applier
from app.audit.requirements import RequirementEnv, register_requirement
from app.ingestion.normalizers import normalize_name_key
from app.mapping import facts
from app.mapping.edit import EntryChanges
from app.models.audit_framework import Suggestion
from app.models.mapping import MappingEntry
from app.services import mapping_service, snapshot_service


# ----------------------------------------------------------------------------------- stage requirement
@register_requirement("mapping_version")
async def _mapping_version(env: RequirementEnv, wanted: Any) -> list[Any]:
    """Satisfied by an APPROVED version that covers every in-scope ledger of the active snapshot.
    A reason may be ``(code_suffix, message)``: the gate then reports ``STAGE_REQUIREMENT_<suffix>``."""
    approved = await facts.latest_approved(env.db, env.engagement.id)
    if approved is None:
        return ["no approved mapping version; map the ledgers and approve the mapping first"]
    snapshot = await snapshot_service.get_active_snapshot(env.db, env.engagement.id)
    if snapshot is None:
        return []  # the gate reports SNAPSHOT_MISSING on its own
    missing = await mapping_service.coverage_missing(env.db, approved, snapshot)
    if missing:
        sample = ", ".join(missing[:3])
        return [("MAPPING_COVERAGE", f"{len(missing)} ledger(s) in the active snapshot are not covered by the approved mapping (for example {sample}); create a new draft")]
    return []


# ----------------------------------------------------------------------------------- appliers
async def _draft_for(db: AsyncSession, suggestion: Suggestion):
    """The engagement's current draft (created from the latest approved version if there is none). Never an approved version."""
    from sqlalchemy import select

    from app.models.mapping import MappingVersion

    draft = (await db.execute(select(MappingVersion).where(MappingVersion.engagement_id == suggestion.engagement_id, MappingVersion.status == "draft"))).scalar_one_or_none()
    if draft is None:
        draft = await mapping_service.create_draft(db, suggestion.firm_id, suggestion.engagement_id, "latest_approved", commit=False)
    return draft


async def _apply(db: AsyncSession, suggestion: Suggestion, ledger_key: str, changes: EntryChanges) -> str:
    from sqlalchemy import select

    draft = await _draft_for(db, suggestion)
    key = normalize_name_key(ledger_key)
    entry = (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == draft.id, MappingEntry.ledger_key == key))).scalar_one_or_none()
    if entry is None:
        raise LookupError(f"ledger '{ledger_key}' is not in the draft mapping")
    await mapping_service.edit_entry(db, suggestion.firm_id, entry.id, changes, source="suggestion", suggestion_id=suggestion.id, commit=False)
    return f"mapping_entry:{entry.id}"


def _missing(payload: dict[str, Any], *keys: str) -> list[dict[str, str]]:
    return [{"code": "FIELD_REQUIRED", "field": k, "message": f"'{k}' is required."} for k in keys if not payload.get(k)]


@register_applier("ledger_mapping")
class LedgerMappingApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        return _missing(payload, "ledger_key", "head_code")

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        data: dict[str, Any] = {"head_code": payload["head_code"]}
        if "subhead_code" in payload:
            data["subhead_code"] = payload["subhead_code"]
        return await _apply(db, suggestion, payload["ledger_key"], EntryChanges(**data))


@register_applier("tax_tag")
class TaxTagApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        problems = _missing(payload, "ledger_key")
        if not payload.get("add") and not payload.get("remove"):
            problems.append({"code": "FIELD_REQUIRED", "field": "add", "message": "Give at least one tag to add or remove."})
        return problems

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        return await _apply(db, suggestion, payload["ledger_key"], EntryChanges(add_tags=list(payload.get("add") or []), remove_tags=list(payload.get("remove") or [])))


@register_applier("party_attribute")
class PartyAttributeApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        problems = _missing(payload, "ledger_key")
        if not isinstance(payload.get("party"), dict) or not payload["party"]:
            problems.append({"code": "FIELD_REQUIRED", "field": "party", "message": "'party' must be an object with the attributes to set."})
        return problems

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        return await _apply(db, suggestion, payload["ledger_key"], EntryChanges(party=payload["party"]))
