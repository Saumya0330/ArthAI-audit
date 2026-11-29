"""Stage and rule registry (M3 §6). Modules register at import time; ``registry_loader`` imports
every module's registrations from one place so the registry is complete at API/worker start.

Rules are Python classes/functions; PARAMETERS are data (rule packs). A rule never writes to the DB.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Iterable

from app.audit import enums

if TYPE_CHECKING:  # pragma: no cover
    from app.audit.context import FindingDraft, RuleContext, StageContext


class RegistryError(Exception):
    """Misconfigured registry (duplicate id, unknown stage, dependency cycle...)."""


class UnknownStage(RegistryError):
    pass


RuleFn = Callable[["RuleContext"], Awaitable[list["FindingDraft"]]]
StageRunner = Callable[["StageContext"], Awaitable[None]]


@dataclass(frozen=True)
class RuleDef:
    rule_id: str
    version: str
    stage: str
    title: str
    run: RuleFn
    description: str = ""
    citations: tuple[str, ...] = ()
    params: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    mapping_refs: tuple[str, ...] = ()
    review_status: str = "draft"
    default_severity: str = "medium"


@dataclass(frozen=True)
class StageDef:
    key: str
    module: str
    title: str
    description: str = ""
    depends_on: tuple[str, ...] = ()
    optional_depends_on: tuple[str, ...] = ()
    requires: dict[str, Any] = field(default_factory=dict)  # mapping_version / inputs / portal_files / params
    runner: StageRunner | None = None  # None = run every rule of the stage in rule-id order
    output_tables: tuple[str, ...] = ()
    extra_packs: tuple[str, ...] = ()  # overlay packs merged into the run (e.g. "selftest")
    serialize_outputs: Callable[..., Awaitable[Any]] | None = None


_STAGES: dict[str, StageDef] = {}
_RULES: dict[str, RuleDef] = {}


# ------------------------------------------------------------------------------ registration
def define_stage(**meta: Any) -> StageDef:
    stage = StageDef(
        depends_on=tuple(meta.pop("depends_on", ())),
        optional_depends_on=tuple(meta.pop("optional_depends_on", ())),
        output_tables=tuple(meta.pop("output_tables", ())),
        extra_packs=tuple(meta.pop("extra_packs", ())),
        **meta,
    )
    if stage.key in _STAGES:
        raise RegistryError(f"duplicate stage '{stage.key}'")
    _STAGES[stage.key] = stage
    return stage


def register_stage(**meta: Any):
    """Decorator form: the decorated coroutine becomes the stage runner (custom stages)."""

    def deco(runner: StageRunner) -> StageRunner:
        define_stage(runner=runner, **meta)
        return runner

    return deco


def register_rule(
    *, rule_id: str, version: str, stage: str, title: str, description: str = "",
    citations: Iterable[str] = (), params: Iterable[str] = (), inputs: Iterable[str] = (),
    mapping_refs: Iterable[str] = (), review_status: str = "draft", default_severity: str = "medium",
):
    """Decorator for ``async def run(ctx) -> list[FindingDraft]``."""
    if review_status not in enums.REVIEW_STATUSES:
        raise RegistryError(f"rule {rule_id}: bad review_status '{review_status}'")
    if default_severity not in enums.SEVERITIES:
        raise RegistryError(f"rule {rule_id}: bad default_severity '{default_severity}'")

    def deco(fn: RuleFn) -> RuleFn:
        if rule_id in _RULES:
            raise RegistryError(f"duplicate rule_id '{rule_id}'")
        _RULES[rule_id] = RuleDef(
            rule_id=rule_id, version=version, stage=stage, title=title, run=fn, description=description,
            citations=tuple(citations), params=tuple(params), inputs=tuple(inputs),
            mapping_refs=tuple(mapping_refs), review_status=review_status, default_severity=default_severity,
        )
        return fn

    return deco


# ------------------------------------------------------------------------------ lookup
def get_stage(key: str) -> StageDef:
    try:
        return _STAGES[key]
    except KeyError:
        raise UnknownStage(f"unknown stage '{key}'") from None


def all_stages() -> list[StageDef]:
    return [_STAGES[k] for k in sorted(_STAGES)]


def all_rules(stage: str | None = None, module: str | None = None) -> list[RuleDef]:
    rules = [r for r in _RULES.values() if (stage is None or r.stage == stage)]
    if module is not None:
        rules = [r for r in rules if _STAGES.get(r.stage) and _STAGES[r.stage].module == module]
    return sorted(rules, key=lambda r: r.rule_id)


def rules_for_stage(stage_key: str) -> list[RuleDef]:
    return all_rules(stage=stage_key)


def stage_param_keys(stage_key: str) -> set[str]:
    """Parameter keys the stage's rules declare + the stage's own ``requires.params``."""
    keys = {k for r in rules_for_stage(stage_key) for k in r.params}
    keys |= set(get_stage(stage_key).requires.get("params", ()))
    return keys


def stage_input_keys(stage_key: str) -> set[str]:
    keys = {k for r in rules_for_stage(stage_key) for k in r.inputs}
    keys |= set(get_stage(stage_key).requires.get("inputs", ()))
    return keys


# ------------------------------------------------------------------------------ validation / planning
def validate_registry() -> None:
    """Fail loudly on dangling references and dependency cycles (also called by tests)."""
    for s in _STAGES.values():
        for dep in (*s.depends_on, *s.optional_depends_on):
            if dep not in _STAGES:
                raise RegistryError(f"stage '{s.key}' depends on unknown stage '{dep}'")
    for r in _RULES.values():
        if r.stage not in _STAGES:
            raise RegistryError(f"rule '{r.rule_id}' belongs to unknown stage '{r.stage}'")
    topological_order(list(_STAGES))  # raises on cycles


def topological_order(keys: Iterable[str]) -> list[str]:
    """Dependency-first order over ``keys`` (only edges between the given keys count)."""
    wanted = set(keys)
    order: list[str] = []
    state: dict[str, int] = {}  # 1 visiting, 2 done

    def visit(k: str, trail: tuple[str, ...]) -> None:
        if state.get(k) == 2:
            return
        if state.get(k) == 1:
            raise RegistryError("stage dependency cycle: " + " -> ".join((*trail, k)))
        state[k] = 1
        for dep in sorted(get_stage(k).depends_on):
            if dep in wanted:
                visit(dep, (*trail, k))
        state[k] = 2
        order.append(k)

    for k in sorted(wanted):
        visit(k, ())
    return order


def with_dependencies(requested: Iterable[str]) -> list[str]:
    """``requested`` plus all transitive hard dependencies, dependency-first."""
    seen: set[str] = set()
    stack = list(requested)
    while stack:
        k = stack.pop()
        if k in seen:
            continue
        seen.add(k)
        stack.extend(get_stage(k).depends_on)
    return topological_order(seen)


def clear_registry_for_tests() -> tuple[dict, dict]:
    """Snapshot + clear (tests restore with ``restore_registry``)."""
    saved = (dict(_STAGES), dict(_RULES))
    _STAGES.clear()
    _RULES.clear()
    return saved


def restore_registry(saved: tuple[dict, dict]) -> None:
    _STAGES.clear()
    _RULES.clear()
    _STAGES.update(saved[0])
    _RULES.update(saved[1])
