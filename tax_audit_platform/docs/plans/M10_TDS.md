# Module M10 — TDS / TCS Compliance and 26AS / AIS Reconciliation

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M5 (M9 portal-file infra pattern)
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` (§5 params incl. `table` type and `transaction_date` scope), `M5_LEDGER_MAPPING.md` (`tds:*` tags, party `deductee_type`, `pan`, `lower_deduction_certificate`, `is_transporter`)
**Migration**: `0010_m10_tds` (down_revision `0009`)

---

## 1. Purpose & position in the flow

Step "TDS" of the product flow. Two sides:
1. **Deductor side (client pays)** — for each payee and TDS section: was tax deductible, was it
   deducted at the right rate and time, was it deposited by the due date, interest u/s 201(1A), and the
   disallowance leads u/s 40(a)(i)/(ia). Produces the data behind **Form 3CD clause 34**
   (34(a) TDS/TCS details, 34(b) statements furnished in time, 34(c) interest) and inputs to clause
   21(b) (40(a) disallowance).
2. **Deductee side (client receives)** — TDS credits in **Form 26AS / AIS** vs income and TDS
   receivable in books (income omissions, unclaimed or excess credits).

All rates, thresholds, due dates and applicability conditions are **rule-pack parameters**
(effective-dated; Finance Act 2025 changes from 1 April 2025 apply to FY 2025-26).

## 2. Scope / non-goals

**In scope**: stage `m10.tds` (deductor computations + rules), stage `m10.credits` (26AS/AIS recon),
26AS/AIS file upload & parsing (JSON/text; PDF not parsed in v1), TDS statement (24Q/26Q/27Q/27EQ)
filing particulars as an engagement input table, pack params (rate/threshold tables), outputs for
clause 34.
**Non-goals**: salary TDS computation per employee (Sec 192 — only aggregate salary-ledger checks and
the auditor's 24Q particulars), preparing TDS returns, TRACES integration, Form 16/16A generation,
concluding disallowance (leads only; M11 assembles clause amounts after auditor conclusion).

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M1 vouchers/lines/bills; M2 client constitution, PAN; M4 TB (prior-year turnover input), helpers; M5 `ctx.mapping` (`tds:*` tags on expense ledgers, `tds_payable`, `tds_receivable`, `tcs_*`, party attributes); M6 counterparty resolver; M3 params/inputs |
| Writes | `tds_portal_file`/`tds_portal_entry` (engagement-level parsed 26AS/AIS), run outputs `m10_payee_section`, `m10_deduction_event`, `m10_deposit`, `m10_clause34`, `m10_credit_recon`; findings |
| Consumed by | M11 (clause 34 table, 40(a)(i)/(ia) amounts after conclusion), M12, M13 |

## 4. Legal & professional grounding (`[VERIFY]` every row against the Act as amended by Finance Act 2025)

| Provision | Summary for FY 2025-26 | Param key prefix |
|---|---|---|
| 194C | Payments to contractors: single payment threshold ₹30,000 / aggregate ₹1,00,000; 1% (individual/HUF payee) / 2% (others); 194C(6) no TDS for transporters owning ≤ 10 goods carriages furnishing PAN + declaration | `tds.194C.*` |
| 194J | Fees for professional services (b) 10%; technical services/royalty for film/call centre (a) 2%; threshold ₹50,000 per type (raised from ₹30,000 by FA 2025); director's remuneration without threshold | `tds.194J.*` |
| 194I | Rent: (a) plant/machinery 2%, (b) land/building/furniture 10%; threshold ₹50,000 **per month or part of a month** (FA 2025; earlier ₹2,40,000 p.a.) | `tds.194I.*` |
| 194H | Commission/brokerage 2% (from 1-Oct-2024); threshold ₹20,000 (FA 2025) | `tds.194H.*` |
| 194A | Interest other than on securities: 10%; threshold ₹10,000 for payers other than banks/co-op/post office (FA 2025) | `tds.194A.*` |
| 194Q | Purchase of goods: 0.1% on amount exceeding ₹50 lakh per seller per year; buyer applicable only if buyer's turnover > ₹10 crore in the preceding FY | `tds.194Q.*` |
| 194R | Benefit/perquisite of business: 10%; threshold ₹20,000 | `tds.194R.*` |
| 192 | Salary: slab rates; v1 checks only that salary ledgers have TDS activity/24Q particulars when payments exceed the basic exemption proxy | `tds.192.*` |
| 195 | Payments to non-residents: rates per Act/DTAA; v1 flags payments to `overseas` parties without TDS lines | `tds.195.*` |
| 206AA | No PAN → higher of twice the rate, rate in force, or 20% (with exceptions) | `tds.206AA.*` |
| Who must deduct | Individuals/HUFs liable under 194A, 194C, 194H, 194I, 194J only if business turnover > ₹1 crore / professional receipts > ₹50 lakh in the **preceding** FY; else 194M may apply (not v1) | `tds.individual_huf_audit_condition` |
| Sec 197 | Lower/nil deduction certificate | party `lower_deduction_certificate` |
| Due dates (Rule 30) | Deposit by the 7th of the following month; for March, 30 April (non-Government deductors) | `tds.deposit_due_rule` (table) |
| 201(1A) | Interest 1% per month or part (not deducted, from date deductible to date deducted); 1.5% per month or part (deducted, not paid, from date deducted to date paid) | `tds.201_1A.*` |
| 40(a)(ia) | 30% of sums payable to residents disallowed if TDS not deducted, or deducted but not paid by the due date of return u/s 139(1) | `sec40a_ia.disallow_pct` |
| 40(a)(i) | 100% of sums payable outside India / to non-residents on similar default | `sec40a_i.disallow_pct` |
| 206C(1H) | **Omitted from 1-Apr-2025** (TCS on sale of goods) — v1 checks only other TCS sections if tagged `[VERIFY]` | `tcs.*` |
| Sec 203A/200(3) | TAN; quarterly statements (24Q/26Q/27Q/27EQ) due dates | `tds.statement_due_dates` (table) |
| Form 3CD clause 34(a)/(b)/(c) | Reporting columns | `extra.clause_candidate` |
| Secondary | CORAA TDS reconciliation (matched/variance/books-only/26AS-only; Sec 199 & Rule 37BA gating; name-bridging for TAN-less entries); QuickAudit (194C/194J/194Q scrutiny with PAN-based rate detection; 26AS PDF pivot) | design parity |

### 4.1 Pack parameter tables (`params/m10.yaml`, `type: table`, `scope: transaction_date`)
`tds.rates`: columns `section`, `sub_clause`, `payee_type` (`individual_huf`, `others`, `any`),
`rate_pct`, `effective_from`, `effective_to`, `citation`.
`tds.thresholds`: `section`, `sub_clause`, `basis` (`single`, `aggregate_fy`, `per_month`,
`per_seller_fy`), `amount`, `comparison` (`exceeds` | `at_least`), effective dates, citation.
`tds.deposit_due_rule`: `deductor_type`, `month` (`03` vs `other`), `due_day`, `due_month_offset`.
`tds.201_1A`: `not_deducted_rate_pct_per_month` (1), `not_paid_rate_pct_per_month` (1.5),
`month_rule` = `part_month_counts_full`.
`tds.statement_due_dates`: quarter → due date (e.g. Q4 31 May) per form.
Values **must** come from the Act text as amended; every row cited; `[VERIFY]` until CA sign-off.

### 4.2 Engagement inputs (`inputs/m10.yaml`)
| Key | Type | Meaning |
|---|---|---|
| `tds.preceding_year_turnover` | money | `$derived` from PY engagement M4/M8 if available; else required for individuals/HUFs (applicability) and for 194Q buyer test |
| `tds.tan` | text | client's TAN (format check) |
| `tds.statements` | table (`form`, `quarter`, `filed_on`, `token_no`, `tds_reported`, `includes_all_transactions` yes/no/partial) | particulars for clause 34(b) |
| `tds.transporter_declarations` | table (`party_ledger`, `pan`, `declaration_received` yes/no) | 194C(6) |
| `tds.subsequent_payments` | table (`month`, `section`, `amount`, `paid_on`, `challan_no`) | deposits made after FY end (not in this FY's books) — needed for March deductions and 40(a)(ia) "paid by return due date" |
| `tds.return_due_date` | date | due date u/s 139(1) for this assessee (`$derived` from pack param `itr.due_date_audit_cases` `[VERIFY]`) |

## 5. Stage `m10.tds` — deductor side

Depends on `m4.trial_balance`; requires `mapping_version`, input `tds.preceding_year_turnover` (only
for individual/HUF clients or when 194Q tags exist).

### 5.1 Applicability gate
If client constitution ∈ {individual, huf} and preceding-year turnover ≤ threshold (param), sections
194A/194C/194H/194I/194J are **not applicable** — record in `m10_payee_section.applicability` and emit
an info finding; still compute 194Q only if buyer test passes (param `tds.194Q.buyer_turnover_limit`).

### 5.2 Credit/payment events per payee and section
For each voucher line debited to a ledger tagged `tds:<section>` (expense or asset): payee = M6
counterparty resolver (party credited in the same voucher, else payment counterparty); event date =
voucher date (**credit or payment, whichever earlier** — books credit date for credited amounts;
payment date for direct cash/bank payments); amount = taxable base (line amount excluding GST lines
in the same voucher, per CBDT Circular 23/2017 when GST shown separately `[VERIFY]`).
TDS deducted on the event = credit lines to `tds_payable` ledgers in the **same voucher** attributed to
the payee/section (if several sections in one voucher, allocate by tag of the TDS ledger
`tds_payable:<section>` when present, else proportionally and flag `allocation_estimated`); also
later journals debiting the payee and crediting `tds_payable` (matched by payee + month).
Write `m10_deduction_event` rows (`event_type` `credit`/`payment`, base, tds_deducted, deducted_on).

### 5.3 Per payee × section computation (`m10_payee_section`)
1. Aggregate FY base; apply thresholds by `basis` (single per event, aggregate FY, per month for 194I,
   per seller FY above ₹50 lakh for 194Q (TDS only on the excess)). Determine the first event when
   deduction became required (aggregate crossing → deduction applies to the whole aggregate for
   194C/194J/194H/194A `[VERIFY each]`).
2. Rate = `tds.rates` by section/sub-clause/payee type (`deductee_type` → individual_huf vs others)
   on the event date; 206AA if party PAN missing/invalid; lower certificate (party
   `lower_deduction_certificate` with rate and validity dates) overrides within validity;
   194C(6) transporter with declaration → nil.
3. Expected TDS per event; compare with deducted → `short_deducted`, `not_deducted`, `excess`.
4. Deposits (`m10_deposit`): debits to `tds_payable` ledgers via bank (payments to Government) by
   month + `tds.subsequent_payments` input; allocate deductions to deposits FIFO by month of deduction.
   Due date per `tds.deposit_due_rule`; delay days.
5. Interest 201(1A) estimate: not-deducted months (1%) and deducted-not-paid months (1.5%), "part of a
   month counts as a full month" — computed per event, summed; clearly labelled **estimate**.
6. 40(a)(ia)/(i) lead amount: base of events not deducted, or deducted but not paid by
   `tds.return_due_date` → × `sec40a_ia.disallow_pct` (residents) / `sec40a_i.disallow_pct`.

### 5.4 Rules

| Rule | Logic | Severity |
|---|---|---|
| `M10.TDS.NOT_DEDUCTED` | Applicable payee-section with expected > 0 and deducted = 0 | high |
| `M10.TDS.SHORT_DEDUCTED` | Deducted < expected beyond ₹1 | medium |
| `M10.TDS.LATE_DEDUCTION` | Deducted later than the event date (journal in later month) | medium |
| `M10.TDS.LATE_DEPOSIT` | Deposit after due date | medium |
| `M10.TDS.NOT_DEPOSITED` | Deducted, no deposit by FY end nor in `tds.subsequent_payments` | high |
| `M10.TDS.40A_IA_LEAD` | 40(a)(ia)/(i) lead amount > 0 | high (`extra.clause_candidate: "21(b)"`) |
| `M10.TDS.NO_PAN_206AA` | Payee without valid PAN where TDS applicable | medium |
| `M10.TDS.UNTAGGED_EXPENSE_WITH_PARTY_PAYMENTS` | Expense ledgers tagged `tds:review` or untagged with payments to parties above the lowest threshold | low |
| `M10.TDS.194Q_CHECK` | Purchases per seller > limit without 194Q deduction (when buyer test passes) | medium |
| `M10.TDS.STATEMENTS_LATE_OR_MISSING` | `tds.statements` quarter missing or filed after due date; reported TDS ≠ books deducted for the quarter | medium (`clause_candidate: "34(b)"`) |
| `M10.TDS.INTEREST_201_1A` | Estimated interest > 0 | low (`clause_candidate: "34(c)"`) |
| `M10.TDS.ALLOCATION_ESTIMATED` | Vouchers where TDS was allocated proportionally | info |
| `M10.TDS.NOT_APPLICABLE_NOTE` | Applicability gate result (individual/HUF) | info |

### 5.5 Clause 34(a) output (`m10_clause34`)
Per section (and nature of payment): total amount of payment/credit, amount on which tax was
required to be deducted, amount on which deducted at specified rate (and amount deducted), amount on
which deducted at less than specified rate (and amount), amount of tax deducted not deposited — the
3CD 34(a) column set `[VERIFY current columns]`; plus 34(b) rows from `tds.statements`, 34(c) interest
estimate rows. M11 copies these after auditor review.

## 6. Stage `m10.credits` — deductee side (26AS / AIS)

Requires uploaded 26AS/AIS files (else skipped with info finding).
1. Upload `POST /engagements/{id}/tds-files` (`kind` = `26as` | `ais`; formats: 26AS text/JSON export,
   AIS JSON `[VERIFY]`; PDF not parsed) → `tds_portal_entry` rows: `deductor_tan`, `deductor_name`,
   `section`, `transaction_date`, `amount_paid_credited`, `tds_deposited`, `status`, `quarter`.
2. Books side: income lines (`PL.REV.*`) per customer/payer + `tds_receivable` debits per payer.
3. Match per deductor: by party PAN/TAN (party attribute) → name bridging (normalized name exact) →
   unmatched. Buckets: `matched`, `variance` (amount/TDS differ beyond tolerance), `books_only`,
   `26as_only`.

| Rule | Logic | Severity |
|---|---|---|
| `M10.CR.26AS_INCOME_NOT_IN_BOOKS` | 26AS/AIS amount credited > books income for the deductor (possible unrecorded income) | by materiality, min medium |
| `M10.CR.TDS_NOT_IN_26AS` | Books TDS receivable without 26AS credit (claim at risk) | medium |
| `M10.CR.TDS_IN_26AS_NOT_BOOKED` | 26AS TDS not accounted | low |
| `M10.CR.AIS_OTHER_INFORMATION` | AIS SFT/other entries (interest, rent received, sale of securities) not traced to books — list | info |

## 7. Data model

| Table | Scope | Notes |
|---|---|---|
| `tds_portal_file`, `tds_portal_entry` | engagement | like M9 `portal_file`/`portal_document`; digest provider for staleness |
| `m10_deduction_event` | run | payee key, section, event fields, `allocation_estimated` |
| `m10_payee_section` | run | payee key, PAN, deductee type, section, applicability, base, threshold basis, expected, deducted, short, not deducted, deposits allocated, delays, interest estimate, 40(a) lead |
| `m10_deposit` | run | month, section (if known), amount, paid_on, source (`books`/`input`) |
| `m10_clause34` | run | clause rows (34a/34b/34c) |
| `m10_credit_recon` | run | deductor key, books vs 26AS/AIS figures, bucket |

## 8. API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST/GET | `/api/v1/engagements/{id}/tds-files` | Upload/list 26AS/AIS |
| GET | `/api/v1/tds-files/{id}/entries` | Parsed entries |
| GET | `/api/v1/audit-runs/{run_id}/m10/payee-sections?section=&status=&search=` | Deductor-side table |
| GET | `/api/v1/audit-runs/{run_id}/m10/events?payee_key=&section=` | Events behind a row |
| GET | `/api/v1/audit-runs/{run_id}/m10/deposits` | Deposits vs due dates |
| GET | `/api/v1/audit-runs/{run_id}/m10/clause34` | Clause 34 tables |
| GET | `/api/v1/audit-runs/{run_id}/m10/credits?bucket=` | 26AS/AIS reconciliation |

## 9. DO's and DON'Ts

**DO** resolve every rate/threshold on the event date from the pack; apply exact comparison per
param `comparison`; label interest and disallowance figures as **estimates/leads**; exclude GST from
the base only when shown separately; record allocation estimates; keep the applicability gate result
visible.
**DON'T** hard-code any rate, threshold or due date; assume a payee's status without `deductee_type`
or PAN; treat 26AS mismatches as income conclusions; parse PDFs heuristically; compute salary TDS per
employee in v1.

## 10. Tests

Boundary tests per section and threshold basis (e.g. 194J ₹50,000 vs ₹50,000.01 per the pack's
comparison; 194I monthly threshold; 194Q excess-only); rate selection by payee type and PAN; 206AA;
lower certificate validity; transporter declaration; individual/HUF applicability gate; deposit due
dates incl. March → 30 April; 201(1A) month counting (part month); 40(a)(ia) with deposit before/after
return due date; FIFO deposit allocation; multi-section voucher allocation. Golden `m10_cases.xml`
(+ 26AS/AIS fixtures). Determinism.

## 11. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | Params tables (rates, thresholds, due dates, 201(1A), 40(a)), law refs, inputs — **CA review mandatory before shipping** | Pack loads; CA checklist |
| T2 | Migration `0010` + ORM; 26AS/AIS adapters | Parser tests |
| T3 | Events extraction (§5.2) | Unit + golden |
| T4 | Payee-section computation (§5.3) | Boundary tests |
| T5 | Deposits, interest, 40(a) leads | Tests |
| T6 | Rules + clause 34 output | Golden findings |
| T7 | Stage `m10.credits` | Recon tests |
| T8 | Endpoints, digest providers, README, contract | API tests |

## 12. Definition of done & open questions

Done: payee×section table, deposits and clause-34 rows correct on golden data; every rule fires;
26AS/AIS recon buckets; all values from the pack; M1–M9 green.

| # | Question | Default |
|---|---|---|
| Q1 | Exact FA 2025 thresholds/rates per section (and any mid-year changes) | Pack values `[VERIFY]`; CA sign-off required |
| Q2 | 26AS/AIS downloadable machine-readable formats | Text/JSON adapters; PDF later |
| Q3 | Government deductor due dates | Not in scope (non-corporate private clients) |
| Q4 | Treatment of provisions at year end (TDS on accruals credited to "expenses payable") | Treated as credit events on the provision voucher date `[VERIFY GN]` |

## 13. API additions (merged into `FRONTEND_API_CONTRACT.md` §6H)

Screens: **TDS dashboard** (by section: base, expected, deducted, short, late deposits, interest
estimate, 40(a) lead), **Payee × section table** (drill to events → vouchers), **Deposits calendar**
(month, due date, paid on, delay), **Clause 34 preview**, **26AS/AIS upload & reconciliation** (bucket
tabs), **TDS settings** (inputs: preceding-year turnover, TAN, statements table, transporter
declarations, subsequent payments).

**END OF M10 PLAN**
