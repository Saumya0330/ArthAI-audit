"""State shared by pipeline stages: the issue collector and the run context.

Loaders and normalisation steps do not write issues to the DB directly. They hand them to the
``IssueCollector``; the DQ engine later emits them through the check that owns the code
(DQ001/DQ004/DQ005/DQ013 …), so *every* issue goes through one gate.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.models.staging import IngestionIssue
from app.quality.codes import DEFAULT_SEVERITY, DQCode, Severity

MAX_ISSUES_PER_CODE = 2000  # guard against a corrupt file producing millions of rows


def make_issue(
    job_id: uuid.UUID,
    code: DQCode | str,
    message: str,
    *,
    severity: Severity | str | None = None,
    source_record_id: uuid.UUID | None = None,
    context: dict[str, Any] | None = None,
) -> IngestionIssue:
    code = DQCode(code)
    sev = Severity(severity) if severity is not None else DEFAULT_SEVERITY[code]
    return IngestionIssue(
        id=uuid.uuid4(),
        job_id=job_id,
        severity=sev.value,
        code=code.value,
        message=message,
        source_record_id=source_record_id,
        context=context,
    )


@dataclass
class IssueCollector:
    job_id: uuid.UUID
    _by_code: dict[str, list[IngestionIssue]] = field(default_factory=lambda: defaultdict(list))
    _overflow: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def add(
        self,
        code: DQCode | str,
        message: str,
        *,
        severity: Severity | str | None = None,
        source_record_id: uuid.UUID | None = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        code = DQCode(code)
        bucket = self._by_code[code.value]
        if len(bucket) >= MAX_ISSUES_PER_CODE:
            self._overflow[code.value] += 1
            return
        bucket.append(
            make_issue(
                self.job_id, code, message,
                severity=severity, source_record_id=source_record_id, context=context,
            )
        )

    def pop(self, code: DQCode | str) -> list[IngestionIssue]:
        """Remove and return all issues collected for ``code`` (plus an overflow summary)."""
        code = DQCode(code)
        issues = self._by_code.pop(code.value, [])
        dropped = self._overflow.pop(code.value, 0)
        if dropped:
            issues.append(
                make_issue(
                    self.job_id, code,
                    f"{dropped} further {code.value} issues were not recorded individually "
                    f"(limit {MAX_ISSUES_PER_CODE} per code).",
                    severity=issues[0].severity if issues else None,
                    context={"suppressed": dropped},
                )
            )
        return issues

    def count(self, code: DQCode | str) -> int:
        code = DQCode(code)
        return len(self._by_code.get(code.value, [])) + self._overflow.get(code.value, 0)

    def all_codes(self) -> list[str]:
        return sorted(set(self._by_code) | set(self._overflow))


@dataclass
class PipelineContext:
    """Facts gathered while the pipeline runs that the DQ checks need."""

    job_id: uuid.UUID
    snapshot_id: uuid.UUID | None = None
    record_counts: dict[str, int] = field(default_factory=dict)  # parsed, by record type
    duplicate_keys: dict[str, list[str]] = field(default_factory=dict)  # record type → dup keys
    collector: IssueCollector | None = None

    def __post_init__(self) -> None:
        if self.collector is None:
            self.collector = IssueCollector(self.job_id)
