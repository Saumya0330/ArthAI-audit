"""M12 export jobs (M12 section 6.1): a job pins the run heads (and the clause edits and report particulars) it uses, is built by a worker, and its files are stored through the FileStore with a manifest.
Stale heads are refused unless ``options.allow_stale`` is set, which marks the outputs as drafts ("DRAFT - stale data"). A signed-off engagement can download its artefacts but not regenerate them.
The Form 3CD e-filing JSON is validated against the CBDT schema; when the validation fails the file is not produced and the report is stored on the job."""
from __future__ import annotations

import hashlib
import io
import json
import logging
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.registry_loader import ensure_loaded
from app.audit.staleness import stage_statuses
from app.m12 import builders, efiling, render
from app.m12.doc import TEMPLATE_VERSION, Doc, content_checksum
from app.models.m11 import Form3cdClauseEdit, ReportParticulars
from app.models.m12 import ExportArtifact, ExportJob
from app.models.source import SourceFile
from app.models.tenancy import Client, Engagement
from app.services import form3cd_service, scope
from app.services.errors import ConflictError, GateFailedError, InvalidRequestError, NotFoundError
from app.storage.base import FileStore

log = logging.getLogger(__name__)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF, HTML, JSON, ZIP = "application/pdf", "text/html", "application/json", "application/zip"
TYPES = ("workpapers_xlsx", "fs_xlsx", "fs_pdf", "form3cd_xlsx", "form3cd_pdf", "form3cd_json", "findings_xlsx", "full_pack_zip")
FS, F3CD = "m8.statements", "m11.form3cd"
USES = {"fs_xlsx": [FS], "fs_pdf": [FS], "form3cd_xlsx": [F3CD], "form3cd_pdf": [F3CD], "form3cd_json": [F3CD], "workpapers_xlsx": None, "findings_xlsx": None, "full_pack_zip": None}
NEEDS = {"fs_xlsx": [FS], "fs_pdf": [FS], "form3cd_xlsx": [F3CD], "form3cd_pdf": [F3CD], "form3cd_json": [F3CD], "full_pack_zip": [FS, F3CD]}


def enqueue_export(job_id: uuid.UUID) -> None:
    """Hand the job to the worker. Isolated so tests can replace it."""
    from app.worker.tasks import run_export  # noqa: PLC0415 - importing configures the broker

    run_export.send(str(job_id))


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------------- start
async def pins_for(db: AsyncSession, engagement: Engagement, statuses: dict[str, Any], used: list[str]) -> dict[str, Any]:
    edits = (await db.execute(select(Form3cdClauseEdit.clause, Form3cdClauseEdit.version).where(Form3cdClauseEdit.engagement_id == engagement.id, Form3cdClauseEdit.is_current.is_(True)))).all()
    part = (await db.execute(select(ReportParticulars.version).where(ReportParticulars.engagement_id == engagement.id, ReportParticulars.is_current.is_(True)))).scalar_one_or_none()
    return {"stages": {k: str(statuses[k].head.audit_run_id) for k in used if k in statuses and statuses[k].head is not None}, "clause_edits": {c: v for c, v in sorted(edits)},
            "report_particulars_version": part, "template_version": TEMPLATE_VERSION}


async def start_export(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID, actor_id: uuid.UUID | None, type_: str, options: dict[str, Any] | None, enqueue: bool = True) -> ExportJob:
    ensure_loaded()
    engagement = await scope.get_engagement(db, engagement_id, firm_id)
    if engagement.status in ("signed_off", "archived"):
        raise ConflictError(f"The engagement is {engagement.status}: its exports can be downloaded but not regenerated")
    if type_ not in TYPES:
        raise InvalidRequestError(f"type must be one of {', '.join(TYPES)}")
    options = dict(options or {})
    statuses = {s.stage_key: s for s in await stage_statuses(db, engagement)}
    needs = NEEDS.get(type_, [])
    errors = [{"code": "EXPORT_STAGE_MISSING", "message": f"stage {k} has no completed run"} for k in needs if statuses.get(k) is None or statuses[k].head is None]
    if errors:
        raise GateFailedError("The export needs stage results that do not exist yet", errors)
    used = USES.get(type_) or sorted(k for k, s in statuses.items() if s.head is not None)
    stale = [k for k in used if statuses[k].stale]
    if stale and not options.get("allow_stale"):
        raise GateFailedError("Stale stage results: run the stages again, or pass options.allow_stale for a watermarked draft",
                              [{"code": "EXPORT_STAGE_STALE", "message": f"stage {k} is stale ({', '.join(statuses[k].stale_reasons)})"} for k in stale])
    pins = await pins_for(db, engagement, statuses, used)
    pins["stale"] = stale
    job = ExportJob(firm_id=firm_id, engagement_id=engagement_id, type=type_, options=options, pins=pins, is_draft=bool(stale), requested_by=actor_id)
    db.add(job)
    await db.commit()
    if enqueue:
        enqueue_export(job.id)
    return job


# ----------------------------------------------------------------------------------- build
class Built:
    def __init__(self, filename: str, media_type: str, data: bytes, checksum: str):
        self.filename, self.media_type, self.data, self.checksum = filename, media_type, data, checksum


def _name(e: Engagement, client: Client, what: str, ext: str) -> str:
    safe = "".join(ch if ch.isalnum() else "_" for ch in client.name)[:40]
    return f"{safe}_AY{e.assessment_year}_{what}.{ext}"


def render_doc(doc: Doc, what: str, ext: str, e: Engagement, client: Client, pdf: bool = False, html_only: bool = False) -> Built:
    if ext == "xlsx":
        return Built(_name(e, client, what, "xlsx"), XLSX, render.to_xlsx(doc), content_checksum(doc))
    if pdf and not html_only:
        return Built(_name(e, client, what, "pdf"), PDF, render.to_pdf(doc), content_checksum(doc))
    return Built(_name(e, client, what, "html"), HTML, render.to_html(doc).encode("utf-8"), content_checksum(doc))


async def efiling_json(ctx: builders.ExportContext, client: Client, now: datetime, allow_incomplete: bool = False) -> tuple[Built | None, dict[str, Any]]:
    e = ctx.engagement
    view = await form3cd_service.final_view(ctx.db, e.firm_id, e.id)
    particulars = await form3cd_service.get_particulars(ctx.db, e.firm_id, e.id)
    form = particulars.get("form") or view["form"]
    if form not in ("3CA", "3CB"):
        report = {"form": form, "valid": False, "schema_errors": [], "unmapped_clauses": [], "unresolved_clauses": [], "row_problems": [], "complete": False,
                  "note": "The report form (3CA or 3CB) is not selected: record it in the report particulars."}
        return None, report
    facts = await builders.report_facts(ctx.db, e, client, form, particulars, ctx.heads)
    document = efiling.build(form, client, e, view, particulars, now.date(), facts)
    report = efiling.validate(form, document, client.constitution, view)
    writable = not report["schema_errors"] and not report["row_problems"] and (report["valid"] or allow_incomplete)
    if not writable:
        return None, report
    text = json.dumps(efiling.envelope(form, e, document), indent=1, ensure_ascii=False, sort_keys=True)
    suffix = "" if report["valid"] else "-INCOMPLETE-DRAFT"
    report["incomplete_draft"] = not report["valid"]
    return Built(_name(e, client, f"Form{form}-3CD{suffix}", "json"), JSON, text.encode("utf-8"), hashlib.sha256(efiling.checksum_payload(document).encode("utf-8")).hexdigest()), report


async def build_artifacts(ctx: builders.ExportContext, job: ExportJob, now: datetime) -> tuple[list[Built], dict[str, Any] | None]:
    e, client = ctx.engagement, await builders.client_of(ctx)
    html_only = bool(job.options.get("html_only"))
    t = job.type
    if t == "workpapers_xlsx":
        return [render_doc(await builders.workpapers_doc(ctx), "workpapers", "xlsx", e, client)], None
    if t == "findings_xlsx":
        return [render_doc(await builders.findings_doc(ctx), "findings", "xlsx", e, client)], None
    if t in ("fs_xlsx", "fs_pdf"):
        return [render_doc(await builders.fs_doc(ctx), "financial_statements", "xlsx" if t == "fs_xlsx" else "pdf", e, client, pdf=True, html_only=html_only)], None
    if t in ("form3cd_xlsx", "form3cd_pdf"):
        return [render_doc(await builders.form3cd_doc(ctx), "form3cd", "xlsx" if t == "form3cd_xlsx" else "pdf", e, client, pdf=True, html_only=html_only)], None
    if t == "form3cd_json":
        built, report = await efiling_json(ctx, client, now, bool(job.options.get("allow_incomplete")))
        return ([built] if built else []), report
    # full pack: every document, the e-filing file when it validates (its validation report otherwise) and the manifest
    items: list[Built] = [render_doc(await builders.workpapers_doc(ctx), "workpapers", "xlsx", e, client), render_doc(await builders.fs_doc(ctx), "financial_statements", "xlsx", e, client),
                          render_doc(await builders.form3cd_doc(ctx), "form3cd", "xlsx", e, client), render_doc(await builders.findings_doc(ctx), "findings", "xlsx", e, client)]
    pdf_engine = "weasyprint"
    for doc, what in ((await builders.fs_doc(ctx), "financial_statements"), (await builders.form3cd_doc(ctx), "form3cd")):
        try:
            items.append(render_doc(doc, what, "pdf", e, client, pdf=True, html_only=html_only))
        except render.PdfUnavailable:
            pdf_engine = "unavailable (HTML produced instead)"
            items.append(render_doc(doc, what, "pdf", e, client, pdf=True, html_only=True))
    built, report = await efiling_json(ctx, client, now, bool(job.options.get("allow_incomplete")))
    items.append(built or Built("form3cd_json_validation_report.json", JSON, json.dumps(report, indent=1, ensure_ascii=False).encode("utf-8"), hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()))
    manifest = {"export_job_id": str(job.id), "type": t, "pins": job.pins, "draft": job.is_draft, "template_version": TEMPLATE_VERSION, "pdf_engine": pdf_engine, "generated_at": now.isoformat(),
                "files": [{"name": b.filename, "content_checksum": b.checksum, "size": len(b.data)} for b in items]}
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as z:
        for b in items:
            z.writestr(zipfile.ZipInfo(b.filename, (2000, 1, 1, 0, 0, 0)), b.data)
        z.writestr(zipfile.ZipInfo("manifest.json", (2000, 1, 1, 0, 0, 0)), json.dumps(manifest, indent=1, ensure_ascii=False))
    content = hashlib.sha256("\n".join(f"{b.filename}:{b.checksum}" for b in sorted(items, key=lambda x: x.filename)).encode("utf-8")).hexdigest()
    return [Built(_name(e, client, "full_pack", "zip"), ZIP, body.getvalue(), content)], report


async def _store(db: AsyncSession, store: FileStore, job: ExportJob, built: Built, now: datetime) -> ExportArtifact:
    sha = hashlib.sha256(built.data).hexdigest()
    uri = store.store(sha, io.BytesIO(built.data))
    sf = (await db.execute(select(SourceFile).where(SourceFile.engagement_id == job.engagement_id, SourceFile.sha256 == sha))).scalar_one_or_none()
    if sf is None:
        sf = SourceFile(firm_id=job.firm_id, engagement_id=job.engagement_id, kind="export", filename=built.filename, sha256=sha, size_bytes=len(built.data), storage_uri=uri, uploaded_by=job.requested_by,
                        status="stored")
        db.add(sf)
        await db.flush()
    manifest = {"export_job_id": str(job.id), "type": job.type, "pins": job.pins, "draft": job.is_draft, "template_version": TEMPLATE_VERSION, "file_sha256": sha, "generated_at": now.isoformat()}
    art = ExportArtifact(firm_id=job.firm_id, export_job_id=job.id, source_file_id=sf.id, filename=built.filename, media_type=built.media_type, content_checksum=built.checksum, size_bytes=len(built.data), manifest=manifest)
    db.add(art)
    return art


async def run_export_job(job_id: uuid.UUID, session_factory, store: FileStore) -> None:
    ensure_loaded()
    async with session_factory() as db:
        job = await db.get(ExportJob, job_id)
        if job is None or job.status != "queued":
            return  # a retried message for a finished job is a no-op
        job.status, job.started_at = "running", _now()
        await db.commit()
        try:
            engagement = await db.get(Engagement, job.engagement_id)
            statuses = {s.stage_key: s for s in await stage_statuses(db, engagement)}
            moved = [k for k, v in job.pins.get("stages", {}).items() if statuses.get(k) is None or statuses[k].head is None or str(statuses[k].head.audit_run_id) != v]
            if moved:
                raise ConflictError(f"The pinned runs of {', '.join(moved)} are no longer the current heads; start the export again")
            ctx = builders.ExportContext(db, job.firm_id, engagement, statuses, job.options, "DRAFT - stale data" if job.is_draft else None)
            now = _now()
            built, report = await build_artifacts(ctx, job, now)
            job.validation_report = report
            if job.type == "form3cd_json" and not built:
                job.status, job.error = "failed", "The e-filing JSON was not written (schema validation failed, a row has a problem, or clauses are unresolved; use the option allow_incomplete for a labelled draft): see the validation report"
            else:
                for b in built:
                    await _store(db, store, job, b, now)
                    await db.execute(update(ExportArtifact).where(ExportArtifact.firm_id == job.firm_id, ExportArtifact.export_job_id != job.id, ExportArtifact.filename == b.filename,
                                                                  ExportArtifact.superseded.is_(False)).values(superseded=True))
                job.status = "completed"
        except Exception as exc:  # noqa: BLE001
            log.exception("export job %s failed", job_id)
            await db.rollback()
            job = await db.get(ExportJob, job_id)
            job.status, job.error = "failed", str(exc)[:1000]
        job.finished_at = _now()
        await db.commit()


# ----------------------------------------------------------------------------------- read
def artifact_view(a: ExportArtifact) -> dict[str, Any]:
    return {"id": str(a.id), "filename": a.filename, "media_type": a.media_type, "content_checksum": a.content_checksum, "size_bytes": a.size_bytes, "superseded": a.superseded, "manifest": a.manifest,
            "created_at": a.created_at.isoformat()}


async def job_view(db: AsyncSession, job: ExportJob) -> dict[str, Any]:
    arts = (await db.execute(select(ExportArtifact).where(ExportArtifact.export_job_id == job.id).order_by(ExportArtifact.filename))).scalars().all()
    return {"id": str(job.id), "engagement_id": str(job.engagement_id), "type": job.type, "options": job.options, "pins": job.pins, "draft": job.is_draft, "status": job.status, "error": job.error,
            "validation_report": job.validation_report, "queued_at": job.queued_at.isoformat(), "started_at": job.started_at.isoformat() if job.started_at else None,
            "finished_at": job.finished_at.isoformat() if job.finished_at else None, "artifacts": [artifact_view(a) for a in arts]}


async def list_jobs(db: AsyncSession, firm_id: uuid.UUID, engagement_id: uuid.UUID) -> list[dict[str, Any]]:
    await scope.get_engagement(db, engagement_id, firm_id)
    jobs = (await db.execute(select(ExportJob).where(ExportJob.engagement_id == engagement_id).order_by(ExportJob.queued_at.desc(), ExportJob.id))).scalars().all()
    return [await job_view(db, j) for j in jobs]


async def get_job(db: AsyncSession, firm_id: uuid.UUID, job_id: uuid.UUID) -> dict[str, Any]:
    job = await db.get(ExportJob, job_id)
    if job is None or job.firm_id != firm_id:
        raise NotFoundError("Export job not found")
    return await job_view(db, job)


async def artifact_file(db: AsyncSession, firm_id: uuid.UUID, artifact_id: uuid.UUID, store: FileStore):
    a = await db.get(ExportArtifact, artifact_id)
    if a is None or a.firm_id != firm_id:
        raise NotFoundError("Artefact not found")
    sf = await db.get(SourceFile, a.source_file_id)
    path = store.resolve(sf.storage_uri)
    if not path.exists():
        raise NotFoundError("The stored file is missing")
    return path, a

