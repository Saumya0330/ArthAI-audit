# Module M5 — Ledger Classification & Mapping (FS Heads, Tax Tags, Party Attributes)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1, M2, M3, M4
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` (§5 packs, §7 findings, §9.7 suggestions), `M4_OPENING_BALANCES_AND_TB.md` (§5 helpers, §7.4 PY linking)
**Migration**: `0005_m5_mapping` (down_revision `0004`)

---

## 1. Purpose & position in the flow

Clients name Tally ledgers freely ("HDFC CC A/c", "Ramesh Salary", "Sharma Ji Loan"). Every later
module needs to know **what each ledger is** in legal and presentation terms. M5 gives every ledger:

| Layer | Example for ledger "Professional Fees" | Consumed by |
|---|---|---|
| **1. FS head** (ICAI non-corporate format line + note sub-head) | `PL.EXP.OTHER` → sub-head `PL.EXP.OTHER.LEGAL_PROFESSIONAL` | M8 statements, M6/M7 populations |
| **2. Tax tags** (which law applies) | `tds:194J_b`, `sec40a_ia_relevant`, `gst44:in_scope` | M6, M9, M10, M11 |
| **3. Party attributes** (for party ledgers) | MSME status, related party, PAN, GST registration type, deductee type, transporter | M10, M11 (43B(h), 40A(2)(b), clause 44), M9 |

The result is a **versioned mapping** per engagement: drafted automatically (deterministic rules →
carry-forward from last year → name/group rules), reviewed and edited by the auditor with an
**impact preview**, then **approved**. Audit runs pin the approved version
(`audit_run.mapping_version_id`, M3 C1).

```
active snapshot ledgers + M4 TB ─► auto-map engine ─► DRAFT mapping_version ─► auditor review
   (carry-forward PY, group map, name rules, party rules)      │  (edit, bulk, CSV, suggestions M13)
                                                               ▼
                                     validate ─► APPROVED (immutable) ─► pinned by audit runs
                                                               └─► stage m5.mapping_review (findings)
```

## 2. Scope / non-goals

**In scope**: FS taxonomy data (ICAI non-corporate), tax-tag vocabulary (rule pack), mapping rule
set (product heuristics), mapping versions/entries, auto-map engine, review/edit/bulk/CSV
import-export, validation & approval, impact preview & diff, head-total preview, stage
`m5.mapping_review`, suggestion appliers (`ledger_mapping`, `tax_tag`, `party_attribute`), M3 FK and
gate requirement for `mapping_version`.

**Non-goals**: rendering statements, notes, MSME split of trade payables, current/non-current split
amounts on the face (M8 does the presentation using M5 data); any TDS/43B/40A computation (M10/M11);
LLM mapping suggestions (M13 — M5 only provides the applier and the slot); cross-client learning.

## 3. Inputs and outputs

| Direction | What | Where |
|---|---|---|
| Reads | ledgers, groups (tree, nature), ledger PAN/GSTIN/attrs | M1 canonical (active snapshot) |
| Reads | members (`capital_ledger_name`, PAN), client constitution, previous-FY engagement | M2 |
| Reads | `m4_tb_line` of the current `m4.trial_balance` head (balances for preview/validation); `prior_year.ledger_links` input | M4 |
| Reads | rule pack (tag vocabulary), inputs, suggestions | M3 |
| Writes | taxonomy, tag, ruleset tables; `mapping_version`, `mapping_entry`, `mapping_change`; findings of `m5.mapping_review` | M5 |
| Writes | FK `audit_run.mapping_version_id → mapping_version.id` | migration |
| Consumed by | M6–M11 via `mapping_service.get_pinned(run)` (heads, tags, party attributes by ledger key); M8 (head totals, notes); M12 (mapping schedule in workpapers); M13 (suggestions) | — |

## 4. Legal & professional grounding

| Need | Source | Used for |
|---|---|---|
| Presentation format for non-corporate entities (Balance Sheet, Statement of P&L, notes), with disclosure relaxations by entity level | **ICAI Guidance Note on Financial Statements of Non-Corporate Entities** (applicable from FY 2024-25 `[VERIFY]`) | FS taxonomy heads and sub-heads |
| Classification current / non-current (12-month / operating cycle) | Same GN `[VERIFY para]` | `classification_basis` on borrowings, loans & advances, investments |
| Accounting Standards for non-company entities (AS 2 inventories, AS 10 PPE, AS 13 investments, AS 26 intangibles) | ICAI AS (Level I–IV applicability) `[VERIFY]` | head definitions (PPE vs intangibles vs CWIP; current vs non-current investments) |
| TDS sections that determine tags | IT Act 1961: 192, 194A, 194C, 194H, 194I(a)/(b), 194J(a)/(b), 194Q, 194R, 195 `[VERIFY sub-clauses for FY 2025-26]` | `tds:*` tags (M10) |
| Disallowance provisions | 40(a)(i)/(ia), 40(b) (partners' interest/remuneration), 40A(2)(b) (related parties), 40A(3)/(3A) (cash), 43B (statutory dues, bonus, leave encashment, interest to banks/FIs), 43B(h) (MSME), 36(1)(va) (employees' PF/ESI contributions), 37(1) Explanation 1 (penalties/offences), 37(2B) (political-party advertisement) `[VERIFY]` | disallowance tags (M11) |
| MSME status | MSMED Act 2006 Sec 2 (classification), Sec 15 (payment period), Udyam registration | party attributes (M11 43B(h)) |
| GST break-up of expenditure | Form 3CD clause 44 (registered / composition / unregistered / exempt) `[VERIFY]` | `gst44:*` tags + party `gst_registration_type` |
| Practice reference (secondary) | CORAA "ledger classification … carries forward each year"; QuickAudit "AI based mapping with previous year" | carry-forward design; M13 agent hook |

**Rule**: heads are ICAI presentation (taxonomy data with GN citations); tags are law (rule-pack data
with Act citations); mapping heuristics are product logic (no legal citation required, but versioned).

## 5. Reference data (versioned files under `rules/`, loaded like M3 packs)

### 5.1 FS taxonomy — `rules/taxonomies/icai_nce/<version>/heads.yaml`
Each head: `code`, `parent`, `label`, `statement` (`BS`/`PL`), `nature` (`equity`, `liability`,
`asset`, `income`, `expense`), `mappable` (leaf heads only), `sort`, `gn_ref`, `split_by`
(optional: `party.msme_status` for trade payables; `entry.classification_basis` for maturity),
`citations`. Version 1.0.0 (all `[VERIFY]` against the GN text):

| Code | Label | Notes |
|---|---|---|
| `BS.OF.CAPITAL` | Owners' capital account | proprietor / partners' fixed capital |
| `BS.OF.CURRENT` | Owners' current account | partnership current accounts |
| `BS.OF.RESERVES` | Reserves and surplus | |
| `BS.NCL.BORROWINGS` | Long-term borrowings | maturity split via `classification_basis` |
| `BS.NCL.DTL` | Deferred tax liabilities (net) | |
| `BS.NCL.OTHER` | Other long-term liabilities | |
| `BS.NCL.PROVISIONS` | Long-term provisions | |
| `BS.CL.BORROWINGS` | Short-term borrowings | incl. bank OD/CC |
| `BS.CL.TRADE_PAYABLES` | Trade payables | `split_by: party.msme_status` → (i) micro & small, (ii) others (M8) |
| `BS.CL.OTHER` | Other current liabilities | statutory dues, advances from customers, expenses payable |
| `BS.CL.PROVISIONS` | Short-term provisions | |
| `BS.NCA.PPE` | Property, plant and equipment | |
| `BS.NCA.INTANGIBLES` | Intangible assets | |
| `BS.NCA.CWIP` | Capital work-in-progress | |
| `BS.NCA.INTANGIBLES_UD` | Intangible assets under development | |
| `BS.NCA.INVESTMENTS` | Non-current investments | |
| `BS.NCA.DTA` | Deferred tax assets (net) | |
| `BS.NCA.LOANS_ADVANCES` | Long-term loans and advances | |
| `BS.NCA.OTHER` | Other non-current assets | |
| `BS.CA.INVESTMENTS` | Current investments | |
| `BS.CA.INVENTORIES` | Inventories | closing value from M4 input |
| `BS.CA.TRADE_RECEIVABLES` | Trade receivables | |
| `BS.CA.CASH_BANK` | Cash and bank balances | sub-heads `.CASH`, `.BANK`, `.FD` |
| `BS.CA.LOANS_ADVANCES` | Short-term loans and advances | |
| `BS.CA.OTHER` | Other current assets | |
| `PL.REV.OPERATIONS` | Revenue from operations | sub-heads sale of products / services / other operating revenue |
| `PL.REV.OTHER_INCOME` | Other income | sub-heads interest, dividend, rent, gain on sale, misc |
| `PL.EXP.MATERIALS` | Cost of materials consumed | manufacturing |
| `PL.EXP.PURCHASES` | Purchases of stock-in-trade | trading |
| `PL.EXP.INV_CHANGE` | Changes in inventories | computed by M8 (not mappable) |
| `PL.EXP.EMPLOYEE` | Employee benefits expense | |
| `PL.EXP.PARTNER_REMUNERATION` | Partners' remuneration | `[VERIFY]` GN presentation; separate sub-head so 40(b) data is clean |
| `PL.EXP.FINANCE` | Finance costs | sub-head `.PARTNER_INTEREST` `[VERIFY]` |
| `PL.EXP.DEPRECIATION` | Depreciation and amortisation | |
| `PL.EXP.OTHER` | Other expenses | sub-heads: power & fuel, rent, repairs (buildings / machinery / others), insurance, rates & taxes, freight, travelling, communication, printing & stationery, legal & professional, payments to auditor, advertisement, commission, bad debts, donations, miscellaneous |
| `PL.EXCEPTIONAL` / `PL.EXTRAORDINARY` / `PL.PRIOR_PERIOD` | per GN | |
| `PL.TAX` | Tax expense (current / deferred) | |
| `EQ.DRAWINGS` | Drawings (presented as deduction from owners' capital/current account) | mappable; M8 presents |
| `SYS.SUSPENSE` | Suspense / unclassifiable | mappable only with note; M8 reports it separately |

### 5.2 Tax-tag vocabulary — `rules/packs/it1961/tags.yaml` (part of the rule pack → new pack version)
Each tag: `code`, `label`, `category` (`nature`, `tds`, `disallowance`, `gst`, `party`), `applies_to`
(`expense`, `income`, `asset`, `liability`, `any`), `citations`, `used_by` (modules), `exclusive_group`
(tags in the same group are mutually exclusive, e.g. one TDS section per ledger).
Initial vocabulary (illustrative, complete list in the file, all `[VERIFY]`):

* **nature**: `cash`, `bank`, `bank_od`, `fixed_deposit`, `partner_capital`, `partner_current`,
  `drawings`, `loan_taken_secured`, `loan_taken_unsecured`, `loan_given`, `deposit_taken`,
  `fixed_asset`, `cwip`, `depreciation`, `gst_output_cgst|sgst|igst|cess`, `gst_input_cgst|sgst|igst|cess`,
  `gst_rcm_payable`, `gst_cash_ledger`, `tds_payable`, `tds_receivable`, `tcs_payable`,
  `tcs_receivable`, `income_tax_paid`, `advance_tax`, `provision`, `prepaid`, `stock`, `suspense`.
* **tds** (`exclusive_group: tds_section`): `tds:192`, `tds:194A`, `tds:194C`, `tds:194H`,
  `tds:194I_a`, `tds:194I_b`, `tds:194J_a`, `tds:194J_b`, `tds:194Q`, `tds:194R`, `tds:195`,
  `tds:not_applicable`, `tds:review` (ambiguous).
* **disallowance**: `sec40a3_relevant`, `sec40b_interest`, `sec40b_remuneration`,
  `sec43b:tax_duty`, `sec43b:employer_pf_esi`, `sec43b:bonus_commission`, `sec43b:leave_encashment`,
  `sec43b:interest_bank_fi`, `sec36_1_va:employee_contribution`, `sec37:penalty_fine`,
  `sec37:political_advertisement`, `donation`, `personal_expense_suspect`, `capital_nature_suspect`,
  `prior_period`, `exempt_income`.
* **gst** (`exclusive_group: gst44`): `gst44:in_scope`, `gst44:out_of_scope` (salaries,
  depreciation, interest, taxes, etc.).

### 5.3 Mapping rule set — `rules/mapping/<version>/rules.yaml` (product heuristics)
Each rule: `rule_id`, `priority`, `match` (any of: `group_subtree` list of reserved-group name keys,
`group_nature`, `name_any` keyword list matched on whole tokens of the normalized name (M4 §7.4
normalization), `name_regex`, `not_name_any`), `set_head`, `set_subhead`, `add_tags`,
`party_rule` (bool), `confidence` (decimal string), `needs_review` (bool). Validated at load: every
head/tag code exists in the referenced taxonomy/pack versions.

Initial group map (head by Tally reserved group; confidence `"0.60"` unless stated):

| Tally group subtree | Head | Notes |
|---|---|---|
| Capital Account | `BS.OF.CAPITAL` | partner ledgers refined by members (§6.2 step 3) |
| Reserves & Surplus | `BS.OF.RESERVES` | |
| Secured Loans / Unsecured Loans | `BS.NCL.BORROWINGS` | `needs_review` (maturity), tags `loan_taken_*` |
| Bank OD A/c | `BS.CL.BORROWINGS` | tag `bank_od` |
| Loans (Liability) (other children) | `BS.NCL.BORROWINGS` | `needs_review` |
| Sundry Creditors | `BS.CL.TRADE_PAYABLES` | party rule |
| Duties & Taxes | `BS.CL.OTHER` | name rules add GST/TDS tags |
| Provisions | `BS.CL.PROVISIONS` | |
| Current Liabilities (other) | `BS.CL.OTHER` | |
| Fixed Assets | `BS.NCA.PPE` | tag `fixed_asset`; name rules for intangibles/CWIP |
| Investments | `BS.NCA.INVESTMENTS` | `needs_review` (current vs non-current) |
| Stock-in-Hand | `BS.CA.INVENTORIES` | tag `stock` |
| Sundry Debtors | `BS.CA.TRADE_RECEIVABLES` | party rule |
| Cash-in-Hand | `BS.CA.CASH_BANK` (`.CASH`) | tag `cash`, confidence `"0.95"` |
| Bank Accounts | `BS.CA.CASH_BANK` (`.BANK`) | tag `bank`, confidence `"0.95"` |
| Deposits (Asset) | `BS.NCA.LOANS_ADVANCES` | `needs_review` |
| Loans & Advances (Asset) | `BS.CA.LOANS_ADVANCES` | `needs_review`, tag `loan_given` |
| Misc. Expenses (ASSET) | `BS.CA.OTHER` | `needs_review` |
| Current Assets (other) | `BS.CA.OTHER` | |
| Suspense A/c | `SYS.SUSPENSE` | `needs_review`, tag `suspense` |
| Branch / Divisions | — (unmapped) | always manual |
| Sales Accounts | `PL.REV.OPERATIONS` | |
| Direct Incomes / Income (Direct) | `PL.REV.OPERATIONS` | `needs_review` |
| Indirect Incomes / Income (Indirect) | `PL.REV.OTHER_INCOME` | |
| Purchase Accounts | `PL.EXP.PURCHASES` | `needs_review` if the client is a manufacturer (`PL.EXP.MATERIALS`) |
| Direct Expenses / Expenses (Direct) | `PL.EXP.OTHER` | name rules refine |
| Indirect Expenses / Expenses (Indirect) | `PL.EXP.OTHER` | name rules refine |

Initial name rules (confidence `"0.80"`, applied within the matching nature only), e.g.:
salary/wages/bonus/stipend/staff welfare → `PL.EXP.EMPLOYEE` + `tds:192` (salary only) /
`sec43b:bonus_commission` (bonus); PF/ESI employer → `PL.EXP.EMPLOYEE` + `sec43b:employer_pf_esi`;
interest (expense) → `PL.EXP.FINANCE` (+ `tds:194A` unless bank/NBFC tokens → `tds:not_applicable` with
review); bank charges → `PL.EXP.FINANCE`; rent → `PL.EXP.OTHER.RENT` + `tds:review` (194I(a) vs (b));
professional/legal/consultancy/retainer → legal & professional + `tds:194J_b`; technical services →
`tds:194J_a`; audit fee → payments to auditor + `tds:194J_b`; commission/brokerage → `tds:194H`;
freight/cartage/transport/contract/labour charges → `tds:194C`; electricity/power/fuel → power & fuel;
repairs → repairs sub-head only (whether a repair is really capital spending is an M6 lead, never an
auto tag); donation →
donations + `donation`; penalty/fine/late fee/interest on TDS/GST/income tax → `sec37:penalty_fine`
`[VERIFY: interest on delayed tax payments treatment]`; depreciation → `PL.EXP.DEPRECIATION` +
`depreciation`; drawings → `EQ.DRAWINGS` + `drawings`; CGST/SGST/IGST/UTGST/cess with input/ITC/
receivable tokens → `gst_input_*`, with output/payable tokens → `gst_output_*`, RCM → `gst_rcm_payable`;
TDS/TCS with payable vs receivable tokens → `tds_payable` / `tds_receivable`; advance tax / income tax
→ `advance_tax` / `income_tax_paid`; fixed deposit/FD → `BS.CA.CASH_BANK.FD` + `fixed_deposit`
(`needs_review` for maturity). Salaries, depreciation, interest, taxes, bank charges, donations also get
`gst44:out_of_scope`; other expense heads default `gst44:in_scope` `[VERIFY with CA]`.

## 6. Logic & algorithms

### 6.1 Mapping scope
**In-scope ledgers** = ledgers of the active snapshot with non-zero opening, any movement in the
audit population, or non-zero closing (from M4 TB head; if no M4 run exists for this snapshot, use
M4's `ledger_tb()` helper directly). Zero-activity ledgers may be mapped but are not required.
Entries are keyed by ledger **`name_key`** (snapshot-independent natural key), so a mapping survives
re-uploads.

### 6.2 Auto-map engine (`app/mapping/engine.py`, deterministic, pure given its inputs)
For each in-scope ledger without a manual entry in the draft, in this order; head is decided by the
first step that sets it, tags and party attributes accumulate (respecting `exclusive_group`):

1. **Carry-forward**: approved mapping of the previous-FY engagement of the same client (M4 §7.2
   rule) — match by `name_key`, then via `prior_year.ledger_links`. Copies head, sub-head, tags, party
   attributes, classification basis. Provenance `carry_forward`, confidence `"0.95"`. If the ledger's
   group path changed since PY → `needs_review`.
2. **Members**: ledger whose `name_key` equals `normalize_name_key(engagement_member.capital_ledger_name)`
   → `BS.OF.CAPITAL` (or `BS.OF.CURRENT` if the name contains "current"), tag `partner_capital` /
   `partner_current`, `member_id` link, confidence `"0.95"`.
3. **Name rules** (priority order) constrained to the ledger's group nature.
4. **Group map** (§5.3 table) by the nearest reserved ancestor group.
5. **Party rules** for ledgers in sundry-debtors/creditors subtrees (§6.3).
6. None → unmapped (`head = null`).
Each step records `provenance`, `rule_id`, `confidence`; `needs_review = rule.needs_review OR
confidence < "0.75"` (framework constant, documented).

### 6.3 Party attributes (entry `party` JSON, validated by a Pydantic model)
| Attribute | Values | Auto-fill |
|---|---|---|
| `party_type` | `customer`, `supplier`, `both`, `employee`, `partner`, `bank`, `government`, `other` | from subtree (debtors → customer, creditors → supplier) |
| `pan` | PAN | ledger `pan` (validated with M2 validator; invalid → left empty + note) |
| `gstin` | GSTIN | ledger `gstin` (validated) |
| `gst_registration_type` | `regular`, `composition`, `unregistered`, `sez`, `overseas`, `unknown` | Tally ledger registration type field if present (`[VERIFY]` field name), else `regular` when a valid GSTIN exists, else `unknown` |
| `deductee_type` | `individual`, `huf`, `firm`, `company`, `aop_boi`, `trust`, `government`, `other`, `unknown` | M1 `attrs.deductee_type`, else PAN 4th character (M2 table) |
| `msme_status` | `micro`, `small`, `medium`, `not_msme`, `unknown` | `unknown` (must be confirmed; Tally MSME fields `[VERIFY]` may pre-fill) |
| `udyam_number` | text | Tally field if present `[VERIFY]` |
| `msme_activity` | `manufacturing`, `services`, `trading`, `unknown` | `unknown` (Udyam certificate shows it; M11 needs it because the applicability of 43B(h) to traders is debated `[VERIFY]`) |
| `msme_agreed_days` | integer or null | null (M11 applies statutory default when no agreement) |
| `related_party` | bool + `relationship` text | `true` suggested (needs review) when the party's PAN or normalized name equals a member's |
| `is_transporter` | bool | `true` (needs review) when name contains transport/roadways/logistics/carrier/cargo |
| `lower_deduction_certificate` | text (cert no., rate, validity) | empty |

### 6.4 Draft lifecycle
* At most **one draft** per engagement. `POST /engagements/{id}/mapping-versions` creates it:
  from the latest approved version (copy entries, then auto-map only new in-scope ledgers) or from
  scratch (full auto-map). The draft records `snapshot_id` it was prepared against and the taxonomy,
  ruleset and pack versions used.
* Edits (single, bulk, CSV import, suggestion accept) change draft entries and append
  `mapping_change` rows (entry key, field, old, new, actor, source `manual|bulk|csv|suggestion|auto`,
  suggestion id, at). Manual edits set `provenance = manual`, `confidence = "1.00"`, `reviewed = true`.
* `auto-map` re-run touches only entries that are unmapped or still `auto` provenance and unreviewed.
* Approved versions are **immutable**; a new draft supersedes on approval (previous approved →
  `superseded`).

### 6.5 Validation (`POST /mapping-versions/{id}/validate`, also run on approve)
**Blockers** (approval refused, codes):
* `MAP_UNMAPPED_IN_SCOPE` — any in-scope ledger without head.
* `MAP_NATURE_CONFLICT` — head nature incompatible with ledger group nature (asset/liability groups
  → `BS.*`/`EQ.*`; income/expense → `PL.*`) without an `override_note`.
* `MAP_EXCLUSIVE_TAGS` — two tags of one `exclusive_group`.
* `MAP_TAG_NATURE` — tag `applies_to` incompatible with the head nature.
* `MAP_UNKNOWN_CODE` — head/tag not in the pinned taxonomy/pack.
* `MAP_MEMBER_LEDGER_MISSING` — partnership/LLP member without any linked capital ledger.
**Warnings** (approval allowed; recorded on the version and surfaced as findings in
`m5.mapping_review`): unreviewed `needs_review` entries; parties with `msme_status = unknown` that have
a closing credit balance; borrowings/loans/investments without `classification_basis`; suspense
mapped; ledgers with `tds:review`.

### 6.6 Classification basis (for M8 maturity split)
Entries under `BS.NCL.BORROWINGS`, `BS.CL.BORROWINGS`, `BS.*.LOANS_ADVANCES`, `BS.*.INVESTMENTS`,
`BS.CA.CASH_BANK.FD` carry `classification_basis`: `all_current` | `all_non_current` | `split` with
`current_portion_amount` (money string, must be ≤ the ledger's closing magnitude at validation time).
The head chosen should match (`all_current` → `BS.CL.*`/`BS.CA.*`); for `split`, map to the
non-current head and M8 moves the current portion.

### 6.7 Impact preview & diff
* `POST /mapping-versions/{id}/preview` with a list of proposed changes → before/after **head totals**
  (closing net from M4 TB of the draft's snapshot), list of ledgers moved, tag changes, and the
  **stages that would become stale** (any change → stages with `requires: mapping_version`; tag
  changes listed per module that declares the tag in `used_by`).
* `GET /mapping-versions/{a}/diff/{b}` → entries added / removed / changed (field-level).
* `GET /mapping-versions/{id}/head-totals` → BS/P&L head totals tree (a quick preview, not M8 output);
  `Σ BS + Σ PL` must equal the TB closing net (zero) — mismatch only if unmapped ledgers exist.

### 6.8 M3 integration
* Migration adds FK `audit_run.mapping_version_id → mapping_version.id`.
* Stage requirement kind `mapping_version` (M3 §6.1): satisfied when an **approved** version exists
  whose entries cover all in-scope ledgers of the run's snapshot. Gate code
  `STAGE_REQUIREMENT_MAPPING_VERSION` (missing) or `STAGE_REQUIREMENT_MAPPING_COVERAGE` (new ledgers
  after a re-upload — "create a new draft").
* Run pins the **current approved** version id. Staleness `MAPPING_CHANGED` when a newer approved
  version exists.
* Pinned access for rules: `ctx.mapping` (read-only) → `head_of(ledger_key)`, `tags_of(ledger_key)`,
  `party_of(ledger_key)`, `ledgers_with_tag(tag)`, `ledgers_under_head(code, include_subheads=True)`,
  returning ledger ids of the run's snapshot (join on `name_key`). This is the **only** way M6–M11
  read mapping.

### 6.9 Stage `m5.mapping_review` (depends: `m4.trial_balance`; requires: `mapping_version`)

| Rule | Logic | Severity |
|---|---|---|
| `M5.MAP.UNREVIEWED_LOW_CONFIDENCE` | Approved with `needs_review` entries still unreviewed — one finding listing ledgers with balances | by materiality of Σ balances |
| `M5.MAP.NATURE_OVERRIDE` | Entries approved with nature overrides — list with notes | info |
| `M5.MAP.MSME_UNKNOWN_PAYABLES` | Creditors with closing credit balance and `msme_status = unknown` (43B(h) cannot be assessed) | medium |
| `M5.MAP.PARTY_PAN_MISSING` | Parties with transactions and no PAN (needed for TDS/3CD reporting) | low |
| `M5.MAP.CLASSIFICATION_BASIS_MISSING` | Borrowings/loans/investments without basis | medium |
| `M5.MAP.TDS_REVIEW_TAGS` | Ledgers still tagged `tds:review` | medium |
| `M5.MAP.SUSPENSE_MAPPED` | Ledgers mapped to `SYS.SUSPENSE` with balance | by materiality |

## 7. Data model

| Table | Columns (beyond id, timestamps) | Notes |
|---|---|---|
| `fs_taxonomy` | `code` (`icai_nce`), `version`, `title`, `checksum`, `review_status`, `citations` | global; unique (code, version) |
| `fs_head` | `taxonomy_id`, `code`, `parent_code`, `label`, `statement`, `nature`, `mappable`, `sort`, `gn_ref`, `split_by`, `citations` | unique (taxonomy_id, code) |
| `tax_tag` | `rule_pack_id`, `code`, `label`, `category`, `applies_to`, `exclusive_group`, `used_by` text[], `citations`, `description` | unique (rule_pack_id, code) |
| `mapping_ruleset` | `version`, `checksum`, `taxonomy_id`, `rule_pack_id` | global |
| `mapping_rule` | `ruleset_id`, `rule_id`, `priority`, `match` jsonb, `set_head`, `set_subhead`, `add_tags` text[], `party_rule`, `confidence`, `needs_review` | |
| `mapping_version` | `firm_id`, `engagement_id`, `version_no`, `status` (`draft`,`approved`,`superseded`,`discarded`), `snapshot_id` (prepared against), `taxonomy_id`, `rule_pack_id`, `ruleset_id`, `based_on_version_id`, `stats` jsonb (counts mapped/unmapped/needs_review), `warnings` jsonb, `checksum` (on approval), `created_by`, `approved_by`, `approved_at`, `note` | unique (engagement_id, version_no); partial unique (engagement_id) where status = `draft` |
| `mapping_entry` | `mapping_version_id`, `ledger_key`, `ledger_name` (display, from snapshot), `head_code`, `subhead_code`, `tags` text[], `party` jsonb, `member_id` (FK engagement_member, null), `classification_basis`, `current_portion_amount`, `provenance` (`carry_forward`,`member`,`name_rule`,`group_rule`,`party_rule`,`manual`,`suggestion`,`csv`), `rule_id`, `confidence` numeric(5,4), `needs_review`, `reviewed`, `reviewed_by`, `override_note`, `note`, `suggestion_id` | unique (mapping_version_id, ledger_key); GIN on `tags` |
| `mapping_change` | `mapping_version_id`, `ledger_key`, `field`, `old_value` jsonb, `new_value` jsonb, `source`, `suggestion_id`, `actor_id`, `at` | append-only |
| `audit_run` | add FK on `mapping_version_id` | |

Approved-version checksum = sha256 of canonical JSON of entries sorted by `ledger_key`.
Not keyed on snapshot → no `_PURGE_SQL` changes. `mapping_version.snapshot_id` FK RESTRICT.

## 8. API endpoints & CLI

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/api/v1/fs-taxonomies` · `/fs-taxonomies/{code}/{version}/heads` | taxonomy list / head tree | 200 |
| GET | `/api/v1/tax-tags?category=&pack_version=` | tag vocabulary | 200 |
| GET | `/api/v1/engagements/{id}/mapping` | summary: current approved (id, version_no, approved_at, coverage vs active snapshot), current draft (id, stats), `coverage_ok` | 200 |
| POST | `/api/v1/engagements/{id}/mapping-versions` | `{"from": "latest_approved" \| "scratch"}` → draft | 201 (409 draft exists) |
| GET | `/api/v1/mapping-versions/{id}` | header + stats + warnings | 200 |
| GET | `/api/v1/mapping-versions/{id}/entries?filter=unmapped\|needs_review\|mapped\|all&head=&tag=&group_id=&provenance=&search=&limit=&offset=` | entries joined with TB figures (closing, movement) and group path | 200 |
| PATCH | `/api/v1/mapping-entries/{entry_id}` | `{head_code?, subhead_code?, add_tags?, remove_tags?, party?, classification_basis?, current_portion_amount?, reviewed?, override_note?, note?}` (draft only) | 200 |
| POST | `/api/v1/mapping-versions/{id}/entries/bulk` | `{entry_ids, changes}` → per-entry results | 200 |
| POST | `/api/v1/mapping-versions/{id}/auto-map` | `{"scope": "unmapped" \| "auto_unreviewed"}` | 200 (counts) |
| POST | `/api/v1/mapping-versions/{id}/preview` | `{changes: [{entry_id, ...}]}` → impact | 200 |
| POST | `/api/v1/mapping-versions/{id}/validate` | blockers + warnings | 200 |
| POST | `/api/v1/mapping-versions/{id}/approve` | `{note}` → approved | 200 (409 with blocker `errors[]`) |
| POST | `/api/v1/mapping-versions/{id}/discard` | draft only | 200 |
| GET | `/api/v1/mapping-versions/{a}/diff/{b}` | field-level diff | 200 |
| GET | `/api/v1/mapping-versions/{id}/head-totals` | head tree with totals | 200 |
| GET | `/api/v1/mapping-versions/{id}/export.csv` | `ledger_name, group_path, closing, head_code, subhead_code, tags (;), party fields…, classification_basis, current_portion_amount, reviewed, note` | 200 |
| POST | `/api/v1/mapping-versions/{id}/import` | multipart CSV in the export format; validates every row first, applies all-or-nothing; returns row errors | 200 / 422 |
| GET | `/api/v1/mapping-versions/{id}/changes?ledger_key=` | change log | 200 |

All write endpoints: draft-only (409 `MAP_NOT_DRAFT`), engagement editable (M3 guard), audit events.
**CLI**: `audit mapping status <engagement>`, `audit mapping draft <engagement> [--scratch]`,
`audit mapping export <version> > file.csv`, `audit mapping import <version> file.csv`,
`audit mapping approve <version> --note`.

## 9. Integration contracts & extension points

* **Rules in M6–M11** read mapping only via `ctx.mapping` (§6.8). They must **declare the tags/heads
  they use** in the rule definition (new M3 rule field `mapping_refs`), so the preview can tell which
  stages a change affects.
* **M8** uses heads, sub-heads, `split_by` (MSME split from party attributes; maturity split from
  `classification_basis`), `EQ.DRAWINGS`, member links (partner capital note).
* **M10** uses `tds:*` tags and party `deductee_type`, `pan`, `lower_deduction_certificate`,
  `is_transporter`.
* **M11** uses disallowance tags, `msme_status`/`msme_agreed_days` + M4 open bills (43B(h)),
  `related_party` (40A(2)(b), related-party clause), `is_transporter` (40A(3A) limit), `gst44:*` +
  `gst_registration_type` (clause 44), member links (40(b)).
* **M13 suggestion appliers** registered by M5: `ledger_mapping` (payload `{ledger_key, head_code,
  subhead_code}`), `tax_tag` (`{ledger_key, add, remove}`), `party_attribute` (`{ledger_key, party:
  {...}}`). Applier writes to the current draft (creates one from latest approved if none), with
  provenance `suggestion`, and never to an approved version.
* Adding heads/tags/rules = new taxonomy / pack / ruleset version; existing mapping versions keep
  their pinned versions; a new draft migrates codes (renamed codes need a `replaced_by` map in the
  new version file).

## 10. DO's and DON'Ts (M5-specific)

**DO**
1. Key entries by ledger `name_key`; display the exact Tally name.
2. Keep the engine deterministic: same inputs → same draft (sorted processing, no randomness).
3. Record provenance, rule id and confidence on every auto entry and log every change.
4. Validate codes against the **pinned** taxonomy/pack/ruleset versions.
5. Show balances next to every entry (auditors map by materiality).
6. Treat MSME status, related party and transporter flags as auditor-confirmed facts — auto values
   are suggestions with `needs_review`.

**DON'T**
1. Don't modify approved versions; don't let runs use drafts.
2. Don't infer MSME status from the party name or let auto rules set it to anything but `unknown`
   (unless a Tally MSME field explicitly says so, `[VERIFY]`).
3. Don't put statutory thresholds in mapping rules — tags only say *which* law applies.
4. Don't compute FS presentation (splits, regrouping) here — M8 does.
5. Don't let any module read `mapping_entry` tables directly — use `ctx.mapping` / `mapping_service`.
6. Don't let an LLM write entries — suggestions + appliers only (master C8).

## 11. Tests

| Layer | Cases |
|---|---|
| Loader | taxonomy/tag/ruleset load; unknown code in rules → refused; exclusive groups; immutability by checksum |
| Engine (unit) | each provenance step; priority ordering; nature constraint on name rules; exclusive tag conflict resolution (higher priority wins, loser recorded in note); member link; party auto-fill incl. PAN 4th-char deductee type; determinism (shuffled input → identical output) |
| Carry-forward (db) | PY engagement approved mapping → CY draft copies by name_key and by `prior_year.ledger_links`; group change → needs_review |
| Validation | every blocker code; warnings recorded; `current_portion_amount` > closing rejected |
| Lifecycle | one draft rule; approve supersedes; discard; edits on approved → 409; signed-off engagement → 409 |
| Preview/diff | totals move exactly by the moved ledgers' balances; stale-stage list; diff field-level |
| CSV | export → import round-trip unchanged; row errors reported without partial apply; Excel-style numbers as text |
| M3 integration | gate fails without approved mapping; coverage failure after re-upload with a new ledger; pinned `ctx.mapping` helpers return snapshot ledger ids; staleness on new approval |
| Stage `m5.mapping_review` | each rule on a golden mapping |
| Suggestions | appliers create/modify draft entries; never approved ones |

Golden data: `m5_cases.xml` (ledgers covering every reserved group, partners' capital, GST/TDS
duty ledgers, rent/professional/freight/commission/salary/bonus/PF ledgers, a transporter, a party
whose PAN equals a partner's, a suspense ledger) + expected draft `expected/m5_cases_draft.json`.

## 12. Task breakdown

| # | Task | Exit criterion |
|---|---|---|
| T1 | Taxonomy `icai_nce` 1.0.0 heads.yaml (with GN refs), `tags.yaml` (pack version bump), mapping ruleset 1.0.0; loaders | Loader tests green; CA review checklist generated (CSV of heads/tags/rules) |
| T2 | Migration `0005` + ORM `app/models/mapping.py` (+ FK on `audit_run`) | up/down OK |
| T3 | Engine (`app/mapping/engine.py`) + party attribute model | Engine unit tests + golden draft |
| T4 | Draft lifecycle service (create, edit, bulk, auto-map, change log, discard) | Lifecycle tests |
| T5 | Validation + approval + checksum | Validation tests |
| T6 | Preview, diff, head totals | Preview tests |
| T7 | CSV export/import | Round-trip tests |
| T8 | M3 integration: requirement kind, gate codes, pinning, staleness, `ctx.mapping`, rule field `mapping_refs` | Integration tests |
| T9 | Stage `m5.mapping_review` | Stage tests |
| T10 | Suggestion appliers | Applier tests |
| T11 | API routers + CLI + README + `FRONTEND_API_CONTRACT.md` update | API tests; contract matches |

## 13. Definition of done & open questions

**Done when**
- [ ] A draft is produced automatically for the golden company with expected heads/tags/party values.
- [ ] Auditor can edit (single, bulk, CSV), preview impact, validate and approve; approved is immutable.
- [ ] Next FY's draft carries forward the approved mapping.
- [ ] Audit runs refuse to start without an approved covering mapping and pin it; `ctx.mapping` works.
- [ ] `m5.mapping_review` findings appear; suggestions apply only to drafts.
- [ ] M1–M5 suites green.

| # | Open question | Default |
|---|---|---|
| Q1 | Exact GN presentation of partners' remuneration and interest (separate line vs within employee benefits/finance costs) | Separate sub-heads; M8 presents per GN after `[VERIFY]` |
| Q2 | Tally ledger fields for GST registration type and MSME/Udyam details | Read if present; otherwise `unknown` |
| Q3 | Should firm-level mapping memory across clients be used (same CA firm)? | No in v1; M13 may use it as retrieval for suggestions only |
| Q4 | Default `gst44` scope for each expense sub-head | As listed in §5.3; CA to confirm |
| Q5 | Review threshold `0.75` | Framework constant; revisit after pilot |

## 14. API additions (merged into `FRONTEND_API_CONTRACT.md` §6C)

Screens: **Mapping workbench** — left: filter chips (Unmapped / Needs review / Mapped / All), group
tree; centre: entries grid (ledger, group path, closing Dr/Cr, head, sub-head, tags, provenance badge,
confidence, reviewed tick); right: entry editor (head picker from taxonomy tree filtered by nature,
tag picker grouped by category with exclusive groups as radio, party attributes form, classification
basis); top bar: Auto-map, Validate, Approve, Export/Import CSV, version switcher, diff view.
**Impact preview** modal before saving bulk changes (head totals before/after, stages that will be
stale). **Head totals** preview (BS/P&L tree). **Change log** tab.

Entry (list item):
```
{ "id": "uuid", "ledger_key": "professional fees", "ledger_name": "Professional Fees",
  "group_path": "Primary > Indirect Expenses", "closing_debit": "240000.00", "closing_credit": "0.00",
  "head_code": "PL.EXP.OTHER", "subhead_code": "PL.EXP.OTHER.LEGAL_PROFESSIONAL",
  "tags": ["tds:194J_b", "gst44:in_scope"], "party": null, "member_id": null,
  "classification_basis": null, "current_portion_amount": null,
  "provenance": "name_rule", "rule_id": "NR.PROFESSIONAL", "confidence": "0.8000",
  "needs_review": false, "reviewed": false, "override_note": null, "note": null }
```
Validation response: `{ "blockers": [{"code": "MAP_UNMAPPED_IN_SCOPE", "entry_ids": [...], "message": "..."}],
"warnings": [{"code": "...", "entry_ids": [...], "message": "..."}] }`.

**END OF M5 PLAN**
