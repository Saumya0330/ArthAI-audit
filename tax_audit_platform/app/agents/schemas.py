"""Output schemas of the agents (M13 section 6). Every model output is validated against one of these and then against the pinned code lists before anything is stored."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class MappingItem(BaseModel):
    ledger_key: str
    head_code: str | None = None
    subhead_code: str | None = None
    tags: list[str] = Field(default_factory=list)
    party_attributes: dict[str, str] = Field(default_factory=dict)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(max_length=600)
    evidence: list[str] = Field(default_factory=list)  # voucher keys the suggestion rests on


class MappingSuggestions(BaseModel):
    items: list[MappingItem]


LEAD_CATEGORIES = ("personal_expense", "capital_in_revenue", "cash_loan", "related_party_payment", "income_not_in_revenue", "other")


class NarrationLead(BaseModel):
    category: Literal["personal_expense", "capital_in_revenue", "cash_loan", "related_party_payment", "income_not_in_revenue", "other"]
    voucher_keys: list[str] = Field(min_length=1)
    reason: str = Field(max_length=400)
    confidence: float = Field(ge=0, le=1)


class NarrationLeads(BaseModel):
    leads: list[NarrationLead]


class QueryPlanOut(BaseModel):
    plan: dict
    explanation: str = Field(default="", max_length=500)


class Claim(BaseModel):
    text: str
    type: Literal["amount", "date", "section", "party", "count", "percentage"]
    value: str
    source_id: str


class ClauseDraft(BaseModel):
    text: str = Field(max_length=4000)
    claims: list[Claim] = Field(default_factory=list)


class SentenceVerdict(BaseModel):
    sentence: str
    verdict: Literal["supported", "unsupported", "conclusory"]
    reason: str = Field(default="", max_length=400)


class VerifierOut(BaseModel):
    sentences: list[SentenceVerdict]


class TriageGroup(BaseModel):
    finding_ids: list[str] = Field(min_length=1)
    reason: str = Field(max_length=300)


class TriageOut(BaseModel):
    groups: list[TriageGroup]
    order: list[str]
    reasons: dict[str, str] = Field(default_factory=dict)


class LedgerLink(BaseModel):
    cy_ledger_key: str
    py_ledger_key: str
    reason: str = Field(max_length=300)
    confidence: float = Field(ge=0, le=1)


class LedgerLinks(BaseModel):
    links: list[LedgerLink]


class LawAnswer(BaseModel):
    answer: str = Field(max_length=3000)
    citations: list[str] = Field(default_factory=list)  # law_reference ref_ids
    found: bool = True
