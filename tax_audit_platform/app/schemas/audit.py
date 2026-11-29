"""M3 request/response schemas. Money and rates are serialised as decimal STRINGS (master C5)."""
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Money(BaseModel):
    """Marker base for schemas with Decimal fields. Pydantic v2 serialises Decimal to a JSON STRING
    (``"5900.00"``), which is what the contract requires (C5); tests assert it."""


# ---------------------------------------------------------------- library (read-only)
class StageOut(BaseModel):
    key: str
    module: str
    title: str
    description: str
    depends_on: list[str]
    optional_depends_on: list[str]
    requires: dict[str, Any]


class RuleOut(BaseModel):
    rule_id: str
    version: str
    stage: str
    title: str
    description: str
    citations: list[str]
    params: list[str]
    inputs: list[str]
    review_status: str
    default_severity: str


class RulePackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pack_id: str
    version: str
    title: str
    supported_fy_from: date
    supported_fy_to: date
    review_status: str
    release_notes: list | None
    loaded_at: datetime


class ParamOut(BaseModel):
    key: str
    type: str
    scope: str
    description: str | None
    verify_status: str
    citations: list[str]
    windows: list[dict[str, Any]]  # {value, effective_from, effective_to}


class LawReferenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ref_id: str
    source_type: str
    authority_level: int
    title: str
    citation_text: str
    summary: str | None
    url: str | None
    effective_from: date | None
    effective_to: date | None
    version: str


# ---------------------------------------------------------------- inputs
class InputDefinitionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    type: str
    options: list | None
    table_columns: list | None
    default: Any | None
    required_for_stages: list[str]
    help: str | None
    citations: list[str]


class InputItemOut(BaseModel):
    key: str
    label: str
    type: str
    value: Any | None
    file_id: uuid.UUID | None
    source: Literal["entered", "default", "derived", "missing"]
    version: int | None
    note: str | None
    entered_by: uuid.UUID | None
    entered_at: datetime | None


class InputsOut(BaseModel):
    items: list[InputItemOut]
    missing_required: dict[str, list[str]]


class InputPut(BaseModel):
    value: Any | None = None
    file_id: uuid.UUID | None = None
    note: str | None = None


class InputValueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    value: Any | None
    file_id: uuid.UUID | None
    version: int
    is_current: bool
    note: str | None
    entered_by: uuid.UUID | None
    entered_at: datetime


# ---------------------------------------------------------------- runs / stages
class HeadOut(BaseModel):
    audit_run_id: uuid.UUID
    finished_at: datetime | None
    finding_counts: dict[str, int]


class StageStatusOut(BaseModel):
    stage_key: str
    module: str
    title: str
    depends_on: list[str]
    head: HeadOut | None
    stale: bool
    stale_reasons: list[str]
    running: bool
    newer_rule_pack_available: bool


class StageStatusResponse(BaseModel):
    stages: list[StageStatusOut]


class AuditRunStart(BaseModel):
    stages: list[str] = Field(min_length=1)
    include_dependencies: bool = True
    rule_pack_version: str | None = None


class AuditRunStarted(BaseModel):
    audit_run_id: uuid.UUID
    stages_planned: list[str]


class RulePackRef(BaseModel):
    pack_id: str
    version: str


class RunStageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stage_key: str
    seq: int
    status: str
    skipped_reason: str | None
    finding_count: int
    rules_executed: list | None
    checksum: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class AuditRunOut(BaseModel):
    id: uuid.UUID
    engagement_id: uuid.UUID
    status: str
    cancel_requested: bool
    snapshot_id: uuid.UUID
    mapping_version_id: uuid.UUID | None
    rule_pack: RulePackRef
    params_digest: str
    inputs_digest: str
    code_version: str
    stages_requested: list[str]
    stages_planned: list[str]
    checksum: str | None
    reproduces_run_id: uuid.UUID | None
    reproducible: bool | None
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_summary: str | None
    stages: list[RunStageOut] = []


# ---------------------------------------------------------------- findings
class FindingOut(_Money):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    audit_run_id: uuid.UUID
    stage_key: str
    module: str
    rule_id: str
    rule_version: str
    rule_review_status: str
    fingerprint: str
    severity: str
    category: str | None
    title: str
    detail: str
    amount: Decimal | None
    status: str
    conclusion: str | None
    needs_reconfirmation: bool
    evidence_count: int
    evidence_truncated: int
    citations: list[str]
    population: dict | None
    parameters: dict | None
    extra: dict | None
    carried_from_finding_id: uuid.UUID | None
    assigned_to: uuid.UUID | None
    created_at: datetime
    last_event_at: datetime | None


class EvidenceOut(_Money):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    evidence_type: str
    ref_id: uuid.UUID | None
    natural_key: str | None
    role: str
    amount: Decimal | None
    display: dict | None


class FindingEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_type: str
    from_status: str | None
    to_status: str | None
    conclusion: str | None
    note: str | None
    actor_id: uuid.UUID | None
    at: datetime


class FindingDetailOut(BaseModel):
    finding: FindingOut
    evidence: list[EvidenceOut]
    events: list[FindingEventOut]
    citations: list[LawReferenceOut]


class TransitionRequest(BaseModel):
    to_status: str
    conclusion: str | None = None
    note: str | None = None


class BulkTransitionRequest(TransitionRequest):
    finding_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)


class BulkResult(BaseModel):
    finding_id: str
    ok: bool
    status: str | None = None
    detail: str | None = None
    errors: list[dict] = []


class BulkTransitionResponse(BaseModel):
    results: list[BulkResult]


class CommentRequest(BaseModel):
    note: str


class AssignRequest(BaseModel):
    user_id: uuid.UUID | None = None


# ---------------------------------------------------------------- suggestions
class SuggestionOut(_Money):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    engagement_id: uuid.UUID
    audit_run_id: uuid.UUID | None
    kind: str
    target_type: str | None
    target_ref: str | None
    payload: dict
    rationale: str | None
    cited_evidence: list | None
    confidence: Decimal | None
    provider: str | None
    model_id: str | None
    task_alias: str | None
    prompt_version: str | None
    verifier_status: str
    verifier_report: dict | None
    status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    applied_ref: str | None
    created_at: datetime


class AcceptRequest(BaseModel):
    edits: dict[str, Any] | None = None
    note: str | None = None


class RejectRequest(BaseModel):
    note: str


# ---------------------------------------------------------------- misc
class IssueFilter(BaseModel):
    severity: Literal["blocking", "warning", "info"] | None = None
    code: str | None = None


class BulkDispositionRequest(BaseModel):
    issue_ids: list[uuid.UUID] | None = None
    filter: IssueFilter | None = None
    disposition: Literal["acknowledged", "waived", "needs_fix"]
    note: str | None = None

    @model_validator(mode="after")
    def _selection(self) -> "BulkDispositionRequest":
        if not self.issue_ids and not (self.filter and (self.filter.severity or self.filter.code)):
            raise ValueError("Send issue_ids or a filter with severity and/or code")
        return self


class BulkDispositionResult(BaseModel):
    issue_id: str
    ok: bool
    detail: str | None = None


class BulkDispositionResponse(BaseModel):
    results: list[BulkDispositionResult]
    updated: int
    failed: int


class ArchiveRequest(BaseModel):
    note: str | None = None
