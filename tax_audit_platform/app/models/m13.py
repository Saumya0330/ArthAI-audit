"""M13 tables (M13 section 8): firm AI settings, LLM call log, result cache, agent runs, query plans. Must stay identical to migration ``0014_m13_agents``.
No prompt or completion text is stored in ``llm_call`` (usage only). The ``debug_capture`` setting exists but nothing stores content yet (the plan needs encryption at rest and a 7 day purge: not built)."""
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Numeric, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._common import JSON, created_ts, tstz, uuid_pk

AGENT_RUN_STATUSES = ("queued", "running", "completed", "failed")


class FirmAiSettings(Base):
    __tablename__ = "firm_ai_settings"

    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    use_firm_history: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    allow_party_names: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    debug_capture: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    monthly_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    style_guide: Mapped[str | None] = mapped_column(Text)
    alias_flags: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))  # {alias: false} switches one agent off
    updated_at: Mapped[datetime | None] = tstz()


class LlmCall(Base):
    __tablename__ = "llm_call"
    __table_args__ = (Index("ix_llm_call_firm_created", "firm_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("engagement.id"))
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    inputs_digest: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cache_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0, server_default="0")
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    stop_reason: Mapped[str | None] = mapped_column(Text)
    request_id: Mapped[str | None] = mapped_column(Text)
    fallback_used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    outcome: Mapped[str] = mapped_column(Text, nullable=False, default="ok", server_default="ok")  # ok | refused | invalid_output | error
    purpose: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_ts()


class LlmResultCache(Base):
    __tablename__ = "llm_result_cache"
    __table_args__ = (UniqueConstraint("firm_id", "task", "prompt_version", "inputs_digest", name="uq_llm_result_cache_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_version: Mapped[str] = mapped_column(Text, nullable=False)
    inputs_digest: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = created_ts()


class AgentRun(Base):
    __tablename__ = "agent_run"
    __table_args__ = (CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="status"), Index("ix_agent_run_engagement", "engagement_id", "created_at"))

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False, default="manual", server_default="manual")
    scope: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="queued", server_default="queued")
    suggestion_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    llm_call_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    notes: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default=text("'[]'::jsonb"))  # what was skipped or refused, never hidden
    error: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = created_ts()
    finished_at: Mapped[datetime | None] = tstz()


class QueryPlan(Base):
    __tablename__ = "query_plan"
    __table_args__ = (Index("ix_query_plan_engagement", "engagement_id", "created_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    firm_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("firm.id"), nullable=False)
    engagement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("engagement.id"), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    plan: Mapped[dict] = mapped_column(JSON, nullable=False)
    validation: Mapped[dict] = mapped_column(JSON, nullable=False)
    stats: Mapped[dict | None] = mapped_column(JSON)  # row count, truncated, run time
    result_digest: Mapped[str | None] = mapped_column(Text)
    saved_name: Mapped[str | None] = mapped_column(Text)  # set when the plan is saved as a custom report
    snapshot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("data_snapshot.id"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = created_ts()
