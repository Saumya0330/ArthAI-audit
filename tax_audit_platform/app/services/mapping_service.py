"""Mapping versions: lifecycle, edits, auto-map, validation and approval (M5 sections 6.4, 6.5, 8).

Rules of the road: at most one draft per engagement; every write needs a DRAFT (409 ``MAP_NOT_DRAFT``)
and an editable engagement; every entry change appends a ``mapping_change`` row; approved versions are
never touched again. Other modules read mapping through ``app.mapping.view.MappingView`` only.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.mapping import facts
from app.mapping.edit import Change, EntryChanges, EntryState, apply_changes
from app.mapping.engine import DraftEntry, automap
from app.models.audit_framework import RulePack
from app.models.mapping import MappingChange, MappingEntry, MappingVersion
from app.models.source import DataSnapshot
from app.models.tenancy import Engagement
from app.services import lifecycle, mapping_validation, scope, snapshot_service
from app.services.audit_service import record_audit
from app.services.errors import GateFailedError, NotFoundError, ValidationFailedError

AUTO_PROVENANCES = ("carry_forward", "member", "name_rule", "group_rule", "party_rule")
ENTRY_FIELDS = ("head_code", "subhead_code", "tags", "party", "classification_basis", "current_portion_amount", "reviewed", "override_note", "note")


_last_tick = datetime.min.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    """Strictly increasing within the process, so the change log keeps its order even where the clock is coarse."""
    global _last_tick
    now = datetime.now(timezone.utc)
    _last_tick = now if now > _last_tick else _last_tick + timedelta(microseconds=1)
    return _last_tick


def _gate(code: str, message: str) -> GateFailedError:
    return GateFailedError(message, [{"code": code, "message": message}])


# ----------------------------------------------------------------------------------- loading
async def get_version(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID) -> MappingVersion:
    v = await db.get(MappingVersion, version_id)
    if v is None or v.firm_id != firm_id:
        raise NotFoundError("Mapping version not found")
    return v


async def get_entry(db: AsyncSession, firm_id: uuid.UUID, entry_id: uuid.UUID) -> tuple[MappingEntry, MappingVersion]:
    e = await db.get(MappingEntry, entry_id)
    if e is None:
        raise NotFoundError("Mapping entry not found")
    return e, await get_version(db, firm_id, e.mapping_version_id)  # firm check through the version


async def writable(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID) -> tuple[MappingVersion, Engagement]:
    """The draft to write to; refuses approved / superseded / discarded versions and locked engagements."""
    version = await get_version(db, firm_id, version_id)
    if version.status != "draft":
        raise _gate("MAP_NOT_DRAFT", f"Mapping version {version.version_no} is {version.status}; only a draft can be changed.")
    engagement = await db.get(Engagement, version.engagement_id)
    lifecycle.assert_engagement_editable(engagement)
    return version, engagement


def state_of(e: MappingEntry) -> EntryState:
    return EntryState(e.head_code, e.subhead_code, list(e.tags or []), dict(e.party) if e.party else None, e.classification_basis,
                      e.current_portion_amount, e.reviewed, e.override_note, e.note, e.provenance, e.confidence, e.needs_review, e.rule_id)


def write_state(e: MappingEntry, s: EntryState) -> None:
    for name in ("head_code", "subhead_code", "tags", "party", "classification_basis", "current_portion_amount", "reviewed", "override_note",
                 "note", "provenance", "confidence", "needs_review", "rule_id"):
        setattr(e, name, getattr(s, name))


def _log(db: AsyncSession, version: MappingVersion, ledger_key: str, changes: list, source: str, actor_id: uuid.UUID | None,
         suggestion_id: uuid.UUID | None = None) -> None:
    for c in changes:
        db.add(MappingChange(mapping_version_id=version.id, ledger_key=ledger_key, field=c.field, old_value=c.old, new_value=c.new,
                             source=source, suggestion_id=suggestion_id, actor_id=actor_id, at=_now()))


async def refresh_stats(db: AsyncSession, version: MappingVersion) -> dict[str, int]:
    await db.flush()
    rows = (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version.id))).scalars().all()
    stats = {
        "entries": len(rows), "mapped": sum(1 for e in rows if e.head_code), "unmapped": sum(1 for e in rows if not e.head_code),
        "needs_review": sum(1 for e in rows if e.needs_review and not e.reviewed), "reviewed": sum(1 for e in rows if e.reviewed),
    }
    version.stats = stats
    return stats


# ----------------------------------------------------------------------------------- draft creation
def _new_entry(version_id: uuid.UUID, d: DraftEntry) -> MappingEntry:
    return MappingEntry(
        mapping_version_id=version_id, ledger_key=d.ledger_key, ledger_name=d.ledger_name, head_code=d.head_code, subhead_code=d.subhead_code,
        tags=d.tags, party=d.party, member_id=d.member_id, classification_basis=d.classification_basis, provenance=d.provenance, rule_id=d.rule_id,
        confidence=d.confidence, needs_review=d.needs_review, reviewed=False, note=d.note)


async def _draft_entries(db: AsyncSession, engagement: Engagement, snapshot_id: uuid.UUID, reference: facts.Reference,
                         only_keys: set[str] | None = None) -> list[DraftEntry]:
    ledgers = [s.facts for s in await facts.snapshot_ledgers(db, snapshot_id) if only_keys is None or s.facts.key in only_keys]
    members = await facts.members_of(db, engagement.id)
    carry = await facts.carry_forward(db, engagement, ledgers, reference)
    return automap(ledgers, reference.rules, reference.tag_specs, members, carry)


async def create_draft(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, source: str = "latest_approved",
                       actor_id: uuid.UUID | None = None, *, commit: bool = True) -> MappingVersion:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    snapshot = await snapshot_service.get_active_snapshot(db, engagement_id)
    if snapshot is None:
        raise _gate("MAP_NO_SNAPSHOT", "The engagement has no active snapshot to map.")
    if (await db.execute(select(MappingVersion.id).where(MappingVersion.engagement_id == engagement_id, MappingVersion.status == "draft"))).first():
        raise _gate("MAP_DRAFT_EXISTS", "A draft mapping already exists; continue with it or discard it first.")

    base = await facts.latest_approved(db, engagement_id) if source == "latest_approved" else None
    if base is not None:
        taxonomy_id, pack_id, ruleset_id = base.taxonomy_id, base.rule_pack_id, base.ruleset_id  # codes stay valid for the copied entries
    else:
        ruleset = await facts.latest_ruleset(db)
        if ruleset is None:
            raise _gate("MAP_NO_RULESET", "No mapping ruleset is loaded; run 'audit rules load' first.")
        taxonomy_id, pack_id, ruleset_id = ruleset.taxonomy_id, ruleset.rule_pack_id, ruleset.id
    reference = await facts.load_reference(db, taxonomy_id, pack_id, ruleset_id)

    last_no = (await db.execute(select(func.max(MappingVersion.version_no)).where(MappingVersion.engagement_id == engagement_id))).scalar_one()
    version = MappingVersion(
        firm_id=firm_id, engagement_id=engagement_id, version_no=(last_no or 0) + 1, status="draft", snapshot_id=snapshot.id,
        taxonomy_id=taxonomy_id, rule_pack_id=pack_id, ruleset_id=ruleset_id, based_on_version_id=base.id if base else None, created_by=actor_id)
    db.add(version)
    await db.flush()

    have: set[str] = set()
    if base is not None:
        for e in (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == base.id))).scalars():
            db.add(MappingEntry(
                mapping_version_id=version.id, ledger_key=e.ledger_key, ledger_name=e.ledger_name, head_code=e.head_code, subhead_code=e.subhead_code,
                tags=list(e.tags or []), party=e.party, member_id=e.member_id, classification_basis=e.classification_basis,
                current_portion_amount=e.current_portion_amount, provenance=e.provenance, rule_id=e.rule_id, confidence=e.confidence,
                needs_review=e.needs_review, reviewed=e.reviewed, reviewed_by=e.reviewed_by, override_note=e.override_note, note=e.note))
            have.add(e.ledger_key)
    in_scope_keys = {s.facts.key for s in await facts.snapshot_ledgers(db, snapshot.id)}
    created = 0
    for d in await _draft_entries(db, engagement, snapshot.id, reference, only_keys=in_scope_keys - have):
        db.add(_new_entry(version.id, d))
        _log(db, version, d.ledger_key, [_Created(d)], "auto", actor_id)
        created += 1
    await refresh_stats(db, version)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.draft_created", object_type="mapping_version", object_id=version.id,
                 detail={"version_no": version.version_no, "from": "approved" if base else "scratch", "auto_mapped": created})
    if commit:
        await db.commit()
        await db.refresh(version)
    else:
        await db.flush()
    return version


class _Created:
    """A change-log line for an entry the engine created (``field='entry'``)."""

    def __init__(self, d: DraftEntry):
        self.field, self.old = "entry", None
        self.new = {"head_code": d.head_code, "subhead_code": d.subhead_code, "tags": d.tags, "provenance": d.provenance, "rule_id": d.rule_id}


# ----------------------------------------------------------------------------------- auto-map re-run
def _eligible(e: MappingEntry, scope_name: str) -> bool:
    if e.reviewed:
        return False
    if scope_name == "unmapped":
        return e.head_code is None
    return e.provenance in AUTO_PROVENANCES  # auto_unreviewed


async def auto_map(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, scope_name: str, actor_id: uuid.UUID | None = None) -> dict[str, int]:
    if scope_name not in ("unmapped", "auto_unreviewed"):
        raise ValidationFailedError("Invalid scope", [{"code": "FIELD_INVALID", "field": "scope", "message": "scope must be 'unmapped' or 'auto_unreviewed'."}])
    version, engagement = await writable(db, firm_id, version_id)
    reference = await facts.reference_of(db, version)
    existing = {e.ledger_key: e for e in (await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version.id))).scalars()}
    in_scope = {s.facts.key for s in await facts.snapshot_ledgers(db, version.snapshot_id)}
    wanted = {k for k in in_scope if k not in existing} | {k for k, e in existing.items() if k in in_scope and _eligible(e, scope_name)}
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    for d in await _draft_entries(db, engagement, version.snapshot_id, reference, only_keys=wanted):
        e = existing.get(d.ledger_key)
        if e is None:
            db.add(_new_entry(version.id, d))
            _log(db, version, d.ledger_key, [_Created(d)], "auto", actor_id)
            counts["created"] += 1
            continue
        before = state_of(e)
        after = EntryState(d.head_code, d.subhead_code, d.tags, d.party, d.classification_basis, e.current_portion_amount, e.reviewed, e.override_note,
                           d.note, d.provenance, d.confidence, d.needs_review, d.rule_id)
        diffs = [_diff(f, getattr(before, f), getattr(after, f)) for f in ("head_code", "subhead_code", "tags", "party", "classification_basis") if getattr(before, f) != getattr(after, f)]
        write_state(e, after)
        e.member_id = d.member_id or e.member_id
        if diffs:
            _log(db, version, e.ledger_key, diffs, "auto", actor_id)
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1
    await refresh_stats(db, version)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.auto_mapped", object_type="mapping_version", object_id=version.id,
                 detail={"scope": scope_name, **counts})
    await db.commit()
    return counts


def _diff(field_: str, old: Any, new: Any) -> Change:
    return Change(field_, old, new)


# ----------------------------------------------------------------------------------- editing
async def closing_magnitudes(db: AsyncSession, version: MappingVersion) -> dict[str, Decimal]:
    return {s.facts.key: abs(s.closing_net) for s in await facts.snapshot_ledgers(db, version.snapshot_id, only_in_scope=False)}


def _raise(problems: list[dict[str, str]]) -> None:
    raise ValidationFailedError("Mapping entry validation failed", problems)


async def edit_entry(db: AsyncSession, firm_id: uuid.UUID, entry_id: uuid.UUID, changes: EntryChanges, *, source: str = "manual",
                     actor_id: uuid.UUID | None = None, suggestion_id: uuid.UUID | None = None, commit: bool = True) -> MappingEntry:
    entry, v = await get_entry(db, firm_id, entry_id)
    version, _eng = await writable(db, firm_id, v.id)
    reference = await facts.reference_of(db, version)
    closing = (await closing_magnitudes(db, version)).get(entry.ledger_key) if "current_portion_amount" in changes.model_fields_set else None
    state = state_of(entry)
    result = apply_changes(state, changes, reference, source, closing)
    if result.problems:
        _raise(result.problems)
    if result.changes:
        write_state(entry, state)
        entry.reviewed_by = actor_id if state.reviewed else None
        if suggestion_id:
            entry.suggestion_id = suggestion_id
        _log(db, version, entry.ledger_key, result.changes, source, actor_id, suggestion_id)
        await refresh_stats(db, version)
        record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.entry_edited", object_type="mapping_entry", object_id=entry.id,
                     detail={"version_id": str(version.id), "fields": [c.field for c in result.changes], "source": source})
    if commit:
        await db.commit()
        await db.refresh(entry)
    return entry


async def bulk_edit(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, entry_ids: list[uuid.UUID], changes: EntryChanges,
                    actor_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
    """Each entry is applied on its own; one bad entry does not block the others (results say which)."""
    version, _eng = await writable(db, firm_id, version_id)
    reference = await facts.reference_of(db, version)
    closing = await closing_magnitudes(db, version)
    results = []
    entries = {e.id: e for e in (await db.execute(select(MappingEntry).where(MappingEntry.id.in_(entry_ids), MappingEntry.mapping_version_id == version.id))).scalars()}
    for eid in entry_ids:
        e = entries.get(eid)
        if e is None:
            results.append({"entry_id": str(eid), "status": "not_found", "problems": [{"code": "NOT_FOUND", "field": "entry_id", "message": "Entry not in this version."}]})
            continue
        state = state_of(e)
        res = apply_changes(state, changes, reference, "bulk", closing.get(e.ledger_key))
        if res.problems:
            results.append({"entry_id": str(eid), "status": "rejected", "problems": res.problems})
            continue
        if res.changes:
            write_state(e, state)
            e.reviewed_by = actor_id if state.reviewed else None
            _log(db, version, e.ledger_key, res.changes, "bulk", actor_id)
        results.append({"entry_id": str(eid), "status": "updated" if res.changes else "unchanged", "problems": []})
    await refresh_stats(db, version)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.bulk_edited", object_type="mapping_version", object_id=version.id,
                 detail={"entries": len(entry_ids), "updated": sum(1 for r in results if r["status"] == "updated")})
    await db.commit()
    return results


# ----------------------------------------------------------------------------------- validation / approval
async def validate(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID) -> dict[str, Any]:
    version = await get_version(db, firm_id, version_id)
    result = await mapping_validation.validate_version(db, version)
    if version.status == "draft":
        version.warnings = [w.as_dict() for w in result.warnings]
        await db.commit()
    return result.as_dict()


def entries_checksum(entries: list[MappingEntry]) -> str:
    """sha256 of the canonical JSON of the entries sorted by ledger key (M5 section 7)."""
    payload = [{
        "ledger_key": e.ledger_key, "head_code": e.head_code, "subhead_code": e.subhead_code, "tags": sorted(e.tags or []), "party": e.party,
        "member_id": str(e.member_id) if e.member_id else None, "classification_basis": e.classification_basis,
        "current_portion_amount": str(e.current_portion_amount) if e.current_portion_amount is not None else None, "override_note": e.override_note,
    } for e in sorted(entries, key=lambda x: x.ledger_key)]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


async def approve(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, note: str | None, actor_id: uuid.UUID | None = None) -> MappingVersion:
    version, _eng = await writable(db, firm_id, version_id)
    result = await mapping_validation.validate_version(db, version)
    if result.blockers:
        raise GateFailedError("The mapping cannot be approved yet", [{"code": b.code, "message": b.message, "entry_ids": [str(i) for i in b.entry_ids]} for b in result.blockers])
    entries = list((await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version.id))).scalars())
    for prev in (await db.execute(select(MappingVersion).where(MappingVersion.engagement_id == version.engagement_id, MappingVersion.status == "approved"))).scalars():
        prev.status = "superseded"
    version.status, version.checksum, version.approved_by, version.approved_at, version.note = "approved", entries_checksum(entries), actor_id, _now(), note
    version.warnings = [w.as_dict() for w in result.warnings]
    await refresh_stats(db, version)
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.approved", object_type="mapping_version", object_id=version.id,
                 detail={"version_no": version.version_no, "warnings": len(result.warnings), "entries": len(entries)})
    await db.commit()
    await db.refresh(version)
    return version


async def discard(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, actor_id: uuid.UUID | None = None) -> MappingVersion:
    version, _eng = await writable(db, firm_id, version_id)
    version.status = "discarded"
    record_audit(db, firm_id=firm_id, actor_id=actor_id, action="mapping.discarded", object_type="mapping_version", object_id=version.id,
                 detail={"version_no": version.version_no})
    await db.commit()
    await db.refresh(version)
    return version


# ----------------------------------------------------------------------------------- reading
async def version_out(db: AsyncSession, v: MappingVersion) -> dict[str, Any]:
    ref = await facts.reference_of(db, v)
    pack = await db.get(RulePack, v.rule_pack_id)
    return {
        "id": str(v.id), "engagement_id": str(v.engagement_id), "version_no": v.version_no, "status": v.status, "snapshot_id": str(v.snapshot_id),
        "taxonomy": {"code": ref.taxonomy.code, "version": ref.taxonomy.version},
        "rule_pack": {"pack_id": pack.pack_id, "version": pack.version},
        "ruleset_version": ref.ruleset.version, "based_on_version_id": str(v.based_on_version_id) if v.based_on_version_id else None,
        "stats": v.stats or {}, "warnings": v.warnings or [], "checksum": v.checksum, "created_by": str(v.created_by) if v.created_by else None,
        "approved_by": str(v.approved_by) if v.approved_by else None, "approved_at": v.approved_at.isoformat() if v.approved_at else None,
        "note": v.note, "created_at": v.created_at.isoformat() if v.created_at else None,
    }


async def coverage_missing(db: AsyncSession, version: MappingVersion, snapshot: DataSnapshot) -> list[str]:
    """Ledger keys in scope of ``snapshot`` that the version does not cover with a head."""
    mapped = {e.ledger_key for e in (await db.execute(
        select(MappingEntry).where(MappingEntry.mapping_version_id == version.id, MappingEntry.head_code.is_not(None)))).scalars()}
    return sorted(s.facts.key for s in await facts.snapshot_ledgers(db, snapshot.id) if s.facts.key not in mapped)


async def summary(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    snapshot = await snapshot_service.get_active_snapshot(db, engagement_id)
    approved = await facts.latest_approved(db, engagement_id)
    draft = (await db.execute(select(MappingVersion).where(MappingVersion.engagement_id == engagement_id, MappingVersion.status == "draft"))).scalar_one_or_none()
    out: dict[str, Any] = {"approved": None, "draft": None, "coverage_ok": False}
    if approved is not None:
        missing = await coverage_missing(db, approved, snapshot) if snapshot is not None else []
        out["approved"] = {"id": str(approved.id), "version_no": approved.version_no, "approved_at": approved.approved_at.isoformat() if approved.approved_at else None,
                           "uncovered_ledgers": len(missing)}
        out["coverage_ok"] = snapshot is not None and not missing
    if draft is not None:
        out["draft"] = {"id": str(draft.id), "version_no": draft.version_no, "stats": draft.stats or {}}
    return out
