"""Engagement inputs for runs (M3 §9.4, §9.6): freezing, digests, derived defaults, digest providers.

Inputs are typed, auditor-entered facts the books do not contain. A run freezes the CURRENT value
(or the definition default) of every input so the run is reproducible; staleness compares digests of
the keys a stage declares.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.canon import digest, jsonable
from app.models.audit_framework import EngagementInputValue, InputDefinition, RulePack
from app.models.onboarding import EngagementMember, EngagementProfile
from app.models.tenancy import Client, Engagement

DERIVED = "$derived"

# key -> async fn(db, engagement) -> canonical value or None.  (e.g. M4 'prior_year.source')
_DERIVED_DEFAULTS: dict[str, Callable[[AsyncSession, Engagement], Awaitable[Any]]] = {}


def register_input_default(key: str):
    """Decorator: the owning module computes the default of an input whose definition says ``$derived``."""

    def deco(fn):
        _DERIVED_DEFAULTS[key] = fn
        return fn

    return deco


async def derived_default(db: AsyncSession, engagement: Engagement, key: str) -> Any:
    """Value of a ``$derived`` default (None when no module computes it / it has no value)."""
    fn = _DERIVED_DEFAULTS.get(key)
    return await fn(db, engagement) if fn else None


@dataclass(frozen=True)
class DigestProvider:
    name: str
    stages: tuple[str, ...]
    fn: Callable[[AsyncSession, Engagement], Awaitable[Any]]  # returns a deterministic JSON-able structure


_PROVIDERS: dict[str, DigestProvider] = {}


def register_digest_provider(name: str, stages: list[str] | tuple[str, ...]):
    """Decorator for engagement-level data that rules depend on but that is not an input
    (audit adjustments, portal files, match decisions, 3CD clause edits). The function returns the
    FROZEN copy (JSON-able, deterministic); its digest drives ``INPUTS_CHANGED`` staleness."""

    def deco(fn):
        _PROVIDERS[name] = DigestProvider(name, tuple(stages), fn)
        return fn

    return deco


def providers_for_stage(stage_key: str) -> list[DigestProvider]:
    return [p for p in _PROVIDERS.values() if stage_key in p.stages]


def clear_extensions_for_tests() -> tuple[dict, dict]:
    saved = (dict(_DERIVED_DEFAULTS), dict(_PROVIDERS))
    _DERIVED_DEFAULTS.clear()
    _PROVIDERS.clear()
    return saved


def restore_extensions(saved: tuple[dict, dict]) -> None:
    _DERIVED_DEFAULTS.clear()
    _DERIVED_DEFAULTS.update(saved[0])
    _PROVIDERS.clear()
    _PROVIDERS.update(saved[1])


# --------------------------------------------------------------------------------------- freezing
async def definitions_for(db: AsyncSession, pack_ids: list[uuid.UUID]) -> dict[str, InputDefinition]:
    rows = (await db.execute(select(InputDefinition).where(InputDefinition.rule_pack_id.in_(pack_ids)))).scalars().all()
    return {d.key: d for d in rows}


async def current_values(db: AsyncSession, engagement_id: uuid.UUID) -> dict[str, EngagementInputValue]:
    rows = (
        await db.execute(
            select(EngagementInputValue).where(
                EngagementInputValue.engagement_id == engagement_id, EngagementInputValue.is_current.is_(True)
            )
        )
    ).scalars().all()
    return {r.key: r for r in rows}


async def freeze_inputs(
    db: AsyncSession, engagement: Engagement, pack_ids: list[uuid.UUID], *, include_facts: bool = True
) -> dict[str, Any]:
    """Frozen inputs: ``{"values": {key: {type, value, file_id, source}}, "providers": {name: frozen}, "facts": ...}``."""
    defs = await definitions_for(db, pack_ids)
    current = await current_values(db, engagement.id)

    values: dict[str, dict[str, Any]] = {}
    for key in sorted(set(defs) | set(current)):
        d = defs.get(key)
        cur = current.get(key)
        if cur is not None:
            values[key] = {"type": d.type if d else "text", "value": cur.value,
                           "file_id": str(cur.file_id) if cur.file_id else None, "source": "entered"}
        elif d is not None and d.default is not None:
            if d.default == DERIVED:
                derived = await derived_default(db, engagement, key)
                if derived is None:
                    continue
                values[key] = {"type": d.type, "value": derived, "file_id": None, "source": "derived"}
            else:
                values[key] = {"type": d.type, "value": d.default, "file_id": None, "source": "default"}

    providers: dict[str, Any] = {}
    for name in sorted(_PROVIDERS):
        providers[name] = jsonable(await _PROVIDERS[name].fn(db, engagement))

    frozen: dict[str, Any] = {"values": values, "providers": providers}
    if include_facts:
        frozen["facts"] = await freeze_facts(db, engagement)
    return jsonable(frozen)


async def freeze_facts(db: AsyncSession, engagement: Engagement) -> dict[str, Any]:
    """M2 facts rules may read (profile, members, constitution) frozen with the run."""
    client = await db.get(Client, engagement.client_id)
    profile = await db.get(EngagementProfile, engagement.id)
    members = (
        await db.execute(
            select(EngagementMember).where(EngagementMember.engagement_id == engagement.id)
            .order_by(EngagementMember.created_at, EngagementMember.id)
        )
    ).scalars().all()
    profile_dict = {} if profile is None else {
        c: getattr(profile, c) for c in (
            "activity_type", "profession_category", "cash_receipts_within_limit", "cash_payments_within_limit",
            "presumptive_scheme", "declared_profit_below_presumptive", "sec_44ad4_applicable",
            "income_exceeds_basic_exemption", "audited_under_other_law", "other_law_name",
            "other_audit_report_date", "tax_regime_opted", "declared_turnover", "declared_gross_receipts",
        )
    }
    return {
        "constitution": client.constitution if client else None,
        "profile": profile_dict,
        "members": [
            {"name": m.name, "pan": m.pan, "role": m.role, "profit_share_pct": m.profit_share_pct,
             "is_working_partner": m.is_working_partner,
             "capital_interest_rate_per_deed": m.capital_interest_rate_per_deed,
             "capital_ledger_name": m.capital_ledger_name, "joined_on": m.joined_on, "left_on": m.left_on}
            for m in members
        ],
    }


def inputs_digest(frozen: dict[str, Any]) -> str:
    """Digest of values + providers (facts are frozen for reproducibility but are not inputs)."""
    return digest({
        "values": {k: (v["type"], v["value"], v["file_id"]) for k, v in frozen["values"].items()},
        "providers": frozen["providers"],
    })


def restricted_digest(frozen: dict[str, Any], keys: set[str], stage_key: str) -> str:
    """Digest of only the input keys a stage declares + the providers that list the stage."""
    names = {p.name for p in providers_for_stage(stage_key)}
    return digest({
        "values": {k: (v["type"], v["value"], v["file_id"]) for k, v in frozen["values"].items() if k in keys},
        "providers": {n: frozen["providers"].get(n) for n in sorted(names)},
    })


async def latest_pack_ids(db: AsyncSession, pack_id: str) -> list[uuid.UUID]:
    rows = (await db.execute(select(RulePack.id).where(RulePack.pack_id == pack_id))).scalars().all()
    return list(rows)
