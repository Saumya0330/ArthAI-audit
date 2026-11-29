"""Form 3CD overlay, final view, report particulars and the firm profile (M11 sections 8, 10).

Final value of a clause = the BASELINE of the latest completed ``m11.form3cd`` run, overlaid with the auditor's current edit. Edits are engagement-level, append-only versions; they never
change a run's baseline and are not lost when a new run is made: an edit made against a baseline that has since changed is flagged ``baseline_changed`` and the auditor reconfirms."""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import date
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.staleness import stage_heads
from app.m11.catalogue import DEFAULT_VERSION, Clause, load_catalogue
from app.m11.keys import STAGE
from app.models.m11 import EDIT_STATUSES, FirmMember, FirmProfile, Form3cdClauseEdit, Form3cdClauseValue, Form3cdDocument, ReportParticulars
from app.services import lifecycle, scope
from app.services.audit_service import record_audit
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

SHAPE_TYPES = {"text": (str,), "object": (dict,), "table": (list, dict, str), "yes_no": (str, dict)}


def clause_view(c: Clause) -> dict[str, Any]:
    from app.m12 import efiling_sections  # noqa: PLC0415 - the e-filing mapping describes how a clause is entered

    return {"clause": c.clause, "title": c.title, "applies_to": list(c.applies_to), "source": c.source, "source_ref": c.source_ref, "shape": c.shape, "default": c.default,
            "utility_sections": list(c.utility_sections), "entry": efiling_sections.clause_entry(c.clause)}


def catalogue_view(version: str | None = None) -> dict[str, Any]:
    cat = load_catalogue(version or DEFAULT_VERSION)
    return {"form_version": cat.form_version, "checksum": cat.checksum, "clauses": [clause_view(c) for c in cat.clauses]}


async def _head(db: AsyncSession, engagement_id: uuid.UUID):
    return (await stage_heads(db, engagement_id)).get(STAGE)


async def _baseline(db: AsyncSession, run_id: uuid.UUID) -> dict[str, Form3cdClauseValue]:
    return {r.clause: r for r in (await db.execute(select(Form3cdClauseValue).where(Form3cdClauseValue.audit_run_id == run_id))).scalars()}


async def _current_edits(db: AsyncSession, engagement_id: uuid.UUID) -> dict[str, Form3cdClauseEdit]:
    return {e.clause: e for e in (await db.execute(select(Form3cdClauseEdit).where(Form3cdClauseEdit.engagement_id == engagement_id, Form3cdClauseEdit.is_current.is_(True)))).scalars()}


def merge(c: Clause, base: Form3cdClauseValue | None, edit: Form3cdClauseEdit | None) -> dict[str, Any]:
    """One clause of the final view: baseline overlaid with the current edit."""
    baseline_value = base.value if base else None
    checksum = (base.lineage or {}).get("baseline_checksum") if base else None
    changed = bool(edit and base and edit.based_on_baseline and checksum and edit.based_on_baseline != checksum)
    overridden = bool(edit and edit.status == "edited" and edit.override_value is not None)
    status = edit.status if edit else (base.status if base else "source_missing")
    return {**clause_view(c), "baseline": {"value": baseline_value, "status": base.status if base else "source_missing", "note": base.note if base else "the stage has not run", "lineage": base.lineage if base else {},
                                              "used_heads": base.used_heads if base else {}},
            "value": edit.override_value if overridden else baseline_value, "status": status, "edited": overridden, "remarks": edit.remarks if edit else None, "reason": edit.reason if edit else None,
            "edit_version": edit.version if edit else None, "baseline_changed": changed}


async def final_view(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    head = await _head(db, engagement_id)
    cat = load_catalogue()
    base = await _baseline(db, head.audit_run_id) if head else {}
    edits = await _current_edits(db, engagement_id)
    doc = (await db.execute(select(Form3cdDocument).where(Form3cdDocument.audit_run_id == head.audit_run_id))).scalar_one_or_none() if head else None
    clauses = [merge(c, base.get(c.clause), edits.get(c.clause)) for c in cat.clauses]
    counts = Counter(c["status"] for c in clauses)
    return {"form_version": cat.form_version, "audit_run_id": str(head.audit_run_id) if head else None, "form": doc.form if doc else None, "form_reason": doc.document.get("form_reason") if doc else None,
            "counts": dict(counts), "resolved": sum(counts.get(s, 0) for s in ("auto", "edited", "reviewed", "not_applicable")), "total": len(clauses), "clauses": clauses}


async def clause_detail(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, clause: str) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    c = load_catalogue().get(clause)
    if c is None:
        raise NotFoundError("Clause not found")
    head = await _head(db, engagement_id)
    base = (await _baseline(db, head.audit_run_id)).get(clause) if head else None
    history = (await db.execute(select(Form3cdClauseEdit).where(Form3cdClauseEdit.engagement_id == engagement_id, Form3cdClauseEdit.clause == clause).order_by(Form3cdClauseEdit.version))).scalars().all()
    current = next((e for e in history if e.is_current), None)
    return {**merge(c, base, current), "history": [{"version": e.version, "status": e.status, "override_value": e.override_value, "remarks": e.remarks, "reason": e.reason, "source": e.source,
                                                    "is_current": e.is_current, "at": e.at.isoformat(), "based_on_run_id": str(e.based_on_run_id) if e.based_on_run_id else None} for e in history]}


def _check_shape(c: Clause, value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, SHAPE_TYPES[c.shape]) or isinstance(value, bool):
        raise InvalidRequestError(f"Clause {c.clause} expects a {c.shape} value ({' or '.join(t.__name__ for t in SHAPE_TYPES[c.shape])}); the e-filing schema is checked when the form is exported")


async def put_edit(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, clause: str, actor_id: uuid.UUID | None, body: dict[str, Any], *, commit: bool = True) -> dict[str, Any]:
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    c = load_catalogue().get(clause)
    if c is None:
        raise NotFoundError("Clause not found")
    status = body.get("status")
    if status not in EDIT_STATUSES:
        raise InvalidRequestError(f"status must be one of {', '.join(EDIT_STATUSES)}")
    if status == "not_applicable" and not (body.get("reason") or "").strip():
        raise InvalidRequestError("A clause marked not applicable needs a reason")
    if status == "edited" and body.get("override_value") is None and not (body.get("remarks") or "").strip():
        raise InvalidRequestError("An edit needs an override_value or remarks")
    _check_shape(c, body.get("override_value"))
    head = await _head(db, engagement_id)
    base = (await _baseline(db, head.audit_run_id)).get(clause) if head else None
    previous = (await db.execute(select(Form3cdClauseEdit).where(Form3cdClauseEdit.engagement_id == engagement_id, Form3cdClauseEdit.clause == clause).order_by(Form3cdClauseEdit.version.desc()).limit(1))).scalar_one_or_none()
    if previous is not None:
        previous.is_current = False
        await db.flush()
    row = Form3cdClauseEdit(firm_id=firm_id, engagement_id=engagement_id, clause=clause, version=(previous.version + 1) if previous else 1, override_value=body.get("override_value"),
                            remarks=body.get("remarks"), status=status, reason=body.get("reason"), source=body.get("source", "manual"), based_on_run_id=head.audit_run_id if head else None,
                            based_on_baseline=(base.lineage or {}).get("baseline_checksum") if base else None, actor_id=actor_id)
    db.add(row)
    await db.flush()
    record_audit(db, firm_id=firm_id, action="form3cd.edit", object_type="form3cd_clause_edit", object_id=row.id, actor_id=actor_id, detail={"clause": clause, "status": status})
    if commit:
        await db.commit()
    return await clause_detail(db, firm_id, engagement_id, clause)


# ----------------------------------------------------------------------------------- firm profile and members
async def get_firm_profile(db: AsyncSession, firm_id: uuid.UUID) -> dict[str, Any]:
    p = await db.get(FirmProfile, firm_id)
    return {"firm_name": p.firm_name, "frn": p.frn, "address": p.address} if p else {"firm_name": None, "frn": None, "address": None}


async def put_firm_profile(db: AsyncSession, firm_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
    if not (body.get("firm_name") or "").strip():
        raise InvalidRequestError("firm_name is required")
    p = await db.get(FirmProfile, firm_id)
    if p is None:
        p = FirmProfile(firm_id=firm_id, firm_name=body["firm_name"].strip())
        db.add(p)
    p.firm_name, p.frn, p.address = body["firm_name"].strip(), body.get("frn"), body.get("address")
    from datetime import datetime, timezone  # noqa: PLC0415

    p.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return await get_firm_profile(db, firm_id)


async def list_members(db: AsyncSession, firm_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (await db.execute(select(FirmMember).where(FirmMember.firm_id == firm_id).order_by(FirmMember.name, FirmMember.id))).scalars().all()
    return [{"id": str(m.id), "name": m.name, "membership_no": m.membership_no, "is_partner": m.is_partner} for m in rows]


async def put_members(db: AsyncSession, firm_id: uuid.UUID, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace the member list: rows with an ``id`` are updated, rows without one are added, members left out are removed unless a report refers to them."""
    keep: set[uuid.UUID] = set()
    for it in items:
        if not (it.get("name") or "").strip():
            raise InvalidRequestError("every member needs a name")
        m = await db.get(FirmMember, uuid.UUID(it["id"])) if it.get("id") else None
        if m is not None and m.firm_id != firm_id:
            raise NotFoundError("Member not found")
        if m is None:
            m = FirmMember(firm_id=firm_id, name=it["name"].strip())
            db.add(m)
            await db.flush()
        m.name, m.membership_no, m.is_partner = it["name"].strip(), it.get("membership_no"), bool(it.get("is_partner", False))
        keep.add(m.id)
    used = set((await db.execute(select(ReportParticulars.signing_member_id).where(ReportParticulars.firm_id == firm_id, ReportParticulars.signing_member_id.is_not(None)))).scalars())
    for m in (await db.execute(select(FirmMember).where(FirmMember.firm_id == firm_id))).scalars():
        if m.id not in keep:
            if m.id in used:
                raise ConflictError(f"Member {m.name} signs a report and cannot be removed")
            await db.delete(m)
    await db.commit()
    return await list_members(db, firm_id)


# ----------------------------------------------------------------------------------- report particulars (3CA / 3CB)
def particulars_view(r: ReportParticulars | None) -> dict[str, Any]:
    if r is None:
        return {"version": 0, "form": None, "signing_member_id": None, "place": None, "report_date": None, "udin": None, "observations": [], "other_law": None, "other_auditor": None, "report_options": {}}
    return {"version": r.version, "form": r.form, "signing_member_id": str(r.signing_member_id) if r.signing_member_id else None, "place": r.place,
            "report_date": r.report_date.isoformat() if r.report_date else None, "udin": r.udin, "observations": r.observations, "other_law": r.other_law, "other_auditor": r.other_auditor, "report_options": r.report_options or {},
            "at": r.at.isoformat()}


def _report_options(raw: Any) -> dict[str, Any]:
    """The CA's per-report choices: style I|We, head_office, branches (whole number), account_type (profit_and_loss | income_and_expenditure). Only given keys are kept; nothing is defaulted here."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) - {"style", "head_office", "branches", "account_type"}:
        raise InvalidRequestError("report_options may only have style, head_office, branches and account_type")
    out: dict[str, Any] = {}
    if raw.get("style") not in (None, "I", "We"):
        raise InvalidRequestError("style must be I or We")
    if raw.get("account_type") not in (None, "profit_and_loss", "income_and_expenditure"):
        raise InvalidRequestError("account_type must be profit_and_loss or income_and_expenditure")
    if raw.get("branches") is not None and (not isinstance(raw["branches"], int) or isinstance(raw["branches"], bool) or not 0 <= raw["branches"] <= 999):
        raise InvalidRequestError("branches must be a whole number from 0 to 999")
    if raw.get("head_office") is not None and not str(raw["head_office"]).strip():
        raise InvalidRequestError("head_office must not be empty")
    for k, v in raw.items():
        if v is not None:
            out[k] = v.strip() if isinstance(v, str) else v
    return out


async def get_particulars(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> dict[str, Any]:
    await scope.get_engagement(db, engagement_id, firm_id)
    r = (await db.execute(select(ReportParticulars).where(ReportParticulars.engagement_id == engagement_id, ReportParticulars.is_current.is_(True)))).scalar_one_or_none()
    return particulars_view(r)


async def put_particulars(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, body: dict[str, Any]) -> dict[str, Any]:
    """A new version of the particulars. The UDIN, the date and the signing member are what the auditor enters; nothing here is filled automatically."""
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    lifecycle.assert_engagement_editable(engagement)
    if body.get("form") not in (None, "3CA", "3CB"):
        raise InvalidRequestError("form must be 3CA or 3CB")
    member = None
    if body.get("signing_member_id"):
        member = await db.get(FirmMember, uuid.UUID(body["signing_member_id"]))
        if member is None or member.firm_id != firm_id:
            raise InvalidRequestError("signing_member_id is not a member of the firm")
    options = _report_options(body.get("report_options"))
    obs = body.get("observations") or []
    if not isinstance(obs, list) or any(not isinstance(o, dict) or not (o.get("text") or "").strip() for o in obs):
        raise InvalidRequestError("observations must be a list of items with a text")
    report_date = date.fromisoformat(body["report_date"]) if body.get("report_date") else None
    previous = (await db.execute(select(ReportParticulars).where(ReportParticulars.engagement_id == engagement_id).order_by(ReportParticulars.version.desc()).limit(1))).scalar_one_or_none()
    if previous is not None:
        await db.execute(update(ReportParticulars).where(ReportParticulars.engagement_id == engagement_id).values(is_current=False))
    row = ReportParticulars(firm_id=firm_id, engagement_id=engagement_id, version=(previous.version + 1) if previous else 1, form=body.get("form"), signing_member_id=member.id if member else None,
                            place=body.get("place"), report_date=report_date, udin=body.get("udin"), observations=[{"text": o["text"].strip(), "finding_ids": o.get("finding_ids", [])} for o in obs],
                            other_law=body.get("other_law"), other_auditor=body.get("other_auditor"), report_options=options, actor_id=actor_id)
    db.add(row)
    await db.flush()
    record_audit(db, firm_id=firm_id, action="report_particulars.save", object_type="report_particulars", object_id=row.id, actor_id=actor_id, detail={"version": row.version})
    await db.commit()
    return particulars_view(row)

