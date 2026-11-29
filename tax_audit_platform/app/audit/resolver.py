"""Parameter freezing and resolution (M3 §5.5, C1, C4).

At run start the pack parameters relevant to the engagement's FY window are FROZEN into the run
(``audit_run.params_resolved``). Rules then read from that frozen copy only, so a run never depends
on the live pack tables again.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Iterable

from app.audit import values
from app.models.audit_framework import RuleParam


class ParamError(Exception):
    """Base class for resolver errors (these are programming/configuration errors, not data errors)."""


class ParamNotDefined(ParamError):
    """No value is effective on the requested date (a gap in the pack)."""


class ParamScopeError(ParamError):
    """``get`` used on a transaction_date key, or ``get_on`` on an fy key."""


class UndeclaredParam(ParamError):
    """A rule read a parameter it did not declare."""


def freeze_params(
    rows: Iterable[RuleParam], pack_labels: list[dict[str, str]], fy_start: date, fy_end: date
) -> dict[str, Any]:
    """Collapse parameter rows (possibly from several packs) into the frozen run structure."""
    params: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    for r in sorted(rows, key=lambda r: (r.key, r.effective_from)):
        if r.effective_to is not None and r.effective_to < fy_start:
            continue
        if r.effective_from > fy_end:
            continue
        entry = params.setdefault(r.key, {
            "type": r.type, "scope": r.scope, "verify_status": r.verify_status,
            "citations": [], "windows": [],
        })
        origin = str(r.rule_pack_id)
        if sources.setdefault(r.key, origin) != origin:
            raise ParamError(f"parameter key '{r.key}' is defined by two packs in one run")
        entry["windows"].append({
            "from": r.effective_from.isoformat(),
            "to": r.effective_to.isoformat() if r.effective_to else None,
            "value": r.value,
        })
        for c in r.citations:
            if c not in entry["citations"]:
                entry["citations"].append(c)
        if r.verify_status == "unverified":
            entry["verify_status"] = "unverified"
    return {"packs": pack_labels, "params": params}


class ParamResolver:
    """Read-only typed access to a frozen parameter set. Records every key it serves."""

    def __init__(self, frozen: dict[str, Any], fy_end: date, allowed: set[str] | None = None):
        self._params: dict[str, dict[str, Any]] = frozen["params"]
        self._fy_end = fy_end
        self._allowed = allowed
        self.served: dict[str, Any] = {}

    # -- access ------------------------------------------------------------------------------
    def restricted(self, allowed: Iterable[str]) -> "ParamResolver":
        """A resolver limited to the keys a rule declared (undeclared access raises)."""
        return ParamResolver({"params": self._params}, self._fy_end, set(allowed))

    def _entry(self, key: str) -> dict[str, Any]:
        if self._allowed is not None and key not in self._allowed:
            raise UndeclaredParam(f"parameter '{key}' was not declared by this rule")
        try:
            return self._params[key]
        except KeyError:
            raise ParamNotDefined(f"parameter '{key}' is not in the pinned rule pack") from None

    def _value_on(self, key: str, on: date) -> Any:
        entry = self._entry(key)
        for w in entry["windows"]:
            start = date.fromisoformat(w["from"])
            end = date.fromisoformat(w["to"]) if w["to"] else None
            if start <= on and (end is None or on <= end):
                return w["value"], entry["type"]
        raise ParamNotDefined(f"parameter '{key}' has no value effective on {on}")

    def get(self, key: str) -> Any:
        """Value for an ``fy``-scoped key (effective on the engagement's FY end)."""
        entry = self._entry(key)
        if entry["scope"] != "fy":
            raise ParamScopeError(f"'{key}' is transaction_date-scoped: use get_on(key, date)")
        stored, type_ = self._value_on(key, self._fy_end)
        self.served[key] = stored
        return values.typed(type_, stored)

    def get_on(self, key: str, on: date) -> Any:
        """Value for a ``transaction_date``-scoped key on a given transaction date."""
        entry = self._entry(key)
        if entry["scope"] != "transaction_date":
            raise ParamScopeError(f"'{key}' is fy-scoped: use get(key)")
        stored, type_ = self._value_on(key, on)
        self.served.setdefault(key, {})[on.isoformat()] = stored
        return values.typed(type_, stored)

    # -- introspection -----------------------------------------------------------------------
    def keys(self) -> list[str]:
        return sorted(self._params)

    def has(self, key: str) -> bool:
        return key in self._params
