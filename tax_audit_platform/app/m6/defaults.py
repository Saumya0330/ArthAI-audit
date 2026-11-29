"""Derived defaults of the M6 engagement inputs and the holiday calendar reader (M6 sections 4.2, 9).

* ``m6.large_txn_threshold`` defaults to performance materiality when entered, else 500000.00.
* The three keyword tables default to ``rules/scrutiny/keywords.yaml``.
* Holidays come from ``rules/calendars/india/<year>.yaml`` plus the engagement's ``m6.additional_holidays``.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit import values
from app.audit.inputs import register_input_default
from app.config import settings
from app.models.tenancy import Engagement

FALLBACK_LARGE_TXN = "500000.00"
_TABLES = {  # input key -> (keywords.yaml key, column name)
    "m6.generic_narrations": ("generic_narrations", "phrase"),
    "m6.personal_keywords": ("personal_keywords", "keyword"),
    "m6.capital_keywords": ("capital_keywords", "keyword"),
}


def rules_dir() -> Path:
    return Path(settings.rules_path)


def keyword_defaults() -> dict[str, list[str]]:
    path = rules_dir() / "scrutiny" / "keywords.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


def _table(key: str) -> Any:
    yaml_key, column = _TABLES[key]
    rows = [{column: w} for w in keyword_defaults().get(yaml_key, [])]
    return values.canonical("table", rows, columns=[{"name": column, "type": "text"}])


for _key in _TABLES:
    def _make(key: str):
        @register_input_default(key)
        async def _default(db: AsyncSession, engagement: Engagement) -> Any:
            return _table(key)

        return _default

    _make(_key)


@register_input_default("m6.large_txn_threshold")
async def large_txn_default(db: AsyncSession, engagement: Engagement) -> Any:
    current = await inputs_mod.current_values(db, engagement.id)
    entered = current.get("materiality.performance")
    if entered is not None and entered.value not in (None, "") and Decimal(str(entered.value)) > 0:
        return str(entered.value)
    return FALLBACK_LARGE_TXN


# ----------------------------------------------------------------------------------- calendar
def calendar_for(year: int) -> dict[str, Any] | None:
    path = rules_dir() / "calendars" / "india" / f"{year}.yaml"
    if not path.exists():
        return None
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {"year": raw["year"], "source": raw.get("source"),
            "holidays": [{"date": h["date"].isoformat() if isinstance(h["date"], date) else str(h["date"]), "description": h["description"]}
                         for h in raw.get("holidays", [])]}


def holiday_map(years: set[int], additional: list[dict[str, Any]]) -> dict[date, str]:
    """``{date: description}`` for the national holidays of the given years plus the auditor's additional holidays."""
    out: dict[date, str] = {}
    for y in sorted(years):
        cal = calendar_for(y)
        for h in (cal or {}).get("holidays", []):
            out[date.fromisoformat(h["date"])] = h["description"]
    for row in additional:
        out[row["date"]] = row["description"]
    return out
