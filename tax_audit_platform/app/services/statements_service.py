"""Read service for the financial statements of a run (M8 section 8). The single source M11 (Form 3CD) and M12 (reports) read figures from;
it returns what the stage stored and never recomputes."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.m8 import M8Note, M8StatementLine, M8TieOut
from app.services import audit_run_service
from app.services.errors import NotFoundError


PROVISIONAL = "Provisional: depreciation roll-forward (M11) is pending; the depreciation charge, profit and fixed-asset note are as per books."


def _s(x) -> str | None:
    return None if x is None else str(x)


def line_view(r: M8StatementLine, numbers: dict[str, int | None]) -> dict[str, Any]:
    return {"line_code": r.line_code, "label": r.label, "level": r.level, "statement": r.statement, "note_ref": r.note_ref, "note_no": numbers.get(r.note_ref),
            "current": _s(r.current_amount), "previous": _s(r.previous_amount), "current_rounded": _s(r.current_rounded), "previous_rounded": _s(r.previous_rounded),
            "is_total": r.is_total}


def note_view(n: M8Note) -> dict[str, Any]:
    return {"note_code": n.note_code, "note_no": n.note_no, "title": n.title, "content": n.content, "text": n.text, "suppressed": n.suppressed,
            "suppression_reason": n.suppression_reason}


async def _lines(db: AsyncSession, run_id: uuid.UUID) -> list[M8StatementLine]:
    rows = list((await db.execute(select(M8StatementLine).where(M8StatementLine.audit_run_id == run_id).order_by(M8StatementLine.statement, M8StatementLine.sort))).scalars())
    if not rows:
        raise NotFoundError("This run has no financial statements; run stage m8.statements")
    return rows


async def statements(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    rows = await _lines(db, run.id)
    numbers = {n.note_code: n.note_no for n in (await db.execute(select(M8Note).where(M8Note.audit_run_id == run.id))).scalars()}
    tie = [{"check_code": t.check_code, "ok": t.ok, "difference": str(t.difference)} for t in (await db.execute(select(M8TieOut).where(M8TieOut.audit_run_id == run.id))).scalars()]
    return {"provisional": True, "provisional_reason": PROVISIONAL, "balance_sheet": [line_view(r, numbers) for r in rows if r.statement == "BS"], "profit_and_loss": [line_view(r, numbers) for r in rows if r.statement == "PL"],
            "tie_outs_ok": all(t["ok"] for t in tie), "tie_outs": tie}


async def get_figures(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> dict[str, dict[str, str]]:
    """``{line_code: {current, previous}}`` for the downstream modules (unrounded amounts)."""
    run = await audit_run_service.get_run(db, firm_id, run_id)
    return {r.line_code: {"current": str(r.current_amount), "previous": _s(r.previous_amount)} for r in await _lines(db, run.id)}


async def notes(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID, include_suppressed: bool = False) -> list[dict[str, Any]]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    q = select(M8Note).where(M8Note.audit_run_id == run.id).order_by(M8Note.sort)
    if not include_suppressed:
        q = q.where(M8Note.suppressed.is_(False))
    return [note_view(n) for n in (await db.execute(q)).scalars()]


async def note(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID, code: str) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    n = (await db.execute(select(M8Note).where(M8Note.audit_run_id == run.id, M8Note.note_code == code))).scalar_one_or_none()
    if n is None:
        raise NotFoundError("Note not found")
    return note_view(n)


async def tie_outs(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID) -> list[dict[str, Any]]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    return [{"check_code": t.check_code, "expected": str(t.expected), "actual": str(t.actual), "difference": str(t.difference), "ok": t.ok, "detail": t.detail}
            for t in (await db.execute(select(M8TieOut).where(M8TieOut.audit_run_id == run.id).order_by(M8TieOut.check_code))).scalars()]


async def drill(db: AsyncSession, firm_id: uuid.UUID, run_id: uuid.UUID, line_code: str) -> dict[str, Any]:
    run = await audit_run_service.get_run(db, firm_id, run_id)
    r = (await db.execute(select(M8StatementLine).where(M8StatementLine.audit_run_id == run.id, M8StatementLine.line_code == line_code))).scalar_one_or_none()
    if r is None:
        raise NotFoundError("Statement line not found")
    return {"line_code": r.line_code, "label": r.label, "current": _s(r.current_amount), "previous": _s(r.previous_amount), "components": r.components}
