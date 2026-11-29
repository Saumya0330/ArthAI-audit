# Tax Audit Platform — Module M1: Tally Ingestion & DB Storage

M1 takes a Tally export (XML or JSON), stages it, loads a normalised **canonical** ledger/voucher
model under an immutable **snapshot**, builds period balances, runs 16 data-quality checks, and
produces an ingestion report with control totals. Later modules (M2…M12) read the active
snapshot; they never parse Tally.

Source of truth for the design: `M1_IMPLEMENTATION_PLAN.md`.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env

docker compose up -d                               # PostgreSQL 16 + Redis 7
alembic upgrade head                               # create all tables
python scripts/seed_dev.py                         # prints an engagement id

uvicorn app.main:app --reload                      # API  -> http://localhost:8000/docs
dramatiq app.worker.tasks --processes 1 --threads 1   # worker (separate terminal)

audit ingest ./export.xml --engagement <engagement_id>
audit report <job_id>
audit issues <job_id> --severity blocking
```

Tests (`pytest`): pure unit tests always run; DB-backed tests (`@pytest.mark.db`) use a separate
`tax_audit_test` database on the server in `AUDIT_DATABASE_URL` and **skip themselves** if PostgreSQL
is unreachable. Benchmark: `python scripts/benchmark.py --vouchers 10000`.

> Windows: Dramatiq's multi-process worker is not supported natively — use WSL/Docker for the worker,
> or set `AUDIT_USE_STUB_BROKER=true` and call `run_ingestion_pipeline` directly while developing.

## Pipeline

```
upload ──► source_file (sha256, dedup per engagement)
ingest ──► ingestion_job (queued) ──► Dramatiq ──► run_ingestion_pipeline
   parsing/staging   adapter streams RawRecords ──► source_record   (idempotent, chunked)
   resolving/loading groups → ledgers → voucher types → cost centres → stock → vouchers/lines/bills
   aggregating       ledger_period_balance (12 months + 'FY' row per ledger)
   checking          DQ001-DQ016  ──► ingestion_issue ──► gate: pass | pass_with_warnings | fail
   completed         control totals + canonical_content_hash stored on the job
```

* **Gate** → snapshot status `ready` / `ready_with_warnings` / `failed`. A failed ingest never touches
  the currently active snapshot. Activation is explicit: `POST /snapshots/{id}/activate`.
* **Re-running** a job (crash/retry) first purges its partial snapshot and issues; staging is idempotent.

## Layout (who may call whom)

`api/` (HTTP only) → `services/` (business logic) → `ingestion/`, `quality/`, `storage/` → `models/` (ORM).
`schemas/` are Pydantic I/O types. No business logic in routers, no ORM queries in `schemas/`.

## Extending M1 for later modules

| To add… | Do this | Touches M1 code? |
|---|---|---|
| A new input format (CSV, Busy, Zoho) | Class with `profile`, `sniff`, `iter_records` → append to `ADAPTERS` in `ingestion/adapters/__init__.py` | 1 line |
| A DQ check | Subclass `DQCheck`, decorate with `@register_check` in `quality/checks.py` | none |
| A new module's API | `app/api/<module>.py` + one `include_router` line in `api/router.py` | 1 line |
| New tables | New models + new Alembic revision; reference `data_snapshot.id` | none |
| Reading M1 data | Filter every canonical query by the engagement's **active** `snapshot_id` | none |
| A cloud file store | Implement `FileStore` (`storage/base.py`), return it from `dependencies.get_file_store` | 1 line |
| Real authentication | Replace `dependencies.get_current_user_id` (currently an optional `X-User-Id` header) | 1 function |
| Per-snapshot derived data | Store it keyed on `snapshot_id`; M1 purge helpers live in `ingestion/cleanup.py` | add table to `_PURGE_SQL` |

## Data dictionary (conventions)

* Money `NUMERIC(18,2)`, quantities `NUMERIC(18,4)`, ids `UUID`, timestamps `TIMESTAMPTZ`. Python uses `Decimal` only.
* Debit and credit are **separate columns**; exactly one is non-zero per line.
* `name` = exact Tally string; `name_key` = NFC + strip + lower (comparison/joins only).
* `attrs` JSONB = Tally fields not modelled yet; never core accounting data.
* Cancelled / optional / post-dated / out-of-period vouchers are **stored with flags**, never deleted.

| Table | Purpose |
|---|---|
| `firm`, `app_user`, `client`, `engagement` | tenancy; engagement = one client × one financial year |
| `source_file` | an uploaded export (sha256-unique per engagement) |
| `ingestion_job` / `ingestion_chunk` | one pipeline run / its staging batches; `counts`, `control_totals`, `gate_result` |
| `data_snapshot` | immutable result of one job; `is_active` (max one per engagement), `status` |
| `source_record` | raw parsed payload (JSONB) per Tally entity — lineage target of canonical rows |
| `ingestion_issue` | DQ findings (`severity`, `code`, `context`) + auditor `disposition` |
| `ledger_group`, `ledger`, `cost_centre`, `voucher_type`, `stock_item` | masters, per snapshot |
| `voucher`, `voucher_line`, `bill_allocation`, `voucher_inventory_line` | transactions, per snapshot |
| `ledger_period_balance` | opening / movement / closing per ledger per month + `FY` |
| `audit_event` | who did what (ids/counts only — no client data) |

```mermaid
erDiagram
  firm ||--o{ client : has
  client ||--o{ engagement : has
  engagement ||--o{ source_file : receives
  source_file ||--o{ ingestion_job : "ingested by"
  ingestion_job ||--o{ source_record : stages
  ingestion_job ||--o{ ingestion_issue : raises
  ingestion_job ||--|| data_snapshot : produces
  engagement ||--o{ data_snapshot : owns
  data_snapshot ||--o{ ledger_group : contains
  ledger_group ||--o{ ledger : groups
  data_snapshot ||--o{ voucher : contains
  voucher_type ||--o{ voucher : types
  voucher ||--o{ voucher_line : has
  ledger ||--o{ voucher_line : posted_to
  voucher_line ||--o{ bill_allocation : has
  voucher ||--o{ voucher_inventory_line : has
  stock_item ||--o{ voucher_inventory_line : moves
  ledger ||--o{ ledger_period_balance : summarised_in
```

## API

`POST /api/v1/engagements` · `GET /engagements/{id}` · `POST /engagements/{id}/uploads` ·
`POST /uploads/{file_id}/ingest` · `GET /ingestion-jobs/{id}[/report|/issues]` ·
`POST /ingestion-issues/{id}/disposition` · `GET /engagements/{id}/snapshots` ·
`POST /snapshots/{id}/activate` · `GET /snapshots/{a}/diff/{b}` — OpenAPI at `/docs`.

## Design notes & deliberate deviations from the plan

1. **`convert_tally_amount`**: the plan's pseudo-code contradicts its own mandatory §11.2 test matrix
   (it maps `("1000.00","No")` to a *debit*). The implementation follows the matrix: a Tally export
   amount that is **negative is a debit, positive a credit**, whatever `ISDEEMEDPOSITIVE` says.
2. **Reserved Tally groups / voucher types** (Sundry Debtors, Sales Accounts, Sales, Payment …) are
   usually absent from exports; `ingestion/tally_defaults.py` seeds any that are missing
   (`attrs.synthetic = true`), otherwise nearly every ledger would fail DQ005.
3. **Ledger postings inside inventory entries** (`ALLINVENTORYENTRIES.LIST > ACCOUNTINGALLOCATIONS.LIST`)
   are loaded as voucher lines — without them stock vouchers never balance.
4. **DQ006** cannot be found by SQL (the staging table is UNIQUE on the key), so duplicates are
   detected while streaming and kept in `PipelineContext`; the first occurrence wins. DQ016 accounts for them.
5. DQ001/004/005/013 (+ part of 015) are raised during loading and emitted through their registered
   check via the `IssueCollector`, so every issue passes through one gate. `DQCheck.run` therefore has an
   optional 4th argument (`ctx`).
6. Unparseable **dates/amounts** (DQ013) are *blocking* when money is affected (a voucher date cannot be
   stored as text in a NOT NULL `DATE`; a zeroed amount would corrupt totals) and *warning* otherwise.
7. `byte_offset` is chunk-granular for XML (lxml reads in blocks) and `0` for JSON (ijson exposes none).
8. Extra safety indexes beyond the v1 DDL: one-active-snapshot partial unique index,
   `source_record(job_id, record_type, source_seq)`, `ingestion_issue(job_id)`. The DDL has **21** tables (plan text says 20).
9. Aggregates follow the plan's filter `in_period AND NOT cancelled` — **optional vouchers are included**.
10. Stock `opening_value` is stored as a magnitude (raw text kept in `attrs.raw_opening_value`).
11. Unresolved reference ⇒ mandatory FKs skip the row (blocking issue); optional FKs keep the row with NULL.
12. Loaders take a `LoadContext` and insert via multi-row `INSERT` (`db/bulk.py`) to stay under asyncpg's
    32 767-parameter limit; UUIDs are generated client-side.


---

# Onboarding (M2)

Plan: `docs/plans/M2_CLIENT_ONBOARDING.md` (migration `0002_m2_client_onboarding`).

```bash
alembic upgrade head                      # adds client/engagement columns + 3 tables
python scripts/seed_dev.py --fy 2025-26   # synthetic partnership firm, GSTIN, 2 partners
export AUDIT_CLI_USER_ID=<user_id printed by the seed>

audit client validate-pan ABCFX1234F
audit client create --pan AABFD1234Q --name "X Traders" -c partnership_firm --state-code 27 --gst-status registered
audit client add-gstin <client_id> <GSTIN>
audit engagement create <client_id> --fy 2025-26
audit engagement readiness <engagement_id>
```

* **Identity.** Every endpoint needs a firm context: `X-User-Id` (resolves to the user's firm) or, in dev
  only, `X-Firm-Id` (`AUDIT_ALLOW_FIRM_HEADER`, default true; set false in production). No context -> 401;
  another firm's object -> 404. M1 routes are firm-scoped too.
* **Validation is offline and pure** (`app/onboarding/validators.py`): PAN (company `C` rejected),
  GSTIN (state code, mod-36 checksum, PAN segment), LLPIN, FY -> AY -> rule pack. Reference data
  (constitutions, PAN holder table, GST states) lives in `app/onboarding/reference_data.py` with `[VERIFY]`s.
* **M2 stores facts, it decides nothing**: 44AB applicability and 3CA/3CB come later (M11) from
  `engagement_profile` + the books + the M3 rule pack.
* **Readiness** (`GET /engagements/{id}/readiness`) is a pure function (`onboarding/readiness.py`);
  M3 will call `onboarding_service.readiness(db, engagement_id, firm_id)` before an audit run.
* **DQ017** (`quality/checks.py`) warns when the Tally COMPANY PAN/GSTIN differs from the client profile
  (masked in the issue context). Field names are `[VERIFY]` against a real TallyPrime export.
* **Lookup** is `ManualProvider` only (`AUDIT_CLIENT_LOOKUP_PROVIDER=manual`).
* **CORS** origins: `AUDIT_CORS_ORIGINS` (default `http://localhost:5173`).
* Audit events mask PAN/GSTIN (`ABCFX****F`); nothing identifying is logged.

### M2 implementation notes (decisions the plan left open)

1. `client.onboarding_status`: `complete` = valid PAN + constitution (+ LLPIN for LLPs) + name + principal
   state; otherwise `draft` (see `client_service.compute_onboarding_status` - one function to change).
2. `FIELD_REQUIRED` is an extra error code (other-law name, cancelled-from date).
3. A PATCH on a `legacy` client recalculates its status (-> `complete` or `draft`).
4. `GET /clients` lists every status unless `?status=` is given.
5. M1 test factories: `make_engagement` now reuses one default firm and generates unique synthetic PANs
   (partial unique index on `(firm_id, pan)`); `make_client`'s defaults are unchanged.

---

# Audit framework (M3)

Plan: `docs/plans/M3_AUDIT_RUN_FRAMEWORK.md` (migration `0003_m3_audit_framework`). M3 contains no
accounting logic: it is the spine every later module (M4-M13) plugs into.

```bash
alembic upgrade head
audit rules load                                   # law references + rule packs (also done at API start)
export AUDIT_ENABLE_SELFTEST=true                  # dev only: framework.selftest stage + its pack
audit run start <engagement_id> --stage framework.selftest
audit findings <engagement_id>
audit run reproduce <run_id>                       # same pins -> same checksum
dramatiq app.worker.tasks                          # runs both ingestion and audit-run actors
```

| Piece | Where |
|---|---|
| Rule packs & law references (YAML, versioned, cited) | `rules/` - loader + validation in `app/audit/packs.py` |
| Frozen parameter resolver (`get` / `get_on`) | `app/audit/resolver.py` |
| Stage + rule registry, rule context, finding drafts | `app/audit/registry.py`, `context.py`, `registry_loader.py` |
| Gate checks, run creation, pins | `app/services/audit_run_service.py` |
| Worker execution, checksums, cancellation | `app/audit/orchestrator.py` |
| Fingerprint, carry-forward, status machine | `app/audit/findings.py`, `app/services/finding_service.py` |
| Heads & staleness | `app/audit/staleness.py` |
| Engagement inputs + digest providers | `app/audit/inputs.py`, `app/services/input_service.py` |
| Suggestions + appliers | `app/audit/appliers.py`, `app/services/suggestion_service.py` |
| Lifecycle edit guard | `app/services/lifecycle.py` (`assert_engagement_editable`) |

Rules of the road: a run pins snapshot, rule pack, **frozen** parameters, **frozen** inputs and code
version; same pins -> identical checksum. Rules are read-only (`SET TRANSACTION READ ONLY`), declare the
parameters/inputs they use (undeclared access raises), and return `FindingDraft`s - the framework writes.
Thresholds live in packs, never in code; adding one = a NEW pack version (a loaded version is immutable).
Findings are leads, never conclusions; only the auditor closes one (and only with a conclusion + note).
`AUDIT_ALLOW_UNREVIEWED_RULES=false` (production) skips rules whose `review_status` is `draft`.

### How to add a stage and a rule (for M5-M13; `app/m4/` is the worked example)

```python
# app/audit_m4/stages.py  (then add ONE import line to app/audit/registry_loader.py)
from app.audit.context import FindingDraft, RuleContext
from app.audit.registry import define_stage, register_rule

define_stage(key="m4.trial_balance", module="M4", title="Trial balance & tie-outs",
             depends_on=[], requires={"inputs": []}, output_tables=("tb_row",))

@register_rule(rule_id="M4.TB.NET_ZERO", version="1.0.0", stage="m4.trial_balance",
               title="Trial balance nets to zero", citations=["SA500"],
               params=["sec44ab.cash_ratio_limit_pct"], inputs=["materiality.overall"],
               review_status="draft", default_severity="high")
async def tb_net_zero(ctx: RuleContext) -> list[FindingDraft]:
    limit = ctx.params.get("sec44ab.cash_ratio_limit_pct")       # Decimal, recorded on the finding
    rows = (await ctx.db.execute(text(f"... WHERE {ctx.population.standard_vouchers('v')}"), ctx.population.params)).all()
    return [FindingDraft(title="...", detail="... Requires auditor review.", natural_keys=["ledger:cash"],
                         amount=Decimal("1.00"), evidence=[ctx.evidence.ledger(...)])]
```

1. Parameters / input definitions go in `rules/packs/it1961/{params,inputs}/<module>.yaml` + a version bump in `pack.yaml`.
2. `natural_keys` must be snapshot-independent (voucher GUID, ledger `name_key`, ...) - they make the fingerprint.
3. Use `@register_digest_provider` for engagement data that is not an input (adjustments, portal files) so staleness works.
4. Custom runners (`register_stage`) get a `StageContext` with a write session for the module's own output tables;
   list them in `output_tables` (cleanup after a failed stage) and provide `serialize_outputs` for the checksum.
5. Test with the `make_audit_ready` factory (FY 2025-26 books) - see `tests/test_audit_runs.py`.

### M3 implementation notes (decisions the plan left open)

1. The `selftest` pack is an **overlay**: stages declare `extra_packs=("selftest",)` and its parameters are frozen
   into the run next to the engagement's pack (a key may not be defined by two packs).
2. Finding status machine follows the plan's diagram exactly; the pre-filled frontend contract listed two more
   arrows (open -> closed, escalated -> investigating) - the contract text now matches the implementation.
3. `audit_run.cancel_requested` was added (cancellation needs a flag the worker can see between stages).
4. Accepted `finding_lead` suggestions create **manual** findings (`module=MANUAL`, rule `MANUAL.FINDING_LEAD`)
   attached to the suggestion's run (or the latest finished run); they always appear in `scope=current`.
5. Readiness items `snapshot_active` / `warnings_dispositioned` are reported once by the run gate as
   `SNAPSHOT_MISSING` / `SNAPSHOT_WARNINGS_OPEN`, not also as `READINESS_*`.
6. Input documents (`kind = input_document`) are excluded from the Tally upload list and cannot be ingested.
7. `requires` kinds with no registered checker (`mapping_version`, `portal_files`) are reported as unmet until
   their module (M5/M9/M10) registers one with `@register_requirement`.


# Opening balances, trial balance & explorer (M4)

M4 re-performs the trial balance from voucher lines, compares opening balances with the prior year, rolls stock
and party bills forward, and lets the auditor drill from any figure down to the voucher and the raw Tally record.

**Stages** (`app/m4/`; run with `audit run start <engagement> --stage m4.trial_balance` ...):

| Stage | Output tables | Rules |
|---|---|---|
| `m4.trial_balance` | `m4_tb_line`, `m4_tb_summary`, `m4_cash_day_balance` | 13 (`M4.TB.*`) |
| `m4.opening_balances` (needs `m4.trial_balance`) | `m4_py_balance`, `m4_opening_comparison` | 7 (`M4.OB.*`) |
| `m4.inventory` (skipped when there is no stock) | `m4_stock_summary`, `m4_stock_totals` | 6 (`M4.INV.*`) |
| `m4.party_balances` | `m4_party_balance`, `m4_open_bill` | 4 (`M4.PARTY.*`) |

**Conventions** (shared by later modules): the audit population is `in_period AND NOT cancelled AND NOT optional`;
"net" is debit minus credit; balances are re-computed from voucher lines (the stored aggregate is only used for the
reconciliation column); money is `Decimal`, never float; findings only point at things for review.
`app/m4/queries.py` (`population_sql`, `group_subtree`, `ledger_tb`, `cash_day_balances`) is a public helper API:
changing its behaviour means a version bump of every rule that uses it.

**Prior year**: `prior_year.source` defaults to `prior_engagement` when the same client has an earlier-FY engagement with
an active snapshot, else `none`; or choose `uploaded_tb` (CSV/XLSX, template at `GET /api/v1/m4/templates/prior-year-tb.csv`).
Ledgers are linked exact, then unique-normalised, then manual (`prior_year.ledger_links`); nothing is guessed. An accepted
`py_ledger_link` suggestion appends to that input.

**Explorer** endpoints (`/api/v1/engagements/{id}/explorer/...`, contract section 6B) read the active snapshot. CSV
downloads are built in memory (UTF-8 with BOM). The CLI has `audit tb` and `audit ledger`.

### M4 implementation notes (decisions the plan left open)

1. Pack `it1961` is now **1.1.0** (adds `inputs/m4.yaml`); `prior_year.source` has a derived default (`source: derived`).
2. `m4_py_balance` also stores `py_group_path` and `py_nature`; `m4_party_balance` stores `ledger_name` (display only).
3. A malformed prior-year TB file fails the stage with `PYImportError` (the message names the row); nothing is guessed.
4. `m4.ageing_buckets` uses `to_days = 99999` for "no upper limit"; the "old balance" threshold is the last bucket's `from_days`.
5. M1 keeps no discount tag on inventory lines, so `M4.TB.INVENTORY_LINE_ARITHMETIC` cannot skip discounted lines.
6. Voucher order is the original Tally order `(voucher_date, source_seq, line_no)`; the statement cursor is a row number
   (the running balance needs the whole ledger anyway); the voucher register uses a true keyset cursor.
7. Not yet checked against a real TallyPrime export (plan task T0): the reserved `Profit & Loss A/c` ledger under
   *Primary* (Q1), opening bill allocations on ledger masters, stock side convention, closing-value sign, discount tag.


# Ledger classification & mapping (M5)

M5 decides **what each ledger is**: an FS head (ICAI non-corporate format line and sub-head), tax tags (which law applies,
for example `tds:194J_b`) and, for parties, attributes (PAN/GSTIN, deductee type, MSME status, related party, transporter).
It drafts the mapping automatically, lets the auditor edit it with an impact preview, validates it and **approves** it;
audit runs pin the approved version.

```
active snapshot + M4 balances -> auto-map -> DRAFT -> edit / bulk / CSV / suggestions -> validate -> APPROVED (immutable)
```

* **Reference data** (versioned files, immutable by checksum, loaded by `audit rules load`): taxonomy
  `rules/taxonomies/icai_nce/1.0.0`, tag vocabulary `rules/packs/it1961/tags.yaml` (pack **1.2.0**, now carried by every later pack version), mapping ruleset
  `rules/mapping/1.0.0`. `scripts/export_mapping_checklist.py` writes the CA review checklist (`docs/review/m5_ca_review_checklist.csv`).
* **Engine** (`app/mapping/engine.py`, pure and deterministic): carry-forward from last year's approved mapping (by name
  key, then `prior_year.ledger_links`), partner capital ledgers, name rules (first match by priority, within the group's
  nature), group map (nearest ancestor group), party attributes. Group-map entries have confidence 0.60 and so always
  need review (below the 0.75 framework constant); cash and bank are 0.95.
* **Lifecycle** (`app/services/mapping_service.py`): one draft per engagement; every write needs a draft (`MAP_NOT_DRAFT`)
  and an editable engagement; each field change is logged in `mapping_change`. Approval runs validation (blockers refuse it),
  supersedes the previous approved version and stores a checksum.
* **Plugging into M3**: stage requirement kind `mapping_version` (gate codes `STAGE_REQUIREMENT_MAPPING_VERSION` /
  `STAGE_REQUIREMENT_MAPPING_COVERAGE`), runs pin the approved version, only stages that require a mapping go stale
  (`MAPPING_CHANGED`) when a new one is approved, and rules read mapping **only** through `ctx.mapping`
  (`head_of`, `tags_of`, `party_of`, `ledgers_with_tag`, `ledgers_under_head`; all async). Rules declare what they use in
  `mapping_refs=("tag:tds:review", "head:SYS.SUSPENSE")`.
* **Stage** `m5.mapping_review` (7 rules, `M5.MAP.*`) looks at the approved mapping the run is pinned to.
* **Suggestions**: appliers for `ledger_mapping`, `tax_tag` and `party_attribute` write to the draft, never to an approved version.
* **CLI**: `audit mapping status|draft|export|import|approve`.

### M5 implementation notes (decisions the plan left open)

1. The pack loader now also reads `tags.yaml`; pack `it1961` was **1.2.0** at M5. Taxonomy and ruleset are loaded by the same `load_rules`; a ruleset names a pack id and uses its newest loaded version for the tag vocabulary (old pack directories are not kept, so pinning a version would break fresh installs).
2. An entry takes a TOP-LEVEL head and optionally one of its sub-heads; sub-heads themselves are not mapped to directly.
3. Within name rules the FIRST match (by priority) decides head, sub-head and tags; group-map tags are added only if they do not
   clash with an exclusive group. A group default yielding to a specific rule is silent; nothing is written to the note.
4. Rules the plan lists only as examples were filled in (partner remuneration / interest, rates and taxes, communication,
   travelling, printing, advertisement, bad debts, income tax expense, insurance). They are `[VERIFY]` like everything else.
5. A plain `CGST` / `SGST` / `IGST` ledger (no input / output wording) gets only the group head `BS.CL.OTHER` with review,
   no GST tag - the same ledger often carries both sides (see the synthetic data).
6. Extra validation code `MAP_PORTION_INVALID` (current portion above the closing balance) and extra warning codes are named
   in the API contract; the plan listed the warning kinds but not their codes.
7. `m5.mapping_review`: one finding per ledger for undecided TDS sections and suspense balances; one listing finding for
   unreviewed entries, nature overrides, unknown MSME status, missing PAN and missing maturity basis.
8. MSME status is never inferred; party GSTIN/PAN are validated with the M2 validators and left empty (with a note) when invalid.
   The synthetic GSTINs supplied by the product team fail the check character, so their parties show `gst_registration_type: unknown`.
9. Only stages that require a mapping go stale on a new approval (the M3 code compared the mapping for every stage).


# Transaction scrutiny & math checks (M6)

Stage `m6.scrutiny` tests 100% of the audit population (depends on `m4.trial_balance`, needs an approved M5 mapping):

| Family | Rules |
|---|---|
| Statutory cash / mode of payment | `M6.CASH.40A3_DAY_LIMIT`, `40A3A_PRIOR_LIABILITY`, `43_1_CAPITAL`, `SPLIT_PAYMENTS`, `269ST_DAY_AGGREGATE`, `269ST_SINGLE_TRANSACTION`, `M6.LOAN.269SS_ACCEPTANCE`, `269T_REPAYMENT`, `M6.MODE.BANK_INSTRUMENT_CASH` |
| Duplicates | `M6.DUP.EXACT`, `SAME_PARTY_AMOUNT`, `SUPPLIER_INVOICE_REF` |
| Patterns | `M6.PAT.ROUND_AMOUNTS`, `WEEKEND_HOLIDAY`, `LARGE_TRANSACTIONS`, `REVENUE_LEDGER_REVERSALS` |
| Entry integrity | `M6.INT.BACKDATED_CREATION`, `ALTERED_LATER`, `POST_DATED`, `NARRATION_MISSING`, `NARRATION_GENERIC` |
| Substance | `M6.SUB.PERSONAL_EXPENSE`, `CAPITAL_IN_REVENUE`, `CASH_EXPENSE_CONCENTRATION` |

* **Law in the data, comparison in the code**: limits are pack parameters (`params/m6.yaml`, resolved on the voucher date with
  `params.get_on`); the comparison is part of the law and fixed in the rule: 40A(3) and 43(1) "exceeds" (`>`), 269SS / 269T /
  269ST "or more" (`>=`). Rule 6DD is never applied: a hint (`extra.rule_6dd_possible`) only.
* **Shared helpers** `app/m6/helpers.py` (public; M7 and M11 reuse them): cash / bank / contra classification, counterparty
  resolution (voucher party ledger, else the single non-cash line, else aggregate by the counter ledger), attribution of a cash
  voucher to its target ledgers, statutory streams, running balances, normalisers. `Books` loads the population once per stage run.
* **Inputs and data**: 12 engagement inputs (`inputs/m6.yaml`; defaults of the keyword tables come from
  `rules/scrutiny/keywords.yaml`, the large-transaction threshold from performance materiality) and the holiday calendars
  `rules/calendars/india/<year>.yaml`. Changing either file changes defaults for every engagement - review them like pack data.
* **Output**: `m6_cash_summary` (month x head of the counter ledger; `CONTRA` row for cash <-> bank), served at
  `/audit-runs/{id}/m6/cash-summary`. Rule precision metrics are a generic M3 service (`app/audit/metrics.py`).
* `scripts/export_m6_checklist.py` writes the CA review checklist (`docs/review/m6_ca_review_checklist.csv`).

### M6 implementation notes (decisions the plan left open)

1. Pack `it1961` is **1.3.0**. A new engagement-input type `integer` was needed (migration 0006 widens the CHECK constraint); the
   list-valued `m6.weekly_offs` is a one-column table (`weekday`).
2. The holiday files list only the fixed-date national holidays (26 Jan, 15 Aug, 2 Oct, 25 Dec); lunar-calendar gazetted holidays
   are not entered without a checked source - the auditor adds them in `m6.additional_holidays`.
3. A payment that is part cash and part bank is attributed to its target ledgers in proportion to the cash actually paid.
4. Non-bill-wise creditors with an opening balance: cash payments settle the OLDEST balance first (the same assumption as M4's
   FIFO ageing), so they go to 40A(3A) until the opening balance is used up. Bill-wise creditors: by the bill named.
5. 43(1) "a supplier whose bill was debited to such ledgers" is detected through bill references only (the bill was created by a
   voucher that also debits a fixed-asset / CWIP ledger).
6. Split payments: a cluster is days whose first-to-last distance is at most `m6.split_window_days`; days already flagged by the
   day-limit rule are not repeated.
7. `M6.PAT.REVENUE_LEDGER_REVERSALS`: a Journal that credits an expense ledger is treated as a reversal when the ledger's earlier
   debits in the year cover the credit. `M6.INT.NARRATION_*`, `DUP.*` groups and the backdated / altered rules: findings per voucher type
   (narration) or per group / voucher (the others).
8. `M6.INT.ALTERED_LATER` uses `max(100, 5% of vouchers)` created after the edit (framework constant); vouchers with a non-numeric
   `MASTERID` / missing `ALTERID` are left out of the two id rules and the number is written into the population filters.
9. `M6.MODE.BANK_INSTRUMENT_CASH` reads the bank allocation field `TRANSACTIONTYPE` ([VERIFY]) and does nothing when it is absent.


# Journal entry testing (M7)

Stage `m7.jet` (SA 240; depends on `m4.trial_balance` and `m6.scrutiny`, needs an approved M5 mapping). In Tally every voucher is a journal
entry, so M7 tests **all** vouchers and treats `Journal` / `Reversing Journal` as the non-routine ones (one attribute).

1. **Completeness first**: the vouchers tested must equal M4's trial-balance period debits and credits and a direct voucher count
   (`M7.JET.POPULATION_COMPLETENESS`, high on a mismatch). If they do not reconcile every other rule still runs and every finding says so.
2. **Attributes** per voucher (`MANUAL`, `PERIOD_END`, `POST_CLOSING`, `HIGH_VALUE`, `ROUND`, `ENDING_DIGITS`, `NO_NARRATION`,
   `UNUSUAL_COMBINATION`, `RARE_PAIR`, `SELDOM_USED`, `RARE_USER`, `HOLIDAY`, `ALTERED`, `REVERSED`, `RELATED_PARTY`,
   `REVENUE_OR_CASH_VIA_JOURNAL`); the score is their number (unweighted). `app/m7/engine.py` is pure; M6 helpers are reused
   (round amounts, narrations, holidays, the altered-later algorithm now lives in `app/m6/helpers.py`).
3. **Rules** (10, `M7.JET.*`): completeness, high-risk entry (by score), post-closing, period-end manual high-value, unusual
   combinations (catalogue `rules/jet/combinations.yaml`), year-end reversals, seldom-used accounts, rare users, Benford first digit
   (MAD above 0.015) and ending-digit / round clusters.
4. **Outputs**: `m7_entry_score` (one row per voucher with at least one attribute) and `m7_profile` (reconciliation, population by type /
   month / user, attribute counts, computability notes, Benford tables) for the SA 230 workpaper.
5. Nothing is called improper or fraudulent; there are no statutory parameters, every threshold is an auditor input (`inputs/m7.yaml`, pack 1.4.0).
6. `scripts/export_m7_checklist.py` writes the CA review checklist (`docs/review/m7_ca_review_checklist.csv`).

### M7 implementation notes (decisions the plan left open)

1. Pack `it1961` is **1.4.0**; new input type `percent` (migration 0007 widens the CHECK constraint, as 0006 did for `integer`).
2. **POST_CLOSING**: by voucher date-times if the export has any (the field names `CREATEDDATETIME`, `ENTEREDDATETIME`, `CREATEDON`,
   `ALTEREDDATETIME`, `LASTALTEREDDATETIME`, `ALTEREDON` are guesses kept in one constant, `[VERIFY]`), otherwise by the creation-sequence
   proxy: a year voucher created after the first voucher dated after the year end. Which one was used is written into the profile notes.
3. **REVERSED** needs the equal-and-opposite voucher, which usually sits AFTER the year end: vouchers dated up to `m7.reversal_window_days`
   after the year end are loaded for this purpose only.
4. **ENDING_DIGITS**: whole-rupee amounts of four or more digits that end in 999 or repeat one digit. **RARE_PAIR**: the (debit head, credit head)
   pair occurs in at most two vouchers. Both are code constants, written here.
5. **ENDING_DIGITS_CLUSTER** needs at least ten lines in a group (framework constant; the plan gives only the 3x rule) and is computed on lines
   per user and per head. Benford uses the head's lines (both sides) and skips heads below `m7.benford_min_population`.
6. M7 findings do not repeat M6's: a voucher that M6 already flags is still scored here, because the finding is about the entry.

### M7 follow-up (CA reviewer's answers, 2026-11-27)

* MASTERID order is only a proxy for "created after the year end"; the profile says so, and when no timestamp exists POST_CLOSING states that it is a data
  limitation (not evidence) and points to the Tally Edit Log. A missing timestamp is a data gap, not a finding.
* The ten-line floor of the ending-digit cluster is the input `m7.cluster_min_lines` (default 10).
* RARE_PAIR ignores GST / TDS / TCS tagged legs of a compound entry unless that would leave nothing, so a sale with its tax lines is judged by the sale.
* SELDOM_USED findings carry `touch_count`, `involves_cash_or_bank`, `first_entry`, `last_entry` and `head_code` in `extra`.

### M8 implementation notes (decisions the plan left open)

1. Pack `it1961` is **1.5.0** (the seven `fs.*` inputs; `fs.entity_level` is `required_for_stages` AND gated with the `inputs` requirement). Migration `0008_m8_statements`
   adds `fs_adjustment` (versioned rows, one current per adjustment), `m8_statement_line`, `m8_note`, `m8_tie_out` and the suggestion kind `fs_adjustment`.
2. M3 extension: `FrozenInputs.provider(name)` reads the frozen copy of a digest provider. The provider `fs_adjustments` (accepted AND proposed adjustments) is declared for
   `m8.statements`, so editing the register makes the stage stale without any change to M3 staleness code.
3. M8 reads M4 outputs from the run that holds them (`stage_heads`): a fresh M4 is not run again, so its tables sit under an earlier run.
4. Sign convention: every presented amount is `sign x (debit - credit)` with sign +1 for assets / expenses and -1 for equity / liabilities / income; `EQ.DRAWINGS`
   therefore reduces the owners' funds. Layout (`app/m8/layout.py`) is presentation data, `[VERIFY]` against the ICAI Guidance Note.
5. Regrouping is per LEDGER, not per party: a debtor ledger with a credit balance moves to other current liabilities, a creditor with a debit balance to short-term
   advances, a bank ledger (tag `bank` / `bank_od`) with a credit balance to short-term borrowings. Balances are never netted. (The plan names `m4_party_balance`; the
   ledger balance is the same figure, so M8 does not depend on the party stage.)
6. Closing stock: a stock ledger WITH movement is used as booked; otherwise `inventory.closing_stock_value` replaces it and the difference goes to "Changes in inventories"
   (opening less closing). The gate `fs_closing_stock` asks for the input only when the stock ledgers carry no entries in the year.
7. Current tax: `fs.current_tax` is presented as a provision (system entries, flagged `source: system`) only when the books carry no tax expense.
8. Previous year: PY balances are placed through the CURRENT mapping using the M4 ledger links; a PY ledger with a balance and no link is shown under "Suspense and unmapped balances"
   in the comparatives and raised as `M8.FS.PY_UNCLASSIFIED`.
9. Profit appropriation: `by_ratio` (default for a partnership firm or LLP) allocates the profit by the members' profit-share percentages in the capital note, labelled as NOT booked;
   `as_booked` (default otherwise) adds no allocation. The profit for the year always carries to the owners' funds line. The plan's "profit transfer journal" case is not modelled separately.
10. Level-based suppression: `rules/fs/notes.yaml` has an `exempt_levels` list per note. It is EMPTY for every note: the level criteria and the exempt notes must come from the
    Guidance Note text and the CA reviewer (see open questions). A note with no balance is hidden with the reason "no balance in this note".
11. Rounding is applied only to the stored `*_rounded` columns; totals are computed unrounded, and a total's rounding difference is returned in its drill-down.
12. The PPE note is a ledger list "as per books": the opening / additions / depreciation roll-forward by block is M11's depreciation work table, not M8's.

### M8 follow-up (CA reviewer's answers)

* Entity level (I-IV) decides which Accounting Standard relaxations apply, not which balance-sheet notes exist: `rules/fs/notes.yaml` keeps `exempt_levels` empty for the line-item notes (a note with no balance is hidden instead) and is to be filled only for AS-specific disclosures.
* A booked profit-transfer entry is already in the capital accounts and is not allocated again. The unbooked allocation by the profit-sharing ratio is for partnership firms and LLPs only; a proprietorship or HUF carries the profit to the owner's capital. Detecting a booked transfer from the ledgers is not implemented (open item).
* The statements are labelled PROVISIONAL until the depreciation roll-forward (M11) exists: `provisional: true` on the statements response and the finding `M8.FS.PROVISIONAL_DEPRECIATION`.
* A Level I entity gets `M8.FS.CASH_FLOW_STATEMENT_LEVEL_I` (this product produces no Cash Flow Statement). A negative cash, fixed-asset or capital line is a MEDIUM finding; other negative lines stay low.
* The layout and labels stay `[VERIFY]` until checked against the Guidance Note formats; constitution-specific wording ("Members' funds" for an AOP or society) is not implemented.

### M9 implementation notes (decisions the plan left open)

1. Pack `it1961` is **1.7.0** after the CA's M9 answers (four `gst.*` params, six `m9.*` inputs). Migration `0009_m9_gst` adds `portal_file`, `portal_document`, `m9_match_decision` (engagement level, not purged with a snapshot) and the run outputs `m9_books_gst_doc`, `m9_match`, `m9_summary`, `m9_clause44`.
2. Portal files and the auditor's match decisions are frozen into each run by two M3 digest providers (`m9_portal_files`, `m9_match_decisions`), so a new upload or decision makes `m9.gst` stale. Parsed rows are read from the frozen file ids.
3. Parsers: GSTR-2B / 2A / GSTR-1 as Excel (built from the CA's sample workbooks, never from a real client file) and GSTR-3B as JSON (portal / API keys: `sup_details`, `itc_elg`, `inward_sup`). The sample 2A workbook carries no GSTIN or period, so those come from the upload form. Item rows of one invoice are grouped into one document and counted once. Amendments are v2.
4. The Tally `GSTR-3B.json` the CA supplied holds only table headings (no GSTIN, period or amounts, UTF-16): it is refused with that reason. Use the portal JSON or the manual table `m9.gstr3b_manual`; a parsed file wins over a manual row for the same month.
5. Coverage: a books document is compared with GSTR-2B (or GSTR-1) only when a return was uploaded for the month of its voucher; the rest are skipped and listed in `M9.GST.SOURCE_MISSING`. The portal side of a comparison includes every uploaded return of the GSTIN, so a document that appears in a later month's 2B still matches.
6. Reverse-charge documents (a liability line on the RCM ledger) are left out of the 2B comparison: their ITC reaches the return through 3B Table 4(A)(3), not 2B. A voucher with both input and output GST lines is not classified and is not compared.
7. (Superseded in part by the M9 follow-up for the rule itself.) The allowed months after the year end default to the months up to the Sec 16(4) cut-off month (8 for a March year end). `M9.ITC.TIME_LIMIT` can therefore fire only when the auditor widens the input `m9.include_2b_periods_after_fy`. It tests the first 2B period a document appears in (first day after the cut-off date); "booked after the cut-off" cannot arise because only year vouchers are in the population.
8. `M9.ITC.RULE37_180_DAYS`: see the M9 follow-up (modelled from the invoice date and the bill allocations; the test is "more than" `gst.rule37_days`).
9. Clause 44 scope: M5 assigns `gst44:in_scope` only for some rule matches (the M5 plan says "other expense heads default to in scope"), so M9 applies that default to every other ledger: every `PL.EXP.*` line and every capital addition (`BS.NCA.PPE`, `CWIP`, `INTANGIBLES`, `INTANGIBLES_UD`) not tagged `gst44:out_of_scope`. Registered `regular` / `sez` are split into "exempt / nil-rated" (voucher with no GST lines) and "other registered" (voucher with GST lines) - the plan's method, `[VERIFY]` with the Guidance Note. An unknown registration (or no party) is reported as unregistered AND listed in `M9.C44.REGISTRATION_UNKNOWN`.
10. The mapping keeps only VALID party GSTINs. M9 reads the ledger master's own GSTIN as well, so a wrong GSTIN is still shown on the document and reported by `M9.GSTIN.INVALID_PARTY`.
11. `M9.RCM.NOT_BOOKED` is a keyword lead: an expense ledger name or narration with a notified-service keyword, on a voucher with no GST charged and no reverse-charge liability line. `gst.rcm_service_keywords` and `gst.blocked_17_5_keywords` are the plan's examples and are `[VERIFY]`; the CA completes them from the notifications and the section.
12. `M9.RCM.3B_MISMATCH` compares the whole year and therefore needs a GSTR-3B (file or manual) for all twelve months; with fewer it does not fire. `M9.OUT.BOOKS_VS_GSTR1` compares the year only when all twelve GSTR-1 months are uploaded.

### M9 follow-up (CA reviewer's answers)

* **Sec 16(4)** runs from the financial year of the INVOICE and bites on the GSTR-3B in which the ITC is claimed, not on the 2B or the booking date. `M9.ITC.TIME_LIMIT` now has two leads: (1) HIGH - an invoice dated in an earlier year, booked after that year's cut-off (the booking date is a stated proxy for the 3B claim; booked ON the cut-off is in time); (2) MEDIUM - a claimed document that first appears in a GSTR-2B after the current year's cut-off ("does not prove a late claim"). A document in 2B that was never claimed in a 3B by the cut-off needs the per-document 3B claim, which the 3B return does not give: open item.
* **Rule 37** is modelled from the invoice date: the invoice must be older than `gst.rule37_days` at the year end, payments are taken from the bill allocations (`Agst Ref`) and counted when dated within the period; the unpaid share of the ITC is the lead, and a payment made after the period is reported as "paid late: reverse with interest, may be taken again". Reverse-charge invoices are excluded. An invoice with no bill allocation cannot be tested and is counted in one info finding. The interest under Sec 50 is not computed.
* **Clause 44**: whether a registered supplier's supply is exempt cannot be read from the voucher, so the registered "exempt / nil-rated" column is filled only from the input `m9.clause44_exempt_ledgers`; a registered supplier's voucher with no GST and a ledger not listed is shown under "other registered", kept as a memo (`registered_no_gst_unclassified`) and reported by `M9.C44.REGISTERED_NO_GST`. Expenditure that is not a supply (employment, partner remuneration and interest, depreciation, bad debts, donations, provisions) is excluded and listed with the reason; capital additions stay in.
* The two keyword lists are the CA's lists (`gst.rcm_service_keywords`, `gst.blocked_17_5_keywords`); they are leads and need HSN/SAC and end use before any conclusion.
* Real downloads: the CA lists what differs (2B amendment and IMS sections, GSTR-1 B2CS grouping, HSN and document series, 3B Table 4 sub-rows and 6.1). Verification on a real file stays an open item.

### M10 implementation notes (decisions the plan left open)

Delivered: the DEDUCTOR side (stage `m10.tds`, rules, clause 34 rows, endpoints) and the DEDUCTEE side (26AS / AIS parsers, upload endpoints, stage `m10.credits`, four rules) with migration 0010 for both.

1. Pack `it1961` is **1.8.0**: the tables `tds.rates`, `tds.thresholds`, `tds.deposit_due_rule`, `tds.statement_due_dates` (each row carries its own effective dates; `9999-12-31` means open-ended), the simple parameters for 201(1A) interest (1 and 1.5 per cent a month), the 206AA floor (20), the 194Q buyer limit (Rs 10 crore), the individual / HUF limits (Rs 1 crore business, Rs 50 lakh professional), 40(a) percentages (30 and 100) and `itr.due_date_audit_cases`; the six `tds.*` inputs. **Every value is the plan's, marked `[VERIFY]`, and needs the CA checklist before shipping** (plan task T1).
2. Migration `0010_m10_tds` adds `tds_portal_file`, `tds_portal_entry` (engagement level, columns as in the plan), `m10_deduction_event`, `m10_payee_section`, `m10_deposit`, `m10_clause34`, `m10_credit_recon`.
3. Events: every debit to a ledger tagged `tds:<section>` is one event (`credit` when the voucher credits a party ledger, else `payment`); the base is the line amount (GST sits on its own ledger lines, so it is outside the base). Tax deducted is the credit to `tds_payable` ledgers in the SAME voucher; with several TDS lines the credit is split in proportion to the amounts and flagged `allocation_estimated` (the ledgers carry no per-section tag); a later journal (Dr payee, Cr TDS payable) is attached to the payee's oldest shortfall.
4. Thresholds by basis: `single`, `aggregate_fy` (once the aggregate exceeds the limit, the whole aggregate to date is deductible), `per_month`, `per_seller_fy` (194Q: tax only on the excess). The comparison (`exceeds` or `at_least`) is a column of the table. Rate by payee type (individual / HUF against others; an unknown deductee type is charged the higher rate), 206AA when the mapping holds no valid PAN (the higher of twice the rate and the floor), nil for a transporter with a declaration (194C(6)). A lower-deduction certificate is only noted: its rate and validity are free text in the mapping and are not applied.
5. Deposits: books deposits are debits to TDS-payable ledgers against a bank or cash ledger, plus the input `tds.subsequent_payments`; they cover the deductions oldest first. Due dates from `tds.deposit_due_rule` (7th of the next month; 30 April for March). Interest estimate: 1 per cent per month or part from the event to the date deducted (or the year end when never deducted), and 1.5 per cent from the date deducted to the deposit date (or the year end) when the deposit is after the due date. The 40(a)(ia) lead: the base of the part not deducted plus the part deducted but deposited after `tds.return_due_date`, at the pack percentage; non-resident payments use the other percentage and are only listed for review.
6. Salary (192) and payments to non-residents (195) are not computed (the rate of 195 depends on the Act or the treaty): a 195 payment with no deduction is listed. Statements: clause 34(b) compares the entered 26Q / 27Q rows with the due dates and the tax the books show deducted in the quarter; 24Q is not compared.
7. The applicability gate (an individual or HUF at or below the turnover limit need not deduct under 194A, 194C, 194H, 194I, 194J) needs the input `tds.preceding_year_turnover`; the run gate asks for it (`STAGE_REQUIREMENT_INPUT`). 194Q is not part of the gate and has its own buyer test.
8. Untagged expense ledgers: only the ledgers that are not purchases, employee or partner costs, depreciation or tagged out of scope; `tds:review` ledgers (rent, where 194I(a) and (b) cannot be told apart by name) are listed by `M10.TDS.UNTAGGED_EXPENSE_WITH_PARTY_PAYMENTS` until the auditor tags them.

### M10 follow-up (CA reviewer's answers, and the sample files)

* **40(a)(ia)**: the lead covers NON-deduction (nothing deducted: the full base of the payment) and non-deposit by the return due date; a SHORT deduction is a separate review (`M10.TDS.SHORT_DEDUCTED`, title "Short deduction review") that shows the full base and the implied un-deducted base (shortfall divided by the rate) and is no longer part of the lead.
* **Aggregate thresholds**: once the cumulative amount to a payee in the year exceeds the threshold, the whole aggregate to date is deductible (what the engine already does); 194C also tests each single payment.
* **Form 26AS** (text download, layout of the sample): Part I (tax deducted) and Part VI (tax collected) are read; the transactions of each deductor must add up to its totals or the file is refused; Part II (15G / 15H) and Part VII (refunds) are ignored and listed. Only rows with status F (final) are compared; a negative row (a reversal) reduces the amount.
* **AIS / TIS text** (layout of the TIS annexure): the TDS/TCS rows (deductor name, TAN, section, amount) and the SFT rows (source, code, amount) are read by the columns of each row. The capital-gains table of the AIS (SFT-17) is for the taxpayer's own securities and is not read. A PDF is refused (the supplied `26AS.pdf` is the blank rule 114-I form). The ITR JSON samples are not used by M10.
* **Matching** is by deductor NAME (case, punctuation, "limited / ltd / private / pvt / llp" ignored): the party attributes of the mapping carry no TAN, so TAN bridging is not available. A deductor present only in the AIS / TIS is compared on the amount alone.
* A file must be for the client's PAN and for the engagement's financial year, else it is stored as `failed` with the reason.
* **194T** (payments by a firm or LLP to its partners, 10 per cent above Rs 20,000 aggregate per partner): new tag `tds:194T`, carried by the partner remuneration and partner interest rules of the NEW mapping ruleset **1.1.0** (1.0.0 stays loaded for the mappings made with it; the newest ruleset drafts new mappings), rate and threshold rows in the pack tables, pack **1.9.0**. The payee is each partner credited in the voucher (a ledger of the partners' capital / current accounts, by tag or head), the base split in proportion to the credits; the PAN comes from the mapping attributes or the partner's M2 record (matched by the capital ledger name; the M3 facts now carry the partner's PAN). A client that is not a firm or LLP has the tag ignored. Profit-share distributions and capital withdrawals are not tagged, so they are not tested.
* **194A threshold by payee**: the new optional party attribute `payee_category` (`bank_post_office`, `senior_citizen`, `other`, `unknown`; a column of the mapping CSV) selects the Rs 50,000 or Rs 1,00,000 threshold (pack parameters); with `unknown` the default Rs 10,000 is used and `M10.TDS.194A_THRESHOLD_REVIEW` (low) lists interest within the higher thresholds so that the category is recorded.
* **Rent** stays at Rs 50,000 per month or part of a month (the CA confirmed the pack basis).

### M11 implementation notes (what is built, what is not)

**Sources.** The clause catalogue comes from the notified Form 3CD (`form3Cd.pdf`, amended up to the IT (Eighth Amdt.) Rules 2025, w.e.f. 1-4-2025): 83 entries (clauses 28, 29 and 36 are omitted in the form),
headings abridged. The e-filing structure comes from the CBDT schemas `schema_3CA.json` and `schema_3CB.json` (schema change document V2.5, 31 March 2026), kept in `tests/golden_files/form3cd/`; every
`utility_sections` entry of the catalogue is tested to exist in both schemas. The match of a clause to its e-filing sections is by name and by the clause references of the change document `[VERIFY]` in M12.

**Built.** Catalogue data (`rules/form3cd/AY2026-27.yaml`, outside the rule pack so that no pack version changes) and loader; migration `0011_m11_form3cd` (clause values, assembled document, edit
overlay, report particulars, firm profile and members, and the eight work tables); stage `m11.form3cd` (hard dependencies M4 and M8, optional M6, M9, M10) with statuses `auto`, `needs_input`,
`source_missing`, `not_applicable` and lineage (the head of each source stage used is recorded); form selection (3CA when audited under another law, 3CB otherwise, unknown until recorded); providers:
identity (clauses 1-7), 44AB applicability (8), partners (9(a)), related parties listing (23), ratios (40), quantitative details of traded goods (35(a)), GST break-up (44, from M9), TDS/TCS
(34(a), (b), (c), from M10), and the findings-based clauses (21(a), 21(b), 21(d), 31(ba)-(bd), 31(d), 31(e)) that include ONLY findings the auditor concluded `exception_reportable` and list the open
ones as pending; every other clause that only the auditor can supply is `needs_input` with the catalogue default shown as the proposal; the edit overlay (append-only versions, `baseline_changed`),
final view, clause detail, report particulars (versions; the UDIN and the signing member are never filled automatically), firm profile and members; four rules.

**Computed clauses (pack 1.10.0, CA answers of 2026-11-27).** Clause 18 (depreciation): common blocks of Appendix I of the Income-tax Rules 1962 as pack data (`dep.rates`), custom blocks with their own
rate, full rate on opening WDV less deductions plus additions used 180 days or more, half rate on additions used for less than 180 days, optional additional depreciation entered per block (never assumed);
opening WDV is an input and a missing block list is a data gap, not zero. Clause 20(b) (Sec 36(1)(va)): deposits entered per fund and month against the statutory due day (`sec36_1_va.pf_due_day`,
`esi_due_day`, default 15th of the following month); a deposit after the due date is inadmissible whatever the return due date. Clause 21(c) (Sec 40(b)): remuneration and interest booked per partner from
the books, deed particulars from `c21c.partners`, limit of Rs 6,00,000 / Rs 3,00,000 / 90 per cent / 60 per cent and 12 per cent interest from the pack; book profit is the net profit per books plus the
remuneration debited (ESTIMATE, no other Chapter IV-D adjustment). Clauses 22 and 26 (Sec 43B(h) and 43B): suppliers classified in `c22.vendors` (micro and small only; a trader, a medium enterprise and an
unknown type are listed for review), 15 or 45 days from the written-agreement flag, payments applied to the oldest bill first (ESTIMATE); Sec 43B sums from ledgers tagged `sec43b:*` with the payments entered in
`c26.sums`. Clause 25 (Sec 41(1)) from `c25.items`. Clause 31(a) and 31(c) from the M6 findings the auditor concluded (31(b), specified sums, is entered by the auditor). Work tables are served by
`GET /audit-runs/{run_id}/m11/{depreciation|partners-40b|sec43b|msme|employee-funds}`; findings `M11.DEP.NEGATIVE_BLOCK`, `M11.36_1_VA.LATE_DEPOSIT`, `M11.43BH.UNPAID_BEYOND_LIMIT`, `M11.43B.NOT_PAID`,
`M11.40B.INADMISSIBLE`, `M11.41_1.ITEM`. A table input cell cannot be empty, so an optional date is empty text and an optional rate or day count is 0. The M6 repayment finding now carries clause 31(c)
(it was 31(b); 31(b) is the specified-sums clause in the notified form).

**Not built yet.** The related-party and ratio work tables (the clause values exist), `CLAUSE.SOURCE_STALE`, the `form3cd_catalog` table, the suggestion hook and the review CSV/CLI. The it2025 pack for FY 2026-27
(Income-tax Act 2025, in force from 1-4-2026) is not started; section numbers of the 2025 Act are not used anywhere in it1961. Edits are checked for their top-level shape only: the e-filing schema is checked
when the form is exported (M12).

**Decisions.** (1) The 44AB test uses turnover per the books and the cash shares of M6 against turnover and total expenses (proxies for total receipts and payments) `[VERIFY Guidance Note]`; with no
M6 run the lower limit is used and said so. (2) Gross profit for clause 40 is turnover less purchases, materials and change in inventories `[VERIFY]`; finished goods produced is entered by the auditor.
(3) A clause with a catalogue default (`Nil`, `Not applicable`) shows it as a proposal but stays `needs_input` until the auditor edits or reviews it. (4) The related-parties listing covers payees flagged related in
the mapping and the partners' remuneration and interest credited to their accounts; it makes no judgement of reasonableness.

### M13 implementation notes (agent layer)

**Principle held.** Rules compute every number and flag; agents only propose. An agent reads through typed read-only tools pinned to one engagement and writes ONLY `suggestion` rows; a person accepts, and the owning module's applier turns it into normal versioned data. AI is OFF for every firm until its settings say otherwise (`PUT /firm/ai-settings`).

**Built.** Migration `0014_m13_agents` (the plan says `0013`, which the report-options migration had already taken): `firm_ai_settings`, `llm_call` (usage only, no prompt or completion text), `llm_result_cache`, `agent_run`, `query_plan`.
`app/llm/llm_service.py` is the only file that imports a provider SDK or names a model id (the boundary test is live): a registry of 8 task aliases (default model for all of them, override with `AUDIT_LLM_MODEL__<ALIAS>` or `AUDIT_LLM_DEFAULT_MODEL`), providers `anthropic` and `fake`
(`AUDIT_LLM_PROVIDER`), schema-validated output with one retry, refusal handling (`LLMRefusal`, never retried with a changed prompt), the per-firm result cache, a monthly budget, a usage row per call, and `redact()` (PAN, GSTIN, e-mail, mobile). Prompts are versioned files in `app/llm/prompts/<alias>/v1.md`.
`app/agents/`: `tools/core.py` (13 read-only tools, row cap 200, engagement scoped), `verifier.py` (deterministic layer plus model layer; both must pass; `failed` drafts cannot be accepted), `service.py` (run lifecycle and the mapping, narration, triage, PY ledger-link and clause-drafting agents), `planner.py` (query plan grammar,
validator, executor, saved plans re-run without the model), `law.py` (full-text search ranked by relevance then authority, in force in the engagement year; "Ask the law pack" answers only from retrieved entries), `evals.py` and the CLI `audit eval`. Worker actor `run_agent`. Appliers: `draft_text` now writes an fs note, a Form 3CD clause remark or a finding comment; `triage_rank` stores the accepted order (a view preference); `finding_lead` keeps the `AI.NARRATION.*` rule id.

**Not verified.** The Anthropic adapter and the server-side refusal fallback (off unless `AUDIT_LLM_SERVER_FALLBACK=1`) were written from the SDK documentation and never run against the live API (no key, and no client data may be sent): run the live smoke test before relying on them. The price table is an estimate. `complete_batch` works with the fake provider only (the Message Batches path is refused on the live provider).

**Not built.** Encrypted debug capture (the `debug_capture` switch exists but stores nothing); the optional model summary of "ask your books" rows; the live eval runner and golden sets for the model-backed aliases (they need CA-reviewed synthetic examples; `verifier` and `query_plan` evals run free); automatic runs after `m6.scrutiny` or after a mapping draft (firm settings for batched triggers); a firm admin role for the settings; the model-written PAN-like and party extraction of drafts beyond the claims list.

### M12 implementation notes (review, sign-off and exports)

**Built.** Migration `0012_m12_review_export` (`review_signoff`, `review_note`, `export_job`, `export_artifact`); `app/services/review_service.py`: stage sign-offs (prepared, then reviewed by a different person: SA 220),
sign-offs that are invalidated when the stage head moves or the stage is stale (the record is kept), review notes (threads, status open / answered / cleared; only a reviewer or partner clears), the engagement
transitions `in_audit -> under_review -> signed_off` and back (every unmet condition is returned at once as `errors[]`, 409), the lock (M3 guard) and the signed-off pins; `app/services/export_service.py`: export jobs
pinned to the run heads, clause edits and report particulars, stale heads refused unless `options.allow_stale` (outputs are watermarked "DRAFT - stale data"), worker actor `run_export`, files stored through the
FileStore (kind `export`) with a manifest, a content checksum that excludes generation times, older artefacts of the same file marked superseded; `app/m12/`: a neutral document model rendered to xlsx (openpyxl
write-only, Indian number format, Decimal cells) and to HTML / PDF; builders for the workpapers (cover, index, per-stage summary with rules, versions, parameters and sign-off, findings, evidence rows with source record
ids, stage output tables, mapping schedule, adjustments, review notes), financial statements, Form 3CA/3CB + 3CD (final view: baseline plus edits) and the findings register; the full pack zip with a manifest.
Roles come from the engagement input `engagement.team`; authentication is still the `X-User-Id` placeholder, so a role action needs a user listed in the team.

**Decisions to confirm.** (1) Findings of severity `info` (the M11 needs-input and source-missing notices) do not block a stage review; open findings of other severities need a conclusion or a `carry_open_note`
("open at sign-off"). (2) Sign-off needs a clause status other than `needs_input` / `source_stale` for every Form 3CD clause; `source_missing` clauses do not block. (3) The report particulars must be complete
(form, signing member who is a firm partner, place, date, UDIN) and a final `full_pack_zip` must exist for the current heads. (4) PDFs need WeasyPrint (system libraries): without it `fs_pdf` / `form3cd_pdf` fail with a clear
message unless `options.html_only` is set, and the full pack falls back to HTML and says so in its manifest. (5) Documents are built from Python (not Jinja2 templates) so one model feeds xlsx and HTML.

**E-filing JSON (not complete).** The CBDT schema (Ver2.5, `rules/form3cd/utility_schema/AY2026-27`) is used for validation. Form_Details, CreationInfo and the identity part of PartA including the address are mapped (the client's GST state code is converted to the utility state code by state name from the schema's own list; GST 26, Dadra/Daman, is ambiguous and reported as missing; country is India 91). The Declaration of Form 3CB (points 1, 2, 3 and 5 follow paragraphs 1, 2, 3 and 5 of the form; observations go to code 17 Others) is mapped from the report particulars and the new `report_options` (migration 0013: `style` I/We, `head_office`, `branches`, `account_type`; the CA's choices, pre-filled I for a sole practitioner firm and We otherwise, Income and expenditure for a trust). The Declaration of Form 3CA (point 1 and 3; the Act comes from the utility's list in the schema through `other_law.act_code`), `OtherInformation1` (the signatory and the firm's address), PartA's 44AB clauses and indirect-tax registrations are mapped, and the file is written in the utility's `{metadata, data}` envelope. The Form3cdFlags (25 of 30, from the clause answers) and 28 clause sections are mapped from typed row definitions (`app/m12/efiling_sections.py`; the same definitions give the front end its entry forms, `entry` in the catalogue, and every mapped section is validated against the schema in a test). Clauses that are unresolved or not yet mapped keep the file from being complete: it is written only as a labelled `...-INCOMPLETE-DRAFT.json` when `options.allow_incomplete` is set (see `docs/KNOWN_LIMITATIONS.md`, section A), so the export reports `not mapped` and the schema errors and produces NO file (a partial file
is never handed over). Completing the mapping needs the clause-by-clause field rules of the change document and the utility code lists.

**Report wording.** The Form 3CD export has a `Report` sheet with the official Form 3CA / 3CB text (3CB: Notification S.O. 1902(E), 25 July 2014, verify it is unamended; 3CA: current Income Tax Department form); only the placeholders are filled, a missing fact shows `[to be entered]` and is listed.

**Not built.** a DOCX output; the assembly deadline reminder (SA 230); signed download URLs; the prior-engagement source that reads the signed-off pins.

### M6 follow-up (CA reviewer's answers, 2026-11-27)

* The four fixed national holidays stay as the baseline; movable and state holidays come from `m6.additional_holidays`. A holiday never exempts a cash payment.
* 40A(3A): when no bill reference links a payment to last year's liability the match is an ESTIMATE (oldest balance first); the finding says so
  (`extra.prior_year_match = "estimated_fifo"`, otherwise `"bill_reference"`) and capital items stay under 43(1).
* The multi-day split check stays a separate lead (`M6.CASH.SPLIT_PAYMENTS`); the statutory test is per person per calendar day.
* Credit notes, debit notes and journal reversals (earlier debits of the ledger, or a journal against a provision, which covers reversals of prior-year
  accruals) are listed in an info finding per ledger (`category = reversal_noted`) instead of being netted out silently.
* A Government / bank hint adds a reminder to verify the challan or other payment evidence; it is never an exemption.
* Cash findings list their vouchers in `extra.vouchers`; they stay one finding per person per day because the statute aggregates per person per day.
