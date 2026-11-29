# Module M8 — Financial Statements (Vertical Balance Sheet, Statement of P&L, Notes)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M5 (M6/M7 optional)
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md`, `M4_OPENING_BALANCES_AND_TB.md` (§6 outputs, §7 PY), `M5_LEDGER_MAPPING.md` (§5.1 taxonomy, §6.6 classification basis)
**Migration**: `0008_m8_statements` (down_revision `0007`)

---

## 1. Purpose & position in the flow

Steps "Balance Sheet (vertical)" → "P&L" of the product flow. M8 produces the **financial
statements of a non-corporate entity in the ICAI format** — vertical Balance Sheet, Statement of
Profit and Loss, notes and schedules, with previous-year comparatives — computed deterministically
from the M4 trial balance + M5 approved mapping + auditor inputs + accepted audit adjustments.
Output is **data** (statement lines, notes, tie-outs); M12 renders it to Excel/PDF.

```
M4 TB (run head) + M5 mapping (pinned) + inputs (closing stock, entity level, tax, adjustments)
   └─► adjusted TB ─► head totals ─► presentation rules (splits, regrouping, appropriation)
                        └─► BS + P&L + notes + comparatives ─► tie-outs ─► findings
```

## 2. Scope / non-goals

**In scope**: stage `m8.statements`; audit adjustments register (proposed/accepted reclassifications
and adjustments, never posted to books); presentation rules; notes (owners'/partners' capital
accounts, borrowings, trade payables with MSE split, PPE movement as per books, inventories,
receivables, cash & bank, loans & advances, revenue, other income, expense notes, payments to
auditor); comparatives; tie-outs; disclosure level handling; JSON outputs.
**Non-goals**: Excel/PDF rendering (M12); income-tax computations (depreciation u/s 32, 40(b) etc. —
M11); cash-flow statement (optional per GN level `[VERIFY]` — later version); consolidation.

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M4 `m4_tb_line` (current head of `m4.trial_balance` for the run's snapshot), `m4_py_balance` (PY), `m4_party_balance` (contra balances), `inventory.closing_stock_value`/`inventory.valuation_basis`; M5 pinned mapping (heads, sub-heads, `split_by`, `classification_basis`, party `msme_status`, member links); PY approved mapping (for comparatives); M2 constitution, members (profit-sharing ratio); M3 params/inputs |
| Writes | `fs_adjustment` (engagement-level register), run outputs `m8_statement_line`, `m8_note`, `m8_tie_out`; findings stage `m8.statements` |
| Consumed by | M11 (accounting ratios clause, turnover for 44AB applicability, partners' remuneration/interest figures, profit for 40(b) book-profit), M12 (rendering, workpapers), M13 drafting (notes text) |

## 4. Legal & professional grounding (`[VERIFY]` every reference)

| Source | Use |
|---|---|
| ICAI **Guidance Note on Financial Statements of Non-Corporate Entities** (format of Balance Sheet, Statement of P&L, notes; applicable from FY 2024-25) | Structure, line items, note requirements, comparatives |
| ICAI criteria for classification of non-company entities into **Levels I–IV** for AS applicability and disclosure exemptions (revised 2024 `[VERIFY]`) | `fs.entity_level` input; level-based note suppression table in the taxonomy |
| AS 2 (inventories), AS 10 (PPE), AS 13 (investments), AS 4 (events after the balance sheet date), AS 5 (prior period items), AS 29 (provisions) | Note content, current/non-current classification |
| Indian Partnership Act 1932 / LLP Act 2008 (profit sharing per deed/agreement) | Appropriation per profit-sharing ratio (M2 members) |
| MSMED Act 2006 Sec 22 (disclosures of dues to micro/small enterprises) `[VERIFY applicability to non-corporates]` | Trade payables split (i) MSE (ii) others |
| Secondary | QuickAudit BS Tool (non-corporate ICAI vertical BS, capital note, TB difference check); CORAA (Schedule III for companies — not our scope) |

## 5. Engagement inputs (`inputs/m8.yaml`)

| Key | Type | Default | Meaning |
|---|---|---|---|
| `fs.entity_level` | enum `I`,`II`,`III`,`IV` | — (required) | ICAI level; drives disclosure suppression |
| `fs.business_type` | enum `trading`,`manufacturing`,`service`,`mixed` | `$derived` from mapping (materials head used → manufacturing) | P&L line choice |
| `fs.rounding` | enum `rupees`,`hundreds`,`thousands`,`lakhs` | `rupees` | presentation only |
| `fs.current_tax` | money | `"0.00"` | if not booked; presented as provision via adjustment |
| `fs.profit_appropriation_mode` | enum `as_booked`,`by_ratio` | `as_booked` if a profit-transfer entry exists, else `by_ratio` | partnership/LLP/AOP appropriation |
| `fs.notes_text` | table (`note_code`, `text`) | empty | accounting policies & other narrative notes (drafting agent may suggest) |
| `fs.signatories` | table (`name`, `designation`) | members | statement signatures (rendering only) |

Audit adjustments are **not** an input table; they have their own register (§6.2) because they need
per-entry status and lineage.

## 6. Logic & algorithms

### 6.1 Adjusted trial balance
1. Start from `m4_tb_line` closing balances (audit population).
2. Apply **accepted** `fs_adjustment` entries (§6.2) → adjusted closing per ledger key / per head.
3. Closing stock: if the stock-in-hand ledgers have **movement** in the year (stock booked by journal,
   non-integrated accounts) use ledger balances; else use `inventory.closing_stock_value` (required when
   stock items or stock ledgers exist → otherwise gate requirement fails with
   `STAGE_REQUIREMENT_INPUT inventory.closing_stock_value`). Opening stock = opening of stock ledgers
   (cross-checked by M4).
4. Head totals = Σ adjusted closing by mapped head (sub-heads roll up).

### 6.2 Audit adjustments register (`fs_adjustment`, engagement-level, versioned rows)
Each adjustment: `adj_no`, `type` (`reclassification` | `adjustment`), `description`, `lines`
(`ledger_key` **or** `head_code`, `debit`, `credit`; must balance), `reason`, `source_finding_id`
(optional link to an M3 finding), `status` (`proposed`, `accepted`, `rejected`), `decided_by`,
`decided_at`, `client_acknowledged` (bool). Only `accepted` entries affect M8; all are listed in the
workpaper (M12) as "summary of audit adjustments". Reclassifications move between heads without
changing profit; adjustments may change profit (e.g. provision for expenses, current tax).
The books (Tally data) are **never** modified.

### 6.3 Presentation rules (deterministic, each documented with the GN reference)
1. **Contra balances / regrouping**: debit-balance creditors → `BS.CA.LOANS_ADVANCES` ("advances to
   suppliers"); credit-balance debtors → `BS.CL.OTHER` ("advances from customers") — per party
   (from `m4_party_balance`), not netted. Bank accounts with credit balances → `BS.CL.BORROWINGS`.
   Each regroup produces a `m8_tie_out` reconciliation line.
2. **MSE split** of `BS.CL.TRADE_PAYABLES` by party `msme_status`: micro + small → (i); medium,
   not_msme → (ii); `unknown` → (ii) **and** a finding `M8.FS.MSE_STATUS_UNKNOWN` (amount). 
3. **Maturity split** using `classification_basis` / `current_portion_amount` (M5 §6.6); missing basis →
   keep mapped head + finding.
4. **P&L**: revenue from operations, other income, total income; expenses by head; changes in
   inventories = opening − closing (stock-in-trade/FG/WIP combined unless sub-heads distinguish);
   profit before tax; tax expense (booked tax ledgers + accepted adjustments); profit after tax.
5. **Appropriation** (firms, LLPs, AOPs/BOIs): `as_booked` → profit transferred via entries to
   partners' capital/current accounts (found as credits to `partner_*` ledgers from the P&L
   appropriation ledger — see M4 Q1 synthetic group); `by_ratio` → allocate profit after tax by
   members' `profit_share_pct` (ratios must total 100 else finding and no allocation) and present in
   the capital accounts note as "share of profit (as per deed)", clearly labelled as not booked.
   Proprietor/HUF: profit transferred to capital account.
6. **Owners' / partners' capital note** per member: opening, capital introduced, interest on capital,
   remuneration, share of profit/loss, drawings, closing — from ledger movements on member-linked
   ledgers (M5 member links), classified by the counter-head of each movement (e.g. Cr from
   `PL.EXP.PARTNER_REMUNERATION` = remuneration). Unclassifiable movements → "other" line + finding.
7. **PPE note (as per books)**: per PPE ledger: opening, additions (debits excluding depreciation
   contra), deletions (credits excluding depreciation), depreciation for the year (credits from
   depreciation head), closing. Gross block/accumulated depreciation split only if separate ledgers
   exist (mapping sub-head `ACCUM_DEPRECIATION` `[VERIFY need]`); otherwise net-block presentation +
   info finding.
8. **Disclosure level**: taxonomy heads/notes carry `min_level` / `exempt_levels`; suppress per
   `fs.entity_level` and record suppressed notes in outputs.
9. **Comparatives**: PY amounts per head from `m4_py_balance` mapped with the PY engagement's approved
   mapping (by ledger key), else via CY mapping through `prior_year.ledger_links`/exact key; unmapped
   PY ledgers → "PY unclassified" line + finding. If PY source is `none`, comparatives blank and stated.
10. Rounding per `fs.rounding` applied **only** at the presentation layer; totals computed on unrounded
    values; rounding differences shown on a dedicated line if any (never forced into a ledger).

### 6.4 Tie-outs (`m8_tie_out`) and findings

| Check / rule | Logic | Severity |
|---|---|---|
| `M8.FS.BS_DOES_NOT_BALANCE` | Total equity & liabilities ≠ total assets | high |
| `M8.FS.TB_TIE` | Σ BS + P&L (pre-appropriation) ≠ adjusted TB net (zero) | high |
| `M8.FS.PROFIT_TO_CAPITAL_TIE` | Profit after tax ≠ amounts appropriated to owners (as booked or by ratio) | high |
| `M8.FS.UNMAPPED_OR_SUSPENSE` | Balances on `SYS.SUSPENSE` or unmapped ledgers in the statements | by materiality |
| `M8.FS.MSE_STATUS_UNKNOWN` | Trade payables with unknown MSME status | medium |
| `M8.FS.MATURITY_BASIS_MISSING` | Borrowings/loans/investments without basis | medium |
| `M8.FS.CAPITAL_MOVEMENT_UNCLASSIFIED` | Member-ledger movements that couldn't be classified | low |
| `M8.FS.RATIOS_TOTAL_NOT_100` | `by_ratio` mode with ratios ≠ 100 | high |
| `M8.FS.PY_UNCLASSIFIED` | PY balances not mapped for comparatives | low |
| `M8.FS.PROPOSED_ADJUSTMENTS_OPEN` | Adjustments still `proposed` | info |
| `M8.FS.NEGATIVE_ASSET_OR_LIABILITY_LINE` | A presented line with the wrong sign after regrouping | medium |

## 7. Data model

| Table | Columns | Notes |
|---|---|---|
| `fs_adjustment` | `firm_id`, `engagement_id`, `adj_no`, `type`, `description`, `lines` jsonb, `reason`, `source_finding_id`, `status`, `client_acknowledged`, `created_by`, `decided_by`, `decided_at`, `version`, `is_current` | append-only versions; engagement-locked on sign-off; changes make `m8.statements` stale (M3 staleness: inputs digest includes adjustment register digest — **M3 extension**: modules may register extra digest providers) |
| `m8_statement_line` | `audit_run_id`, `statement` (`BS`,`PL`), `line_code`, `label`, `level` (indent), `note_ref`, `current_amount`, `previous_amount`, `sort`, `is_total`, `sign` | run output |
| `m8_note` | `audit_run_id`, `note_code`, `title`, `table` jsonb (rows/columns, money strings), `text`, `suppressed` bool, `suppression_reason` | run output |
| `m8_tie_out` | `audit_run_id`, `check_code`, `expected`, `actual`, `difference`, `ok`, `detail` jsonb | run output |

## 8. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/audit-runs/{run_id}/m8/statements?statement=BS\|PL` | Statement lines (current & previous) |
| GET | `/api/v1/audit-runs/{run_id}/m8/notes` · `/m8/notes/{note_code}` | Notes |
| GET | `/api/v1/audit-runs/{run_id}/m8/tie-outs` | Tie-out checks |
| GET | `/api/v1/audit-runs/{run_id}/m8/lines/{line_code}/drill` | Ledgers behind a line (with adjustments) → explorer |
| GET/POST | `/api/v1/engagements/{id}/fs-adjustments` | List / create (status `proposed`) |
| PATCH | `/api/v1/fs-adjustments/{id}` | Edit while proposed |
| POST | `/api/v1/fs-adjustments/{id}/decide` | `{status: accepted\|rejected, note, client_acknowledged}` |

## 9. Integration, DO's and DON'Ts

* M11 reads: revenue from operations (turnover for 44AB and ratios), gross profit, net profit,
  partners' remuneration/interest and book profit inputs, closing stock — via a read service
  `statements_service.get_figures(run_id)`; never by re-deriving.
* M13: suggestion kinds `fs_adjustment` (proposed adjustment from a finding) and `draft_text` for
  `fs.notes_text` — appliers in M8 create **proposed** items only.
* **DO** keep every presented figure traceable: line → heads → ledgers → vouchers (drill endpoint).
* **DO** show regroupings and adjustments explicitly; **DON'T** net debit and credit party balances.
* **DON'T** modify books, force balancing figures, or hide rounding differences.
* **DON'T** compute tax law amounts here.

## 10. Tests

Golden: `m8_cases.xml` (partnership with 2 partners, remuneration and interest booked, profit
transfer journal; trading stock with closing input; debtor with credit balance; creditor MSME micro;
bank OD credit; loan with split basis; PY engagement for comparatives) → expected BS/P&L/notes JSON
hand-computed. Unit: each presentation rule; appropriation by ratio incl. loss; level suppression;
rounding presentation. Tie-outs: injected unmapped ledger; ratios ≠ 100. Determinism checksum.
Adjustments: accept/reject flow, staleness on change, never touches canonical tables.

## 11. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | Taxonomy update (note definitions, `min_level`/`exempt_levels`, GN refs) + `inputs/m8.yaml` | Loads |
| T2 | Migration `0008` + ORM; M3 digest-provider extension | up/down OK |
| T3 | Adjustments register (service, API, staleness) | Tests |
| T4 | Adjusted TB + head totals + closing stock logic | Unit tests |
| T5 | Presentation rules 1–4 (regroup, MSE, maturity, P&L) | Golden partial |
| T6 | Appropriation + capital note + PPE note + other notes | Golden full |
| T7 | Comparatives + level suppression + rounding | Tests |
| T8 | Tie-outs + rules + stage registration | Golden findings |
| T9 | Endpoints, drill, README, contract | API tests |

## 12. Definition of done & open questions

Done: golden partnership statements match hand-computed figures; BS balances; profit ties to
capital; every line drills to ledgers; adjustments applied only when accepted; M1–M7 green.

| # | Question | Default |
|---|---|---|
| Q1 | Exact GN line for partners' remuneration/interest | Separate sub-heads (M5 Q1) |
| Q2 | Cash-flow statement requirement by level | Not in v1 |
| Q3 | Level criteria values (turnover/borrowing limits) | Auditor selects level; criteria shown as help text `[VERIFY]` |
| Q4 | Gross block vs net block when Tally has single ledgers | Net block + info finding |

## 13. API additions (merged into `FRONTEND_API_CONTRACT.md` §6F)

Screens: **Balance Sheet** and **Statement of P&L** (vertical, current vs previous year, note refs
clickable, line → drill drawer → ledger statement), **Notes** viewer, **Tie-outs** panel (green/red),
**Audit adjustments** register (create, balance indicator, accept/reject, link to finding),
**FS settings** (entity level, business type, rounding, appropriation mode, notes text).

**END OF M8 PLAN**
