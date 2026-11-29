"""Client lookup provider interface (M2 §6.5, decision U3).

Only ``ManualProvider`` exists: PAN/GSTIN lookup is manual entry + offline validation. A future
vendor implementation must cache per firm, never auto-save (results pre-fill a form the user
confirms) and set ``client.lookup_source = "provider:<name>"``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from app.config import settings


@dataclass
class LookupResult:
    found: bool
    provider: str
    legal_name: str | None = None
    trade_name: str | None = None
    constitution_text: str | None = None
    registrations: list[dict[str, Any]] = field(default_factory=list)
    fetched_at: datetime | None = None
    raw_ref: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """``found=false`` responses stay minimal (contract: ``{"found": false, "provider": "manual"}``)."""
        if not self.found:
            return {"found": False, "provider": self.provider}
        return {
            "found": True, "provider": self.provider, "legal_name": self.legal_name,
            "trade_name": self.trade_name, "constitution_text": self.constitution_text,
            "registrations": self.registrations,
            "fetched_at": self.fetched_at.isoformat() if self.fetched_at else None,
            "raw_ref": self.raw_ref,
        }


class ClientLookupProvider(Protocol):
    name: str

    def lookup_by_pan(self, pan: str) -> LookupResult: ...

    def lookup_by_gstin(self, gstin: str) -> LookupResult: ...


class ManualProvider:
    name = "manual"

    def lookup_by_pan(self, pan: str) -> LookupResult:
        return LookupResult(found=False, provider=self.name)

    def lookup_by_gstin(self, gstin: str) -> LookupResult:
        return LookupResult(found=False, provider=self.name)


_PROVIDERS: dict[str, type] = {"manual": ManualProvider}


def get_lookup_provider() -> ClientLookupProvider:
    """Select by ``AUDIT_CLIENT_LOOKUP_PROVIDER`` (default ``manual``). Register new vendors in ``_PROVIDERS``."""
    try:
        return _PROVIDERS[settings.client_lookup_provider]()
    except KeyError:
        raise RuntimeError(f"Unknown client lookup provider '{settings.client_lookup_provider}'") from None
