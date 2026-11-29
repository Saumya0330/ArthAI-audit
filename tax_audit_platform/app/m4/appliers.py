"""M4 suggestion applier: ``py_ledger_link`` appends one row to the engagement input
``prior_year.ledger_links`` through the normal input service (M3 section 9.7; master C8: a human accepts)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.appliers import register_applier
from app.m4.prior_year import link_rows
from app.models.audit_framework import Suggestion
from app.services import input_service

KEY = "prior_year.ledger_links"


@register_applier("py_ledger_link")
class PyLedgerLinkApplier:
    def validate(self, payload: dict[str, Any]) -> list[dict[str, str]]:
        return [{"code": "FIELD_REQUIRED", "field": f, "message": f"'{f}' is required."}
                for f in ("py_ledger_name", "cy_ledger_name")
                if not isinstance(payload.get(f), str) or not payload[f].strip()]

    async def apply(self, db: AsyncSession, suggestion: Suggestion, payload: dict[str, Any]) -> str:
        rows = (await input_service.list_inputs(db, suggestion.firm_id, suggestion.engagement_id))["items"]
        current = link_rows(next((i["value"] for i in rows if i["key"] == KEY), None))
        new = {"py_ledger_name": payload["py_ledger_name"].strip(), "cy_ledger_name": payload["cy_ledger_name"].strip()}
        if new not in current:
            await input_service.put_input(db, suggestion.firm_id, suggestion.engagement_id, KEY, value=[*current, new],
                                          note="Added from an accepted suggestion.", commit=False)
        return f"input:{KEY}"
