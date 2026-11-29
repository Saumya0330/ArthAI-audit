"""M12 review workflow (M12 section 5): stage sign-offs (prepared -> reviewed), review notes, and the engagement transitions in_audit -> under_review -> signed_off (and back).

Roles come from the engagement input ``engagement.team`` (user_id, role). Authentication is a placeholder in this build (the X-User-Id header), so every action that needs a role requires a user id
that is listed in the team with that role. A stage sign-off is tied to the stage head it was made against: when the head changes (a new run) or the stage becomes stale, the sign-off is
invalidated; every sign-off record is kept. Findings of severity ``info`` (the clause needs-input and source-missing notices of M11) do not block a stage review."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import inputs as inputs_mod
from app.audit import registry
from app.audit.registry_loader import ensure_loaded
from app.audit.staleness import StageStatus, stage_statuses
from app.models.audit_framework import Finding
from app.models.m11 import FirmMember, ReportParticulars
from app.models.m12 import ExportJob, ReviewNote, ReviewSignoff
from app.models.tenancy import Engagement
from app.services import form3cd_service, lifecycle, scope
from app.services.errors import ConflictError, GateFailedError, InvalidRequestError, NotFoundError

OPEN_FINDING_STATUSES = ("open", "investigating", "escalated")
DEFAULT_REQUIRED = ("m4.trial_balance", "m4.inventory", "m4.party_balances", "m5.mapping_review", "m6.scrutiny", "m7.jet", "m8.statements", "m11.form3cd")
OPTIONAL_REQUIRED = ("m9.gst", "m10.tds")  # required once they have been run
TRANSITIONS = {("in_audit", "under_review"), ("under_review", "signed_off"), ("signed_off", "in_audit"), ("under_review", "in_audit")}
FULL_PACK = "full_pack_zip"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------------- roles
async def team_roles(db: AsyncSession, engagement_id: uuid.UUID) -> dict[str, set[str]]:
    cur = (await inputs_mod.current_values(db, engagement_id)).get("engagement.team")
    out: dict[str, set[str]] = {}
    if cur is not None:
        cols = [c["name"] if isinstance(c, dict) else c for c in cur.value.get("columns", [])]
        for r in cur.value.get("rows", []):
            row = dict(zip(cols, r)) if not isinstance(r, dict) else r
            out.setdefault(str(row.get("user_id")), set()).add(row.get("role"))
    return out


async def require_role(db: AsyncSession, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, *roles: str) -> None:
    if actor_id is None:
        raise InvalidRequestError("This action needs a user (X-User-Id) who is listed in the engagement team")
    have = (await team_roles(db, engagement_id)).get(str(actor_id), set())
    if not have & set(roles):
        raise ConflictError(f"This action needs the role {' or '.join(roles)} in the engagement team")


# ----------------------------------------------------------------------------------- stages
def required_stage_keys(heads: dict[str, Any]) -> list[str]:
    known = {s.key for s in registry.all_stages()}
    return [k for k in DEFAULT_REQUIRED if k in known] + [k for k in OPTIONAL_REQUIRED if k in heads]


async def _current_signoffs(db: AsyncSession, engagement_id: uuid.UUID) -> dict[tuple[str, str], ReviewSignoff]:
    rows = (await db.execute(select(ReviewSignoff).where(ReviewSignoff.engagement_id == engagement_id, ReviewSignoff.is_current.is_(True)))).scalars().all()
    return {(r.scope, r.stage_key or ""): r for r in rows}


async def _refresh_validity(db: AsyncSession, engagement: Engagement, statuses: dict[str, StageStatus], signoffs: dict[tuple[str, str], ReviewSignoff]) -> None:
    """Invalidate stage sign-offs whose head moved or became stale (the record is kept, flagged ``invalidated``)."""
    for (scope_name, key), s in signoffs.items():
        if scope_name != "stage" or s.status == "invalidated":
            continue
        st = statuses.get(key)
        reason = None
        if st is None or st.head is None:
            reason = "the stage has no completed run"
        elif st.head.audit_run_id != s.audit_run_id:
            reason = "the stage was run again after the sign-off"
        elif st.stale:
            reason = "the stage is stale: " + ", ".join(st.stale_reasons)
        if reason:
            s.status, s.invalidated_reason = "invalidated", reason
    await db.flush()


async def open_findings(db: AsyncSession, run_id: uuid.UUID, stage_key: str) -> dict[str, int]:
    rows = (await db.execute(select(Finding.status, Finding.needs_reconfirmation).where(Finding.audit_run_id == run_id, Finding.stage_key == stage_key, Finding.severity != "info"))).all()
    return {"open": sum(1 for s, _ in rows if s in OPEN_FINDING_STATUSES), "needs_reconfirmation": sum(1 for _, n in rows if n)}


def _signoff_view(s: ReviewSignoff | None) -> dict[str, Any] | None:
    if s is None:
        return None
    return {"id": str(s.id), "status": s.status, "audit_run_id": str(s.audit_run_id) if s.audit_run_id else None, "prepared_by": str(s.prepared_by) if s.prepared_by else None,
            "prepared_at": s.prepared_at.isoformat() if s.prepared_at else None, "reviewed_by": str(s.reviewed_by) if s.reviewed_by else None,
            "reviewed_at": s.reviewed_at.isoformat() if s.reviewed_at else None, "partner_signed_by": str(s.partner_signed_by) if s.partner_signed_by else None,
            "partner_signed_at": s.partner_signed_at.isoformat() if s.partner_signed_at else None, "invalidated_reason": s.invalidated_reason, "note": s.note}


async def _load(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID):
    ensure_loaded()
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    statuses = {s.stage_key: s for s in await stage_statuses(db, engagement)}
    signoffs = await _current_signoffs(db, engagement_id)
    await _refresh_validity(db, engagement, statuses, signoffs)
    return engagement, statuses, signoffs


async def stage_row(db: AsyncSession, engagement: Engagement, key: str, st: StageStatus | None, signoff: ReviewSignoff | None, required: bool) -> dict[str, Any]:
    head = st.head if st else None
    counts = await open_findings(db, head.audit_run_id, key) if head else {"open": 0, "needs_reconfirmation": 0}
    return {"stage_key": key, "title": st.title if st else key, "required": required, "audit_run_id": str(head.audit_run_id) if head else None, "has_head": head is not None, "stale": bool(st and st.stale),
            "stale_reasons": st.stale_reasons if st else [], "open_findings": counts["open"], "needs_reconfirmation": counts["needs_reconfirmation"], "signoff": _signoff_view(signoff)}


# ----------------------------------------------------------------------------------- sign-off actions
async def _stage_context(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, key: str):
    engagement, statuses, signoffs = await _load(db, firm_id, engagement_id)
    lifecycle.assert_engagement_editable(engagement)
    st = statuses.get(key)
    if st is None:
        raise NotFoundError("Stage not found")
    if st.head is None:
        raise ConflictError(f"Stage {key} has no completed run")
    if st.stale:
        raise ConflictError(f"Stage {key} is stale ({', '.join(st.stale_reasons)}); run it again before signing it off")
    return engagement, st, signoffs.get(("stage", key))


async def prepare_stage(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, key: str, actor_id: uuid.UUID | None, note: str | None) -> dict[str, Any]:
    engagement, st, current = await _stage_context(db, firm_id, engagement_id, key)
    await require_role(db, engagement_id, actor_id, "preparer", "reviewer", "partner")
    if current is not None and current.status != "invalidated" and current.audit_run_id == st.head.audit_run_id:
        raise ConflictError(f"Stage {key} is already {current.status} for this run")
    if current is not None:
        current.is_current = False
        await db.flush()
    row = ReviewSignoff(firm_id=firm_id, engagement_id=engagement_id, scope="stage", stage_key=key, audit_run_id=st.head.audit_run_id, prepared_by=actor_id, prepared_at=_now(), status="prepared", note=note, pins={})
    db.add(row)
    await db.commit()
    return _signoff_view(row)


async def review_stage(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, key: str, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    engagement, st, current = await _stage_context(db, firm_id, engagement_id, key)
    await require_role(db, engagement_id, actor_id, "reviewer", "partner")
    if current is None or current.status != "prepared" or current.audit_run_id != st.head.audit_run_id:
        raise ConflictError(f"Stage {key} must be prepared (for its current run) before it is reviewed")
    if current.prepared_by == actor_id:
        raise ConflictError("The reviewer must not be the preparer (SA 220)")
    counts = await open_findings(db, st.head.audit_run_id, key)
    errors = []
    if counts["needs_reconfirmation"]:
        errors.append(f"{counts['needs_reconfirmation']} finding(s) need reconfirmation")
    carry = (body.get("carry_open_note") or "").strip()
    if counts["open"] and not carry:
        errors.append(f"{counts['open']} finding(s) are open, investigating or escalated: conclude them, or review with carry_open_note to carry them as open at sign-off")
    if errors:
        raise ConflictError("; ".join(errors))
    current.reviewed_by, current.reviewed_at, current.status = actor_id, _now(), "reviewed"
    if carry:
        current.note = ((current.note + "; ") if current.note else "") + f"open at sign-off ({counts['open']}): {carry}"
    await db.commit()
    return _signoff_view(current)


# ----------------------------------------------------------------------------------- review notes
def note_view(n: ReviewNote) -> dict[str, Any]:
    return {"id": str(n.id), "object_type": n.object_type, "object_id": n.object_id, "thread_id": str(n.thread_id), "text": n.text, "author_id": str(n.author_id) if n.author_id else None,
            "assignee_id": str(n.assignee_id) if n.assignee_id else None, "status": n.status, "created_at": n.created_at.isoformat(), "updated_at": n.updated_at.isoformat()}


async def create_note(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    text_ = (body.get("text") or "").strip()
    if not text_:
        raise InvalidRequestError("text is required")
    thread = body.get("thread_id")
    if thread:
        root = await db.get(ReviewNote, uuid.UUID(str(thread)))
        if root is None or root.engagement_id != engagement_id or root.id != root.thread_id:
            raise NotFoundError("Thread not found")
        n = ReviewNote(firm_id=firm_id, engagement_id=engagement_id, object_type=root.object_type, object_id=root.object_id, thread_id=root.id, text=text_, author_id=actor_id, status="answered")
        if root.status == "open":
            root.status, root.updated_at = "answered", _now()
    else:
        if not body.get("object_type") or not body.get("object_id"):
            raise InvalidRequestError("object_type and object_id are required")
        nid = uuid.uuid4()
        n = ReviewNote(id=nid, firm_id=firm_id, engagement_id=engagement_id, object_type=str(body["object_type"]), object_id=str(body["object_id"]), thread_id=nid, text=text_, author_id=actor_id,
                       assignee_id=uuid.UUID(str(body["assignee_id"])) if body.get("assignee_id") else None, status="open")
    db.add(n)
    await db.commit()
    return note_view(n)


async def list_notes(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, status: str | None = None, object_type: str | None = None) -> list[dict[str, Any]]:
    await scope.get_engagement(db, engagement_id, firm_id)
    q = select(ReviewNote).where(ReviewNote.engagement_id == engagement_id).order_by(ReviewNote.created_at, ReviewNote.id)
    if object_type:
        q = q.where(ReviewNote.object_type == object_type)
    rows = (await db.execute(q)).scalars().all()
    roots = {r.id: r for r in rows if r.id == r.thread_id}
    if status:
        roots = {k: v for k, v in roots.items() if v.status == status}
    return [{**note_view(r), "replies": [note_view(x) for x in rows if x.thread_id == r.id and x.id != r.id]} for r in roots.values()]


async def patch_note(db: AsyncSession, firm_id: uuid.UUID, note_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    n = await db.get(ReviewNote, note_id)
    if n is None or n.firm_id != firm_id:
        raise NotFoundError("Note not found")
    engagement = await scope.get_engagement(db, n.engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    if n.id != n.thread_id:
        raise InvalidRequestError("Only the first note of a thread has a status")
    status = body.get("status")
    if status is not None:
        if status not in ("open", "answered", "cleared"):
            raise InvalidRequestError("status must be open, answered or cleared")
        if status == "cleared":
            await require_role(db, n.engagement_id, actor_id, "reviewer", "partner")
        n.status = status
    if "assignee_id" in body:
        n.assignee_id = uuid.UUID(str(body["assignee_id"])) if body["assignee_id"] else None
    n.updated_at = _now()
    await db.commit()
    return note_view(n)


# ----------------------------------------------------------------------------------- engagement review dashboard and transitions
async def _report_particulars_errors(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> list[str]:
    p = (await db.execute(select(ReportParticulars).where(ReportParticulars.engagement_id == engagement_id, ReportParticulars.is_current.is_(True)))).scalar_one_or_none()
    if p is None:
        return ["report particulars are not entered (form, signing member, place, date, UDIN)"]
    missing = [name for name, v in (("form", p.form), ("signing member", p.signing_member_id), ("place", p.place), ("report date", p.report_date), ("UDIN", p.udin)) if not v]
    errors = [f"report particulars are incomplete: {', '.join(missing)}"] if missing else []
    if p.signing_member_id is not None:
        m = await db.get(FirmMember, p.signing_member_id)
        if m is None or not m.is_partner:
            errors.append("the signing member of the report must be a partner of the firm")
    return errors


async def _final_export_errors(db: AsyncSession, engagement_id: uuid.UUID, heads: dict[str, Any]) -> list[str]:
    jobs = (await db.execute(select(ExportJob).where(ExportJob.engagement_id == engagement_id, ExportJob.type == FULL_PACK, ExportJob.status == "completed", ExportJob.is_draft.is_(False))
                             .order_by(ExportJob.finished_at.desc()))).scalars().all()
    if not jobs:
        return ["the final export set (full_pack_zip) has not been generated"]
    pins = jobs[0].pins.get("stages", {})
    moved = sorted(k for k, v in pins.items() if k in heads and str(heads[k].audit_run_id) != v)
    return [f"the final export set is out of date: {', '.join(moved)} changed after it was generated"] if moved else []


async def readiness(db: AsyncSession, firm_id: uuid.UUID, engagement: Engagement, to: str, statuses: dict[str, StageStatus], signoffs: dict[tuple[str, str], ReviewSignoff]) -> list[str]:
    heads = {k: s.head for k, s in statuses.items() if s.head is not None}
    errors: list[str] = []
    required = required_stage_keys(heads)
    for key in required:
        st = statuses.get(key)
        s = signoffs.get(("stage", key))
        if st is None or st.head is None:
            errors.append(f"stage {key} has no completed run")
            continue
        if st.stale:
            errors.append(f"stage {key} is stale ({', '.join(st.stale_reasons)})")
        if to == "under_review" and (s is None or s.status not in ("prepared", "reviewed")):
            errors.append(f"stage {key} is not prepared" + (f" (sign-off invalidated: {s.invalidated_reason})" if s is not None and s.status == "invalidated" else ""))
        if to == "signed_off" and (s is None or s.status != "reviewed"):
            errors.append(f"stage {key} is not reviewed" + (f" (sign-off invalidated: {s.invalidated_reason})" if s is not None and s.status == "invalidated" else ""))
    if to == "signed_off":
        notes = await list_notes(db, firm_id, engagement.id)
        not_cleared = [n for n in notes if n["status"] != "cleared"]
        if not_cleared:
            errors.append(f"{len(not_cleared)} review note thread(s) are not cleared")
        view = await form3cd_service.final_view(db, firm_id, engagement.id)
        bad = [c["clause"] for c in view["clauses"] if c["status"] in ("needs_input", "source_stale")]
        if bad:
            errors.append(f"{len(bad)} Form 3CD clause(s) still need input or are stale: {', '.join(bad[:12])}{' ...' if len(bad) > 12 else ''}")
        errors += await _report_particulars_errors(db, firm_id, engagement.id)
        errors += await _final_export_errors(db, engagement.id, heads)
    return errors


async def dashboard(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    engagement, statuses, signoffs = await _load(db, firm_id, engagement_id)
    heads = {k: s.head for k, s in statuses.items() if s.head is not None}
    required = set(required_stage_keys(heads))
    keys = sorted(k for k, s in statuses.items() if s.head is not None or k in required)
    rows = [await stage_row(db, engagement, k, statuses.get(k), signoffs.get(("stage", k)), k in required) for k in keys]
    notes = await list_notes(db, firm_id, engagement_id)
    summary = {s: sum(1 for n in notes if n["status"] == s) for s in ("open", "answered", "cleared")}
    ready = {to: await readiness(db, firm_id, engagement, to, statuses, signoffs) for to in ("under_review", "signed_off")}
    await db.commit()
    return {"engagement_status": engagement.status, "locked": engagement.status in ("signed_off", "archived"), "stages": rows, "notes": summary,
            "readiness": {to: {"ready": not errs, "errors": errs} for to, errs in ready.items()}, "engagement_signoff": _signoff_view(signoffs.get(("engagement", "")))}


async def transition(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, to: str, note: str | None) -> dict[str, Any]:
    engagement, statuses, signoffs = await _load(db, firm_id, engagement_id)
    frm = engagement.status
    if (frm, to) not in TRANSITIONS:
        raise ConflictError(f"An engagement cannot move from {frm} to {to}")
    heads = {k: s.head for k, s in statuses.items() if s.head is not None}
    if to == "under_review":
        await require_role(db, engagement_id, actor_id, "preparer", "reviewer", "partner")
    if to == "signed_off":
        await require_role(db, engagement_id, actor_id, "partner")
    if frm == "signed_off" and to == "in_audit":
        await require_role(db, engagement_id, actor_id, "partner")
        if not (note or "").strip():
            raise InvalidRequestError("A reason (note) is required to reopen a signed-off engagement")
    if frm == "under_review" and to == "in_audit" and not (note or "").strip():
        raise InvalidRequestError("A note is required to send an engagement back to in_audit")
    if to in ("under_review", "signed_off"):
        errors = await readiness(db, firm_id, engagement, to, statuses, signoffs)
        if errors:
            await db.commit()  # keep the invalidations found while checking
            raise GateFailedError(f"Cannot move to {to}: {len(errors)} condition(s) not met", [{"code": "TRANSITION_CONDITION", "message": e} for e in errors])
    now = _now()
    existing = signoffs.get(("engagement", ""))
    if to == "signed_off":
        if existing is not None:
            existing.is_current = False
            await db.flush()
        pins = {k: str(h.audit_run_id) for k, h in heads.items()}
        db.add(ReviewSignoff(firm_id=firm_id, engagement_id=engagement_id, scope="engagement", audit_run_id=None, prepared_by=actor_id, prepared_at=now, partner_signed_by=actor_id, partner_signed_at=now,
                             status="signed", pins={"stages": pins}, note=note))
    elif frm == "signed_off" and existing is not None:
        existing.status, existing.invalidated_reason = "invalidated", f"reopened: {note}"
    lifecycle.set_status(engagement, to)
    await db.commit()
    return {"engagement_id": str(engagement_id), "from": frm, "to": to}


async def signed_off_pins(db: AsyncSession, engagement_id: uuid.UUID) -> dict[str, str] | None:
    """The run heads of the engagement sign-off (used by the next year's prior-engagement source)."""
    row = (await db.execute(select(ReviewSignoff).where(ReviewSignoff.engagement_id == engagement_id, ReviewSignoff.scope == "engagement", ReviewSignoff.status == "signed",
                                                         ReviewSignoff.is_current.is_(True)))).scalar_one_or_none()
    return (row.pins or {}).get("stages") if row else None


__all__ = ["dashboard", "transition", "prepare_stage", "review_stage", "create_note", "list_notes", "patch_note", "team_roles", "signed_off_pins"]
