"""Top-level API router. A later module adds itself with one ``include_router`` line here."""
from fastapi import APIRouter

from app.api import (
    audit_runs,
    clients,
    engagement_inputs,
    engagement_profile,
    engagements,
    m8,
    m10,
    m11,
    m12,
    m13,
    m9,
    explorer,
    findings,
    ingestion_jobs,
    issues,
    mapping,
    m4_outputs,
    m6,
    m7,
    onboarding,
    rule_packs,
    session,
    snapshots,
    suggestions,
    uploads,
)

api_router = APIRouter(prefix="/api/v1")
# Frontend prerequisites (contract §6L)
api_router.include_router(session.session_router, prefix="/session", tags=["session"])
api_router.include_router(session.me_router, prefix="", tags=["session"])
api_router.include_router(session.firm_users_router, prefix="/firm", tags=["session"])
api_router.include_router(session.engagement_list_router, prefix="/engagements", tags=["engagements"])
api_router.include_router(session.dashboard_router, prefix="", tags=["session"])
# M1
api_router.include_router(engagements.router, prefix="/engagements", tags=["engagements"])
api_router.include_router(uploads.engagement_uploads_router, prefix="/engagements", tags=["uploads"])
api_router.include_router(uploads.router, prefix="/uploads", tags=["uploads"])
api_router.include_router(ingestion_jobs.router, prefix="/ingestion-jobs", tags=["ingestion"])
api_router.include_router(snapshots.router, prefix="/snapshots", tags=["snapshots"])
api_router.include_router(issues.router, prefix="/ingestion-issues", tags=["issues"])
# M2
api_router.include_router(clients.router, prefix="/clients", tags=["clients"])
api_router.include_router(clients.gst_router, prefix="/gst-registrations", tags=["clients"])
api_router.include_router(onboarding.router, prefix="/onboarding", tags=["onboarding"])
api_router.include_router(onboarding.reference_router, prefix="/reference", tags=["onboarding"])
api_router.include_router(engagement_profile.router, prefix="/engagements", tags=["engagement-setup"])
api_router.include_router(engagement_profile.members_router, prefix="/engagement-members", tags=["engagement-setup"])
# M3
api_router.include_router(rule_packs.stages_router, prefix="/stages", tags=["audit-library"])
api_router.include_router(rule_packs.rules_router, prefix="/rules", tags=["audit-library"])
api_router.include_router(rule_packs.packs_router, prefix="/rule-packs", tags=["audit-library"])
api_router.include_router(rule_packs.law_router, prefix="/law-references", tags=["audit-library"])
api_router.include_router(engagement_inputs.router, prefix="/engagements", tags=["engagement-inputs"])
api_router.include_router(audit_runs.engagement_router, prefix="/engagements", tags=["audit-runs"])
api_router.include_router(audit_runs.router, prefix="/audit-runs", tags=["audit-runs"])
api_router.include_router(findings.engagement_router, prefix="/engagements", tags=["findings"])
api_router.include_router(findings.router, prefix="/findings", tags=["findings"])
api_router.include_router(suggestions.engagement_router, prefix="/engagements", tags=["suggestions"])
api_router.include_router(suggestions.router, prefix="/suggestions", tags=["suggestions"])
# M4
api_router.include_router(explorer.router, prefix="/engagements", tags=["m4-explorer"])
api_router.include_router(m4_outputs.run_router, prefix="/audit-runs", tags=["m4-outputs"])
api_router.include_router(m4_outputs.engagement_router, prefix="/engagements", tags=["m4-outputs"])
api_router.include_router(m4_outputs.template_router, prefix="/m4", tags=["m4-outputs"])
# M5
api_router.include_router(mapping.taxonomy_router, prefix="/fs-taxonomies", tags=["m5-mapping"])
api_router.include_router(mapping.tags_router, prefix="/tax-tags", tags=["m5-mapping"])
api_router.include_router(mapping.engagement_router, prefix="/engagements", tags=["m5-mapping"])
api_router.include_router(mapping.versions_router, prefix="/mapping-versions", tags=["m5-mapping"])
api_router.include_router(mapping.entries_router, prefix="/mapping-entries", tags=["m5-mapping"])
api_router.include_router(m6.run_router, prefix="/audit-runs", tags=["m6-scrutiny"])
api_router.include_router(m6.calendar_router, prefix="/calendars", tags=["m6-scrutiny"])
api_router.include_router(m7.run_router, prefix="/audit-runs", tags=["m7-jet"])
api_router.include_router(m7.jet_router, prefix="/jet", tags=["m7-jet"])
api_router.include_router(m8.run_router, prefix="/audit-runs", tags=["m8-statements"])
api_router.include_router(m8.engagement_router, prefix="/engagements", tags=["m8-statements"])
api_router.include_router(m8.adjustment_router, prefix="/fs-adjustments", tags=["m8-statements"])
api_router.include_router(m9.engagement_router, prefix="/engagements", tags=["m9-gst"])
api_router.include_router(m9.portal_router, prefix="/portal-files", tags=["m9-gst"])
api_router.include_router(m9.run_router, prefix="/audit-runs", tags=["m9-gst"])
api_router.include_router(m10.run_router, prefix="/audit-runs", tags=["m10-tds"])
api_router.include_router(m10.engagement_router, prefix="/engagements", tags=["m10-tds"])
api_router.include_router(m10.file_router, prefix="/tds-files", tags=["m10-tds"])
api_router.include_router(m11.catalog_router, prefix="/form3cd", tags=["m11-form3cd"])
api_router.include_router(m11.engagement_router, prefix="/engagements", tags=["m11-form3cd"])
api_router.include_router(m11.firm_router, prefix="", tags=["m11-form3cd"])
api_router.include_router(m11.run_router, prefix="/audit-runs", tags=["m11-form3cd"])
api_router.include_router(m12.engagement_router, prefix="/engagements", tags=["m12-review-export"])
api_router.include_router(m12.note_router, prefix="/review-notes", tags=["m12-review-export"])
api_router.include_router(m12.job_router, prefix="/export-jobs", tags=["m12-review-export"])
api_router.include_router(m12.artifact_router, prefix="/export-artifacts", tags=["m12-review-export"])
api_router.include_router(m13.firm_router, prefix="", tags=["m13-agents"])
api_router.include_router(m13.engagement_router, prefix="/engagements", tags=["m13-agents"])
api_router.include_router(m13.run_router, prefix="/agent-runs", tags=["m13-agents"])
api_router.include_router(m13.saved_router, prefix="/saved-queries", tags=["m13-agents"])
