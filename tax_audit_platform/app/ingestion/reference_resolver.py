"""Reference resolution: name → UUID maps and parent-before-child ordering.

Strict resolution order (see plan §6.4) — enforced by the order in which
``canonical_loader`` calls the loaders:

    groups → ledgers → voucher types → cost centres → stock items → vouchers
    (voucher_type, party ledger) → voucher lines (ledger, cost centre) → inventory lines (stock)

This module is pure (no DB access) so it is cheap to unit-test.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.ingestion.normalizers import normalize_name_key


@dataclass
class ReferenceMaps:
    """``name_key → uuid`` maps filled by the loaders, consumed by later loaders."""

    groups: dict[str, uuid.UUID] = field(default_factory=dict)
    group_nature: dict[uuid.UUID, str | None] = field(default_factory=dict)
    ledgers: dict[str, uuid.UUID] = field(default_factory=dict)
    voucher_types: dict[str, uuid.UUID] = field(default_factory=dict)
    cost_centres: dict[str, uuid.UUID] = field(default_factory=dict)
    stock_items: dict[str, uuid.UUID] = field(default_factory=dict)

    @staticmethod
    def _lookup(mapping: dict[str, uuid.UUID], name: str | None) -> uuid.UUID | None:
        if not name or not str(name).strip():
            return None
        return mapping.get(normalize_name_key(str(name)))

    def group(self, name: str | None) -> uuid.UUID | None:
        return self._lookup(self.groups, name)

    def ledger(self, name: str | None) -> uuid.UUID | None:
        return self._lookup(self.ledgers, name)

    def voucher_type(self, name: str | None) -> uuid.UUID | None:
        return self._lookup(self.voucher_types, name)

    def cost_centre(self, name: str | None) -> uuid.UUID | None:
        return self._lookup(self.cost_centres, name)

    def stock_item(self, name: str | None) -> uuid.UUID | None:
        return self._lookup(self.stock_items, name)


MISSING_PARENT = "missing_parent"
CYCLE = "cycle"
PARENT_FAILED = "parent_failed"


def order_hierarchy(parents: dict[str, str | None]) -> tuple[list[str], dict[str, str]]:
    """
    Order a parent/child forest so every parent precedes its children.

    ``parents`` maps node key → parent key (None = root).
    Returns ``(ordered_keys, errors)``. ``errors`` maps a node that cannot be loaded to why:
    ``missing_parent`` (its parent is not defined), ``cycle`` (it is part of a loop) or
    ``parent_failed`` (it hangs below a bad node). Ordered keys are sorted by depth and then
    by key, so the result is deterministic.
    """
    depth: dict[str, int] = {}
    errors: dict[str, str] = {}

    for start in parents:
        if start in depth or start in errors:
            continue

        path: list[str] = []
        index_on_path: dict[str, int] = {}
        node: str | None = start
        while True:
            if node is None:  # walked off the top: path[-1] is a root
                _assign(path, depth, root_depth=0)
                break
            if node in depth:  # joined an already-resolved chain
                _assign(path, depth, root_depth=depth[node] + 1)
                break
            if node in errors:  # joined an already-failed chain
                errors.update({k: PARENT_FAILED for k in path})
                break
            if node in index_on_path:  # loop detected
                loop_from = index_on_path[node]
                for i, key in enumerate(path):
                    errors[key] = CYCLE if i >= loop_from else PARENT_FAILED
                break
            if node not in parents:  # parent name never defined
                errors.update({k: PARENT_FAILED for k in path})
                errors[path[-1]] = MISSING_PARENT
                break
            index_on_path[node] = len(path)
            path.append(node)
            node = parents[node]

    ordered = sorted(depth, key=lambda k: (depth[k], k))
    return ordered, errors


def _assign(path: list[str], depth: dict[str, int], root_depth: int) -> None:
    """``path`` runs child → … → nearest-to-root; give the last element ``root_depth``."""
    for offset, key in enumerate(reversed(path)):
        depth[key] = root_depth + offset


def inherit_nature(
    key: str,
    parents: dict[str, str | None],
    own_nature: dict[str, str | None],
) -> str | None:
    """Nature of the nearest ancestor-or-self that has one (None if the chain has none)."""
    seen: set[str] = set()
    node: str | None = key
    while node is not None and node not in seen:
        if own_nature.get(node):
            return own_nature[node]
        seen.add(node)
        node = parents.get(node)
    return None
