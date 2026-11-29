# Module M6 — Transaction Scrutiny & Math Checks

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M5
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` (§5 params, §6 rules, §7 findings), `M4_OPENING_BALANCES_AND_TB.md` (§5 helpers), `M5_LEDGER_MAPPING.md` (§6.8 `ctx.mapping`)
**Migration**: `0006_m6_scrutiny` (down_revision `0005`)

---

## 1. Purpose & position in the flow

Step "transaction scrutiny / math checks" of the product flow. M6 tests **100% of the year's
vouchers** (audit population) for:

1. **Statutory cash and mode-of-payment exceptions** that feed Form 3CD — Sec 40A(3)/(3A), 43(1)
   proviso, 269SS, 269T, 269ST.
2. **Scrutiny leads** an auditor would look for when reading ledgers — duplicates, round sums,
   weekend/holiday postings, back-dated or later-altered entries, missing/generic narrations, large
   items, personal or capital items booked as revenue expenses, wrong-direction postings to revenue
   ledgers.

Every result is a **finding** (M3) with voucher evidence and the exact parameters used. Nothing is
concluded: "Sec 40A(3) exception for review — check Rule 6DD" is a lead; the auditor closes it as
`exception_reportable` (→ M11 clause data) or `no_exception`.

**Boundary with M7 (Journal Entry Testing, SA 240)**: M6 looks at *what* was transacted (cash,
parties, amounts, narrations, statutory limits). M7 looks at *how and when entries were made*
(manual journals, users, timing around period end, unusual account combinations, seldom-used
accounts, Benford). "Unusual ledger pairings" and "period-end clustering" therefore live in **M7**.

## 2. Scope / non-goals

**In scope**: stage `m6.scrutiny` with the rules in §6, pack parameters for statutory limits,
engagement inputs for scrutiny thresholds and keyword lists, a holiday calendar data file, an
analytics output table (`m6_cash_summary`), rule precision metrics endpoint.

**Non-goals**: TDS compliance (M10), 43B / 40A(2)(b) / 40(b) / depreciation computations and the
full clause-31 loan listing (M11 — M6 only flags cash/journal-mode exceptions), GST (M9),
journal-entry testing (M7), automatic conclusions, Rule 6DD determination (auditor judgement; M6
only hints).

## 3. Inputs and outputs

| Direction | What | Where |
|---|---|---|
| Reads | vouchers, lines, voucher types (base type), bill allocations, `voucher.tally_master_id`, `tally_alter_id`, `is_post_dated`, narration, `voucher_line.attrs` (bank allocations) | M1 |
| Reads | audit population CTE, `group_subtree`, ledger running balances | M4 `app/m4/queries.py` |
| Reads | `ctx.mapping`: tags `cash`, `bank`, `bank_od`, `loan_taken_secured`, `loan_taken_unsecured`, `deposit_taken`, `loan_given`, `fixed_asset`, `cwip`, `drawings`, `partner_capital`, `partner_current`, `income_tax_paid`, `advance_tax`, `tds_payable`, `gst_*`; heads `PL.REV.*`, `PL.EXP.*`; party `is_transporter`, `party_type` | M5 |
| Reads | params (pack), inputs, materiality | M3 |
| Writes | findings (+ evidence) for stage `m6.scrutiny`; `m6_cash_summary` | M6 |
| Consumed by | **M11** (40A(3) → clause 21(d); 269SS/269T/269ST → clause 31 exceptions; 43(1) → depreciation clause) via findings with `extra.clause_candidate` and `conclusion = exception_reportable`; **M12** (workpapers); **M13** triage/narration agent (reads findings); frontend findings workbench | — |

## 4. Legal & professional grounding (all `[VERIFY]` until CA sign-off)

| Provision | What it says (summary — cite the Act text in `rules/law/`) | M6 use |
|---|---|---|
| **Sec 40A(3)** | Expenditure for which a payment, or aggregate of payments made to a person **in a day**, otherwise than by account payee cheque/draft or prescribed electronic modes, exceeds **₹10,000** is not allowed; **₹35,000** for payments to transporters for plying, hiring or leasing goods carriages | `M6.CASH.40A3_DAY_LIMIT` |
| **Sec 40A(3A)** | Payment in a later year, exceeding the limit in a day, of an expenditure allowed on accrual earlier → deemed profit of the year of payment | `M6.CASH.40A3A_PRIOR_LIABILITY` |
| **Rule 6DD** | Exceptions (e.g. payments to RBI/banks/Government in legal tender, certain agricultural purchases, banking holiday cases, etc.) | Hint in `extra.rule_6dd_possible`; never auto-excluded |
| **Sec 43(1) proviso** | Cash payment > ₹10,000 to a person in a day for acquiring an asset → excluded from actual cost (depreciation) | `M6.CASH.43_1_CAPITAL` |
| **Sec 269SS** | No acceptance of loan/deposit/specified sum of **₹20,000 or more** (amount, or aggregate with outstanding balance from the same person) otherwise than by account payee cheque/draft, ECS or other prescribed electronic modes; exceptions for Government, banks, etc. | `M6.LOAN.269SS_ACCEPTANCE` |
| **Sec 269T** | Same for **repayment** of loans/deposits/specified advances (₹20,000, incl. interest, aggregate with outstanding) | `M6.LOAN.269T_REPAYMENT` |
| **Sec 269ST** | No receipt of **₹2,00,000 or more** in cash (a) in aggregate from a person in a day, (b) for a single transaction, (c) for transactions relating to one event/occasion; not applicable to receipts covered by 269SS and to Government/banks etc. | `M6.CASH.269ST_*` |
| Form 3CD | Clause 21(d) (40A(3)/(3A)), clause 31 (269SS/269T/269ST particulars), depreciation clause 18 (43(1)) — numbering per AY 2026-27 form `[VERIFY]` | `extra.clause_candidate` |
| ICAI GN on Tax Audit | Reporting of 40A(3) items, acceptance/repayment via journal entries under clause 31, auditor's duty to verify mode of payment from available evidence `[VERIFY GN paras]` | Journal-mode leads; population notes on mode limitations |
| SA 240, SA 330, SA 500, SA 520 | Responding to assessed risks, substantive analytics, examining 100% of a population as a procedure | Scrutiny leads; population definition on each finding |
| Secondary | CORAA "100% of transactions tested"; QuickAudit exceptions: duplicates, round sums, back-dated entries, split cash payments | Coverage parity |

### 4.1 Pack parameters added (`rules/packs/it1961/params/m6.yaml`, new pack version)

| Key | Type | Scope | Value (FY 2025-26) | Citation |
|---|---|---|---|---|
| `sec40a3.cash_limit_per_day` | money | transaction_date | `"10000.00"` | 40A(3) |
| `sec40a3.cash_limit_transporter` | money | transaction_date | `"35000.00"` | 40A(3) proviso |
| `sec43_1.cash_limit_per_day` | money | transaction_date | `"10000.00"` | 43(1) proviso |
| `sec269ss.limit` | money | transaction_date | `"20000.00"` | 269SS |
| `sec269t.limit` | money | transaction_date | `"20000.00"` | 269T |
| `sec269st.limit` | money | transaction_date | `"200000.00"` | 269ST |
| `rule6dd.hint_tags` | list | fy | e.g. `["income_tax_paid", "advance_tax", "gst_cash_ledger"]` (payments to Government) | Rule 6DD `[VERIFY]` |

Comparison semantics are part of the law and must be exact: 40A(3) and 43(1) "**exceeds**" (`>`);
269SS/269T/269ST "**of … or more**" (`≥`). Encode as rule logic (documented in the rule docstring),
not as a parameter.

### 4.2 Engagement inputs added (`inputs/m6.yaml`; auditor judgement, with defaults)

| Key | Type | Default |
|---|---|---|
| `m6.round_amount_multiple` | money | `"1000.00"` |
| `m6.round_amount_min` | money | `"50000.00"` |
| `m6.duplicate_window_days` | integer | 7 |
| `m6.split_window_days` | integer | 3 |
| `m6.backdate_days` | integer | 30 |
| `m6.large_txn_threshold` | money | `$derived` = `materiality.performance` if entered, else `"500000.00"` |
| `m6.weekly_offs` | list of weekdays | `["SUN"]` |
| `m6.include_govt_payments` | boolean | `false` (payments to tax ledgers / Government excluded from the 40A(3) population; Rule 6DD) |
| `m6.additional_holidays` | table (`date`, `description`) | empty |
| `m6.generic_narrations` | table (`phrase`) | from `rules/scrutiny/keywords.yaml` |
| `m6.personal_keywords` | table (`keyword`) | from keywords file (e.g. school fee, tuition, LIC premium, mediclaim of family, household, grocery, personal, gift to family, jewellery) |
| `m6.capital_keywords` | table (`keyword`) | from keywords file (e.g. purchase of, machine, machinery, computer, laptop, air conditioner, furniture, installation, renovation, construction) |

Holiday calendar: `rules/calendars/india/<year>.yaml` (national/gazetted holidays with source note,
`[VERIFY]` each year) — product data, versioned with the pack; combined with `m6.additional_holidays`
(state/local holidays chosen by the auditor).

## 5. Shared mechanics

* **Population**: M4 audit population; each rule narrows it and writes the narrowing into
  `population.description` + `filters`.
* **Cash line**: a voucher line whose ledger is tagged `cash` (M5). **Bank line**: tagged `bank` or
  `bank_od`. **Cash payment voucher**: has ≥ 1 cash line with **credit**; **cash receipt**: cash line
  with **debit**. Contra vouchers between cash and bank (only cash/bank lines) are deposits/withdrawals,
  excluded from 40A(3)/269ST (bank is the counterparty) and summarised in `m6_cash_summary`.
* **Counterparty (person) resolution** for a cash voucher, in order: (1) `voucher.party_ledger_id`
  when that ledger has `party_type` set or lies in the debtors/creditors subtree; (2) the single
  non-cash line's ledger when it has party attributes; (3) **unidentified** → aggregate by the
  non-cash ledger and say so in the population note ("payee not identifiable from books; aggregated by
  expense ledger"). Multi-line cash vouchers with several non-cash ledgers: amount attributed per line.
* **Mode-of-payment limitation** (state on every statutory finding): Tally shows the ledger used, not
  whether a cheque was account-payee or bearer. If `voucher_line.attrs` bank allocations carry an
  instrument/transaction type (`[VERIFY]` field `TRANSACTIONTYPE`: e.g. Cheque, e-Fund Transfer, Cash)
  use it to raise `M6.MODE.BANK_INSTRUMENT_CASH` leads; otherwise bank lines are presumed compliant.
* **Natural keys**: voucher `tally_guid` (fallback type+number+date); person key = ledger `name_key`;
  day = ISO date.
* **Severity**: statutory rules default `high` (they are reportable items in 3CD if confirmed);
  scrutiny leads by materiality (M4 §8 scheme) with the rule's default floor.
* **Volume control**: statutory rules → one finding per (person, day) or per voucher (each is a
  reportable line). Pattern rules → one finding per ledger (or per day for weekend/holiday) with all
  matching vouchers as evidence (M3 evidence cap applies).

## 6. Stage `m6.scrutiny` — rules

Stage: depends on `m4.trial_balance`; requires `mapping_version`; declares `mapping_refs` per rule.
All rules `version 1.0.0`, `review_status: draft`.

### 6.1 Cash & mode of payment (statutory)

| Rule | Logic | Natural keys | `extra` |
|---|---|---|---|
| `M6.CASH.40A3_DAY_LIMIT` | Cash payments debited to **expenditure** — ledgers under `PL.EXP.*` heads, or to creditor/party ledgers (settlement of expenditure) — aggregated per (person, day). Limit = `sec40a3.cash_limit_transporter` if the person's `is_transporter`, else `sec40a3.cash_limit_per_day` (resolved **on the voucher date**). Flag when aggregate **>** limit. Exclude lines to `drawings`, `partner_*`, `loan_*`, `deposit_taken`, `fixed_asset`/`cwip` (→ 43(1) rule), and tax ledgers (`income_tax_paid`, `advance_tax`) unless the auditor sets input `m6.include_govt_payments` (default false). Creditor settlements whose bill is an `opening`/prior-year bill (M4 `m4_open_bill.origin`, or `against_ref` to a bill created before `fy_start`) go to 40A(3A) instead. | person key, day | `clause_candidate: "21(d)"`, `rule_6dd_possible` (true when the person/ledger has a hint tag or `party_type = government/bank`), `payee_identified` |
| `M6.CASH.40A3A_PRIOR_LIABILITY` | Cash payments in the year settling liabilities that arose in a previous year (opening balance of the creditor / prior-year bills), aggregate per (person, day) **>** limit. | person, day | `clause_candidate: "21(d)"` |
| `M6.CASH.SPLIT_PAYMENTS` | Same person, cash payments each ≤ limit, on ≥ 2 days within `m6.split_window_days`, total > limit — possible splitting to avoid 40A(3) (a lead only; 40A(3) is per day). | person, first day | — |
| `M6.CASH.43_1_CAPITAL` | Cash payments debited to `fixed_asset`/`cwip` ledgers (or to a supplier whose bill was debited to such ledgers) per (person, day) **>** `sec43_1.cash_limit_per_day`. | person, day | `clause_candidate: "18"` |
| `M6.CASH.269ST_DAY_AGGREGATE` | Cash receipts **credited** to customers/income/other ledgers (excluding `loan_taken_*`, `deposit_taken` → 269SS, and bank contra) aggregated per (payer, day) **≥** `sec269st.limit`. | payer, day | `clause_candidate: "31(ba-bd)"` `[VERIFY sub-clauses]` |
| `M6.CASH.269ST_SINGLE_TRANSACTION` | Single voucher cash receipt **≥** limit; also bills (same bill name) settled by several cash receipts totalling **≥** limit (one transaction paid in parts). | voucher or payer+bill | same |
| `M6.LOAN.269SS_ACCEPTANCE` | Credits to `loan_taken_*`/`deposit_taken` ledgers where the counter-line is **cash** (definite) or a **journal** without bank line (`via_journal = true`, review per GN). Flag when amount **≥** `sec269ss.limit` **or** (balance before the credit + amount) **≥** limit. Exclude lenders with `party_type = bank/government`. | lender key, voucher | `clause_candidate: "31(a)"`, `mode: cash|journal` |
| `M6.LOAN.269T_REPAYMENT` | Debits to `loan_taken_*`/`deposit_taken` ledgers by cash or non-bank journal with amount **≥** `sec269t.limit` or balance before repayment **≥** limit. | lender key, voucher | `clause_candidate: "31(b)"` |
| `M6.MODE.BANK_INSTRUMENT_CASH` | Bank lines whose bank allocation transaction type indicates cash/bearer (only if the field exists) on transactions otherwise in scope of the rules above. | voucher | — |

Balances "before" a transaction use the M4 running-balance helper for that ledger in Tally order.

### 6.2 Duplicates

| Rule | Logic | Severity floor |
|---|---|---|
| `M6.DUP.EXACT` | Vouchers with identical (base type, date, set of (ledger, debit, credit) lines) — exact duplicates. Group → one finding per group. | medium |
| `M6.DUP.SAME_PARTY_AMOUNT` | Same party ledger, same amount, same base type (Payment/Purchase/Journal), different voucher numbers, within `m6.duplicate_window_days`. | low |
| `M6.DUP.SUPPLIER_INVOICE_REF` | Purchase/expense vouchers for the same supplier with the same `voucher.reference` (supplier invoice no., normalized: upper-case, strip spaces/`-`/`/`) or same `new_ref` bill name — possible duplicate booking of one bill. | medium |

### 6.3 Patterns

| Rule | Logic | Severity floor |
|---|---|---|
| `M6.PAT.ROUND_AMOUNTS` | Lines on expense/income/party ledgers with amount ≥ `m6.round_amount_min` and an exact multiple of `m6.round_amount_multiple`; one finding per ledger with count and total; skip ledgers where round amounts are normal (tags `loan_*`, `partner_*`, `drawings`, `fixed_deposit`, `advance_tax`). | info |
| `M6.PAT.WEEKEND_HOLIDAY` | All vouchers (every voucher type) dated on weekly offs or holidays; one finding per day with vouchers as evidence; amount = total. | info |
| `M6.PAT.LARGE_TRANSACTIONS` | Vouchers whose largest line ≥ `m6.large_txn_threshold`; one finding per voucher (top items list for vouching). | by materiality |
| `M6.PAT.REVENUE_LEDGER_REVERSALS` | Debits to `PL.REV.*` ledgers outside Credit Note base type, or credits to `PL.EXP.*` ledgers outside Debit Note/Journal-reversal of the same ledger — wrong-direction postings; one finding per ledger. | low |

### 6.4 Entry integrity

| Rule | Logic | Severity floor |
|---|---|---|
| `M6.INT.BACKDATED_CREATION` | Order vouchers by numeric `tally_master_id` (creation sequence `[VERIFY]` per company). "Date frontier" = max voucher date among vouchers created earlier. Flag vouchers whose date is earlier than the frontier by > `m6.backdate_days`. Vouchers without master id → excluded and counted in the population note. | medium |
| `M6.INT.ALTERED_LATER` | Vouchers whose `tally_alter_id` rank is far above their `tally_master_id` rank (altered after ≥ `max(100, 5%)` of the year's later vouchers were created — framework constant) — edited well after entry. Lead to inspect the edit (Tally edit log if available). | low |
| `M6.INT.POST_DATED` | Post-dated vouchers present in the population (M1 flag) — list. | info |
| `M6.INT.NARRATION_MISSING` | Payment, Receipt, Journal, Contra vouchers with blank narration and amount ≥ `m6.round_amount_min`; one finding per voucher type. | low |
| `M6.INT.NARRATION_GENERIC` | Narration (normalized) equal to or consisting only of a phrase in `m6.generic_narrations` (e.g. "being amount paid", "cash", "na", "-", "as per bill"). | info |

### 6.5 Substance leads

| Rule | Logic | Severity floor |
|---|---|---|
| `M6.SUB.PERSONAL_EXPENSE` | Lines on `PL.EXP.*` ledgers whose narration or ledger name contains a `m6.personal_keywords` keyword (whole-word match on normalized text) — possible personal expenses (Sec 37(1)). | medium |
| `M6.SUB.CAPITAL_IN_REVENUE` | Lines on repairs/other expense sub-heads with amount ≥ `m6.round_amount_min` and narration containing a `m6.capital_keywords` keyword — possible capital expenditure charged to revenue. | medium |
| `M6.SUB.CASH_EXPENSE_CONCENTRATION` | Per expense head: share of cash payments in total debits ≥ 50% and total ≥ `m6.round_amount_min` — analytic lead (framework constant 50%). | info |

## 7. Output table

`m6_cash_summary` (keyed on `audit_run_id`): `month`, `head_code`, `cash_payments`, `cash_receipts`,
`bank_to_cash` (withdrawals), `cash_to_bank` (deposits), `voucher_count`. Used for the cash dashboard
and M12 workpapers; deterministic serialization for the checksum. Purge via M3 partial-output cleanup.

## 8. Rule precision metrics (pilot method, v0.1 §5 M4 note)

`GET /api/v1/rules/{rule_id}/metrics?from=&to=` (firm-scoped): counts of findings by conclusion
across the firm's engagements → `precision = exception_* / closed`, `false_positive_rate`,
`median_time_to_close`. Implemented once as a generic M3 service (`app/audit/metrics.py`) — M6 is the
first consumer. Used to tune defaults and to decide CA review priorities. No client data in the
response.

## 9. API endpoints & CLI

M6 adds few endpoints — its results are findings (M3 §6A endpoints, filter `stage=m6.scrutiny`).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/audit-runs/{run_id}/m6/cash-summary?head=&month=` | Cash dashboard rows |
| GET | `/api/v1/rules/{rule_id}/metrics` | Precision metrics (§8) |
| GET | `/api/v1/calendars/india/{year}` | Holiday list (for the inputs form) |

CLI: `audit findings <engagement> --stage m6.scrutiny --rule M6.CASH.40A3_DAY_LIMIT`.

## 10. Integration contracts

* **M11** builds clause data from M6 findings filtered by `extra.clause_candidate` and
  `conclusion = exception_reportable` (and lists `no_exception` closures with notes for documentation).
  For the complete clause-31 listing (all loans accepted/repaid ≥ limit by any mode), M11 queries loan
  ledgers itself; M6 contributes only the mode exceptions. Clause numbers in `extra` are **candidates**
  resolved by M11 against the pinned 3CD form version.
* **M7** reuses M6's counterparty resolver and cash/bank line helpers — put them in
  `app/m6/helpers.py` as public functions.
* **M13** narration agent may propose additional personal/capital leads as `finding_lead`
  suggestions; triage agent ranks M6 findings.
* Keyword lists and calendars are data; changing defaults = new pack version; changing an engagement's
  list = input edit (makes `m6.scrutiny` stale).

## 11. DO's and DON'Ts (M6-specific)

**DO**
1. Resolve every statutory limit with `params.get_on(key, voucher_date)`.
2. Use exact comparison semantics (`>` for 40A(3)/43(1); `≥` for 269SS/269T/269ST).
3. Write the mode-of-payment limitation and payee-identification method into each statutory finding's
   population description.
4. Aggregate per person per **calendar day** (voucher date), not per voucher.
5. Keep pattern rules aggregated per ledger/day to avoid noise; statutory rules itemised.
6. Put reusable helpers in `app/m6/helpers.py` with unit tests (M7/M11 depend on them).

**DON'T**
1. Don't auto-apply Rule 6DD exceptions or conclude disallowance.
2. Don't treat drawings, partner capital, loans or contra deposits/withdrawals as 40A(3) expenditure.
3. Don't hard-code limits, keywords, holidays or weekly offs.
4. Don't use canonical UUIDs in natural keys.
5. Don't duplicate M7 tests (pairings, period-end, users) or M10/M11 computations here.

## 12. Tests

| Layer | Cases |
|---|---|
| Unit (helpers) | counterparty resolution (party ledger, single line, unidentified, multi-line); cash/bank/contra classification; narration normalization; invoice-ref normalization; master-id frontier algorithm; weekend/holiday detection with inputs |
| Boundary | 40A(3): 10,000.00 not flagged, 10,000.01 flagged; transporter 35,000 vs 35,000.01; 269ST: 1,99,999.99 not, 2,00,000.00 flagged; 269SS: 19,999.99 + outstanding 0 not, + outstanding 5,000 flagged; date-scoped param resolution |
| Golden (db) | `m6_cases.xml` (FY 2025-26): split cash payments, transporter, payment to Government (6DD hint), cash asset purchase, cash sale ≥ 2 lakh, single bill settled in 3 cash receipts, cash loan from relative, journal loan from partner, loan repaid in cash, exact duplicate, same-party-same-amount, duplicate supplier invoice ref, round amounts, Sunday & 26-Jan entries, back-dated (master id), altered-later (alter id), blank & generic narrations, personal & capital keywords, debit to sales outside credit note; expected findings JSON |
| Exclusions | drawings/partner/loan/contra not in 40A(3); loans not in 269ST; banks as lenders excluded from 269SS |
| Determinism | rerun checksum identical; evidence ordering stable |
| Metrics | precision computation over synthetic closed findings |

## 13. Task breakdown

| # | Task | Exit criterion |
|---|---|---|
| T1 | Pack version: `params/m6.yaml`, law refs (40A(3), 40A(3A), Rule 6DD, 43(1), 269SS, 269T, 269ST, GN paras), `inputs/m6.yaml`, `rules/scrutiny/keywords.yaml`, `rules/calendars/india/2025.yaml` + `2026.yaml` | Pack loads; CA checklist exported |
| T2 | `app/m6/helpers.py` (cash/bank classification, counterparty resolver, running balance before txn, normalizers) | Helper unit tests |
| T3 | Cash & mode rules (§6.1) | Boundary + golden tests |
| T4 | Duplicate rules (§6.2) | Golden tests |
| T5 | Pattern rules (§6.3) | Golden tests |
| T6 | Integrity rules (§6.4) | Golden tests incl. master/alter id |
| T7 | Substance rules (§6.5) + `m6_cash_summary` (migration `0006`) | Golden tests |
| T8 | Stage registration, `mapping_refs`, determinism test | Stage runs end-to-end on golden file |
| T9 | Metrics service + endpoints + calendar endpoint | API tests |
| T10 | README + `FRONTEND_API_CONTRACT.md` update | Contract matches |

## 14. Definition of done & open questions

**Done when**
- [ ] Every rule in §6 produces the expected findings on `m6_cases.xml` with correct evidence and parameters.
- [ ] Boundary tests prove exact statutory comparisons and date-scoped parameter use.
- [ ] Findings carry clause candidates and population notes (mode limitation, payee method).
- [ ] Rerun checksum identical; M1–M5 suites green.

| # | Open question | Default |
|---|---|---|
| Q1 | ICAI GN position on loans accepted/repaid through journal entries for clause 31 | Flag as `mode: journal` leads for review |
| Q2 | Is `MASTERID` a reliable creation sequence across Tally versions / after data repair? | Use with `[VERIFY]`; skip rule when ids are missing or non-numeric |
| Q3 | Bank allocation instrument field availability in exports | Use only if present |
| Q4 | Include payments to Government in 40A(3) population by default? | No (input to include) |
| Q5 | Saturday as weekly off by default? | Sunday only; auditor adds |

## 15. API additions (merged into `FRONTEND_API_CONTRACT.md` §6D)

Screens: **Scrutiny dashboard** (cards per rule family — Cash & statutory, Duplicates, Patterns,
Entry integrity, Substance — with counts by status; click → findings workbench filtered by
`stage=m6.scrutiny&rule_id=`), **Cash dashboard** (month × head grid from cash-summary, deposits /
withdrawals strip), **Scrutiny settings** (M6 inputs form incl. keyword tables and holiday picker
fed by the calendar endpoint), **Rule metrics** (admin view). Statutory findings show `extra`:
clause candidate chip, "Rule 6DD possible" badge, "payee not identified" badge, `mode` (cash/journal).

**END OF M6 PLAN**
