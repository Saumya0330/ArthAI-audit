/**
 * Response payload types, written from docs/plans/FRONTEND_API_CONTRACT.md (section refs below).
 * Money/decimal values are strings. Unknown future keys are rendered generically by the UI.
 */
export type Money = string;
export type Json = string | number | boolean | null | Json[] | { [k: string]: Json };
export type JsonObject = { [k: string]: Json };

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}
export interface CursorPage<T> {
  items: T[];
  next_cursor: string | null;
}

// ---------------------------------------------------------------- §6L session / firm
export interface SessionView {
  user: { id: string; email: string; role: string };
  firm: { id: string; name: string };
}
export interface FirmUser {
  id: string;
  email: string;
  role: string;
  created_at: string;
}
export interface EngagementListItem {
  id: string;
  client_id: string;
  client_name: string;
  client_pan: string | null;
  constitution: string | null;
  fy_label: string | null;
  assessment_year: string;
  status: string;
  rule_pack: string;
  active_snapshot: { id: string; status: string } | null;
  updated_at: string;
}
export interface Dashboard {
  counts: { clients: number; engagements_by_status: Record<string, number> };
  open_findings_by_severity: Record<"high" | "medium" | "low" | "info", number>;
  attention: {
    engagement_id: string;
    client_name: string;
    fy_label: string | null;
    reason_code: string;
    message: string;
  }[];
  recent_activity: {
    action: string;
    object_type: string;
    object_id: string | null;
    engagement_id: string | null;
    actor_email: string | null;
    at: string;
  }[];
}

// ---------------------------------------------------------------- §5 M1
export interface Engagement {
  id: string;
  firm_id: string;
  client_id: string;
  fy_start: string;
  fy_end: string;
  assessment_year: string;
  status: string;
  created_at: string;
  fy_label: string | null;
  rule_pack: string;
  updated_at: string | null;
}
export interface UploadResult {
  file_id: string;
  sha256: string;
  size_bytes: number;
}
export interface IngestionJob {
  id: string;
  source_file_id: string;
  adapter_profile: string;
  parser_version: string;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  counts: Record<string, number> | null;
  gate_result: string | null;
}
export interface IngestionReport {
  job_id: string;
  status: string;
  gate_result: string | null;
  counts: Record<string, number>;
  control_totals: Record<string, Json>;
  issue_summary: { blocking: number; warning: number; info: number };
  duration_seconds: number | null;
}
export interface Issue {
  id: string;
  job_id: string;
  severity: string;
  code: string;
  message: string;
  source_record_id: string | null;
  context: JsonObject | null;
  disposition: string | null;
  disposition_by: string | null;
  disposition_at: string | null;
  disposition_note: string | null;
}
export interface Snapshot {
  id: string;
  engagement_id: string;
  job_id: string;
  snapshot_no: number;
  is_active: boolean;
  status: string;
  created_at: string;
}
export interface SnapshotDiff {
  snapshot_a: string;
  snapshot_b: string;
  added_count: number;
  removed_count: number;
  changed_count: number;
  added: { tally_guid: string; alter_id_a: number | null; alter_id_b: number | null }[];
  removed: { tally_guid: string; alter_id_a: number | null; alter_id_b: number | null }[];
  changed: { tally_guid: string; alter_id_a: number | null; alter_id_b: number | null }[];
  list_limit: number;
  vouchers_without_guid_a: number;
  vouchers_without_guid_b: number;
}
export interface UploadListItem {
  file_id: string;
  filename: string;
  size_bytes: number;
  sha256: string;
  uploaded_at: string;
  status: string;
  latest_job: { id: string; status: string; gate_result: string | null } | null;
}
export interface BulkResult {
  results: {
    finding_id?: string;
    issue_id?: string;
    ok: boolean;
    status?: string;
    detail?: string;
    errors?: { code: string; message: string }[];
  }[];
  updated?: number;
  failed?: number;
}

// ---------------------------------------------------------------- §6 M2
export interface ValidationMessage {
  code: string;
  field?: string;
  message: string;
}
export interface PanValidation {
  valid: boolean;
  normalized: string | null;
  holder_type: string | null;
  allowed_constitutions: string[];
  errors: ValidationMessage[];
  warnings: ValidationMessage[];
}
export interface GstinValidation {
  valid: boolean;
  normalized: string | null;
  state_code: string | null;
  state_name: string | null;
  pan_segment: string | null;
  errors: ValidationMessage[];
  warnings: ValidationMessage[];
}
export interface LookupResult {
  found: boolean;
  provider: string;
  legal_name?: string;
  trade_name?: string;
}
export interface ConstitutionRef {
  code: string;
  label: string;
  pan_chars: string[];
  required_member_roles: Record<string, number>;
}
export interface GstState {
  code: string;
  name: string;
  legacy: boolean;
}
export interface Address {
  line1: string;
  line2?: string | null;
  city?: string | null;
  district?: string | null;
  state_code?: string | null;
  pincode?: string | null;
}
export interface Client {
  id: string;
  firm_id: string;
  pan: string | null;
  pan_holder_type: string | null;
  constitution: string | null;
  name: string;
  trade_name: string | null;
  llpin: string | null;
  commencement_date: string | null;
  address: Address | null;
  state_code: string | null;
  nature_of_business: string | null;
  business_codes: string[] | null;
  gst_registration_status: string;
  is_registered_12ab: boolean | null;
  onboarding_status: string;
  lookup_source: string;
  needs_revalidation?: boolean;
  created_at: string;
  updated_at: string | null;
  archived_at: string | null;
}
export interface GstRegistration {
  id: string;
  client_id: string;
  gstin: string;
  state_code: string;
  registration_type: string;
  status: string;
  effective_from: string | null;
  cancelled_from: string | null;
  trade_name: string | null;
  principal_place: string | null;
  is_primary: boolean;
  source: string;
  created_at: string;
  updated_at: string | null;
}
export interface ClientDetail extends Client {
  gst_registrations: GstRegistration[];
  engagements: { id: string; fy_label: string | null; assessment_year: string; status: string }[];
}
export interface Profile {
  engagement_id: string;
  activity_type: string;
  profession_category: string | null;
  cash_receipts_within_limit: string;
  cash_payments_within_limit: string;
  presumptive_scheme: string;
  declared_profit_below_presumptive: string;
  sec_44ad4_applicable: string;
  income_exceeds_basic_exemption: string;
  audited_under_other_law: string;
  other_law_name: string | null;
  other_audit_report_date: string | null;
  tax_regime_opted: string;
  declared_turnover: Money | null;
  declared_gross_receipts: Money | null;
  notes: string | null;
  updated_at: string | null;
}
export interface Member {
  id: string;
  engagement_id: string;
  name: string;
  pan: string | null;
  role: string;
  profit_share_pct: string | null;
  is_working_partner: boolean | null;
  capital_interest_rate_per_deed: string | null;
  remuneration_terms: string | null;
  capital_ledger_name: string | null;
  joined_on: string | null;
  left_on: string | null;
  deed_date: string | null;
  created_at: string;
  updated_at: string | null;
}
export interface ReadinessItem {
  key: string;
  status: "ok" | "warning" | "missing";
  blocking: boolean;
  message: string;
}
export interface Readiness {
  engagement_id: string;
  ready_for_audit: boolean;
  items: ReadinessItem[];
}

// ---------------------------------------------------------------- §6A M3
export interface Stage {
  key: string;
  module: string;
  title: string;
  description: string | null;
  depends_on: string[];
  requires: JsonObject | null;
}
export interface StageHead {
  audit_run_id: string;
  finished_at: string | null;
  finding_counts: Record<string, number>;
}
export interface StageStatus {
  stage_key: string;
  module: string;
  title: string;
  depends_on: string[];
  head: StageHead | null;
  stale: boolean;
  stale_reasons: string[];
  running: boolean;
  newer_rule_pack_available: boolean;
}
export interface RunStage {
  stage_key: string;
  seq: number;
  status: string;
  finding_count: number;
  error?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  rules_executed: { rule_id: string; version: string; review_status: string; finding_count: number }[];
}
export interface AuditRun {
  id: string;
  engagement_id: string;
  status: string;
  snapshot_id: string | null;
  mapping_version_id: string | null;
  rule_pack: { pack_id: string; version: string } | null;
  params_digest: string | null;
  inputs_digest: string | null;
  code_version: string | null;
  checksum: string | null;
  reproduces_run_id: string | null;
  reproducible: boolean | null;
  cancel_requested?: boolean;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error?: string | null;
  stages: RunStage[];
}
export interface Finding {
  id: string;
  audit_run_id: string;
  stage_key: string;
  module: string;
  rule_id: string;
  rule_version: string;
  rule_review_status: string;
  severity: string;
  category: string | null;
  title: string;
  detail: string | null;
  amount: Money | null;
  status: string;
  conclusion: string | null;
  needs_reconfirmation: boolean;
  evidence_count: number;
  citations: string[];
  population: { description?: string; count?: number; amount?: Money } | null;
  parameters: JsonObject | null;
  extra?: JsonObject | null;
  assignee_id?: string | null;
  created_at?: string;
}
export interface Evidence {
  evidence_type: string;
  ref_id: string | null;
  role: string;
  amount: Money | null;
  display: JsonObject | null;
}
export interface FindingEvent {
  id?: string;
  event_type?: string;
  kind?: string;
  from_status?: string | null;
  to_status?: string | null;
  note?: string | null;
  actor_id?: string | null;
  at?: string;
  created_at?: string;
  [k: string]: Json | undefined;
}
export interface LawRef {
  ref_id: string;
  title?: string;
  source_type?: string;
  citation?: string;
  text?: string;
  url?: string | null;
  [k: string]: Json | undefined;
}
export interface FindingDetail {
  finding: Finding;
  evidence: Evidence[];
  evidence_total?: number;
  evidence_truncated?: number;
  events: FindingEvent[];
  citations: LawRef[];
}
export interface InputDefinition {
  key: string;
  label: string;
  type: string;
  options?: (string | { code?: string; value?: string; label?: string })[] | null;
  table_columns?: { key?: string; name?: string; label?: string; type?: string; options?: string[] }[] | null;
  required_for_stages?: string[];
  help?: string | null;
  citations?: string[];
  default?: Json;
}
export interface InputValue {
  key: string;
  label: string;
  type: string;
  value: Json;
  file_id: string | null;
  source: "entered" | "default" | "missing";
  version: number | null;
  note: string | null;
  entered_by: string | null;
  entered_at: string | null;
}
export interface InputsResponse {
  items: InputValue[];
  missing_required: Record<string, string[]>;
}
export interface Suggestion {
  id: string;
  engagement_id: string;
  audit_run_id: string | null;
  kind: string;
  target_type: string | null;
  target_ref: string | null;
  payload: JsonObject;
  rationale: string | null;
  cited_evidence: Json[] | null;
  confidence: string | null;
  provider: string | null;
  model_id: string | null;
  task_alias: string | null;
  verifier_status: string;
  verifier_report: JsonObject | null;
  status: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  applied_ref: string | null;
  created_at: string;
}
export interface Rule {
  rule_id: string;
  version: string;
  title: string;
  stage?: string;
  stage_key?: string;
  module?: string;
  citations: string[];
  params: string[] | JsonObject;
  review_status: string;
  description?: string | null;
}
export interface RulePack {
  pack_id: string;
  version: string;
  [k: string]: Json | undefined;
}
export interface PackParam {
  key: string;
  type: string;
  scope: string;
  description: string | null;
  verify_status: string;
  citations: string[];
  windows: { value: Json; effective_from: string | null; effective_to: string | null }[];
}
export interface RuleMetrics {
  rule_id: string;
  from: string | null;
  to: string | null;
  findings: number;
  by_status: Record<string, number>;
  closed_by_conclusion: Record<string, number>;
  precision: string | null;
  false_positive_rate: string | null;
  median_seconds_to_close: number | null;
}

// ---------------------------------------------------------------- §6B M4
export interface GroupNode {
  group_id: string;
  name: string;
  nature: string | null;
  path: string;
  ledger_count: number;
  opening_debit: Money;
  opening_credit: Money;
  period_debit: Money;
  period_credit: Money;
  closing_debit: Money;
  closing_credit: Money;
  children: GroupNode[];
}
export interface TbLine {
  ledger_id: string;
  ledger_name: string;
  group_id?: string;
  group_name?: string;
  group_path: string;
  nature: string | null;
  is_bill_wise?: boolean;
  opening_debit: Money;
  opening_credit: Money;
  period_debit: Money;
  period_credit: Money;
  closing_debit: Money;
  closing_credit: Money;
  voucher_count: number;
  last_voucher_date?: string | null;
  optional_effect_net?: Money;
}
export interface LedgerDetail {
  ledger: {
    ledger_id: string;
    name: string;
    group_path: string;
    pan: string | null;
    gstin: string | null;
    state: string | null;
    is_bill_wise: boolean;
    credit_period_days: number | null;
    source_record_id: string | null;
    attrs: JsonObject | null;
  };
  totals: TbLine;
  monthly: { month: string; debit: Money; credit: Money; closing_net: Money; closing_side: string }[];
}
export interface StatementRow {
  voucher_id: string;
  date: string;
  voucher_type: string;
  number: string | null;
  counter_ledgers: string[];
  narration: string | null;
  debit: Money;
  credit: Money;
  running_balance: Money;
  running_side: string;
  flags: string[];
}
export interface StatementPage extends CursorPage<StatementRow> {
  ledger_id: string;
  opening_balance: Money;
  opening_side: string;
}
export interface VoucherRow {
  voucher_id: string;
  date: string;
  voucher_type: string;
  number: string | null;
  party: string | null;
  narration: string | null;
  amount: Money;
  flags: string[];
}
export interface VoucherDetail {
  voucher_id: string;
  date: string;
  voucher_type: string;
  number: string | null;
  party: string | null;
  narration: string | null;
  reference: string | null;
  tally_guid: string | null;
  alter_id: number | null;
  entered_by: string | null;
  altered_by: string | null;
  flags: string[];
  source_record_id: string | null;
  lines: {
    line_no: number;
    ledger_id: string;
    ledger: string;
    debit: Money;
    credit: Money;
    is_party_line: boolean;
    cost_centre: string | null;
    cost_centres: Json[];
  }[];
  bill_allocations: {
    line_id: string;
    bill_name: string;
    bill_type: string;
    amount: Money;
    credit_period_days: number | null;
  }[];
  inventory_lines: {
    line_no: number;
    item: string;
    qty: string;
    rate: string;
    amount: Money;
    godown: string | null;
    batch: string | null;
    side: string;
  }[];
}
export interface StockItem {
  [k: string]: Json;
}
export interface OpeningRow {
  cy_ledger_id: string | null;
  cy_ledger_key: string | null;
  py_ledger_key: string | null;
  link_method: string | null;
  cy_opening_net: Money | null;
  py_closing_net: Money | null;
  difference_net: Money | null;
  status: string;
}

// ---------------------------------------------------------------- §6C M5
export interface FsHead {
  code: string;
  label: string;
  statement: string;
  nature: string | null;
  mappable: boolean;
  sort: number;
  split_by?: string | null;
  note?: string | null;
  sub_heads: FsHead[];
}
export interface TaxTag {
  code: string;
  label: string;
  category: string;
  applies_to: string[] | string | null;
  exclusive_group: string | null;
  used_by: string[] | null;
  citations: string[];
  description: string | null;
}
export interface MappingSummary {
  approved: { id: string; version_no: number; approved_at: string; uncovered_ledgers: string[] | number } | null;
  draft: { id: string; version_no: number; stats: MappingStats } | null;
  coverage_ok: boolean;
}
export interface MappingStats {
  entries: number;
  mapped: number;
  unmapped: number;
  needs_review: number;
  reviewed: number;
}
export interface MappingVersion {
  id: string;
  engagement_id: string;
  version_no: number;
  status: string;
  snapshot_id: string | null;
  taxonomy: { code: string; version: string };
  rule_pack: { pack_id: string; version: string };
  ruleset_version: string | null;
  based_on_version_id: string | null;
  stats: MappingStats;
  warnings: Json;
  checksum: string | null;
  approved_by: string | null;
  approved_at: string | null;
  note: string | null;
  created_at: string;
}
export interface Party {
  party_type?: string | null;
  pan?: string | null;
  gstin?: string | null;
  gst_registration_type?: string | null;
  deductee_type?: string | null;
  msme_status?: string | null;
  udyam_number?: string | null;
  msme_activity?: string | null;
  msme_agreed_days?: number | null;
  related_party?: { is_related: boolean; relationship: string | null } | null;
  is_transporter?: boolean | null;
  lower_deduction_certificate?: string | null;
  payee_category?: string | null;
  notes?: string[];
}
export interface MappingEntry {
  id: string;
  ledger_key: string;
  ledger_name: string;
  group_path: string;
  closing_debit: Money;
  closing_credit: Money;
  head_code: string | null;
  subhead_code: string | null;
  tags: string[];
  party: Party | null;
  member_id: string | null;
  classification_basis: string | null;
  current_portion_amount: Money | null;
  provenance: string | null;
  rule_id: string | null;
  confidence: string | null;
  needs_review: boolean;
  reviewed: boolean;
  override_note: string | null;
  note: string | null;
  voucher_count?: number;
  in_scope?: boolean;
}
export interface ValidationIssue {
  code: string;
  message: string;
  entry_ids: string[];
  ledger_keys: string[];
}
export interface MappingValidation {
  blockers: ValidationIssue[];
  warnings: ValidationIssue[];
}
export interface MappingPreview {
  head_totals: { code: string; label: string; before_net: Money; after_net: Money; change_net: Money }[];
  unmapped_before: number;
  unmapped_after: number;
  ledgers_moved: number | Json;
  tag_changes: Json;
  tag_modules: Json;
  stages_that_would_become_stale: string[];
  problems: Json;
  note: string | null;
}
export interface HeadTotal {
  code: string;
  label: string;
  statement: string;
  nature: string | null;
  closing_net: Money;
  closing_debit: Money;
  closing_credit: Money;
  children: HeadTotal[];
}
export interface HeadTotals {
  heads: HeadTotal[];
  unmapped: { closing_net: Money; ledgers: number | string[] };
  balance_sheet_net: Money;
  profit_loss_net: Money;
  mapped_net: Money;
  trial_balance_net: Money;
  ties_to_trial_balance: boolean;
}
export interface MappingChange {
  ledger_key: string;
  field: string;
  old_value: Json;
  new_value: Json;
  source: string;
  suggestion_id: string | null;
  actor_id: string | null;
  at: string;
}

// ---------------------------------------------------------------- §6D/E M6/M7
export interface CashSummaryRow {
  month: string;
  head_code: string;
  cash_payments: Money;
  cash_receipts: Money;
  bank_to_cash: Money;
  cash_to_bank: Money;
  voucher_count: number;
}
export interface BenfordHead {
  lines: number;
  digits?: { digit: number; count: number; observed: string; expected: string }[];
  mad?: string;
  conforms?: boolean;
  most_over_represented_digit?: number | null;
  skipped?: boolean;
  minimum?: number;
}
export interface JetProfile {
  reconciled: boolean;
  reconciliation: Record<string, Json>;
  population: { by_voucher_type: Json; by_month: Json; by_user: Record<string, { vouchers: number; debit: Money }> };
  attribute_counts: Record<string, number>;
  notes: string[];
  benford: Record<string, BenfordHead>;
}
export interface JetEntry {
  voucher_id: string;
  voucher_key: string;
  date: string;
  voucher_type: string;
  amount: Money;
  attributes: string[];
  score: number;
  user: string | null;
}

// ---------------------------------------------------------------- §6F M8
export interface FsLine {
  line_code: string;
  label: string;
  level: number;
  statement: string;
  note_ref: string | null;
  note_no: number | null;
  current: Money | null;
  previous: Money | null;
  current_rounded: Money | null;
  previous_rounded: Money | null;
  is_total: boolean;
}
export interface TieOut {
  check_code: string;
  expected?: Money;
  actual?: Money;
  difference: Money;
  ok: boolean;
  detail?: Json;
}
export interface Statements {
  balance_sheet: FsLine[];
  profit_and_loss: FsLine[];
  tie_outs_ok: boolean;
  tie_outs: TieOut[];
}
export interface FsNote {
  note_code: string;
  note_no: number | null;
  title: string;
  content: { columns?: string[]; rows?: Json[][] | JsonObject[] } & JsonObject;
  text: string | null;
  suppressed: boolean;
  suppression_reason: string | null;
}
export interface LineDrill {
  line_code: string;
  label: string;
  current: Money | null;
  previous: Money | null;
  components: {
    ledger_key: string | null;
    ledger: string | null;
    head: string | null;
    amount: Money;
    source: string;
    adjustments: number[];
    reasons: string[];
  }[];
}
export interface AdjustmentLine {
  ledger_key?: string | null;
  head_code?: string | null;
  debit: Money;
  credit: Money;
}
export interface FsAdjustment {
  id: string;
  adj_no: number;
  version: number;
  type: string;
  description: string;
  lines: AdjustmentLine[];
  reason: string | null;
  source_finding_id: string | null;
  status: string;
  client_acknowledged: boolean | null;
  decision_note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
}

// ---------------------------------------------------------------- §6G M9
export interface PortalFile {
  portal_file_id: string;
  kind: string;
  gstin: string | null;
  period: string | null;
  format: string | null;
  status: string;
  is_current: boolean;
  parser_version: string | null;
  row_counts: JsonObject | null;
  error: string | null;
  filename: string;
  uploaded_at: string;
}
export interface PortalFiles {
  items: PortalFile[];
  coverage: Record<string, Record<string, { portal_file_id: string; gstin: string | null } | null>>;
  periods: string[];
}
export interface PortalDocument {
  id: string;
  section: string;
  counterparty_gstin: string | null;
  counterparty_name: string | null;
  doc_type: string | null;
  doc_no: string | null;
  doc_date: string | null;
  value: Money | null;
  taxable_value: Money | null;
  igst: Money | null;
  cgst: Money | null;
  sgst: Money | null;
  cess: Money | null;
  itc_available: string | boolean | null;
  itc_unavailable_reason: string | null;
  reverse_charge: string | boolean | null;
  place_of_supply: string | null;
}
export interface GstMatch {
  id: string;
  kind: string;
  tier: string | null;
  bucket: string;
  books_key: string | null;
  portal_key: string | null;
  differences: Record<string, { books: Money; portal: Money; difference: Money }> | null;
  decision_applied: string | null;
  party: string | null;
  gstin: string | null;
  books: { number: string; date: string; taxable: Money; tax: Money; doc_type: string } | null;
  portal: {
    number: string;
    date: string;
    taxable: Money;
    tax: Money;
    period: string;
    section: string;
    doc_type: string;
    itc_available: Json;
  } | null;
}
export interface GstMatches extends Page<GstMatch> {
  bucket_counts: Record<string, number>;
}
export type GstSourceAmounts = {
  taxable?: Money;
  igst?: Money;
  cgst?: Money;
  sgst?: Money;
  cess?: Money;
  tax?: Money;
} | null;
export interface GstSummaryPeriod {
  period: string;
  rows: Record<string, Record<string, GstSourceAmounts>>;
  sources: JsonObject;
}
export interface GstSummary {
  gstin: string | null;
  monthly: GstSummaryPeriod[];
  annual: GstSummaryPeriod;
}
export interface Clause44 {
  table: Record<string, Money>;
  parties: {
    party_key: string;
    party_name: string;
    registration_type: string;
    column: string;
    amount: Money;
    vouchers: number;
    no_gst_unclassified: boolean | Money;
  }[];
  excluded: { ledger_key: string; ledger: string; head: string | null; amount: Money; reason: string }[];
}

// ---------------------------------------------------------------- §6H M10
export interface TdsRow {
  payee_key: string;
  payee_name: string;
  pan: string | null;
  deductee_type: string | null;
  section: string;
  applicability: string;
  base_total: Money;
  deductible_base: Money;
  threshold_basis: string | null;
  expected_tds: Money;
  deducted_tds: Money;
  short_tds: Money;
  not_deducted_tds: Money;
  excess_tds: Money;
  deposited_tds: Money;
  max_deposit_delay_days: number | null;
  interest_estimate: Money;
  lead_base_40a: Money;
  lead_amount_40a: Money;
  flags: JsonObject | string[] | null;
  issues: string[];
}
export interface TdsPayeeSections extends Page<TdsRow> {
  totals: Record<string, Money>;
  labels: JsonObject | null;
}
export interface TdsEvent {
  payee_key: string;
  payee_name: string;
  section: string;
  event_type: string;
  voucher_id: string | null;
  voucher_key: string | null;
  event_date: string;
  base_amount: Money;
  deductible_base: Money;
  rate_pct: string | null;
  expected_tds: Money;
  tds_deducted: Money;
  deducted_on: string | null;
  allocation_estimated: boolean;
  notes: Json;
  expense_ledger: string | null;
  narration: string | null;
  parts: {
    date: string;
    amount: Money;
    due: string | null;
    paid_on: string | null;
    covered: Money;
    delay_days: number | null;
  }[];
}
export interface TdsDeposits {
  items: {
    month: string;
    section: string;
    amount: Money;
    paid_on: string | null;
    source: string;
    challan_no: string | null;
    detail: JsonObject | null;
  }[];
  calendar: {
    month: string;
    deducted: Money;
    covered: Money;
    uncovered: Money;
    due_date: string | null;
    paid_on: string | null;
    delay_days: number | null;
    status: string;
  }[];
}
export interface TdsFile {
  tds_file_id: string;
  kind: string;
  pan: string | null;
  financial_year: string | null;
  format: string | null;
  status: string;
  is_current: boolean;
  parser_version: string | null;
  row_counts: JsonObject | null;
  error: string | null;
  filename: string;
  uploaded_at: string;
}
export interface TdsCredit {
  deductor_key: string;
  deductor_name: string;
  bucket: string;
  books: { income: Money; tds: Money; vouchers: number } | null;
  portal: { amount: Money; tds: Money; tan: string | null; sections: string[]; source: string } | null;
  differences: { amount: Money; tds: Money } | null;
}

// ---------------------------------------------------------------- §6I M11
export interface ClauseEntryField {
  key: string;
  label: string;
  kind: string;
  required: boolean;
  options?: { code: string; label: string }[];
}
export type ClauseEntry =
  | { type: "rows"; fields: ClauseEntryField[] }
  | { type: "answer"; detail?: "amount" | "details"; answers: string[] }
  | null;
export interface Clause {
  clause: string;
  title: string;
  applies_to: Json;
  source: string;
  source_ref: Json;
  shape: string;
  default: Json;
  utility_sections: Json;
  entry: ClauseEntry;
  baseline: {
    value: Json;
    status: string;
    note: string | null;
    lineage: JsonObject | null;
    used_heads: JsonObject | null;
  } | null;
  value: Json;
  status: string;
  edited: boolean;
  remarks: string | null;
  reason: string | null;
  edit_version: number | null;
  baseline_changed: boolean;
  history?: JsonObject[];
}
export interface Form3cd {
  form_version: string;
  audit_run_id: string | null;
  form: string | null;
  form_reason: string | null;
  counts: Record<string, number>;
  resolved: number;
  total: number;
  clauses: Clause[];
}
export interface ReportParticulars {
  version: number | null;
  form: string | null;
  signing_member_id: string | null;
  place: string | null;
  report_date: string | null;
  udin: string | null;
  observations: { text: string; finding_ids: string[] }[];
  other_law: JsonObject | null;
  other_auditor: JsonObject | null;
  report_options: {
    style?: string | null;
    head_office?: string | null;
    branches?: number | null;
    account_type?: string | null;
  } | null;
}
export interface FirmProfile {
  firm_name: string | null;
  frn: string | null;
  address: Address | null;
}
export interface FirmMember {
  id?: string;
  name: string;
  membership_no: string;
  is_partner: boolean;
}

// ---------------------------------------------------------------- §6J M12
export interface Signoff {
  status: string;
  prepared_by: string | null;
  prepared_at: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
  invalidated_reason: string | null;
  note: string | null;
}
export interface ReviewStage {
  stage_key: string;
  title: string;
  required: boolean;
  audit_run_id: string | null;
  has_head: boolean;
  stale: boolean;
  stale_reasons: string[];
  open_findings: number;
  needs_reconfirmation: number;
  signoff: Signoff | null;
}
export interface ReviewDashboard {
  engagement_status: string;
  locked: boolean;
  stages: ReviewStage[];
  notes: { open: number; answered: number; cleared: number };
  readiness: Record<string, { ready: boolean; errors: string[] }>;
  engagement_signoff: JsonObject | null;
}
export interface ReviewNote {
  id: string;
  thread_id: string;
  object_type: string;
  object_id: string;
  text: string;
  author_id: string | null;
  assignee_id: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  replies?: ReviewNote[];
}
export interface ExportArtifact {
  id: string;
  filename: string;
  media_type: string;
  content_checksum: string;
  size_bytes: number;
  superseded: boolean;
  manifest: JsonObject | null;
}
export interface ValidationReport {
  form?: string;
  schema_version?: string;
  valid?: boolean;
  complete?: boolean;
  incomplete_draft?: boolean;
  schema_errors?: { path: string; message: string; section?: string; clauses?: string[] }[];
  unresolved_clauses?: { clause: string; title: string; status: string }[];
  unmapped_clauses?: { clause: string; title: string; utility_sections: Json }[];
  row_problems?: { clause: string; row: number; field: string; message: string }[];
  note?: string | null;
}
export interface ExportJob {
  id: string;
  type?: string;
  status: string;
  error: string | null;
  draft: boolean;
  pins: JsonObject | null;
  options?: JsonObject | null;
  validation_report: ValidationReport | null;
  artifacts: ExportArtifact[];
  queued_at?: string;
  finished_at?: string | null;
}

// ---------------------------------------------------------------- §6K M13
export interface AiSettings {
  enabled: boolean;
  use_firm_history: boolean;
  allow_party_names: boolean;
  debug_capture: boolean;
  monthly_budget_usd: string | null;
  style_guide: string | null;
  alias_flags: Record<string, boolean>;
  aliases: string[];
  debug_capture_note?: string | null;
}
export interface AgentRun {
  id: string;
  alias: string;
  status: string;
  suggestion_count: number;
  llm_call_ids?: string[];
  notes: string[];
  error: string | null;
  cost_usd: string | null;
  created_at: string;
  finished_at: string | null;
}
export interface AskResult {
  plan_id: string | null;
  plan: Json;
  validation: { valid: boolean; errors: { code: string; path: string; message: string }[] };
  explanation: string | null;
  columns: string[];
  /** The backend sends each row as an object keyed by column; arrays are accepted too. */
  rows: (Json[] | { [column: string]: Json })[];
  truncated: boolean;
  stats: { row_count: number; ms: number; result_digest: string } | null;
}
export interface SavedQuery {
  id: string;
  name: string;
  question: string | null;
  plan: Json;
}
export interface AiUsage {
  items: {
    alias: string;
    model_id: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: string;
  }[];
  month_cost_usd: string;
}
export interface ReviewOrder {
  order: string[];
  groups: Json;
  reasons: Json;
  suggestion_id: string | null;
}
