# Module M11 — Form 3CD (with Form 3CA / 3CB)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M8 (hard), M6, M9, M10 (optional heads)
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` (incl. `optional_depends_on`, digest providers), `M5_LEDGER_MAPPING.md` (tags, party attributes), `M6`, `M8`, `M9`, `M10` plans (their clause outputs)
**Migration**: `0011_m11_form3cd` (down_revision `0010`)

---

## 1. Purpose & position in the flow

Step "Form 3CD" of the product flow. M11 assembles the **statement of particulars (Form 3CD)** and the
data for the **audit report (Form 3CA or 3CB)** for AY 2026-27 under the IT Act 1961 (rule pack
`it1961`), clause by clause:

* **Identity clauses** from M2 (name, address, PAN, registrations, status, previous year, AY).
* **Computed clauses** owned by M11 (44AB applicability, depreciation u/s 32, 40(b), 43B, 43B(h),
  36(1)(va), 40A(2)(b) listing, loans listing for clause 31, ratios, quantitative details).
* **Imported clauses** from other modules' outputs (M6 cash/loan exceptions, M9 clause 44, M10
  clause 34, M8 figures, M4 stock quantities).
* **Input clauses** — facts only the auditor can provide (books of account, method of accounting,
  brought-forward losses, demands/refunds, etc.).

Each clause has a computed **baseline** (per audit run) plus an **auditor edit overlay**
(engagement-level, versioned). The final Form 3CD = baseline ⊕ edits, every value traceable.
Nothing is concluded automatically: findings-based items enter a clause only when the auditor closed
the finding as `exception_reportable` (M3 §7.1).

## 2. Scope / non-goals

**In scope**: clause catalogue (data), clause value model, stage `m11.form3cd` (computations,
imports, applicability, form selection), edit overlay & review statuses, firm profile & signing
particulars, 3CA/3CB report data (observations/qualifications list), assembled `form3cd_document`
JSON for M12, findings for statutory leads computed here.
**Non-goals**: rendering/e-filing JSON (M12), ITR preparation, income computation beyond what clauses
need, Form 10B/10BB (trusts u/s 12AB — out of scope, M2), the `it2025` form (later pack).

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M2 client, registrations, profile, members; M4 TB, PY, `m4_stock_summary`, `m4_open_bill`, party balances; M5 pinned mapping (tags/party attributes/member links); M6 findings (`extra.clause_candidate`, conclusion); M8 `statements_service.get_figures`; M9 `m9_clause44`; M10 `m10_clause34`, 40(a) leads; M3 params/inputs/findings |
| Writes | `form3cd_catalog` (data), `form3cd_clause_value` (run), `form3cd_clause_edit` (engagement), `firm_profile`, `firm_member`, `report_particulars` (engagement), findings stage `m11.form3cd`, `form3cd_document` (run, assembled JSON) |
| Consumed by | M12 (review sign-off, PDF/Excel, e-filing JSON), M13 (clause-drafting & verifier agents) |

## 4. Legal & professional grounding (`[VERIFY]` everything against the **notified Form 3CD applicable to AY 2026-27** and the latest ICAI Guidance Note on Tax Audit)

| Area | Provision | M11 component |
|---|---|---|
| Applicability | Sec 44AB (a)–(e) with provisos (₹1 cr / ₹10 cr with 5% cash test; ₹50 lakh professions; 44AD(4), 44ADA, 44AE/44BB/44BBB cases) | §6.2 |
| Form selection | Rule 6G: 3CA if accounts audited under any other law, else 3CB; 3CD annexed to both | §6.3 |
| Depreciation | Sec 32, Rule 5 + Appendix I rates by block; half rate if put to use < 180 days; 32(1)(iia) additional depreciation (manufacturing; not under 115BAC/115BAE options `[VERIFY]`); Sec 43(1) proviso (cash > ₹10,000 excluded from actual cost); Sec 43(6) WDV; Sec 50 (block ceases / short-term capital gain) | §6.4 (clause 18) |
| Partners | Sec 40(b): remuneration only to working partners, authorised by and in accordance with the deed; limit on book profit — on first ₹6,00,000 or loss: higher of ₹3,00,000 or 90%; balance 60% (from AY 2025-26 `[VERIFY]`); interest ≤ 12% simple p.a. as authorised | §6.5 (clause 21(c)) |
| Statutory dues on payment | Sec 43B (taxes/duties, employer contributions, bonus/commission, interest to specified lenders, leave encashment, railways) — allowed if paid by due date u/s 139(1); 43B(h) MSE payments only within MSMED Act Sec 15 time (no due-date-of-return relief) | §6.6 (clause 26) |
| Employee contributions | Sec 36(1)(va) with 2(24)(x): deductible only if credited by the due date under the relevant Act | §6.7 (clause 20(b)) |
| Related parties | Sec 40A(2)(b) | §6.8 (clause 23) |
| Loans | Sec 269SS/269T/269ST | §6.9 (clause 31) |
| Inadmissibles | Sec 37 Explanation, 40(a), 40A(3)/(3A), 40A(7)/(9), 14A, 36(1)(iii) | clause 21 (imports + inputs) |
| MSME interest | MSMED Act Sec 23 (interest payable not deductible) | clause 22 (lead + input) |
| Cessation of liability | Sec 41(1) | clause 25 (lead from M4 old payables + input) |
| Ratios | Clause 40 (turnover, GP/turnover, NP/turnover, stock-in-trade/turnover, material consumed/finished goods produced) | §6.10 |
| Quantitative details | Clause 35 | M4 stock summary |
| GST | Clause 44 | M9 |
| TDS | Clause 34 | M10 |
| Guidance | ICAI Guidance Note on Tax Audit u/s 44AB — clause-wise guidance, reporting of "Not applicable"/"Nil", auditor's observations in 3CA/3CB | catalogue help text & defaults |
| Secondary | CORAA 44AB page (clauses 13/14, 17, 18, 21, 26, 34, 23, 44; "judgement clauses drafted as candidates, engine never concludes"); QuickAudit (40A(3), 43B, 43B(h), 269SS/T, depreciation, clause 44) | coverage parity |

## 5. Clause catalogue (data) — `rules/packs/it1961/form3cd/<form_version>.yaml`

One entry per clause/sub-clause:

| Field | Meaning |
|---|---|
| `clause` | e.g. `"21(d)"` — numbering of the notified form version `[VERIFY]` |
| `title` | official heading |
| `applies_to` | constitutions (e.g. clause 9 only firms/LLPs/AOPs/BOIs) |
| `source` | `identity` \| `computed` \| `import` \| `findings` \| `input` \| `mixed` |
| `source_ref` | provider id (e.g. `m10.clause34a`, `m11.depreciation`, `m6:21(d)`) |
| `schema` | JSON schema of the value (scalar, yes/no + details, or table with columns matching the form/utility) |
| `default` | value when no data: `"Nil"` / `"Not applicable"` / `null` (needs input) — per GN practice |
| `requires_input_keys` | engagement input keys for `input`/`mixed` clauses |
| `help` | GN-based guidance text (short, cited) |
| `utility_path` | mapping to the e-filing utility JSON field(s) (filled in M12) |

Initial coverage (v1): clauses 1–44 of the notified form; each assigned a source. Indicative
assignment (numbers `[VERIFY]`):

| Clauses | Source |
|---|---|
| 1–7 identity, 8 (44AB clause), 8a (regime option) | identity / computed / M2 profile |
| 9 partners/members & changes | M2 members |
| 10 nature of business & changes; 11 books of account; 12 presumptive income; 13 method of accounting & ICDS; 14 stock valuation; 15 conversion of capital asset; 16 amounts not credited; 17 land/building transfers (43CA/50C); 19 deductions; 24, 27, 28–30C, 32, 33, 36A, 37–39, 41–43 | inputs (with `Not applicable`/`Nil` defaults by constitution where GN permits) |
| 18 depreciation | computed (§6.4) |
| 20(a) bonus/commission; 20(b) employee contributions | input / computed (§6.7) |
| 21(a) capital/personal/penalty etc. | findings (M6 SUB, M5 `sec37:*` tags) + input |
| 21(b) 40(a) | M10 leads after conclusion + input |
| 21(c) 40(b) | computed (§6.5) |
| 21(d) 40A(3)/(3A) | M6 findings (`exception_reportable`) |
| 21(e)–(i) | inputs (+ tags) |
| 22 MSMED interest | input + lead from §6.6 |
| 23 40A(2)(b) | computed listing (§6.8) |
| 25 41(1) | lead (M4 `M4.PARTY.OLD_PAYABLES`) + input |
| 26 43B | computed (§6.6) |
| 31 269SS/269T/269ST | computed listing (§6.9) + M6 mode exceptions |
| 34 TDS/TCS | M10 |
| 35 quantitative details | M4 stock summary |
| 40 ratios | computed from M8 (§6.10) |
| 44 GST break-up | M9 |

## 6. Logic & algorithms (stage `m11.form3cd`)

Depends on `m4.trial_balance`, `m4.inventory`, `m4.party_balances`, `m8.statements`;
`optional_depends_on`: `m6.scrutiny`, `m9.gst`, `m10.tds`; requires `mapping_version` and the
inputs of §7.

### 6.1 Assembly
For each catalogue entry applicable to the constitution: run its provider → baseline value + status
(`auto`, `needs_input`, `source_missing`, `source_stale`, `not_applicable`) + lineage (finding ids,
output rows, input versions) → `form3cd_clause_value`. Imported providers read the **head** used by
this run (recorded) and copy figures; findings-based providers include only findings with
`conclusion = exception_reportable` and list open ones as `pending_findings` (status `needs_input`).

### 6.2 44AB applicability (clause 8) — computed, auditor-confirmed
1. Turnover/gross receipts = M8 revenue from operations (`get_figures`), shown with components;
   profession receipts if `activity_type` profession/both. `[VERIFY]` GN guidance on inclusion/
   exclusion (GST collected separately excluded, sales returns, etc.).
2. Cash test: cash receipts and cash payments shares from M6 `m6_cash_summary` vs total receipts/
   payments (definitions shown; computed figures + M2 declarations side by side).
3. Presumptive conditions from M2 profile (44AD(4), 44ADA lower income, 44AE/44BB/44BBB).
4. Output: list of applicable sub-clauses of 44AB with reasons; none → finding
   `M11.APPLICABILITY.NOT_INDICATED` (audit may be voluntary or under other law; the auditor decides).
Thresholds from pack (`sec44ab.*`, `sec44ad.*`, `sec44ada.*` — M3 §5.4).

### 6.3 Form selection
`audited_under_other_law = yes` → `3CA` (record law and report date), `no` → `3CB`, `unknown` → status
`needs_input`.

### 6.4 Depreciation (clause 18)
Inputs: `dep.block_map` (table: FA ledger key → block code), `dep.opening_wdv` (table: block,
opening WDV; `$derived` from the PY engagement's signed-off clause 18 closing WDV when available),
`dep.additions_put_to_use` (table: voucher key → put-to-use date, if different from voucher date),
`dep.sale_consideration` (table: block, date, amount — required where FA ledgers have credits),
`dep.additional_depreciation_eligible` (bool, manufacturing & not opted out), plus pack param
`dep.rates` (table: block code, description, rate % — Appendix I `[VERIFY]`), `dep.half_rate_days`
(180).
Steps per block: opening WDV + additions (FA ledger debits in the audit population, excluding
depreciation entries and inter-ledger transfers within the same block; minus amounts in M6
`M6.CASH.43_1_CAPITAL` findings closed `exception_reportable`) − sale consideration → WDV before
depreciation; additions put to use < 180 days get half rate; additional depreciation if eligible;
closing WDV. Negative WDV / block emptied → finding `M11.DEP.BLOCK_CEASES_SEC50` (capital gain lead).
Output: the clause-18 table columns (description of block, rate, opening WDV, adjustments, additions
with dates, deductions, depreciation allowable, WDV at end) `[VERIFY column list]`. Ledgers with
`fixed_asset` tag not in `dep.block_map` → `needs_input`.

### 6.5 Partners (clause 21(c)) — firms/LLPs only
From M8 figures and member links: remuneration and interest per partner (movements from
`PL.EXP.PARTNER_REMUNERATION` / `.PARTNER_INTEREST` heads to member ledgers).
* Interest: implied rate = interest ÷ average capital (monthly balances from M4 helpers) and
  `capital_interest_rate_per_deed`; flag > `sec40b.max_interest_rate_pct` (12) or > deed rate.
* Remuneration: only `is_working_partner` partners and with `remuneration_terms`/deed authorisation
  (M2) — else finding.
* Book profit (auditor-confirmable): net profit per M8 + partners' remuneration debited (and
  adjustments the auditor enters as input `sec40b.book_profit_adjustments` for items computed under
  Secs 28–44D). Limit from pack table `sec40b.remuneration_slabs`; excess → finding
  `M11.40B.EXCESS_REMUNERATION` (lead, `extra.clause_candidate: "21(c)"`).

### 6.6 Sec 43B and 43B(h) (clauses 26, 22)
* **43B**: ledgers tagged `sec43b:*` → opening balance (pre-existing liability) and year's credits.
  Payments during the year (debits via bank/cash). Closing unpaid = liability carried to next year;
  input `sec43b.subsequent_payments` (table: ledger key, amount, paid_on) to determine payment on or
  before `tds.return_due_date`/`itr.due_date` (pack). Clause 26 table: (A) pre-existing at start —
  paid during year / not paid; (B) incurred during year — paid during year / paid after year end on or
  before due date / not paid by due date. Not paid by due date → finding `M11.43B.UNPAID_BY_DUE_DATE`.
* **43B(h)**: payables to parties with `msme_status` ∈ {micro, small} (and `msme_activity` ≠ trading
  unless the auditor sets input `sec43b_h.include_traders` `[VERIFY legal position]`), from M4
  `m4_open_bill` at FY end: due date = bill date + `msme_agreed_days` capped at
  `sec43b_h.max_agreed_days` (45), or `sec43b_h.default_days` (15) when no agreement (pack params,
  MSMED Sec 15). Outstanding beyond due date at FY end and not paid within the time limit (input
  `sec43b_h.subsequent_payments`) → disallowance lead `M11.43BH.MSE_OVERDUE`; amounts disallowed last
  year and paid this year (input from PY clause) → allowable this year (shown). MSMED Sec 23 interest →
  clause 22 lead.

### 6.7 Employee contributions (clause 20(b))
Ledgers tagged `sec36_1_va:employee_contribution`: monthly deductions (credits) and deposits
(debits via bank + input `sec36_1_va.subsequent_payments`); due date per scheme from pack
(`sec36_1_va.due_dates`: PF 15th of following month, ESI 15th `[VERIFY]`). Table: nature, sum
received, due date, actual amount paid, actual date. Late → finding `M11.36_1_VA.LATE_DEPOSIT`.

### 6.8 Related parties (clause 23)
All parties with `related_party = true` (M5) plus members (M2): payments/credits during the year by
nature (expense head) — listing with name, PAN, relationship, nature, amount. No reasonableness
judgement (auditor's), only the listing; parties flagged related without PAN → `needs_input`.

### 6.9 Loans and deposits (clause 31)
All lenders on `loan_taken_*`/`deposit_taken` ledgers: per lender — name, address (input/party),
PAN, amount accepted per transaction ≥ `sec269ss.limit` (or aggregate with outstanding), maximum
outstanding during the year (M4 running balance), whether accepted by account payee cheque/draft/
electronic (bank line → "yes, subject to verification"; cash/journal → from M6 findings with
auditor conclusion), and similarly repayments (269T) and 269ST receipts (from M6). The full listing is
produced regardless of mode (as the form requires); M6 exceptions annotate rows.

### 6.10 Ratios (clause 40) and quantitative details (clause 35)
Ratios from M8 figures (current & previous year): turnover; GP/turnover; NP/turnover; stock-in-trade/
turnover; material consumed/finished goods produced (manufacturing only, else "Not applicable").
Definitions per GN `[VERIFY]`, shown with numerator/denominator. Clause 35 from `m4_stock_summary`
(principal items: opening, purchases, sales, closing, shortage/excess) — items above input
`c35.principal_item_threshold_pct` (default 10% of turnover value) listed; the rest grouped.

### 6.11 Findings (stage `m11.form3cd`)
`M11.APPLICABILITY.NOT_INDICATED`, `M11.FORM.SELECTION_UNKNOWN`, `M11.DEP.BLOCK_CEASES_SEC50`,
`M11.DEP.UNMAPPED_ASSETS`, `M11.40B.EXCESS_REMUNERATION`, `M11.40B.INTEREST_ABOVE_LIMIT`,
`M11.40B.NOT_AUTHORISED`, `M11.43B.UNPAID_BY_DUE_DATE`, `M11.43BH.MSE_OVERDUE`,
`M11.36_1_VA.LATE_DEPOSIT`, `M11.41_1.CESSATION_LEAD`, `M11.CLAUSE.NEEDS_INPUT` (one per clause
needing input), `M11.CLAUSE.SOURCE_STALE`, `M11.CLAUSE.PENDING_FINDINGS`. Statutory leads carry
`extra.clause_candidate`; when the auditor closes them `exception_reportable`, the next run includes
them in the clause.

## 7. Engagement inputs (`inputs/m11.yaml`) — summary
Clause-specific inputs named `c<clause>.<field>` (e.g. `c11.books_prescribed`, `c11.books_maintained`,
`c11.books_location`, `c13.method_of_accounting`, `c13.change_in_method`, `c13.icds_adjustments`
(table), `c14.valuation_method`, `c32.brought_forward_losses` (table), `c41.demands_refunds` (table),
…) with GN help text and constitution filters; plus the computation inputs named in §6
(`dep.*`, `sec40b.*`, `sec43b.*`, `sec43b_h.*`, `sec36_1_va.*`, `c35.*`). Pack params added:
`dep.rates`, `dep.half_rate_days`, `dep.additional_rate_pct`, `sec40b.max_interest_rate_pct`,
`sec40b.remuneration_slabs`, `sec43b_h.max_agreed_days`, `sec43b_h.default_days`,
`sec36_1_va.due_dates`, `itr.due_date_audit_cases` — all cited `[VERIFY]`.

## 8. Edit overlay, review and report particulars

* `form3cd_clause_edit` (engagement-level, append-only versions): `clause`, `override_value` (validated
  against the clause schema), `remarks` (auditor's notes/observations printed with the clause),
  `status` (`edited`, `reviewed`, `not_applicable` + reason), `actor`, `at`, `based_on_run_id`. Digest
  provider (M3) → edits make `m11.form3cd` stale only for display; final document = latest run
  baseline ⊕ current edits (re-assembled on read; no rerun needed for edits).
* If a new run's baseline differs from the baseline an edit was based on → edit flagged
  `baseline_changed` (auditor reconfirms).
* `firm_profile` (firm name, FRN, address), `firm_member` (name, membership no., is_partner) —
  firm-level. `report_particulars` (engagement): form (3CA/3CB), signing member, place, date, UDIN,
  observations/qualifications (ordered list of text items, each optionally linked to findings),
  "books audited by other auditor" details for 3CA. Locked by M12 sign-off.
* **M13 hooks**: suggestion kind `draft_text` with targets `clause_remarks:<clause>` and
  `report_observation`; applier writes a **proposed** edit (status `edited`, `source: suggestion`)
  only after the verifier passed.

## 9. Data model

| Table | Scope | Notes |
|---|---|---|
| `form3cd_catalog` | global (per pack version) | loaded from YAML |
| `form3cd_clause_value` | run | `clause`, `value` jsonb, `status`, `lineage` jsonb, `used_heads` jsonb |
| `form3cd_clause_edit` | engagement | versions, `is_current` |
| `form3cd_document` | run | assembled baseline JSON + checksum |
| `firm_profile`, `firm_member` | firm | |
| `report_particulars` | engagement | versions |
| Work tables | run | `m11_depreciation_block`, `m11_partner_40b`, `m11_43b_item`, `m11_43bh_item`, `m11_36_1_va_item`, `m11_related_party_txn`, `m11_loan_listing`, `m11_ratio` |

## 10. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/form3cd/catalog?version=` | Clause catalogue (titles, schemas, help) |
| GET | `/api/v1/engagements/{id}/form3cd` | Final view: per clause baseline (current head) ⊕ edits, statuses, lineage, counts by status |
| GET | `/api/v1/engagements/{id}/form3cd/clauses/{clause}` | One clause: baseline, edit history, lineage (links to findings/outputs/inputs), help |
| PUT | `/api/v1/engagements/{id}/form3cd/clauses/{clause}` | `{override_value?, remarks?, status, reason?}` |
| GET | `/api/v1/audit-runs/{run_id}/m11/{work_table}` | Depreciation blocks, 40(b), 43B, 43B(h), 36(1)(va), related parties, loans, ratios |
| GET/PUT | `/api/v1/firm-profile` · `/api/v1/firm-members` | Firm particulars |
| GET/PUT | `/api/v1/engagements/{id}/report-particulars` | 3CA/3CB particulars, observations |

## 11. DO's and DON'Ts

**DO** keep clause numbering, columns and rates in data files; show lineage for every value; include
findings-based items only after auditor conclusion; default to `Not applicable`/`Nil` only where the
catalogue says so for the constitution; flag stale/missing sources instead of silently omitting;
keep computed figures labelled as computed and editable.
**DON'T** auto-conclude disallowances; hard-code clause numbers or column sets in Python; overwrite
auditor edits with new runs; let an LLM write clause values directly; fill UDIN or signatures
automatically.

## 12. Tests

Catalogue loader (schemas valid, every clause has a source, constitution filters). Providers: each
computed clause on golden data (`m11_cases.xml`: partnership, depreciation blocks with < 180-day
additions and a sale, cash asset purchase, partner remuneration above limit, interest at 15%, GST and
PF payable at year end with subsequent payments before/after due date, MSE supplier overdue 50 days
with 45-day agreement, related-party rent, cash loan from relative, stock items) → expected clause
JSON hand-computed. Applicability boundaries (₹1 crore vs ₹10 crore with cash test). Overlay: edits,
`baseline_changed`, not-applicable reasons. Findings flow: open → excluded; `exception_reportable` →
included on rerun. Determinism of `form3cd_document`.

## 13. Task breakdown

| # | Task | Exit |
|---|---|---|
| T0 | Obtain notified Form 3CD for AY 2026-27 + e-filing utility schema; CA confirms clause list | Catalogue draft reviewed |
| T1 | Catalogue YAML + params + inputs + law refs; loader | Loads |
| T2 | Migration `0011` + ORM; firm profile/members; report particulars | up/down OK |
| T3 | Assembly framework (providers, statuses, lineage, optional heads) | Unit tests |
| T4 | Identity, inputs, imports (M4/M6/M8/M9/M10 providers) | Golden |
| T5 | Applicability + form selection | Boundary tests |
| T6 | Depreciation | Golden |
| T7 | 40(b), 43B, 43B(h), 36(1)(va) | Golden |
| T8 | Related parties, loans listing, ratios, quantitative | Golden |
| T9 | Overlay, document assembly, findings, endpoints, README, contract | API tests |

## 14. Definition of done & open questions

Done: every catalogue clause resolves to a value or an explicit `needs_input`/`not_applicable` with
reason; computed clauses match hand-computed golden JSON; lineage navigable; edits preserved across
runs; M1–M10 green.

| # | Question | Default |
|---|---|---|
| Q1 | Final clause list/columns for AY 2026-27 (any CBDT amendments) | T0 obtains notified form; catalogue versioned |
| Q2 | 43B(h) for traders | Excluded unless auditor includes `[VERIFY]` |
| Q3 | Book-profit computation detail for 40(b) | Profit per M8 + remuneration + auditor adjustments input |
| Q4 | Opening WDV source for first year on the platform | Input table (from PY 3CD/ITR) |

## 15. API additions (merged into `FRONTEND_API_CONTRACT.md` §6I)

Screens: **Form 3CD workspace** (clause list with status chips — auto / needs input / edited /
reviewed / not applicable / stale; progress bar), **Clause editor** (form generated from the clause
schema; baseline vs edited diff; lineage panel linking to findings, outputs, inputs; remarks;
`baseline_changed` banner), **Computation views** (depreciation blocks, 40(b), 43B, 43B(h), 36(1)(va),
related parties, loans, ratios), **Report particulars** (3CA/3CB, signing member, UDIN, observations
list), **Firm profile** (admin).

**END OF M11 PLAN**
