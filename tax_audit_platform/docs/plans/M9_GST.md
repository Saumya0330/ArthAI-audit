# Module M9 — GST (Portal Files, Reconciliations, ITC Checks, Clause 44)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M5 (M4 open bills)
**Read first**: `00_MASTER_PLAN.md` (U2 uploads), `M3_AUDIT_RUN_FRAMEWORK.md`, `M5_LEDGER_MAPPING.md` (GST tags, party `gst_registration_type`, `gst44:*`)
**Migration**: `0009_m9_gst` (down_revision `0008`)

---

## 1. Purpose & position in the flow

Step "GST" of the product flow. Within a tax audit, GST work serves three ends:
1. **Form 3CD clause 44** — break-up of total expenditure into payments to GST-registered entities
   (exempt/nil-rated, composition, other registered) and unregistered entities.
2. **Accuracy of books vs returns** — turnover and output tax in books vs GSTR-1 / GSTR-3B; input tax
   credit (ITC) in books vs GSTR-2B and GSTR-3B (differences can indicate unrecorded sales/purchases
   or inadmissible credits; relevant to the books audited and to clause 27/other reporting).
3. **ITC eligibility leads** — blocked credits u/s 17(5), ITC not reflected in 2B (Sec 16(2)(aa)),
   time limit u/s 16(4), reversal for non-payment within 180 days (Rule 37), reverse charge (RCM).

Portal data arrives as **files uploaded by the auditor** (decision U2) behind a `PortalSource`
interface. All matching is deterministic and tiered; fuzzy/probable matches are **never
auto-accepted**.

## 2. Scope / non-goals

**In scope**: portal file upload & parsing (GSTR-2B, GSTR-2A, GSTR-1, GSTR-3B), books-side GST
register extraction, stage `m9.gst` (reconciliations + rules), clause-44 output, match review
(accept/reject probable matches), engagement inputs and pack params.
**Non-goals**: GSP/API fetch (later `PortalSource`), GSTR-9/9C preparation (later), e-invoice/e-way
bill validation, GST payable computation/return preparation, HSN-wise rate validation (later),
concluding on ITC eligibility.

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M1 vouchers/lines (GST ledgers, party, `reference`, date, base type), ledger GSTINs; M2 client GST registrations (which GSTINs, periods); M4 `m4_open_bill` (Rule 37 ageing); M5 tags `gst_input_*`, `gst_output_*`, `gst_rcm_payable`, `gst_cash_ledger`, heads `PL.REV.*`/`PL.EXP.*`/`BS.NCA.PPE`, party `gstin`, `gst_registration_type`, `gst44:*`; M3 params/inputs |
| Writes | `portal_file`, `portal_document` (engagement-level parsed data); run outputs `m9_books_gst_doc`, `m9_match`, `m9_summary`, `m9_clause44`; `m9_match_decision` (auditor decisions on probable matches, engagement-level); findings stage `m9.gst` |
| Consumed by | M11 (clause 44 table; ITC/turnover differences as candidates for other clauses), M12 (recon workpapers), M13, frontend |

## 4. Legal & professional grounding (`[VERIFY]` all)

| Provision | Summary | Use |
|---|---|---|
| CGST Act Sec 16(2)(aa) | ITC only if details of the invoice/debit note are furnished by the supplier in GSTR-1 and communicated (i.e. appear in GSTR-2B) | `M9.ITC.NOT_IN_2B` |
| CGST Act Sec 16(4) | ITC for an invoice of a FY cannot be taken after **30 November** following the end of that FY (or annual return date, earlier) | `M9.ITC.TIME_LIMIT` |
| CGST Rules Rule 36(4) | ITC restricted to invoices reflected in GSTR-2B | same as 16(2)(aa) |
| CGST Act Sec 16(2) second proviso + Rule 37 | ITC to be reversed if the supplier is not paid value + tax within **180 days** of invoice date | `M9.ITC.RULE37_180_DAYS` |
| CGST Act Sec 17(5) | Blocked credits (motor vehicles with exceptions, food & beverages, outdoor catering, beauty treatment, health services, life/health insurance, club membership, travel benefits to employees, works contract/construction of immovable property, goods lost/stolen/written off/gifts/free samples, personal consumption, etc.) | `M9.ITC.BLOCKED_17_5` (keyword/sub-head leads) |
| CGST Act Sec 9(3), 9(4); RCM notifications | Tax payable by recipient on notified services (e.g. GTA, advocate services, security services by non-body corporate, sponsorship) and specified supplies from unregistered persons | `M9.RCM.*` |
| GSTR-3B Table 3.1(d), Table 4 | Inward supplies liable to RCM; ITC availed/reversed | 3B parsing & recon |
| Form 3CD clause 44 | Break-up of total expenditure of entities registered / not registered under GST (applicable from AY 2022-23 after deferment `[VERIFY]`) | `m9_clause44` |
| ICAI GN on Tax Audit — clause 44 guidance (what is "expenditure", inclusion of capital expenditure, exclusion of non-GST items) | `gst44:*` tags drive inclusion; capital expenditure included `[VERIFY]` |
| Secondary | CORAA GST reconciliation (document-grain matching, buckets matched/books-only/portal-only, Rule 36(4), 17(5), RCM vs 3B 3.1(d), IMS-rejected docs); QuickAudit (invoice-number normalisation, fuzzy tiers, amount tiebreaks, Exact/Probable/Mismatch/Only-in-2A/Only-in-Books) | Matching design |

Pack params (`params/m9.yaml`): `gst.itc_time_limit_month_day` = `"11-30"` (fy scope, 16(4)),
`gst.rule37_days` = 180, `gst.rcm_service_keywords` (list; notified categories as keywords, with
citations to notifications), `gst.blocked_17_5_keywords` (list with citations).

Engagement inputs (`inputs/m9.yaml`): `m9.amount_tolerance` (`"1.00"`), `m9.date_window_days` (7),
`m9.include_2b_periods_after_fy` (default: up to and including the 16(4) cut-off month),
`m9.gstr3b_manual` (table: `gstin`, `period`, `table`, `field`, `amount` — used only when 3B files
cannot be parsed), `m9.company_gstin` (`$derived`: the single active registration; required when the
client has several and the Tally company maps to one).

## 5. Portal files

### 5.1 Upload & storage
`POST /engagements/{id}/portal-files` (multipart: `file`, `kind`, optional `gstin`, `period`):
`kind` ∈ `gstr2b`, `gstr2a`, `gstr1`, `gstr3b`. Stored via M1 `FileStore` as `source_file` with
`kind = 'gst_portal'` (immutable, sha256, duplicate → 409). Parsing runs synchronously for small
files, else in the worker (`parse_portal_file` actor). One `portal_file` row per upload.

### 5.2 Formats (`PortalSource` adapters, sniff by content like M1)
| Kind | Accepted formats (v1) | Notes |
|---|---|---|
| GSTR-2B | Portal JSON download; portal Excel download | Sections: B2B, B2BA, CDNR, CDNRA, ISD, IMPG, IMPGSEZ; ITC availability flag & reason `[VERIFY JSON keys against current schema]` |
| GSTR-2A | Portal JSON/Excel | Same structure for supplier-filed docs |
| GSTR-1 | Portal JSON (returns offline tool / download) | B2B, B2CL, B2CS, CDNR, CDNUR, EXP, NIL, HSN |
| GSTR-3B | Portal JSON (filed return download) where available; else PDF not parsed → use `m9.gstr3b_manual` | Tables 3.1, 4, 5, 6.1 |
Unsupported / unrecognised file → `portal_file.status = failed` with reason; never partially used.
Validation: file GSTIN must be one of the client's registrations (M2); period must fall in the FY or
the allowed post-FY window; duplicates of the same (kind, gstin, period) → the newer upload supersedes
(both kept; `is_current`).

### 5.3 Parsed rows — `portal_document`
`portal_file_id`, `kind`, `gstin` (own), `period` (YYYY-MM), `section`, `counterparty_gstin`,
`counterparty_name`, `doc_type` (`invoice`, `credit_note`, `debit_note`), `doc_no`, `doc_no_norm`,
`doc_date`, `taxable_value`, `igst`, `cgst`, `sgst`, `cess`, `place_of_supply`, `reverse_charge`,
`itc_available` (2B), `itc_unavailable_reason`, `amended_from` (for amendments), `raw` jsonb.
Amendments replace originals for matching (keep both; original marked `superseded_by`).

## 6. Books-side GST register (stage output `m9_books_gst_doc`)

From vouchers in the audit population:
* **Inward docs**: vouchers with a line on `gst_input_*` (or RCM pattern) → one document per voucher:
  supplier = party ledger (M6 counterparty resolver), supplier GSTIN = party `gstin`, doc no =
  `voucher.reference` (supplier invoice no.; fallback voucher number with flag), doc date =
  `reference_date` else voucher date, taxable value = Σ lines on non-tax, non-party ledgers, tax per
  component from tagged ledgers, `doc_type` from base type (Debit Note from supplier = purchase return
  → credit note semantics `[VERIFY Tally conventions]`).
* **Outward docs**: vouchers with `gst_output_*` lines: customer, GSTIN, doc no = voucher number, etc.
* Normalisation of doc numbers (`doc_no_norm`): upper-case; remove spaces, `/`, `-`, `\`, `.`; strip
  leading zeros of the numeric tail; remove FY tokens like `2025-26`, `25-26`, `FY25` only when the
  remainder stays non-empty. Keep the raw number for display.

## 7. Stage `m9.gst` — reconciliations and rules

Depends on `m4.trial_balance`, `m4.party_balances`; requires `mapping_version`, portal files of kinds
needed by each sub-check (missing kind → that sub-check **skipped** with an info finding
`M9.GST.SOURCE_MISSING`, the rest still run).

### 7.1 ITC: books ↔ GSTR-2B (document grain, per own GSTIN)
Tiers (first match wins; each doc matched at most once; credit notes matched only with credit notes):
1. `exact`: same supplier GSTIN, `doc_no_norm`, doc date, and each tax component within
   `m9.amount_tolerance`.
2. `normalized`: same supplier GSTIN and `doc_no_norm`; date within `m9.date_window_days`; tax within
   tolerance.
3. `amount_differs`: same GSTIN and `doc_no_norm`, tax beyond tolerance (→ "mismatch").
4. `probable`: same GSTIN, total tax within tolerance, date within window, doc numbers differ
   (suggestion; needs auditor decision — `m9_match_decision`).
Buckets per doc: `matched`, `matched_with_differences`, `probable`, `only_in_books`, `only_in_2b`.
Auditor decisions on probable pairs are stored engagement-level keyed by natural keys (supplier
GSTIN + normalized numbers + dates), applied on the next run (inputs digest includes decisions).

### 7.2 Outward: books ↔ GSTR-1, GSTR-1 ↔ GSTR-3B, books ledgers ↔ 3B
* B2B documents matched like 7.1 (customer GSTIN). B2C/exports/nil compared as monthly totals.
* Monthly: GSTR-1 tax liability vs GSTR-3B Table 3.1(a) — differences per month.
* Annual: Σ books output tax ledgers (credits) vs Σ 3B output tax; Σ books turnover (`PL.REV.OPERATIONS`
  heads with GST lines) vs Σ GSTR-1 taxable value.
* ITC: Σ books ITC (input ledgers debits) vs 3B Table 4(A) vs 2B ITC available.

### 7.3 Rules

| Rule | Logic | Severity |
|---|---|---|
| `M9.ITC.NOT_IN_2B` | Books inward docs in `only_in_books` with ITC booked | by materiality, min medium |
| `M9.ITC.ONLY_IN_2B` | 2B docs with no books entry (possible unrecorded purchases) | by materiality, min medium |
| `M9.ITC.AMOUNT_MISMATCH` | `matched_with_differences` beyond tolerance | low |
| `M9.ITC.TIME_LIMIT` | ITC for FY invoices appearing first in 2B periods after the 16(4) cut-off, or booked after the cut-off | high |
| `M9.ITC.RULE37_180_DAYS` | Purchase bills (M4 `m4_open_bill`, payable side) outstanding > `gst.rule37_days` from invoice date at FY end, whose voucher booked ITC → reversal lead | medium |
| `M9.ITC.BLOCKED_17_5` | ITC booked on vouchers whose expense ledger sub-head/narration matches `gst.blocked_17_5_keywords` (e.g. motor car, food, catering, club, health insurance, gift, construction of building) | medium |
| `M9.ITC.UNAVAILABLE_IN_2B` | 2B marks ITC unavailable but books claimed | medium |
| `M9.RCM.NOT_BOOKED` | Expenses on RCM-keyword services or from `unregistered` suppliers in notified categories without RCM liability lines | medium |
| `M9.RCM.3B_MISMATCH` | Books RCM liability ≠ 3B Table 3.1(d) | low |
| `M9.OUT.BOOKS_VS_GSTR1` | Turnover / tax differences books vs GSTR-1 (monthly and annual) | by materiality |
| `M9.OUT.GSTR1_VS_3B` | Liability differences GSTR-1 vs 3B per month | by materiality |
| `M9.OUT.ONLY_IN_GSTR1` / `ONLY_IN_BOOKS` | B2B outward docs present on one side only | by materiality |
| `M9.GSTIN.INVALID_PARTY` | Party GSTINs failing M2 checksum/format | low |
| `M9.GSTIN.TAX_TYPE_MISMATCH` | Intra-state (CGST+SGST) charged where supplier state ≠ own state, or IGST where same state (state codes from GSTINs) | low |
| `M9.GST.SOURCE_MISSING` | A required portal kind not uploaded for a period | info |

### 7.4 Clause 44 output (`m9_clause44`)
Population: expenditure = debits to `PL.EXP.*` and capital additions to `BS.NCA.PPE`/`CWIP`/
`INTANGIBLES` ledgers in the audit population, with tag `gst44:in_scope` (M5); `gst44:out_of_scope`
excluded and listed separately. For each line, counterparty = M6 resolver; classify by party
`gst_registration_type`: `regular`/`sez` → registered (split into "exempt/nil-rated supplies" vs
"others" when the voucher has no GST lines vs has GST lines `[VERIFY GN method]`), `composition` →
composition, `unregistered`/`overseas` → unregistered, `unknown` → unregistered **plus** finding
`M9.C44.REGISTRATION_UNKNOWN`. Output columns follow the 3CD clause 44 table: total expenditure;
registered — exempt/nil, composition, other registered, total registered; unregistered. Plus a
detail table per party for workpapers.

## 8. Data model

| Table | Scope | Columns (beyond ids) |
|---|---|---|
| `portal_file` | engagement | `source_file_id`, `kind`, `gstin`, `period`, `format`, `status` (`parsed`,`failed`,`superseded`), `is_current`, `parser_version`, `row_counts` jsonb, `error` |
| `portal_document` | engagement | §5.3 |
| `m9_match_decision` | engagement | `kind` (`itc`,`outward`), `books_key`, `portal_key`, `decision` (`accept`,`reject`), `note`, `actor_id`, `at` |
| `m9_books_gst_doc` | run | §6 fields + `voucher_id`, `voucher_key` |
| `m9_match` | run | `kind`, `books_doc_id`, `portal_document_id`, `tier`, `bucket`, differences per component, `decision_applied` |
| `m9_summary` | run | monthly/annual comparison rows (books, GSTR-1, 3B, 2B per component) |
| `m9_clause44` | run | clause table + per-party detail rows |

`portal_document` is engagement-level (not snapshot-level); not in `_PURGE_SQL`. Runs freeze the list
of current `portal_file` ids in `inputs_frozen` (M3 extension: digest provider for portal files —
same mechanism as M8 adjustments).

## 9. API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/engagements/{id}/portal-files` | Upload (multipart `file`, `kind`, `gstin?`, `period?`) → 201 `{portal_file_id, status}` |
| GET | `/api/v1/engagements/{id}/portal-files?kind=` | List with status, period, counts; coverage matrix (kinds × months) |
| GET | `/api/v1/portal-files/{id}/documents?section=&limit=&offset=` | Parsed rows |
| GET | `/api/v1/audit-runs/{run_id}/m9/matches?kind=itc\|outward&bucket=&supplier=&limit=&offset=` | Recon rows |
| GET | `/api/v1/audit-runs/{run_id}/m9/summary` | Monthly/annual comparison |
| GET | `/api/v1/audit-runs/{run_id}/m9/clause44` | Clause 44 table + detail |
| POST | `/api/v1/engagements/{id}/gst-match-decisions` | `{kind, books_key, portal_key, decision, note}` |

## 10. DO's and DON'Ts

**DO** validate portal GSTIN/period against M2 registrations; keep raw rows; match per own GSTIN;
normalise doc numbers but always display raw; record tier and differences on every match; make the
16(4) cut-off and Rule 37 days pack params; state skipped sub-checks.
**DON'T** auto-accept probable matches; parse PDFs heuristically in v1; conclude ITC ineligibility;
net credit notes against invoices before matching; scrape or call the GST portal.

## 11. Tests

Parsers: sample 2B/2A/GSTR-1/3B JSON fixtures (synthetic, schema-faithful `[VERIFY]`), Excel 2B;
amendments; unknown format. Normalisation unit tests (`INV/001/25-26` ≙ `INV1`… with uniqueness
guard). Matching: each tier, one-to-one constraint, credit notes, decisions applied on rerun. Rules:
golden `m9_cases.xml` + portal fixtures covering every rule; time-limit boundary (30-Nov vs 1-Dec);
Rule 37 at 180 vs 181 days. Clause 44: registered/composition/unregistered/unknown, out-of-scope
exclusion, capital expenditure inclusion. Determinism.

## 12. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | Params/inputs/law refs (16(2)(aa), 16(4), 17(5), Rule 36(4), Rule 37, 9(3)/9(4), clause 44) | Pack loads |
| T2 | Migration `0009` + ORM | up/down OK |
| T3 | Upload + `PortalSource` adapters (2B JSON/Excel, 2A, GSTR-1 JSON, 3B JSON) | Parser tests |
| T4 | Books GST register | Unit + golden |
| T5 | ITC matching tiers + decisions | Matching tests |
| T6 | Outward & 3B comparisons | Tests |
| T7 | Rules §7.3 | Golden findings |
| T8 | Clause 44 | Tests |
| T9 | M3 digest providers (portal files, match decisions); endpoints; README; contract | API tests |

## 13. Definition of done & open questions

Done: uploads parsed and validated; ITC/outward recons with tiers and buckets; every rule fires on
golden data; clause-44 table produced; probable matches only via auditor decisions; M1–M8 green.

| # | Question | Default |
|---|---|---|
| Q1 | Current GSTR-2B/GSTR-1 JSON schema keys (incl. IMS-era changes) | Build adapters from current portal samples; version adapters |
| Q2 | GSTR-3B source when only PDF is available | Manual input table |
| Q3 | Clause 44 treatment of exempt vs registered "others" split | Per GN `[VERIFY]`; method documented |
| Q4 | Multi-GSTIN within one Tally company | Require `m9.company_gstin` per snapshot; recon per GSTIN only when voucher-level GSTIN exists `[VERIFY]` |

## 14. API additions (merged into `FRONTEND_API_CONTRACT.md` §6G)

Screens: **GST data** (upload by kind/period, coverage matrix months × kinds, parse status), **ITC
reconciliation** (bucket tabs, supplier filter, side-by-side books vs 2B rows, accept/reject probable),
**Outward reconciliation**, **Monthly summary** (books vs GSTR-1 vs 3B vs 2B chart/table),
**Clause 44** table with party detail, GST findings via workbench (`stage=m9.gst`).

**END OF M9 PLAN**
