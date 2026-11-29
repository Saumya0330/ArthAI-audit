"""Read side of mapping versions: entry listing with balances, impact preview, diff, head totals, change log
(M5 sections 6.7 and 8). Money leaves as plain decimal strings; closing balances are Dr-positive nets."""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import registry
from app.ingestion.aggregate_builder import split_net
from app.m4.explorer import s as money
from app.mapping import facts
from app.mapping.edit import EntryChanges, apply_changes
from app.models.mapping import MappingChange, MappingEntry, TaxTag
from app.services import mapping_service as svc
from app.services.errors import InvalidRequestError

ZERO = Decimal("0")
FILTERS = ("all", "unmapped", "needs_review", "mapped")


class PreviewChange(EntryChanges):
    entry_id: uuid.UUID


def _entry_out(e: MappingEntry, s: facts.ScopeLedger | None) -> dict[str, Any]:
    dr, cr = split_net(s.closing_net) if s else (ZERO, ZERO)
    return {
        "id": str(e.id), "ledger_key": e.ledger_key, "ledger_name": e.ledger_name, "group_path": s.facts.group_path if s else None,
        "closing_debit": money(dr), "closing_credit": money(cr), "voucher_count": s.tb.voucher_count if s else 0,
        "head_code": e.head_code, "subhead_code": e.subhead_code, "tags": list(e.tags or []), "party": e.party,
        "member_id": str(e.member_id) if e.member_id else None, "classification_basis": e.classification_basis,
        "current_portion_amount": money(e.current_portion_amount), "provenance": e.provenance, "rule_id": e.rule_id,
        "confidence": format(e.confidence, "f"), "needs_review": e.needs_review, "reviewed": e.reviewed,
        "override_note": e.override_note, "note": e.note, "in_scope": s is not None and facts.in_scope(s.tb),
    }


async def _entries(db: AsyncSession, version_id: uuid.UUID) -> list[MappingEntry]:
    return list((await db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == version_id).order_by(MappingEntry.ledger_key))).scalars())


async def list_entries(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, *, filter_: str, head: str | None, tag: str | None,
                       group_id: uuid.UUID | None, provenance: str | None, search: str | None, limit: int, offset: int) -> dict[str, Any]:
    if filter_ not in FILTERS:
        raise InvalidRequestError(f"filter must be one of {list(FILTERS)}")
    version = await svc.get_version(db, firm_id, version_id)
    scope_by_key = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id, only_in_scope=False)}
    rows = await _entries(db, version.id)
    if group_id is not None:
        from app.m4 import queries

        groups = await queries.group_infos(db, version.snapshot_id)
        wanted = groups[group_id].key if group_id in groups else None
        rows = [e for e in rows if e.ledger_key in scope_by_key and wanted in scope_by_key[e.ledger_key].facts.group_keys]
    if filter_ == "unmapped":
        rows = [e for e in rows if not e.head_code]
    elif filter_ == "mapped":
        rows = [e for e in rows if e.head_code]
    elif filter_ == "needs_review":
        rows = [e for e in rows if e.needs_review and not e.reviewed]
    if head:
        rows = [e for e in rows if head in (e.head_code, e.subhead_code)]
    if tag:
        rows = [e for e in rows if tag in (e.tags or [])]
    if provenance:
        rows = [e for e in rows if e.provenance == provenance]
    if search and search.strip():
        needle = search.strip().casefold()
        rows = [e for e in rows if needle in e.ledger_name.casefold()]
    page = rows[offset: offset + limit]
    return {"items": [_entry_out(e, scope_by_key.get(e.ledger_key)) for e in page], "total": len(rows), "limit": limit, "offset": offset}


async def entry_detail(db: AsyncSession, firm_id: uuid.UUID, entry_id: uuid.UUID) -> dict[str, Any]:
    entry, version = await svc.get_entry(db, firm_id, entry_id)
    scope_by_key = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id, only_in_scope=False)}
    return _entry_out(entry, scope_by_key.get(entry.ledger_key))


# ----------------------------------------------------------------------------------- head totals
def _totals_by_head(entries: list[MappingEntry], scope_by_key: dict[str, facts.ScopeLedger]) -> tuple[dict[str, Decimal], dict[str, Decimal], Decimal, int]:
    by_head: dict[str, Decimal] = {}
    by_sub: dict[str, Decimal] = {}
    unmapped, unmapped_n = ZERO, 0
    for e in entries:
        s = scope_by_key.get(e.ledger_key)
        if s is None or not facts.in_scope(s.tb):
            continue
        if not e.head_code:
            unmapped += s.closing_net
            unmapped_n += 1
            continue
        by_head[e.head_code] = by_head.get(e.head_code, ZERO) + s.closing_net
        if e.subhead_code:
            by_sub[e.subhead_code] = by_sub.get(e.subhead_code, ZERO) + s.closing_net
    return by_head, by_sub, unmapped, unmapped_n


def _node(h, totals: dict[str, Decimal], children: list[dict[str, Any]]) -> dict[str, Any]:
    net = totals.get(h.code, ZERO)
    dr, cr = split_net(net)
    return {"code": h.code, "label": h.label, "statement": h.statement, "nature": h.nature, "closing_net": money(net), "closing_debit": money(dr),
            "closing_credit": money(cr), "children": children}


async def head_totals(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID) -> dict[str, Any]:
    version = await svc.get_version(db, firm_id, version_id)
    ref = await facts.reference_of(db, version)
    scope_by_key = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id)}
    by_head, by_sub, unmapped, unmapped_n = _totals_by_head(await _entries(db, version.id), scope_by_key)
    tree = []
    for h in ref.top_heads():
        kids = [_node(c, by_sub, []) for c in sorted((x for x in ref.heads.values() if x.parent_code == h.code), key=lambda x: (x.sort, x.code))]
        if by_head.get(h.code) is None and not kids:
            continue
        if by_head.get(h.code) is None and all(Decimal(k["closing_net"]) == 0 for k in kids):
            continue
        tree.append(_node(h, by_head, [k for k in kids if k["closing_net"] != "0.00"]))
    bs = sum((v for c, v in by_head.items() if ref.heads[c].statement == "BS"), ZERO)
    pl = sum((v for c, v in by_head.items() if ref.heads[c].statement == "PL"), ZERO)
    tb_net = sum((s.closing_net for s in scope_by_key.values()), ZERO)
    return {"version_id": str(version.id), "heads": tree, "unmapped": {"closing_net": money(unmapped), "ledgers": unmapped_n},
            "balance_sheet_net": money(bs), "profit_loss_net": money(pl), "mapped_net": money(bs + pl), "trial_balance_net": money(tb_net),
            "ties_to_trial_balance": bs + pl + unmapped == tb_net}


# ----------------------------------------------------------------------------------- preview
def stages_needing_mapping() -> list[str]:
    from app.audit.registry_loader import ensure_loaded

    ensure_loaded()
    return sorted(s.key for s in registry.all_stages() if "mapping_version" in (s.requires or {}))


async def preview(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, changes: list[PreviewChange]) -> dict[str, Any]:
    """What the proposed changes would do, without saving anything."""
    version = await svc.get_version(db, firm_id, version_id)
    ref = await facts.reference_of(db, version)
    scope_by_key = {s.facts.key: s for s in await facts.snapshot_ledgers(db, version.snapshot_id)}
    entries = await _entries(db, version.id)
    by_id = {e.id: e for e in entries}
    closing = {k: abs(s.closing_net) for k, s in scope_by_key.items()}

    before_heads, _bs, before_unmapped, _n = _totals_by_head(entries, scope_by_key)
    after_state: dict[uuid.UUID, svc.EntryState] = {}
    moved, tag_changes, problems = [], [], []
    for ch in changes:
        e = by_id.get(ch.entry_id)
        if e is None:
            problems.append({"entry_id": str(ch.entry_id), "problems": [{"code": "NOT_FOUND", "field": "entry_id", "message": "Entry not in this version."}]})
            continue
        state = svc.state_of(e)
        res = apply_changes(state, EntryChanges(**ch.model_dump(exclude={"entry_id"}, exclude_unset=True)), ref, "manual", closing.get(e.ledger_key))
        if res.problems:
            problems.append({"entry_id": str(e.id), "problems": res.problems})
            continue
        after_state[e.id] = state
        bal = scope_by_key[e.ledger_key].closing_net if e.ledger_key in scope_by_key else ZERO
        if (e.head_code, e.subhead_code) != (state.head_code, state.subhead_code):
            moved.append({"entry_id": str(e.id), "ledger_key": e.ledger_key, "ledger_name": e.ledger_name, "from_head": e.head_code, "to_head": state.head_code,
                          "from_subhead": e.subhead_code, "to_subhead": state.subhead_code, "closing_net": money(bal)})
        added, removed = sorted(set(state.tags) - set(e.tags or [])), sorted(set(e.tags or []) - set(state.tags))
        if added or removed:
            tag_changes.append({"entry_id": str(e.id), "ledger_key": e.ledger_key, "added": added, "removed": removed})

    class _After:  # the entry as it would look, for the total calculation
        def __init__(self, e: MappingEntry, st: svc.EntryState | None):
            self.ledger_key, self.head_code, self.subhead_code = e.ledger_key, (st.head_code if st else e.head_code), (st.subhead_code if st else e.subhead_code)

    after_heads, _as, after_unmapped, _n2 = _totals_by_head([_After(e, after_state.get(e.id)) for e in entries], scope_by_key)  # type: ignore[arg-type]
    head_rows = []
    for code in sorted(set(before_heads) | set(after_heads)):
        b, a = before_heads.get(code, ZERO), after_heads.get(code, ZERO)
        if b != a:
            head_rows.append({"code": code, "label": ref.heads[code].label, "before_net": money(b), "after_net": money(a), "change_net": money(a - b)})

    changed_tags = {t for c in tag_changes for t in c["added"] + c["removed"]}
    used_by: dict[str, list[str]] = {}
    if changed_tags:
        for t in (await db.execute(select(TaxTag).where(TaxTag.rule_pack_id == version.rule_pack_id, TaxTag.code.in_(changed_tags)))).scalars():
            used_by[t.code] = list(t.used_by or [])
    stale = stages_needing_mapping() if (moved or tag_changes) else []
    return {
        "head_totals": head_rows, "unmapped_before": money(before_unmapped), "unmapped_after": money(after_unmapped), "ledgers_moved": moved,
        "tag_changes": tag_changes, "tag_modules": used_by, "stages_that_would_become_stale": stale, "problems": problems,
        "note": "Approval creates a new mapping version; stages that require a mapping are marked stale when it is approved.",
    }


# ----------------------------------------------------------------------------------- diff & change log
DIFF_FIELDS = ("head_code", "subhead_code", "tags", "party", "classification_basis", "current_portion_amount", "member_id", "override_note")


def _comparable(e: MappingEntry, name: str) -> Any:
    v = getattr(e, name)
    if name == "tags":
        return sorted(v or [])
    return str(v) if isinstance(v, (Decimal, uuid.UUID)) else v


async def diff(db: AsyncSession, firm_id: uuid.UUID, a_id: uuid.UUID, b_id: uuid.UUID) -> dict[str, Any]:
    a, b = await svc.get_version(db, firm_id, a_id), await svc.get_version(db, firm_id, b_id)
    if a.engagement_id != b.engagement_id:
        raise InvalidRequestError("Versions belong to different engagements")
    ea, eb = {e.ledger_key: e for e in await _entries(db, a.id)}, {e.ledger_key: e for e in await _entries(db, b.id)}
    changed = []
    for key in sorted(set(ea) & set(eb)):
        fields = [{"field": f, "from": _comparable(ea[key], f), "to": _comparable(eb[key], f)} for f in DIFF_FIELDS if _comparable(ea[key], f) != _comparable(eb[key], f)]
        if fields:
            changed.append({"ledger_key": key, "ledger_name": eb[key].ledger_name, "fields": fields})
    return {"a": str(a.id), "b": str(b.id), "added": [{"ledger_key": k, "ledger_name": eb[k].ledger_name} for k in sorted(set(eb) - set(ea))],
            "removed": [{"ledger_key": k, "ledger_name": ea[k].ledger_name} for k in sorted(set(ea) - set(eb))], "changed": changed}


async def change_log(db: AsyncSession, firm_id: uuid.UUID, version_id: uuid.UUID, ledger_key: str | None, limit: int, offset: int) -> dict[str, Any]:
    version = await svc.get_version(db, firm_id, version_id)
    q = select(MappingChange).where(MappingChange.mapping_version_id == version.id)
    if ledger_key:
        q = q.where(MappingChange.ledger_key == ledger_key.strip().lower())
    rows = (await db.execute(q.order_by(MappingChange.at, MappingChange.id))).scalars().all()
    items = [{"ledger_key": c.ledger_key, "field": c.field, "old_value": c.old_value, "new_value": c.new_value, "source": c.source,
              "suggestion_id": str(c.suggestion_id) if c.suggestion_id else None, "actor_id": str(c.actor_id) if c.actor_id else None, "at": c.at.isoformat()}
             for c in rows[offset: offset + limit]]
    return {"items": items, "total": len(rows), "limit": limit, "offset": offset}
