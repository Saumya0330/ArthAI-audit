"""Read-only access to the mapping version PINNED by an audit run - ``ctx.mapping`` (M5 section 6.8).

This is the ONLY way M6-M11 read mapping (never the ``mapping_entry`` table). Entries are keyed by ledger
``name_key``; the ledger ids returned are those of the run's snapshot (joined on ``name_key``). The
entries are loaded once, on first use, through the rule's read-only session.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.canonical import Ledger
from app.models.mapping import MappingEntry


@dataclass(frozen=True)
class MappedLedger:
    ledger_key: str
    ledger_id: uuid.UUID | None  # None when the ledger is not in the run's snapshot
    head_code: str | None
    subhead_code: str | None
    tags: tuple[str, ...]
    party: dict[str, Any] | None
    member_id: uuid.UUID | None
    classification_basis: str | None
    current_portion_amount: Decimal | None


class MappingView:
    def __init__(self, db: AsyncSession, mapping_version_id: uuid.UUID, snapshot_id: uuid.UUID):
        self._db, self.mapping_version_id, self._snapshot_id = db, mapping_version_id, snapshot_id
        self._entries: dict[str, MappedLedger] | None = None

    async def _load(self) -> dict[str, MappedLedger]:
        if self._entries is None:
            ids = {l.name_key: l.id for l in (await self._db.execute(select(Ledger).where(Ledger.snapshot_id == self._snapshot_id))).scalars()}
            rows = (await self._db.execute(select(MappingEntry).where(MappingEntry.mapping_version_id == self.mapping_version_id).order_by(MappingEntry.ledger_key))).scalars()
            self._entries = {e.ledger_key: MappedLedger(e.ledger_key, ids.get(e.ledger_key), e.head_code, e.subhead_code, tuple(e.tags or ()), e.party,
                                                        e.member_id, e.classification_basis, e.current_portion_amount) for e in rows}
        return self._entries

    async def entry_of(self, ledger_key: str) -> MappedLedger | None:
        return (await self._load()).get(ledger_key)

    async def head_of(self, ledger_key: str) -> str | None:
        e = await self.entry_of(ledger_key)
        return e.head_code if e else None

    async def tags_of(self, ledger_key: str) -> tuple[str, ...]:
        e = await self.entry_of(ledger_key)
        return e.tags if e else ()

    async def party_of(self, ledger_key: str) -> dict[str, Any] | None:
        e = await self.entry_of(ledger_key)
        return e.party if e else None

    async def ledgers_with_tag(self, tag: str) -> list[uuid.UUID]:
        return [e.ledger_id for e in (await self._load()).values() if tag in e.tags and e.ledger_id is not None]

    async def ledgers_under_head(self, code: str, include_subheads: bool = True) -> list[uuid.UUID]:
        out = []
        for e in (await self._load()).values():
            hit = e.head_code == code or (include_subheads and e.subhead_code == code)
            if hit and e.ledger_id is not None:
                out.append(e.ledger_id)
        return out

    async def entries(self) -> list[MappedLedger]:
        return list((await self._load()).values())
