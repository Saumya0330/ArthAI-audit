"""Import every model so ``Base.metadata`` is complete (Alembic autogenerate, create_all)."""
from app.models.aggregates import LedgerPeriodBalance
from app.models.audit import AuditEvent
from app.models.audit_framework import (
    AuditRun,
    AuditRunStage,
    EngagementInputValue,
    Finding,
    FindingEvent,
    FindingEvidence,
    InputDefinition,
    LawReference,
    RulePack,
    RuleParam,
    Suggestion,
)
from app.models.canonical import (
    BillAllocation,
    CostCentre,
    Ledger,
    LedgerGroup,
    StockItem,
    Voucher,
    VoucherInventoryLine,
    VoucherLine,
    VoucherType,
)
from app.models.m4 import (
    M4CashDayBalance,
    M4OpenBill,
    M4OpeningComparison,
    M4PartyBalance,
    M4PyBalance,
    M4StockSummary,
    M4StockTotals,
    M4TbLine,
    M4TbSummary,
)
from app.models.m6 import M6CashSummary
from app.models.m11 import FirmMember, FirmProfile, Form3cdClauseEdit, Form3cdClauseValue, Form3cdDocument, ReportParticulars  # noqa: F401
from app.models.m12 import ExportArtifact, ExportJob, ReviewNote, ReviewSignoff  # noqa: F401
from app.models.m13 import AgentRun, FirmAiSettings, LlmCall, LlmResultCache, QueryPlan  # noqa: F401
from app.models.m10 import (
    M10Clause34, M10CreditRecon, M10DeductionEvent, M10Deposit, M10PayeeSection, TdsPortalEntry, TdsPortalFile,
)
from app.models.m9 import M9BooksGstDoc, M9Clause44, M9Match, M9MatchDecision, M9Summary, PortalDocument, PortalFile
from app.models.m8 import FsAdjustment, M8Note, M8StatementLine, M8TieOut
from app.models.m7 import M7EntryScore, M7Profile
from app.models.mapping import (
    FsHead, FsTaxonomy, MappingChange, MappingEntry, MappingRule, MappingRuleset, MappingVersion, TaxTag,
)
from app.models.onboarding import ClientGstRegistration, EngagementMember, EngagementProfile
from app.models.source import DataSnapshot, IngestionChunk, IngestionJob, SourceFile
from app.models.staging import IngestionIssue, SourceRecord
from app.models.tenancy import AppUser, Client, Engagement, Firm

__all__ = [
    "FirmMember", "FirmProfile", "Form3cdClauseEdit", "Form3cdClauseValue", "Form3cdDocument", "ReportParticulars", "M10Clause34", "M10CreditRecon", "M10DeductionEvent", "M10Deposit", "M10PayeeSection", "TdsPortalEntry", "TdsPortalFile", "M9BooksGstDoc", "M9Clause44", "M9Match", "M9MatchDecision", "M9Summary", "PortalDocument", "PortalFile", "FsAdjustment", "M8Note", "M8StatementLine", "M8TieOut", "M6CashSummary", "M7EntryScore", "M7Profile", "FsHead", "FsTaxonomy", "MappingChange", "MappingEntry", "MappingRule", "MappingRuleset", "MappingVersion", "TaxTag",
    "M4CashDayBalance", "M4OpenBill", "M4OpeningComparison", "M4PartyBalance", "M4PyBalance", "M4StockSummary",
    "M4StockTotals", "M4TbLine", "M4TbSummary",
    "AuditRun", "AuditRunStage", "EngagementInputValue", "Finding", "FindingEvent", "FindingEvidence",
    "InputDefinition", "LawReference", "RulePack", "RuleParam", "Suggestion",
    "AppUser", "AuditEvent", "BillAllocation", "Client", "ClientGstRegistration", "CostCentre", "DataSnapshot",
    "Engagement", "EngagementMember", "EngagementProfile", "Firm", "IngestionChunk", "IngestionIssue", "IngestionJob", "Ledger",
    "LedgerGroup", "LedgerPeriodBalance", "SourceFile", "SourceRecord", "StockItem",
    "Voucher", "VoucherInventoryLine", "VoucherLine", "VoucherType",
]
