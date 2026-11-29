"""Firm-scoped lookups (master C7). An object that belongs to another firm is reported exactly
like a missing one (404) so existence is never revealed."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.onboarding import ClientGstRegistration, EngagementMember
from app.models.source import DataSnapshot, IngestionJob, SourceFile
from app.models.staging import IngestionIssue
from app.models.tenancy import Client, Engagement
from app.services.errors import NotFoundError


async def get_client(db: AsyncSession, client_id: uuid.UUID, firm_id: uuid.UUID) -> Client:
    obj = await db.get(Client, client_id)
    if obj is None or obj.firm_id != firm_id:
        raise NotFoundError("Client not found")
    return obj


async def get_engagement(db: AsyncSession, engagement_id: uuid.UUID, firm_id: uuid.UUID) -> Engagement:
    obj = await db.get(Engagement, engagement_id)
    if obj is None or obj.firm_id != firm_id:
        raise NotFoundError("Engagement not found")
    return obj


async def get_gst_registration(db: AsyncSession, reg_id: uuid.UUID, firm_id: uuid.UUID) -> ClientGstRegistration:
    obj = await db.get(ClientGstRegistration, reg_id)
    if obj is None or obj.firm_id != firm_id:
        raise NotFoundError("GST registration not found")
    return obj


async def get_member(db: AsyncSession, member_id: uuid.UUID, firm_id: uuid.UUID) -> EngagementMember:
    obj = await db.get(EngagementMember, member_id)
    if obj is None or obj.firm_id != firm_id:
        raise NotFoundError("Member not found")
    return obj


async def get_source_file(db: AsyncSession, file_id: uuid.UUID, firm_id: uuid.UUID) -> SourceFile:
    obj = await db.get(SourceFile, file_id)
    if obj is None or obj.firm_id != firm_id:
        raise NotFoundError("Uploaded file not found")
    return obj


async def get_job(db: AsyncSession, job_id: uuid.UUID, firm_id: uuid.UUID) -> IngestionJob:
    row = (
        await db.execute(
            select(IngestionJob)
            .join(SourceFile, SourceFile.id == IngestionJob.source_file_id)
            .where(IngestionJob.id == job_id, SourceFile.firm_id == firm_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Ingestion job not found")
    return row


async def get_snapshot(db: AsyncSession, snapshot_id: uuid.UUID, firm_id: uuid.UUID) -> DataSnapshot:
    row = (
        await db.execute(
            select(DataSnapshot)
            .join(Engagement, Engagement.id == DataSnapshot.engagement_id)
            .where(DataSnapshot.id == snapshot_id, Engagement.firm_id == firm_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Snapshot not found")
    return row


async def get_issue(db: AsyncSession, issue_id: uuid.UUID, firm_id: uuid.UUID) -> IngestionIssue:
    row = (
        await db.execute(
            select(IngestionIssue)
            .join(IngestionJob, IngestionJob.id == IngestionIssue.job_id)
            .join(SourceFile, SourceFile.id == IngestionJob.source_file_id)
            .where(IngestionIssue.id == issue_id, SourceFile.firm_id == firm_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Issue not found")
    return row
