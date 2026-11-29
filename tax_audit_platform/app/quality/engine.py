"""DQ check runner + gate logic.

Adding a check = write a ``DQCheck`` subclass in ``app/quality/checks.py`` (or any module
imported there) and decorate it with ``@register_check``. Nothing else changes.
"""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod

from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.context import PipelineContext
from app.models.staging import IngestionIssue


class DQCheck(ABC):
    code: str
    description: str
    severity: str  # default severity: "blocking", "warning", "info"

    @abstractmethod
    async def run(
        self,
        job_id: uuid.UUID,
        snapshot_id: uuid.UUID,
        db: AsyncSession,
        ctx: PipelineContext | None = None,
    ) -> list[IngestionIssue]:
        """Return issues found. ``ctx`` carries facts only the pipeline knows (parse-time
        counts, duplicate keys, issues raised while loading)."""


REGISTERED_CHECKS: list[type[DQCheck]] = []


def register_check(cls: type[DQCheck]) -> type[DQCheck]:
    REGISTERED_CHECKS.append(cls)
    return cls


async def run_all_checks(
    job_id: uuid.UUID,
    snapshot_id: uuid.UUID,
    db: AsyncSession,
    ctx: PipelineContext | None = None,
) -> list[IngestionIssue]:
    from app.quality import checks  # noqa: F401  (import registers the checks)

    all_issues: list[IngestionIssue] = []
    for check_cls in REGISTERED_CHECKS:
        issues = await check_cls().run(job_id, snapshot_id, db, ctx)
        for issue in issues:
            db.add(issue)
            all_issues.append(issue)
    await db.flush()
    return all_issues


def determine_gate(issues: list[IngestionIssue]) -> str:
    has_blocking = any(i.severity == "blocking" for i in issues)
    has_warning = any(i.severity == "warning" for i in issues)
    if has_blocking:
        return "fail"
    if has_warning:
        return "pass_with_warnings"
    return "pass"
