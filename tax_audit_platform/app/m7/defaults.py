"""Derived defaults of the M7 inputs and the reader of the unusual-combination catalogue (M7 sections 5, 6.3)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit.inputs import register_input_default
from app.config import settings
from app.models.tenancy import Engagement

FALLBACK_HIGH_VALUE = "500000.00"


@register_input_default("m7.books_close_date")
async def books_close_default(db: AsyncSession, engagement: Engagement) -> Any:
    """The financial year end: entries recorded after it are post-closing."""
    return engagement.fy_end.isoformat()


@register_input_default("m7.high_value_threshold")
async def high_value_default(db: AsyncSession, engagement: Engagement) -> Any:
    entered = (await inputs_mod.current_values(db, engagement.id)).get("materiality.performance")
    if entered is not None and entered.value not in (None, "") and Decimal(str(entered.value)) > 0:
        return str(entered.value)
    return FALLBACK_HIGH_VALUE


# ----------------------------------------------------------------------------------- combinations catalogue
@dataclass(frozen=True)
class Selector:
    heads: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()

    def matches(self, head: str | None, tags: frozenset[str]) -> bool:
        for h in self.heads:
            if head and (head.startswith(h[:-1]) if h.endswith("*") else head == h):
                return True
        return bool(tags & set(self.tags))


@dataclass(frozen=True)
class Combination:
    code: str
    description: str
    debit: Selector
    credit: Selector


def combinations_path() -> Path:
    return Path(settings.rules_path) / "jet" / "combinations.yaml"


def load_combinations() -> list[Combination]:
    path = combinations_path()
    if not path.exists():
        return []
    out = []
    for e in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("combinations", []):
        sel = lambda d: Selector(tuple(d.get("heads") or ()), tuple(d.get("tags") or ()))  # noqa: E731
        out.append(Combination(e["code"], e["description"], sel(e["debit"]), sel(e["credit"])))
    return out
