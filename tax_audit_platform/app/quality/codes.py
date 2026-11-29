"""Data-quality codes and severities."""
from enum import StrEnum


class Severity(StrEnum):
    BLOCKING = "blocking"
    WARNING = "warning"
    INFO = "info"


class DQCode(StrEnum):
    DQ001 = "DQ001"  # file parses; profile recognised
    DQ002 = "DQ002"  # company period covers engagement FY
    DQ003 = "DQ003"  # every voucher balances
    DQ004 = "DQ004"  # every reference (voucher line → ledger, etc.) resolves
    DQ005 = "DQ005"  # every ledger references an existing group; no group cycles
    DQ006 = "DQ006"  # duplicate source keys within the file
    DQ007 = "DQ007"  # voucher date outside engagement period
    DQ008 = "DQ008"  # duplicate voucher number within type + period
    DQ009 = "DQ009"  # cancelled / optional / post-dated counts
    DQ010 = "DQ010"  # opening + movement = closing (if Tally provides closing)
    DQ011 = "DQ011"  # trial balance nets to zero
    DQ012 = "DQ012"  # unusual sign for ledger nature
    DQ013 = "DQ013"  # unparseable date / number
    DQ014 = "DQ014"  # party ledger missing PAN / GSTIN
    DQ015 = "DQ015"  # near-duplicate names
    DQ016 = "DQ016"  # parsed count equals stored count
    DQ017 = "DQ017"  # Tally company PAN / GSTIN matches the client profile (M2)
    SYS001 = "SYS001"  # unexpected pipeline failure (not a data-quality finding)


DEFAULT_SEVERITY: dict[DQCode, Severity] = {
    DQCode.DQ001: Severity.BLOCKING,
    DQCode.DQ002: Severity.BLOCKING,
    DQCode.DQ003: Severity.BLOCKING,
    DQCode.DQ004: Severity.BLOCKING,
    DQCode.DQ005: Severity.BLOCKING,
    DQCode.DQ006: Severity.BLOCKING,
    DQCode.DQ007: Severity.WARNING,
    DQCode.DQ008: Severity.WARNING,
    DQCode.DQ009: Severity.INFO,
    DQCode.DQ010: Severity.BLOCKING,
    DQCode.DQ011: Severity.BLOCKING,
    DQCode.DQ012: Severity.WARNING,
    DQCode.DQ013: Severity.WARNING,
    DQCode.DQ014: Severity.INFO,
    DQCode.DQ015: Severity.INFO,
    DQCode.DQ016: Severity.BLOCKING,
    DQCode.DQ017: Severity.WARNING,
    DQCode.SYS001: Severity.BLOCKING,
}

DESCRIPTIONS: dict[DQCode, str] = {
    DQCode.DQ001: "File parses; format profile recognised",
    DQCode.DQ002: "Company period covers engagement financial year",
    DQCode.DQ003: "Every voucher balances (debit = credit)",
    DQCode.DQ004: "Every reference resolves to an existing master",
    DQCode.DQ005: "Every ledger references an existing group; no group cycles",
    DQCode.DQ006: "No duplicate source keys (GUID) within the file",
    DQCode.DQ007: "Voucher dates fall inside the engagement period",
    DQCode.DQ008: "No duplicate voucher numbers within type and period",
    DQCode.DQ009: "Cancelled / optional / post-dated voucher counts",
    DQCode.DQ010: "Opening + movement = closing (where the export provides closing)",
    DQCode.DQ011: "Trial balance nets to zero",
    DQCode.DQ012: "Closing sign is consistent with ledger nature",
    DQCode.DQ013: "Dates and numbers parse cleanly",
    DQCode.DQ014: "Party ledgers carry PAN / GSTIN",
    DQCode.DQ015: "No near-duplicate ledger / group names",
    DQCode.DQ016: "Parsed record count equals stored record count",
    DQCode.DQ017: "Tally company PAN / GSTIN matches the client profile",
    DQCode.SYS001: "Unexpected pipeline failure",
}
