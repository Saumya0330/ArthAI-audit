"""Enumerations shared by the audit framework (M3). Plain tuples so ORM CHECKs, schemas and
services agree on one list."""
from __future__ import annotations

RUN_STATUSES = ("queued", "running", "completed", "partial", "failed", "cancelled")
ACTIVE_RUN_STATUSES = ("queued", "running")
STAGE_STATUSES = ("pending", "running", "completed", "failed", "skipped")

SEVERITIES = ("high", "medium", "low", "info")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}  # high first

FINDING_STATUSES = ("open", "investigating", "escalated", "closed")
CONCLUSIONS = ("no_exception", "exception_reportable", "exception_not_reportable")
FINDING_EVENT_TYPES = (
    "created", "carried_forward", "status_changed", "comment", "assigned", "reconfirmation_required",
)
EVIDENCE_TYPES = (
    "voucher", "voucher_line", "ledger", "ledger_group", "source_record", "portal_record",
    "engagement_input", "fs_line", "stage_output",
)
EVIDENCE_ROLES = ("primary", "related")

REVIEW_STATUSES = ("draft", "ca_reviewed")
VERIFY_STATUSES = ("unverified", "ca_reviewed")

PARAM_TYPES = ("money", "integer", "percent", "days", "date", "boolean", "text", "enum", "list", "table")
PARAM_SCOPES = ("fy", "transaction_date")
INPUT_TYPES = ("text", "enum", "boolean", "money", "integer", "percent", "date", "table", "file")
LAW_SOURCE_TYPES = ("act", "rule", "notification", "circular", "icai_gn", "sa", "as", "secondary")

SUGGESTION_KINDS = ("ledger_mapping", "tax_tag", "finding_lead", "query_plan", "draft_text", "triage_rank",
                    "py_ledger_link", "party_attribute", "fs_adjustment")
SUGGESTION_STATUSES = ("pending", "accepted", "rejected", "superseded", "expired")
VERIFIER_STATUSES = ("not_required", "passed", "failed")

# Engagement lifecycle (M3 §9.5). 'active' and 'archived' already existed in M2.
ENGAGEMENT_STATUSES = ("active", "in_audit", "under_review", "signed_off", "archived")
LOCKED_ENGAGEMENT_STATUSES = ("signed_off", "archived")

# Finding status machine (M3 §7.1): from -> allowed targets
# Exactly the arrows of the §7.1 diagram: open -> investigating -> closed, escalated is a side
# state entered from open/investigating and left only by closing, closed -> open is the reopen.
FINDING_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("investigating", "escalated"),
    "investigating": ("escalated", "closed"),
    "escalated": ("closed",),
    "closed": ("open",),
}
NOTE_REQUIRED_TARGETS = ("escalated", "closed")  # plus the reopen (closed -> open)
