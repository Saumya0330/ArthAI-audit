# Module M4 — Opening Balances & Mathematical Extraction (TB, Drill-down, Tie-outs, Arithmetic Checks)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1, M2, M3
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` §6 (stages/rules), §7 (findings), §11 (how modules plug in)
**Migration**: `0004_m4_tb_and_extraction` (down_revision `0003`)

---

## 1. Purpose & position in the flow

First step of the audit pipeline ("mathematical & extraction (opening balances)" in the product flow).
M4 answers three questions before any scrutiny starts:

1. **Are the books arithmetically sound?** Re-perform the trial balance independently from voucher
   lines, check opening balances balance, cash never goes negative, bill-wise and inventory
   arithmetic holds.
2. **Do this year's opening balances equal last year's audited closing balances?** (SA 510)
3. **Can every figure be drilled to its vouchers?** Ledger/voucher explorer endpoints (closes
   frontend gap G5) and pinned TB/schedule outputs that M5, M8, M11 and M12 consume.

```
active snapshot ──► m4.trial_balance ──┬─► m4.opening_balances  (PY audited closing ↔ CY opening)
                    (TB re-performance,│
                     arithmetic checks)├─► m4.inventory          (stock summary, qty reconciliation)
                                       └─► m4.party_balances     (bill-wise outstanding & ageing)
explorer endpoints (no run needed): groups tree · ledgers · ledger statement · voucher register · voucher detail
```

## 2. Scope / non-goals

**In scope**: 4 stages above, their output tables and rules; prior-year balance sources and ledger
linking; explorer (drill-down) endpoints; CSV download of explorer views.

**Non-goals**
* Classification into FS heads (M5) — M4 uses only Tally's group tree and group **nature**
  (`asset/liability/income/expense`, from M1) for its checks.
* Financial statements (M8), depreciation and loans clauses (M11), GST tax arithmetic on invoices (M9),
  TDS (M10).
* Scrutiny-style tests (duplicates, round sums, cash > limit …) — M6. Journal tests — M7.
* Formatted Excel workpapers — M12 (M4 offers plain CSV only).
* Closing-stock **valuation** — the auditor enters the management-certified value; M4 only extracts
  and reconciles.

## 3. Inputs and outputs

| Direction | What | Where |
|---|---|---|
| Reads | `ledger_group`, `ledger`, `voucher_type`, `voucher`, `voucher_line`, `bill_allocation`, `stock_item`, `voucher_inventory_line`, `ledger_period_balance`, `source_record` (lineage only) | M1 |
| Reads | client, engagement, previous-FY engagement of the same client | M2 |
| Reads | run context, params, frozen inputs; writes findings | M3 |
| Writes | output tables §6 (keyed on `audit_run_id`) | M4 |
| Consumed by | **M5** (TB lines to classify, balances for impact preview) · **M6/M7** (cash day-balances, party balances) · **M8** (TB, PY comparatives, closing stock, party balances for regrouping debtors/creditors) · **M11** (loans/advances movement, party balances for 43B(h) ageing) · **M12** (schedules) · **M13** (read-only tools reuse explorer queries) · frontend | — |

## 4. Legal & professional grounding

| Need | Source | Used for |
|---|---|---|
| Opening balances: obtain evidence that they don't contain misstatements, were correctly brought forward, and that policies are consistent | **SA 510** Initial Audit Engagements — Opening Balances `[VERIFY paras]` | `m4.opening_balances` |
| Analytical procedures / re-performance of mathematical accuracy | SA 520, SA 500 (re-performance as an audit procedure) `[VERIFY]` | TB re-performance, arithmetic checks |
| Inventories valued at lower of cost and NRV; valuation is management's responsibility | AS 2 (ICAI); ICAI GN on Tax Audit — clause on method of stock valuation (Form 3CD clause 14) `[VERIFY clause no.]` | closing stock taken as an auditor input with basis; M4 never values stock |
| Quantitative details of principal items (opening, purchases, sales, closing, shortage/excess) | Form 3CD clause 35 `[VERIFY applicability/number for AY 2026-27]` | `m4.inventory` produces the quantity reconciliation M11 can use |
| Payments to micro/small enterprises within MSMED Act Sec 15 periods | IT Act Sec 43B(h) `[VERIFY]` | `m4.party_balances` provides bill dates/ageing; the rule itself is M11 |
| Practice reference (secondary) | CORAA and QuickAudit trial-balance, ledger drill-down and ageing features | UX parity: every figure drills to vouchers in original Tally order |

## 5. Shared definitions used throughout M4

* **Audit population** (master C2): vouchers with `in_period AND NOT is_cancelled AND NOT is_optional`.
* **M1 aggregates difference**: `ledger_period_balance` (LPB) **includes optional vouchers** (M1 README
  note 9). M4 never uses LPB for audit figures; it recomputes from lines with the audit population and
  reports the difference (expected to be exactly the optional vouchers' effect).
* **Group subtree**: all groups whose ancestor chain reaches a given reserved Tally group, matched on
  `name_key` (e.g. `cash-in-hand`, `bank accounts`, `bank od a/c`, `sundry debtors`, `sundry creditors`,
  `stock-in-hand`, `suspense a/c`, `capital account`, `fixed assets`, `loans (liability)`,
  `loans & advances (asset)`). Implement once as a recursive CTE helper `group_subtree(snapshot_id,
  name_keys)` in `app/m4/queries.py`; M6–M11 reuse it until M5 mapping exists.
* **Balance-sheet vs P&L ledger**: by group `nature` — `asset`/`liability` = balance sheet,
  `income`/`expense` = P&L. Ledgers whose nature is null → treated as unknown and reported.
* **Natural keys** (for fingerprints, M3 §7.2): ledger `name_key`; voucher `tally_guid` (fallback
  voucher type name + number + date); stock item `normalize_name_key(name)`; party + bill name for bills.
* **Original Tally order**: `voucher.voucher_date`, then `source_record.source_seq` (position in the
  export), then `voucher_line.line_no`.

## 6. Data model (output tables — all keyed on `audit_run_id`, registered as stage `output_tables`)

All money `NUMERIC(18,2)`, quantities `NUMERIC(18,4)`; every table carries `firm_id`, `audit_run_id`;
deterministic `serialize_outputs` for checksums (sorted by natural key).

| Table | Stage | Columns (beyond ids) |
|---|---|---|
| `m4_tb_line` | trial_balance | `ledger_id`, `ledger_name`, `ledger_key`, `group_id`, `group_path` (text, `Primary > Current Assets > Sundry Debtors`), `nature`, `opening_debit`, `opening_credit`, `period_debit`, `period_credit`, `closing_debit`, `closing_credit`, `lpb_closing_net` (M1 figure), `optional_effect_net`, `voucher_count`, `last_voucher_date` |
| `m4_tb_summary` | trial_balance | one row: totals of each column, `opening_difference_net`, `closing_net`, `ledger_count`, `zero_activity_ledger_count`, `optional_voucher_count`, `optional_effect_total` |
| `m4_cash_day_balance` | trial_balance | `ledger_id`, `ledger_key`, `day`, `opening_net`, `debit`, `credit`, `closing_net` — **only days with movement**, for ledgers in the cash-in-hand subtree |
| `m4_py_balance` | opening_balances | prior-year closing per PY ledger: `py_ledger_name`, `py_ledger_key`, `py_group_name`, `closing_debit`, `closing_credit`, `source` (`prior_engagement` \| `uploaded_tb`), `source_ref` (snapshot id or file id) |
| `m4_opening_comparison` | opening_balances | `cy_ledger_id` (null if no CY match), `cy_ledger_key`, `py_ledger_key` (null if none), `link_method` (`exact`, `normalized`, `manual`, `none`), `cy_opening_net`, `py_closing_net`, `difference_net`, `nature`, `status` (`matched`, `differs`, `py_only`, `cy_only`, `pl_ledger_with_opening`) |
| `m4_stock_summary` | inventory | `stock_item_id`, `item_key`, `item_name`, `unit`, `opening_qty`, `opening_value`, `inward_qty`, `inward_value`, `outward_qty`, `outward_value`, `computed_closing_qty`, `export_closing_qty` (if exported), `export_closing_value` (if exported) |
| `m4_stock_totals` | inventory | one row: opening stock per stock items vs per stock-in-hand ledgers, closing stock per input / per export, differences |
| `m4_party_balance` | party_balances | `ledger_id`, `ledger_key`, `party_side` (`receivable` \| `payable`), `is_bill_wise`, `closing_net`, `billwise_outstanding_net`, `unallocated_net`, `advance_net`, `on_account_net` |
| `m4_open_bill` | party_balances | `ledger_id`, `bill_name`, `bill_date`, `due_date`, `credit_period_days`, `original_amount`, `settled_amount`, `outstanding_amount`, `side` (`dr`/`cr`), `age_days` (at FY end), `age_bucket`, `origin` (`new_ref` \| `opening` \| `fifo`) |

Purge: these tables are run outputs — **not** added to M1's `_PURGE_SQL`; registered with M3's
partial-output cleanup (M3 §8).

## 7. Prior-year balances (sources, linking)

### 7.1 Engagement inputs added by M4 (pack `it1961` new version, `inputs/m4.yaml`)

| key | type | default | meaning |
|---|---|---|---|
| `prior_year.source` | enum `prior_engagement` \| `uploaded_tb` \| `none` | `$derived` (M4 registers `@register_input_default`): `prior_engagement` if a previous-FY engagement of this client with an active snapshot exists, else `none` | where PY closing balances come from |
| `prior_year.audited` | enum `yes` \| `no` \| `unknown` | `unknown` | were PY figures audited (affects finding wording; SA 510 initial engagement) |
| `prior_year.tb_file` | file (CSV/XLSX, template §7.3) | — | required when source = `uploaded_tb` |
| `prior_year.ledger_links` | table (`py_ledger_name`, `cy_ledger_name`) | empty | manual PY→CY links for renamed/merged ledgers |
| `m4.opening_tolerance` | money | `"0.00"` | auditor-chosen tolerance for opening differences |
| `m4.arithmetic_tolerance` | money | `"1.00"` | tolerance for qty × rate and allocation sums (rounding) |
| `inventory.closing_stock_value` | money | — | management-certified closing stock (required for M8 if inventory is material) |
| `inventory.valuation_basis` | text | — | e.g. "lower of cost (FIFO) and NRV" (feeds 3CD stock-valuation clause) |
| `m4.ageing_buckets` | table (`label`, `from_days`, `to_days`) | 0–30, 31–60, 61–90, 91–180, 181–365, >365 | presentation only |

M3's `input_definition` supports an optional `default` (added to M3 §8 in this revision).
Tolerances and buckets are auditor judgement → **inputs, not pack parameters** (master C4/M3 §4).
M4 adds **no** statutory pack parameters.

### 7.2 `prior_engagement` source
Previous-FY engagement = same `client_id`, `fy_end` = this `fy_start − 1 day` (fallback: the FY
immediately before by `fy_label`), non-archived, with an active snapshot. PY closing = recompute the
PY **annual** TB from that snapshot's voucher lines with the audit population (same function as
§8.1) — never from PY LPB. If the PY engagement is `signed_off` (M12) prefer the snapshot pinned by
its sign-off; record which snapshot was used in `m4_py_balance.source_ref`. Note: the PY engagement
does not need a supported rule pack — only data is read.

### 7.3 `uploaded_tb` source
Template (download link `GET /m4/templates/prior-year-tb.csv`): columns `ledger_name`
(required), `group_name` (optional), `closing_debit`, `closing_credit` (decimal strings, one non-zero
or both zero). Parse with `csv` (and `openpyxl` for XLSX — add dependency) in `app/m4/py_import.py`:
reject floats from Excel by reading cells as text/Decimal; totals Dr must equal Cr (else finding
`M4.OB.PY_TB_UNBALANCED`, stage continues). Store parsed rows in `m4_py_balance`. Raw file stays in
`source_file` (kind `input_document`, M3 §9.6).

### 7.4 Linking PY ledgers to CY ledgers (deterministic, in this order)
1. Manual links from `prior_year.ledger_links` (by `normalize_name_key` on both sides).
2. Exact `name_key` match.
3. **Normalized** match: `name_key` with punctuation removed, `&`→`and`, and the tokens `a/c`, `ac`,
   `account`, `ltd`, `pvt` and repeated spaces removed. Only when the normalized key is unique on both
   sides.
4. Otherwise unlinked. (Fuzzy suggestions for unlinked pairs are an M13 `suggestion` kind later —
   never auto-linked.)

## 8. Logic & algorithms (stages and rules)

Rule IDs follow `M4.<AREA>.<NAME>`; all start at version `1.0.0`, `review_status: draft` until CA
review. Severity guidance uses `materiality.performance` (M3 input) when present: amount ≥
performance materiality → `high`; ≥ 10% of it → `medium`; else `low`. If materiality is not entered,
use the rule's default severity. (The 10% factor is a framework constant documented here, not law.)

### 8.1 Stage `m4.trial_balance` (depends on: none)

Steps:
1. Compute per ledger: opening (ledger master), period debit/credit over the audit population,
   closing = opening + debit − credit (net, split to Dr/Cr like M1 `split_net`). Include ledgers with
   no movement. Build `group_path` from the group tree.
2. Compute per ledger `lpb_closing_net` from M1 `ledger_period_balance` (`period_key = 'FY'`) and
   `optional_effect_net` = net of optional vouchers' lines.
3. Write `m4_tb_line`, `m4_tb_summary`.
4. Cash day balances: for ledgers in the cash-in-hand subtree, aggregate lines per day (audit
   population), running balance from opening; write `m4_cash_day_balance`.
5. Run the rules below.

| Rule | Logic | Severity |
|---|---|---|
| `M4.TB.REPERFORMANCE_MISMATCH` | For any ledger, `lpb_closing_net − optional_effect_net ≠ closing_net` → something other than optional vouchers differs (should never happen; indicates an M1/M4 defect). | high |
| `M4.TB.OPTIONAL_VOUCHERS_EFFECT` | Optional vouchers exist → one finding listing their count, total and affected ledgers (they are excluded from audit figures but included in M1 aggregates/Tally views). | info |
| `M4.TB.OPENING_DIFFERENCE` | Σ opening debit ≠ Σ opening credit (Tally's "Difference in opening balances"). | high |
| `M4.TB.CLOSING_NOT_ZERO` | Σ closing net ≠ 0 (should be impossible if the above passes; defensive). | high |
| `M4.TB.SUSPENSE_BALANCE` | Any ledger in the `suspense a/c` subtree with non-zero closing. | by materiality, min medium |
| `M4.TB.PL_LEDGER_OPENING` | Income/expense-nature ledger with non-zero opening balance (P&L ledgers should start the year at zero). | medium |
| `M4.TB.UNKNOWN_NATURE` | Ledger whose group nature is null. | low |
| `M4.TB.CONTRA_BALANCE_PARTY` | Sundry-debtor ledger with credit closing or sundry-creditor ledger with debit closing (advances; relevant to regrouping in M8). One finding per side with all ledgers as evidence. | info |
| `M4.TB.BANK_CREDIT_BALANCE` | Ledger in `bank accounts` subtree with credit closing (overdrawn / should be under Bank OD). | low |
| `M4.TB.CASH_NEGATIVE_DAY` | Any day where a cash ledger's closing net < 0 (cash cannot be negative; suggests unrecorded receipts or wrong dates). One finding per ledger; evidence = each negative day's vouchers; amount = most negative balance. | high |
| `M4.TB.BILL_ALLOCATION_SUM` | For lines with bill allocations: Σ allocation amounts ≠ line amount beyond `m4.arithmetic_tolerance`. | low |
| `M4.TB.INVENTORY_LINE_ARITHMETIC` | Inventory line with qty and rate where `round(qty × rate, 2)` differs from amount beyond tolerance. Skip lines whose attrs carry a discount field (`[VERIFY]` Tally discount tag) and say so in the population. | low |
| `M4.TB.ZERO_ACTIVITY_WITH_BALANCE` | Ledger with non-zero balance and no movement during the year (stale balance; review recoverability/obligation). Group to one finding per nature. | info |

### 8.2 Stage `m4.opening_balances` (depends on: `m4.trial_balance`; requires input `prior_year.source`)

1. Load PY closing per §7 into `m4_py_balance` (`none` → skip steps 2–3).
2. Link (§7.4) and build `m4_opening_comparison` for balance-sheet ledgers on both sides; P&L
   ledgers: only report CY P&L ledgers with non-zero opening (`pl_ledger_with_opening`).
3. Rules:

| Rule | Logic | Severity |
|---|---|---|
| `M4.OB.NO_PRIOR_YEAR_SOURCE` | Source `none` → one finding: opening balances not verified against prior-year closing; SA 510 procedures required (e.g. initial engagement). | medium |
| `M4.OB.DIFFERS` | Linked ledger with `|difference| > m4.opening_tolerance`. | by materiality |
| `M4.OB.PY_ONLY` | PY ledger with non-zero closing and no CY ledger (balance not brought forward / merged). | by materiality |
| `M4.OB.CY_ONLY` | CY balance-sheet ledger with non-zero opening and no PY ledger. | by materiality |
| `M4.OB.TOTAL_CAPITAL_RECON` | Σ CY opening of capital-account subtree vs Σ PY closing of the same subtree + PY net profit/loss (from the PY TB: Σ income − Σ expense nature closings) when the PY P&L was not yet transferred; reports both views without concluding. | info |
| `M4.OB.PY_TB_UNBALANCED` | Uploaded PY TB debits ≠ credits. | high |
| `M4.OB.PY_UNAUDITED` | `prior_year.audited = no/unknown` with source present → reminder finding. | info |

### 8.3 Stage `m4.inventory` (depends on: `m4.trial_balance`; skipped with an info note if the snapshot has no stock items and no stock-in-hand ledgers)

1. Per stock item: opening qty/value (stock item master); inward = inventory lines with
   `attrs.side = debit`; outward = `attrs.side = credit` (`[VERIFY]` side convention against a real
   export, including stock journals and credit/debit notes); computed closing qty = opening + inward −
   outward. If the export carries closing qty/value on the stock item (`attrs`, `[VERIFY]` field names
   e.g. `CLOSINGBALANCE`/`CLOSINGVALUE`) store them as `export_closing_*`.
2. Totals: opening stock per stock items vs Σ opening of ledgers in the stock-in-hand subtree; closing
   stock per input `inventory.closing_stock_value` vs per export (if any).
3. Rules:

| Rule | Logic | Severity |
|---|---|---|
| `M4.INV.NEGATIVE_STOCK` | Computed closing qty < 0 for an item. | medium |
| `M4.INV.QTY_RECON_MISMATCH` | Exported closing qty ≠ computed closing qty. | medium |
| `M4.INV.OPENING_LEDGER_VS_ITEMS` | Opening stock per items ≠ per stock-in-hand ledgers (beyond tolerance). | by materiality |
| `M4.INV.CLOSING_NOT_PROVIDED` | Inventory exists but `inventory.closing_stock_value` not entered (M8 needs it). | medium |
| `M4.INV.CLOSING_INPUT_VS_EXPORT` | Input closing value ≠ exported closing value (when both exist). | by materiality |
| `M4.INV.ITEM_WITHOUT_MOVEMENT_WITH_STOCK` | Item with opening qty > 0 and no movement (slow-moving; NRV review). | info |

### 8.4 Stage `m4.party_balances` (depends on: `m4.trial_balance`)

Parties = ledgers in the sundry-debtors (receivable) and sundry-creditors (payable) subtrees.
1. **Bill-wise ledgers** (`ledger.is_bill_wise = true`): group `bill_allocation` rows (audit
   population) by bill name. Bill direction: side of the parent `voucher_line` (M1 stores magnitude,
   side follows the line — `[VERIFY]` lines carrying bills of mixed direction). `new_ref` creates a
   bill dated at its voucher date; `against_ref` settles it; `advance` and `on_account` are kept as
   separate buckets. Opening bills: read the ledger master's opening bill allocations if M1 kept them in
   `ledger.attrs` (`BILLALLOCATIONS.LIST`, `[VERIFY]`); otherwise the opening balance becomes one
   `origin = opening` bill dated `fy_start − 1 day` with `age_days` marked unknown (null).
2. **Non-bill-wise ledgers**: FIFO — the closing balance is matched against the most recent
   same-side movements going backwards; each consumed movement becomes an `origin = fifo` open bill.
3. Due date = bill date + `credit_period_days` (bill, else ledger) — null if neither.
4. Age at FY end and bucket (`m4.ageing_buckets`). Write `m4_party_balance`, `m4_open_bill`.
5. Rules:

| Rule | Logic | Severity |
|---|---|---|
| `M4.PARTY.BILLWISE_NOT_TIED` | Bill-wise ledger: Σ outstanding + advance + on-account ≠ closing balance. | low |
| `M4.PARTY.OLD_RECEIVABLES` | Receivable bills older than the last ageing bucket's `from_days` (default 365) — recoverability/provision review. One finding per party. | by materiality |
| `M4.PARTY.OLD_PAYABLES` | Payable bills older than the same threshold (possible cessation of liability — Sec 41(1) is judged in M11; this is only a lead). | by materiality |
| `M4.PARTY.ON_ACCOUNT_UNADJUSTED` | Bill-wise party with non-zero on-account amount at year end. | low |

M11 consumes `m4_open_bill` (payables with due dates) for the 43B(h) MSME check — M4 itself makes no
43B(h) judgement.

## 9. Explorer (drill-down) endpoints — not run-pinned

Read the engagement's **active snapshot** (or an explicit `?snapshot_id=` belonging to the
engagement), audit population by default with `?include_optional=true|false` and
`?include_cancelled=` toggles for comparison. Read-only queries in `app/m4/explorer.py`, reusing the
same SQL helpers as the stages so numbers always agree.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/engagements/{id}/explorer/groups` | Group tree with Dr/Cr opening, movement, closing roll-ups |
| GET | `/api/v1/engagements/{id}/explorer/ledgers?search=&group_id=&nature=&nonzero=&limit=&offset=` | Ledger list with TB figures (paged) |
| GET | `/api/v1/engagements/{id}/explorer/ledgers/{ledger_id}` | Ledger master (PAN, GSTIN, bill-wise, credit period, attrs summary, source record link) + FY totals + 12-month summary |
| GET | `/api/v1/engagements/{id}/explorer/ledgers/{ledger_id}/statement?from=&to=&cursor=&limit=` | Ledger account with running balance, original Tally order, keyset pagination (`cursor` = opaque) — each row: date, voucher type, number, counter-ledger(s) summary, narration, debit, credit, running balance Dr/Cr |
| GET | `/api/v1/engagements/{id}/explorer/vouchers?type=&from=&to=&ledger_id=&min_amount=&max_amount=&narration=&flags=&cursor=&limit=` | Voucher register (Day Book) |
| GET | `/api/v1/engagements/{id}/explorer/vouchers/{voucher_id}` | Voucher detail: header, lines (Dr/Cr), bill allocations, inventory lines, cost centres, flags (cancelled/optional/post-dated/out-of-period), alter id, entered/altered by, raw source payload link |
| GET | `/api/v1/engagements/{id}/explorer/source-records/{source_record_id}` | Raw parsed payload (JSON) for lineage |
| GET | `/api/v1/engagements/{id}/explorer/stock-items?search=` | Stock items with opening/inward/outward/closing qty |
| GET | `.../explorer/ledgers/{ledger_id}/statement.csv` and `.../explorer/vouchers.csv` | Same filters, CSV stream (money as plain decimals, UTF-8 BOM for Excel) |

Performance: running balance via a window function over the ordered lines of one ledger; keyset
pagination on (`voucher_date`, `source_seq`, `line_no`). M1 already indexes `voucher_line(ledger_id)`,
`voucher_line(voucher_id)` and `voucher(snapshot_id, voucher_date)`. The M4 migration adds only
**`ledger_group(snapshot_id, parent_id)`** (subtree CTEs). Measure on the 100k-voucher benchmark
before adding any other index.
Firm scoping via M2 `get_current_firm_id`.

## 10. Stage-output endpoints (run-pinned)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/audit-runs/{run_id}/m4/trial-balance?group_id=&nature=&search=&limit=&offset=` | `m4_tb_line` rows + summary |
| GET | `/api/v1/audit-runs/{run_id}/m4/opening-comparison?status=` | comparison rows |
| GET | `/api/v1/audit-runs/{run_id}/m4/stock-summary` | stock rows + totals |
| GET | `/api/v1/audit-runs/{run_id}/m4/party-balances?side=&search=` | party balances |
| GET | `/api/v1/audit-runs/{run_id}/m4/open-bills?ledger_id=&bucket=` | open bills |
| GET | `/api/v1/audit-runs/{run_id}/m4/cash-day-balances?ledger_id=&negative_only=` | cash days |
| GET | `/api/v1/engagements/{id}/prior-year/candidates` | PY engagement candidates + unlinked PY/CY ledgers (to help fill `prior_year.ledger_links`) |
| GET | `/api/v1/m4/templates/prior-year-tb.csv` | template |

The frontend reads "current" results via M3 `stage-status` head `audit_run_id`, then these endpoints.

**CLI**: `audit tb <engagement> [--csv]` (explorer TB), `audit ledger <engagement> "<ledger name>"`.

## 11. Integration contracts & extension points

* Shared helpers in `app/m4/queries.py` are a **public API** for M5–M11: `audit_population_cte()`,
  `group_subtree()`, `ledger_tb()` (per snapshot), `cash_day_balances()`. Changing their behaviour =
  version bump of every rule using them (note in the changelog).
* M5 reads `m4_tb_line` of the run head for its impact preview and unmapped-ledger list.
* M8 reads `m4_tb_line` (current), `m4_py_balance` (comparatives), `inventory.closing_stock_value`
  input, `m4_party_balance` (regrouping of debit-balance creditors / credit-balance debtors).
* M11 reads `m4_open_bill` (43B(h)), `m4_stock_summary` (quantitative details), TB movements of loan
  subtrees (loans clauses).
* M13: read-only agent tools wrap explorer functions (not HTTP). Suggestion kind `py_ledger_link` (new,
  applier in M4: appends a row to `prior_year.ledger_links` input).

## 12. DO's and DON'Ts (M4-specific)

**DO**
1. Use the audit population everywhere; state it in every finding's `population`.
2. Recompute balances from `voucher_line`; use LPB only for the reconciliation column.
3. Keep explorer and stage queries on the **same** helper functions.
4. Sort outputs deterministically (natural keys) for checksums.
5. Treat closing stock and tolerances as auditor inputs.
6. Mark every Tally-field assumption (`[VERIFY]`) and add a golden test once a real export confirms it.

**DON'T**
1. Don't classify ledgers into FS heads — that is M5.
2. Don't auto-link PY↔CY ledgers fuzzily; only manual, exact, unique-normalized.
3. Don't conclude ("bad debt", "liability ceased", "disallowable") — leads only.
4. Don't read PY figures from LPB or from another client.
5. Don't load whole ledgers into memory for statements; paginate with keysets.
6. Don't use floats when parsing XLSX — read as text → Decimal.

## 13. Tests

| Layer | Cases |
|---|---|
| Unit | `split_net`; normalized-name linking (unique-only); FIFO allocation (exact, partial, more movements than balance, zero balance, opposite-side movements); bill-wise grouping (new/against/advance/on-account, opening fallback); ageing buckets edges (0, 30, 31, 365, 366); qty × rate tolerance |
| Golden (db) | `minimal_valid_fy2025.xml` (M3) → hand-computed TB (reuse M1 expected control totals); new `m4_cases.xml`: opening difference, suspense balance, P&L ledger opening, negative cash day, bank credit balance, bill-wise ledger with two invoices + part payment + advance, non-bill-wise creditor for FIFO, optional voucher, 3 stock items incl. negative stock |
| PY sources | prior engagement (FY 2024-25 engagement of same client from `minimal_valid.xml`) → CY opening comparison; uploaded CSV and XLSX (balanced, unbalanced, float-looking cells); manual links; renamed ledger cy_only/py_only |
| Explorer | statement running balance equals TB closing; keyset pagination stable across pages; Tally order; CSV matches JSON; cross-firm 404; include_optional toggle changes totals by exactly the optional effect |
| Determinism | rerun same pins → same checksum; output order independent of insert order |
| Performance | 100k-voucher benchmark: ledger statement page < 300 ms, TB stage within budget recorded (establish baseline; don't guess) |

## 14. Task breakdown

| # | Task | Exit criterion |
|---|---|---|
| T0 | **Verify against a real TallyPrime export** (or Tally sample company): `Profit & Loss A/c` ledger under *Primary* (see Q1), opening bill allocations on ledger masters, inventory side convention, discount tag, stock closing fields | Findings written into this doc's open questions; golden file `m4_cases.xml` reflects reality |
| T1 | Pack version bump with `inputs/m4.yaml`; M3 `input_definition.default` support (if not already built) | Pack loads; defaults served |
| T2 | Migration `0004` (output tables + 1 index) + ORM `app/models/m4.py` | up/down OK |
| T3 | `app/m4/queries.py` helpers (population, subtree, ledger TB, cash days) + unit tests | Helper tests green |
| T4 | Stage `m4.trial_balance` + its rules + outputs | Golden TB & findings match hand-computed |
| T5 | PY sources (`prior_engagement`, `uploaded_tb` CSV/XLSX), linking, stage `m4.opening_balances` | PY tests green |
| T6 | Stage `m4.inventory` | Inventory golden tests |
| T7 | Stage `m4.party_balances` (bill-wise + FIFO + ageing) | Party tests |
| T8 | Explorer endpoints + CSV + firm scoping | Explorer tests; benchmark baseline recorded |
| T9 | Stage-output endpoints, PY candidates, template, CLI | API tests |
| T10 | `py_ledger_link` suggestion applier | Suggestion test with fake suggestion |
| T11 | README section; mark G5 closed and add M4 endpoints in `FRONTEND_API_CONTRACT.md` | Contract matches implementation |

## 15. Definition of done & open questions

**Done when**
- [ ] TB re-performed from vouchers equals M1 aggregates except for the reported optional-voucher effect.
- [ ] Opening balances compared against a prior engagement or an uploaded PY TB with linking.
- [ ] Negative cash days, suspense/P&L-opening/contra balances, bill-wise and inventory arithmetic
      produce findings with voucher evidence.
- [ ] Party bill-wise/FIFO open bills with ageing reconcile to ledger closings.
- [ ] Every explorer figure drills to vouchers in Tally order; frontend gap G5 closed.
- [ ] Rerun checksum identical; M1–M3 suites green.

| # | Open question | Default / action |
|---|---|---|
| Q1 | **Possible M1 gap**: Tally's reserved `Profit & Loss A/c` ledger sits directly under *Primary*. M1 treats a *Primary* parent as "no group" and would raise blocking DQ005 for that ledger. | T0 verifies with a real export. If confirmed, a small M1 fix (separate task, before M4 T4): map ledgers whose parent is *Primary* to a synthetic group `Profit & Loss A/c (Primary)` with nature `liability`, flagged `attrs.synthetic`. M4 then reports its opening via `M4.OB.TOTAL_CAPITAL_RECON`. |
| Q2 | Does the export carry ledger-master opening bill allocations? | Fallback: single `opening` bill with unknown age |
| Q3 | Inventory direction for stock journals / manufacturing journals | Use line side; `[VERIFY]` |
| Q4 | Should `m4.ageing_buckets` default follow firm preference? | Default buckets; per-engagement override |
| Q5 | XLSX dependency `openpyxl` acceptable? | Yes |

## 16. API additions (merged into `FRONTEND_API_CONTRACT.md` §6B)

Screens: **Trial balance** (group tree ↔ flat toggle; columns Opening Dr/Cr, Debit, Credit, Closing
Dr/Cr; click → ledger statement), **Ledger statement** (infinite scroll, running balance, monthly
mini-chart, click row → voucher drawer), **Day book / voucher register** (filters), **Voucher drawer**
(lines, bills, inventory, flags, "view raw" JSON), **Opening balances** (PY vs CY table with status
chips; "link ledgers" helper writing `prior_year.ledger_links`), **Stock summary**, **Party balances &
ageing** (bucket columns, drill to open bills), **Cash book negative days** (calendar heat-strip).

Ledger statement row:
```
{ "voucher_id": "uuid", "date": "2025-06-12", "voucher_type": "Payment", "number": "PV-118",
  "counter_ledgers": ["Cash"], "narration": "Rent for June", "debit": "15000.00", "credit": "0.00",
  "running_balance": "45000.00", "running_side": "Dr", "flags": [] }
```
Page envelope for cursor endpoints: `{ "items": [...], "next_cursor": "opaque" | null }`.
TB line: `{ "ledger_id", "ledger_name", "group_path", "nature", "opening_debit", "opening_credit",
"period_debit", "period_credit", "closing_debit", "closing_credit", "voucher_count" }` (money strings).

**END OF M4 PLAN**
