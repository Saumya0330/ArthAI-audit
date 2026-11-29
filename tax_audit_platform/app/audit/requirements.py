"""Stage ``requires`` checkers (M3 §6.1). Each kind maps to a checker returning human-readable
reasons it is NOT met (empty list = satisfied). Later modules register theirs:

    @register_requirement("mapping_version")      # M5
    @register_requirement("portal_files")         # M9 / M10

A kind with no checker is reported as unmet ("not available yet") rather than silently passing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenancy import Engagement


@dataclass
class RequirementEnv:
    db: AsyncSession
    engagement: Engagement
    pack_param_keys: set[str]  # keys defined by the pinned pack(s)
    frozen_inputs: dict[str, Any]  # what the run would freeze


Checker = Callable[[RequirementEnv, Any], Awaitable[list[Any]]]  # reasons: text, or (code_suffix, text)
_CHECKERS: dict[str, Checker] = {}


def register_requirement(kind: str):
    def deco(fn: Checker) -> Checker:
        _CHECKERS[kind] = fn
        return fn

    return deco


@register_requirement("params")
async def _params(env: RequirementEnv, wanted: Any) -> list[str]:
    missing = sorted(set(wanted) - env.pack_param_keys)
    return [f"parameter '{k}' is not defined in the rule pack" for k in missing]


@register_requirement("inputs")
async def _inputs(env: RequirementEnv, wanted: Any) -> list[str]:
    have = env.frozen_inputs["values"]
    return [f"input '{k}' has no value" for k in sorted(set(wanted)) if k not in have]


async def check(env: RequirementEnv, kind: str, wanted: Any) -> list[str]:
    checker = _CHECKERS.get(kind)
    if checker is None:
        return [f"requirement '{kind}' cannot be checked yet (its module is not installed)"]
    return await checker(env, wanted)
