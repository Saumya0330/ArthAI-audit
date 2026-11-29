# Module M7 — Journal Entry Testing (SA 240)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M6
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md`, `M4_OPENING_BALANCES_AND_TB.md` §5, `M5_LEDGER_MAPPING.md` §6.8, `M6_TRANSACTION_SCRUTINY.md` §5 (helpers)
**Migration**: `0007_m7_jet` (down_revision `0006`)

---

## 1. Purpose & position in the flow

Step "journal entry testing" of the product flow. SA 240 requires the auditor, irrespective of the
assessed risk of management override, to **test the appropriateness of journal entries** recorded in
the general ledger and other adjustments, with emphasis on entries made **at the end of the reporting
period**, and to consider testing throughout the period. M7 does this over **100% of entries** by
(a) proving the population is complete, (b) tagging every entry with risk attributes that SA 240
describes as characteristic of inappropriate entries, (c) scoring and ranking entries, and
(d) raising findings for high-scoring entries and for specific red-flag tests.

In Tally every voucher is a journal entry (debits = credits). M7 therefore tests **all vouchers**,
and treats base type `Journal`/`Reversing Journal` as "manual/non-routine journals" (one attribute,
not the whole population).

## 2. Scope / non-goals

**In scope**: stage `m7.jet`: population completeness, attribute tagging, risk scoring, red-flag
rules (§6), Benford and ending-digit analytics, profile outputs; engagement inputs for JET
parameters; data file of unusual head/tag combinations.
**Non-goals**: cash/statutory limits, duplicates, narrations, weekend/holiday, back-dating (M6 —
M7 **reuses** M6 helpers to compute attributes but does not raise M6's findings again); concluding
fraud (never); IT general controls testing.

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M1 vouchers/lines (incl. out-of-period vouchers for post-closing detection), `entered_by`/`altered_by`, master/alter ids, `voucher.attrs` timestamps if present; M4 TB (completeness), helpers; M5 `ctx.mapping` heads/tags; M6 helpers (round, narration, holiday); M3 params/inputs |
| Writes | findings (stage `m7.jet`), `m7_entry_score`, `m7_profile` |
| Consumed by | M12 (JET workpaper: population, criteria, results — SA 230), M13 triage agent, frontend |

## 4. Legal & professional grounding (`[VERIFY]` paragraph numbers)

| Source | Requirement / guidance | M7 use |
|---|---|---|
| SA 240 (responses to management override) | Test appropriateness of journal entries and adjustments; inquire about inappropriate/unusual activity; select entries made at period end; consider testing throughout the period | Whole stage; period-end emphasis |
| SA 240 application material | Characteristics of fraudulent entries: entries to unrelated, unusual or seldom-used accounts; by individuals who typically do not make entries; recorded at period end or post-closing with little or no explanation; made before or during FS preparation without account numbers; containing round numbers or consistent ending numbers | Attribute list §6.2 |
| SA 330, SA 500 | Completeness and accuracy of information used (population) | `M7.JET.POPULATION_COMPLETENESS` |
| SA 230 | Document population, criteria, results | `m7_profile`, findings population/parameters |
| Secondary | Nigrini, *Benford's Law* (first-digit MAD conformity ranges); CORAA SA 240 module ("last-minute manuals, weekend posts, round numbers, RPT rings") | Benford constants (documented as literature constants, not law) |

M7 adds **no statutory pack parameters**. All thresholds are auditor inputs (§5).

## 5. Engagement inputs (`inputs/m7.yaml`)

| Key | Type | Default |
|---|---|---|
| `m7.period_end_days` | integer | 7 (last N days of the FY) |
| `m7.books_close_date` | date | `fy_end` (date after which entries for the FY are "post-closing") |
| `m7.high_value_threshold` | money | `$derived` = `materiality.performance` else `"500000.00"` |
| `m7.score_threshold` | integer | 3 (entries with ≥ this many attributes become findings) |
| `m7.seldom_used_max_entries` | integer | 3 |
| `m7.rare_user_max_share_pct` | percent | `"5.0000"` |
| `m7.reversal_window_days` | integer | 15 |
| `m7.benford_min_population` | integer | 300 |
| `m7.authorised_journal_users` | table (`user_name`) | empty (if filled, journals by other users are an attribute) |

## 6. Stage `m7.jet`

Depends on `m4.trial_balance`, `m6.scrutiny` (helpers only; no data dependency on M6 findings);
requires `mapping_version`.

### 6.1 Population completeness (always first)
`M7.JET.POPULATION_COMPLETENESS`: Σ debits and Σ credits of the JET population (audit population,
all voucher types) must equal M4 TB period debits/credits; voucher count equals M4 summary count.
Mismatch → `high` finding and **all other M7 rules still run** (results flagged "population not
reconciled" in `m7_profile`). Match → no finding; reconciliation stored in `m7_profile`.

### 6.2 Attributes (computed per voucher; stored in `m7_entry_score.attributes`)

| Code | Attribute | How |
|---|---|---|
| `MANUAL` | Non-routine journal | base type Journal / Reversing Journal |
| `PERIOD_END` | Dated in last `m7.period_end_days` of FY | voucher date |
| `POST_CLOSING` | Recorded after books close | (a) if voucher timestamps exist in `attrs` (`[VERIFY]` e.g. created/altered date-time fields): created/altered after `m7.books_close_date`; else (b) **creation-sequence proxy**: FY voucher whose numeric `tally_master_id` is greater than the smallest master id among vouchers dated after `fy_end` (out-of-period vouchers in the export) → created after next-year entries had begun. If neither is available, attribute not computable (stated in profile). |
| `HIGH_VALUE` | Largest line ≥ `m7.high_value_threshold` | lines |
| `ROUND` | Any line amount multiple of `m6.round_amount_multiple` and ≥ `m6.round_amount_min` | M6 helper |
| `ENDING_DIGITS` | Amount ends in 999 / 9,999 or repeated-digit pattern (e.g. 77,777) | deterministic patterns list in code (documented) |
| `NO_NARRATION` | Blank or generic narration | M6 helper |
| `UNUSUAL_COMBINATION` | Voucher's (debit head/tag, credit head/tag) pair is listed in `rules/jet/combinations.yaml` | §6.3 |
| `RARE_PAIR` | Ledger-head pair occurs in ≤ 2 vouchers in the year | frequency table |
| `SELDOM_USED` | Touches a ledger with ≤ `m7.seldom_used_max_entries` entries in the year (excluding opening-only ledgers) | counts |
| `RARE_USER` | `entered_by`/`altered_by` user with ≤ `m7.rare_user_max_share_pct` of entries, or journal by a user not in `m7.authorised_journal_users` (when list given) | only if user fields exist |
| `HOLIDAY` | Weekend/holiday (M6 calendar) | M6 helper |
| `ALTERED` | Altered later (M6 alter-id rule logic) | M6 helper |
| `REVERSED` | Reversed by an equal-and-opposite voucher (same ledgers, same amounts) within `m7.reversal_window_days` | matching |
| `RELATED_PARTY` | Touches a ledger whose party `related_party = true` | M5 |
| `REVENUE_OR_CASH_VIA_JOURNAL` | Journal crediting `PL.REV.*` or touching `cash` | heads/tags |

Score = number of attributes present (unweighted in v1; weights may be added later as inputs).
Write one `m7_entry_score` row per voucher with ≥ 1 attribute.

### 6.3 Unusual combinations — `rules/jet/combinations.yaml` (product data, versioned)
Entries: `code`, `debit` (head/tag selector), `credit` (head/tag selector), `description`. Initial set:
Dr capital/partner accounts ↔ Cr revenue; Dr expense ↔ Cr capital/partner/loan (expenses paid by
owners not routed through accounts); Dr loans taken ↔ Cr revenue; Dr fixed assets ↔ Cr expense
(capitalisation of expenses); Dr expense ↔ Cr trade receivables (write-offs via journal); Dr trade
payables ↔ Cr revenue (liability written back to income); Dr cash ↔ Cr other income; Dr suspense /
Cr suspense with any P&L head; Dr inventories ↔ Cr P&L head (stock adjustments by journal).

### 6.4 Rules (findings)

| Rule | Logic | Severity |
|---|---|---|
| `M7.JET.POPULATION_COMPLETENESS` | §6.1 | high |
| `M7.JET.HIGH_RISK_ENTRY` | Vouchers with score ≥ `m7.score_threshold`; one finding per voucher; `extra.attributes` lists codes | by score: ≥ threshold+2 → high, else medium |
| `M7.JET.POST_CLOSING_ENTRIES` | All `POST_CLOSING` entries (regardless of score); one finding per voucher | high |
| `M7.JET.PERIOD_END_MANUAL_HIGH_VALUE` | `MANUAL` ∧ `PERIOD_END` ∧ `HIGH_VALUE` | high |
| `M7.JET.UNUSUAL_COMBINATIONS` | Grouped by combination code; evidence = vouchers | by materiality, min medium |
| `M7.JET.YEAR_END_REVERSALS` | `REVERSED` where the original is in the period-end window | medium |
| `M7.JET.SELDOM_USED_ACCOUNTS` | Grouped per seldom-used ledger with amount ≥ high-value threshold | low |
| `M7.JET.RARE_USER_ENTRIES` | Grouped per rare user | medium |
| `M7.JET.BENFORD_FIRST_DIGIT` | Per P&L/BS head population ≥ `m7.benford_min_population`: first-digit distribution vs Benford; MAD; nonconformity when MAD > 0.015 (Nigrini first-digit range, literature constant); evidence = vouchers of the most over-represented digit (capped) | info |
| `M7.JET.ENDING_DIGITS_CLUSTER` | Share of `ENDING_DIGITS`/`ROUND` amounts per user or per ledger head unusually high (> 3× population share; framework constant) | low |

## 7. Output tables (keyed on `audit_run_id`)

| Table | Columns |
|---|---|
| `m7_entry_score` | `voucher_id`, `voucher_key` (natural), `date`, `voucher_type`, `amount` (largest line), `attributes` text[], `score`, `user` |
| `m7_profile` | one row: population counts/amounts by voucher type, month, user; reconciliation to TB (both totals, difference, `reconciled` bool); attribute counts; computability notes (e.g. "POST_CLOSING via master-id proxy", "RARE_USER not computable: no user fields"); Benford tables per head (digit, observed, expected) as JSON |

## 8. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/audit-runs/{run_id}/m7/profile` | Profile + reconciliation + computability notes + Benford tables |
| GET | `/api/v1/audit-runs/{run_id}/m7/entries?min_score=&attribute=&user=&from=&to=&limit=&offset=` | Scored entries (sortable by score/amount) |
| GET | `/api/v1/jet/combinations` | Unusual combination catalogue |

Findings via M3 endpoints (`stage=m7.jet`). CLI: `audit jet <engagement> [--min-score 3]`.

## 9. Integration, DO's and DON'Ts

* Reuse `app/m6/helpers.py`; put JET-specific helpers in `app/m7/`. M13 triage may weight scores — as
  a suggestion (`triage_rank`), never altering `m7_entry_score`.
* **DO** reconcile the population first and print its result in every M7 finding's population note.
  **DO** state when an attribute could not be computed (missing user/timestamp fields).
* **DON'T** call an entry fraudulent or improper; wording: "entry with N risk characteristics
  (SA 240) — examine support and authorisation".
* **DON'T** duplicate M6 findings; M7 findings are about the *entry*, not the transaction type.
* **DON'T** hard-code thresholds other than documented literature/framework constants.

## 10. Tests

Unit: each attribute (incl. master-id post-closing proxy with/without out-of-period vouchers),
reversal matching, rare pair frequency, Benford MAD on synthetic distributions (conforming /
non-conforming), ending-digit patterns. Golden: `m7_cases.xml` (period-end manual high-value journal,
post-closing entry, journal crediting sales from capital, expense capitalised by journal, write-off
of debtor by journal, reversal on 2-Apr of a 30-Mar entry, seldom-used ledger, entries by a rare
user, synthetic Benford-violating head). Completeness: injected mismatch (simulate) → finding.
Determinism: rerun checksum identical.

## 11. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | Inputs file, combinations file, law refs | Pack loads |
| T2 | Migration `0007` + ORM | up/down OK |
| T3 | Population completeness + profile | Tests |
| T4 | Attribute engine (all §6.2) | Unit tests |
| T5 | Scoring + rules §6.4 | Golden tests |
| T6 | Benford & ending digits | Unit + golden |
| T7 | Endpoints + CLI + README + contract | API tests |

## 12. Definition of done & open questions

Done: population reconciles to TB on golden data; every attribute computed or reported as not
computable; high-risk and red-flag findings with evidence; JET profile suitable for an SA 230
workpaper; M1–M6 suites green.

| # | Question | Default |
|---|---|---|
| Q1 | Do TallyPrime exports carry voucher creation/alteration timestamps or edit-log data? | Use if present; else master-id proxy |
| Q2 | Attribute weights | Unweighted v1 |
| Q3 | Benford on very small entities | Skipped below `m7.benford_min_population` |

## 13. API additions (merged into `FRONTEND_API_CONTRACT.md` §6E)

Screens: **JET overview** (population reconciliation banner, attribute counts, computability notes,
score histogram), **Scored entries** table (attribute chips, score, user; row → voucher drawer),
**Benford chart** per head (observed vs expected bars, MAD badge), **JET settings** (inputs).

**END OF M7 PLAN**
