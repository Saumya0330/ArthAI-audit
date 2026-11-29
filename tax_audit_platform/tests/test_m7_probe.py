import pytest
from sqlalchemy import select
from app.audit.orchestrator import execute_run
from app.models.audit_framework import Finding
from app.models.m7 import M7EntryScore, M7Profile
from app.services import audit_run_service as svc, input_service
from tests import factories as f
from tests.m7_dataset import m7_cases
from tests.test_m6_scrutiny import m6_engagement

pytestmark = pytest.mark.db


async def test_probe(db_session, file_store, session_factory, monkeypatch):
    monkeypatch.setattr(svc, "enqueue_audit_run", lambda run_id: None)
    eng = await m6_engagement(db_session, file_store, content=f.render_xml(m7_cases()))
    await input_service.put_input(db_session, eng.firm_id, eng.id, "m7.benford_min_population", value=60)
    run = await svc.start_run(db_session, eng.firm_id, eng.id, svc.StartRequest(stages=["m7.jet"]))
    await execute_run(run.id, session_factory)
    await db_session.refresh(run)
    print("RUN", run.status, run.error_summary)
    p = (await db_session.execute(select(M7Profile).where(M7Profile.audit_run_id == run.id))).scalar_one()
    print("RECON", p.reconciled, p.reconciliation)
    print("NOTES", p.notes)
    print("COUNTS", {k: v for k, v in p.attribute_counts.items() if v})
    print("BENFORD", {h: (t.get("mad"), t.get("lines"), t.get("skipped")) for h, t in p.benford.items()})
    rows = (await db_session.execute(select(M7EntryScore).where(M7EntryScore.audit_run_id == run.id, M7EntryScore.score >= 3).order_by(M7EntryScore.score.desc()))).scalars().all()
    for r in rows:
        print("S", r.score, r.day, r.voucher_type, r.amount, r.entered_by, r.attributes)
    fs = (await db_session.execute(select(Finding).where(Finding.audit_run_id == run.id, Finding.stage_key == "m7.jet").order_by(Finding.rule_id, Finding.amount))).scalars().all()
    for x in fs:
        print("F", x.rule_id, x.severity, x.amount, x.title[:60])
