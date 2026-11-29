/**
 * Label + tone tables, one per contract enum (FRONTEND_PLAN §4.4). Unknown values fall back to a
 * humanised raw string with a neutral tone — never hide a value the API sends.
 */
import { humanize } from "./format";

export type Tone = "ok" | "warn" | "danger" | "info" | "neutral" | "accent";
export interface EnumEntry {
  label: string;
  tone: Tone;
}
export type EnumTable = Record<string, EnumEntry>;

const e = (label: string, tone: Tone = "neutral"): EnumEntry => ({ label, tone });

export const ENUMS = {
  ingestionJobStatus: {
    queued: e("Queued", "info"),
    parsing: e("Parsing", "accent"),
    staging: e("Staging", "accent"),
    resolving: e("Resolving", "accent"),
    loading: e("Loading", "accent"),
    aggregating: e("Aggregating", "accent"),
    checking: e("Checking", "accent"),
    completed: e("Completed", "ok"),
    failed: e("Failed", "danger"),
  },
  gateResult: {
    pass: e("Passed", "ok"),
    pass_with_warnings: e("Passed with warnings", "warn"),
    fail: e("Failed", "danger"),
  },
  snapshotStatus: {
    building: e("Building", "info"),
    ready: e("Ready", "ok"),
    ready_with_warnings: e("Ready with warnings", "warn"),
    failed: e("Failed", "danger"),
  },
  sourceFileStatus: {
    uploaded: e("Uploaded", "info"),
    ingesting: e("Ingesting", "accent"),
    ingested: e("Ingested", "ok"),
    failed: e("Failed", "danger"),
  },
  issueSeverity: {
    blocking: e("Blocking", "danger"),
    warning: e("Warning", "warn"),
    info: e("Info", "info"),
  },
  issueDisposition: {
    acknowledged: e("Acknowledged", "ok"),
    waived: e("Waived", "info"),
    needs_fix: e("Needs fix", "warn"),
  },
  constitution: {
    individual: e("Individual"),
    huf: e("HUF"),
    partnership_firm: e("Partnership firm"),
    llp: e("LLP"),
    aop: e("AOP"),
    boi: e("BOI"),
    trust: e("Trust"),
    ajp: e("Artificial juridical person"),
    local_authority: e("Local authority"),
    government: e("Government"),
    company: e("Company", "warn"),
  },
  onboardingStatus: {
    draft: e("Draft", "info"),
    complete: e("Complete", "ok"),
    legacy: e("Needs re-validation", "warn"),
    archived: e("Archived"),
  },
  gstRegistrationStatus: {
    registered: e("Registered", "ok"),
    unregistered: e("Unregistered"),
    unknown: e("Not known", "warn"),
  },
  gstRegType: {
    regular: e("Regular"),
    composition: e("Composition"),
    casual: e("Casual"),
    sez_unit: e("SEZ unit"),
    sez_developer: e("SEZ developer"),
    isd: e("ISD"),
    other: e("Other"),
  },
  gstRegStatus: {
    active: e("Active", "ok"),
    cancelled: e("Cancelled", "danger"),
    suspended: e("Suspended", "warn"),
  },
  engagementStatus: {
    active: e("Active", "info"),
    in_audit: e("In audit", "accent"),
    under_review: e("Under review", "warn"),
    signed_off: e("Signed off", "ok"),
    archived: e("Archived"),
  },
  rulePack: {
    it1961: e("IT Act 1961"),
    it2025: e("IT Act 2025"),
  },
  memberRole: {
    partner: e("Partner"),
    designated_partner: e("Designated partner"),
    member: e("Member"),
    trustee: e("Trustee"),
    karta: e("Karta"),
    coparcener: e("Coparcener"),
    beneficiary: e("Beneficiary"),
  },
  triState: {
    yes: e("Yes"),
    no: e("No"),
    unknown: e("Not known", "warn"),
  },
  activityType: {
    business: e("Business"),
    profession: e("Profession"),
    both: e("Both"),
    unknown: e("Not known", "warn"),
  },
  presumptiveScheme: {
    none: e("None"),
    "44AD": e("44AD"),
    "44ADA": e("44ADA"),
    "44AE": e("44AE"),
    "44BB": e("44BB"),
    "44BBB": e("44BBB"),
    unknown: e("Not known", "warn"),
  },
  taxRegime: {
    default_new: e("New regime (default)"),
    opted_out_old: e("Opted out (old regime)"),
    not_applicable: e("Not applicable"),
    unknown: e("Not known", "warn"),
  },
  readinessStatus: {
    ok: e("Done", "ok"),
    warning: e("Check", "warn"),
    missing: e("Missing", "danger"),
  },
  auditRunStatus: {
    queued: e("Queued", "info"),
    running: e("Running", "accent"),
    completed: e("Completed", "ok"),
    partial: e("Partial", "warn"),
    failed: e("Failed", "danger"),
    cancelled: e("Cancelled"),
  },
  auditRunStageStatus: {
    pending: e("Pending", "info"),
    running: e("Running", "accent"),
    completed: e("Completed", "ok"),
    failed: e("Failed", "danger"),
    skipped: e("Skipped"),
  },
  severity: {
    high: e("High", "danger"),
    medium: e("Medium", "warn"),
    low: e("Low", "info"),
    info: e("Info"),
  },
  findingStatus: {
    open: e("Open", "danger"),
    investigating: e("Investigating", "accent"),
    escalated: e("Escalated", "warn"),
    closed: e("Closed", "ok"),
  },
  conclusion: {
    no_exception: e("No exception", "ok"),
    exception_reportable: e("Exception — reportable", "danger"),
    exception_not_reportable: e("Exception — not reportable", "warn"),
  },
  ruleReviewStatus: {
    draft: e("Draft rule", "warn"),
    ca_reviewed: e("CA-reviewed", "ok"),
  },
  staleReason: {
    SNAPSHOT_CHANGED: e("Data changed", "warn"),
    MAPPING_CHANGED: e("Mapping changed", "warn"),
    INPUTS_CHANGED: e("Inputs changed", "warn"),
    DEPENDENCY_RERUN: e("Earlier step re-run", "warn"),
  },
  suggestionKind: {
    ledger_mapping: e("Ledger mapping"),
    tax_tag: e("Tax tag"),
    party_attribute: e("Party attribute"),
    finding_lead: e("Finding lead"),
    query_plan: e("Query plan"),
    draft_text: e("Draft text"),
    triage_rank: e("Review order"),
    py_ledger_link: e("Prior-year link"),
    fs_adjustment: e("Statement adjustment"),
  },
  suggestionStatus: {
    pending: e("Pending", "accent"),
    accepted: e("Accepted", "ok"),
    rejected: e("Rejected"),
    superseded: e("Superseded"),
    expired: e("Expired"),
  },
  verifierStatus: {
    not_required: e("Check not required"),
    passed: e("Check passed", "ok"),
    failed: e("Check failed", "danger"),
  },
  mappingVersionStatus: {
    draft: e("Draft", "accent"),
    approved: e("Approved", "ok"),
    superseded: e("Superseded"),
    discarded: e("Discarded"),
  },
  provenance: {
    carry_forward: e("Carried forward"),
    member: e("Member"),
    name_rule: e("Name rule"),
    group_rule: e("Group rule"),
    party_rule: e("Party rule"),
    manual: e("Manual", "accent"),
    suggestion: e("AI suggestion", "accent"),
    csv: e("CSV import"),
  },
  classificationBasis: {
    all_current: e("All current"),
    all_non_current: e("All non-current"),
    split: e("Split"),
  },
  partyType: {
    customer: e("Customer"),
    supplier: e("Supplier"),
    both: e("Customer and supplier"),
    employee: e("Employee"),
    partner: e("Partner"),
    bank: e("Bank"),
    government: e("Government"),
    other: e("Other"),
  },
  partyGstType: {
    regular: e("Regular"),
    composition: e("Composition"),
    unregistered: e("Unregistered"),
    sez: e("SEZ"),
    overseas: e("Overseas"),
    unknown: e("Not known", "warn"),
  },
  deducteeType: {
    individual: e("Individual"),
    huf: e("HUF"),
    firm: e("Firm"),
    company: e("Company"),
    aop_boi: e("AOP / BOI"),
    trust: e("Trust"),
    government: e("Government"),
    other: e("Other"),
    unknown: e("Not known", "warn"),
  },
  msmeStatus: {
    micro: e("Micro"),
    small: e("Small"),
    medium: e("Medium"),
    not_msme: e("Not MSME"),
    unknown: e("Not known", "warn"),
  },
  payeeCategory: {
    bank_post_office: e("Bank / post office"),
    senior_citizen: e("Senior citizen"),
    other: e("Other"),
    unknown: e("Not known", "warn"),
  },
  openingStatus: {
    matched: e("Matched", "ok"),
    differs: e("Differs", "danger"),
    py_only: e("Prior year only", "warn"),
    cy_only: e("Current year only", "warn"),
    pl_ledger_with_opening: e("P&L ledger with opening", "warn"),
  },
  fsAdjustmentStatus: {
    proposed: e("Proposed", "accent"),
    accepted: e("Accepted", "ok"),
    rejected: e("Rejected"),
  },
  fsAdjustmentType: {
    reclassification: e("Reclassification"),
    adjustment: e("Adjustment"),
  },
  portalFileStatus: {
    parsed: e("Parsed", "ok"),
    failed: e("Failed", "danger"),
  },
  gstBucket: {
    matched: e("Matched", "ok"),
    matched_with_differences: e("Matched with differences", "warn"),
    probable: e("Probable", "accent"),
    only_in_books: e("Only in books", "danger"),
    only_in_portal: e("Only in portal", "danger"),
  },
  creditBucket: {
    matched: e("Matched", "ok"),
    variance: e("Variance", "warn"),
    books_only: e("Books only", "danger"),
    "26as_only": e("26AS only", "danger"),
  },
  depositStatus: {
    in_time: e("In time", "ok"),
    late: e("Late", "warn"),
    not_deposited: e("Not deposited", "danger"),
  },
  tdsApplicability: {
    applicable: e("Applicable", "accent"),
    below_threshold: e("Below threshold"),
    not_applicable_entity: e("Not applicable to entity"),
    nil_declared: e("Nil declared"),
    overseas_review: e("Overseas — review", "warn"),
  },
  tdsIssue: {
    not_deducted: e("Not deducted", "danger"),
    short_deducted: e("Short deducted", "warn"),
    excess: e("Excess", "info"),
    not_deposited: e("Not deposited", "danger"),
    late_deposit: e("Late deposit", "warn"),
    no_pan: e("No PAN", "warn"),
    lead_40a: e("40(a) lead", "warn"),
  },
  clauseStatus: {
    auto: e("Auto", "ok"),
    needs_input: e("Needs input", "warn"),
    source_missing: e("Source missing", "danger"),
    not_applicable: e("Not applicable"),
    edited: e("Edited", "accent"),
    reviewed: e("Reviewed", "ok"),
  },
  signoffStatus: {
    prepared: e("Prepared", "accent"),
    reviewed: e("Reviewed", "ok"),
    invalidated: e("Invalidated", "warn"),
  },
  noteStatus: {
    open: e("Open", "danger"),
    answered: e("Answered", "accent"),
    cleared: e("Cleared", "ok"),
  },
  exportStatus: {
    queued: e("Queued", "info"),
    running: e("Running", "accent"),
    completed: e("Completed", "ok"),
    failed: e("Failed", "danger"),
  },
  agentRunStatus: {
    queued: e("Queued", "info"),
    running: e("Running", "accent"),
    completed: e("Completed", "ok"),
    failed: e("Failed", "danger"),
  },
  inputSource: {
    entered: e("Entered", "accent"),
    default: e("Default"),
    derived: e("Derived"),
    missing: e("Missing", "danger"),
  },
  verifyStatus: {
    verified: e("Verified", "ok"),
    unverified: e("Unverified [VERIFY]", "warn"),
    VERIFY: e("Unverified [VERIFY]", "warn"),
  },
} satisfies Record<string, EnumTable>;

export type EnumName = keyof typeof ENUMS;

export function enumEntry(table: EnumName, value: string | null | undefined): EnumEntry {
  if (value === null || value === undefined || value === "") return { label: "–", tone: "neutral" };
  const t = ENUMS[table] as EnumTable;
  return t[value] ?? { label: humanize(value), tone: "neutral" };
}

export const enumLabel = (table: EnumName, value: string | null | undefined) => enumEntry(table, value).label;

export function enumOptions(table: EnumName): { value: string; label: string }[] {
  return Object.entries(ENUMS[table] as EnumTable).map(([value, v]) => ({ value, label: v.label }));
}

/** Titles of Tally data-quality issue codes (contract §5.7). */
export const ISSUE_TITLES: Record<string, string> = {
  DQ001: "File parses; format recognised",
  DQ002: "Company period covers engagement FY",
  DQ003: "Every voucher balances",
  DQ004: "Every reference resolves to a master",
  DQ005: "Ledgers reference existing groups; no cycles",
  DQ006: "No duplicate GUIDs in the file",
  DQ007: "Voucher dates inside engagement period",
  DQ008: "No duplicate voucher numbers",
  DQ009: "Cancelled / optional / post-dated counts",
  DQ010: "Opening + movement = closing",
  DQ011: "Trial balance nets to zero",
  DQ012: "Closing sign consistent with ledger nature",
  DQ013: "Dates and numbers parse cleanly",
  DQ014: "Party ledgers carry PAN / GSTIN",
  DQ015: "No near-duplicate names",
  DQ016: "Parsed count = stored count",
  DQ017: "Tally company PAN / GSTIN matches client",
  SYS001: "Unexpected pipeline failure",
};

/** JET attribute codes (contract §6E). */
export const JET_ATTRIBUTES: Record<string, string> = {
  MANUAL: "Manual entry",
  PERIOD_END: "Near period end",
  POST_CLOSING: "After books closed",
  HIGH_VALUE: "High value",
  ROUND: "Round amount",
  ENDING_DIGITS: "Unusual ending digits",
  NO_NARRATION: "No narration",
  UNUSUAL_COMBINATION: "Unusual account combination",
  RARE_PAIR: "Rare account pair",
  SELDOM_USED: "Seldom-used account",
  RARE_USER: "Rare user",
  HOLIDAY: "Holiday / weekly off",
  ALTERED: "Altered later",
  REVERSED: "Reversed",
  RELATED_PARTY: "Related party",
  REVENUE_OR_CASH_VIA_JOURNAL: "Revenue or cash via journal",
};

export const EXPORT_TYPES: Record<string, { title: string; description: string }> = {
  workpapers_xlsx: { title: "Audit workpapers", description: "Excel workbook of every procedure's results." },
  fs_xlsx: { title: "Financial statements (Excel)", description: "Balance sheet, profit and loss and notes." },
  fs_pdf: { title: "Financial statements (PDF)", description: "Printable statements with notes." },
  form3cd_xlsx: { title: "Form 3CD (Excel)", description: "All clauses with the 3CA / 3CB report sheet." },
  form3cd_pdf: { title: "Form 3CD (PDF)", description: "Printable report and annexure." },
  form3cd_json: { title: "E-filing JSON", description: "Utility file for the income-tax portal." },
  findings_xlsx: { title: "Findings register", description: "Every finding with its conclusion and evidence." },
  full_pack_zip: { title: "Full audit pack", description: "All of the above in one zip file." },
};
