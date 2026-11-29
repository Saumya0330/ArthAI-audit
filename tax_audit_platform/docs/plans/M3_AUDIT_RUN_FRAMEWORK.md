# Module M3 — Audit Run Framework (Runs, Findings, Rule Packs, Inputs, Suggestions)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1 (implemented), M2 (readiness service)
**Read first**: `00_MASTER_PLAN.md` (contracts C1–C10), `M2_CLIENT_ONBOARDING.md` §6.6 (readiness)
**Migration**: `0003_m3_audit_framework` (down_revision `0002`)

---

## 1. Purpose & position in the flow

M3 is the **spine of the audit pipeline**. It contains no accounting logic itself; it gives every
later module (M4–M13) the same machinery so their results are reproducible, traceable and
reviewable in one consistent way:

| Piece | One-line purpose |
|---|---|
| **Rule packs** | Versioned, effective-dated thresholds/rates/dates with legal citations (`it1961` first) |
| **Rule & stage registry** | Code-side catalogue of rules (`rule_id`, version, params used) grouped into pipeline **stages** |
| **Audit run** | One execution of one or more stages, **pinned** to snapshot + mapping version + rule pack version + params + inputs + code version |
| **Orchestrator** | Runs stages in dependency order in the background worker; one run per engagement at a time |
| **Finding model** | One table for every exception from every module, with evidence links, lineage, status history and disposition carry-forward |
| **Engagement inputs** | Typed, versioned auditor-entered facts the books don't contain (materiality, books of account, related parties…) |
| **Law references** | Citable legal sources (Act, Rules, ICAI, SAs; CORAA as secondary) — searchable later by M13 |
| **Suggestion table** | The **only** place AI output lands (M13); human accept/reject; owning module applies |
| **Engagement lifecycle** | `active → in_audit → under_review → signed_off → archived` + edit guard |

```
             ┌─────────────── readiness (M2) + gate checks ───────────────┐
POST /audit-runs ─► audit_run (queued, pins frozen) ─► worker ─► stage 1 ─► stage 2 ─► …
                                                              │ rules read snapshot (read-only)
                                                              ▼
                                         FindingDrafts ─► finding + finding_evidence
                                         (fingerprint, carry-forward, checksum)
```

## 2. Scope / non-goals

**In scope**: everything in the table above, plus a `framework.selftest` stage (dev/test only) that
proves the machinery end-to-end, bulk disposition for M1 ingestion issues (closes frontend gap G4),
and the CI guard that enforces the single-LLM-file rule (master C8).

**Non-goals**
* Any real audit rule (M4+ own those). M3 ships **no legal conclusions**.
* LLM calls (M13). M3 only creates the `suggestion` table and accept/reject flow.
* Review sign-off and exports (M12) — M3 only defines the lifecycle states and the edit guard.
* Ledger mapping (M5) — M3 reserves `audit_run.mapping_version_id` (nullable, FK added by M5).
* A rule DSL. Rules are Python classes; **parameters** are data.

## 3. Inputs and outputs

| Direction | What | Where |
|---|---|---|
| Reads | engagement, client, `rule_pack` column | M1/M2 `tenancy.py` |
| Reads | readiness | `onboarding_service.readiness()` (M2) |
| Reads | active snapshot, ingestion issues | `snapshot_service`, `ingestion_issue` (M1) |
| Reads | canonical tables (through rule context, read-only) | M1 |
| Reads | rule-pack YAML files | `rules/` directory at repo root |
| Writes | `rule_pack`, `rule_param`, `law_reference`, `input_definition`, `engagement_input_value`, `audit_run`, `audit_run_stage`, `finding`, `finding_evidence`, `finding_event`, `suggestion` | this module |
| Writes | `engagement.status` transitions | lifecycle |
| Consumed by | M4–M11 (register stages/rules, emit findings, read params/inputs), M12 (findings, events, lifecycle), M13 (suggestions, law references, read-only tools), frontend | — |

## 4. Legal & professional grounding

| Need | Source | How M3 honours it |
|---|---|---|
| Audit documentation must show nature, timing and extent of procedures, results, conclusions, who performed and who reviewed, and when | SA 230 (paras on form, content and extent; assembly of final file) `[VERIFY para refs]` | `audit_run` pins + `finding` population/parameters/evidence + `finding_event` (who/when/what) |
| Sufficient appropriate audit evidence; tests of 100% populations are still procedures whose population must be defined | SA 500, SA 530 `[VERIFY]` | Every finding stores its `population` (description, filters, count, amount) |
| Materiality is the auditor's judgement | SA 320 `[VERIFY]` | Materiality is an **engagement input**, never a pack parameter |
| Thresholds/limits are statutory and change by year and sometimes mid-year | IT Act 1961 as amended by Finance Acts; CBDT notifications | Effective-dated parameters with citations; FY-scoped vs transaction-date-scoped |
| New law from 1 April 2026 | Income-tax Act 2025 `[VERIFY commencement]` | Separate pack `it2025`; engagement chooses pack by FY (M2 §6.4) |
| Auditor alone concludes; tools assist | ICAI Guidance Note on Tax Audit u/s 44AB (auditor's responsibility) | Findings are leads; statuses record the auditor's conclusion; no auto-conclusion |
| Secondary practice reference | CORAA "deterministic core" approach and "engine never concludes judgement clauses" (coraa.ai Sec 44AB page) | Same principle; we additionally pin and checksum runs |

## 5. Rule packs (data files) and parameters

### 5.1 Directory layout (repo root, versioned in git)

```
rules/
├── law/                         # law_reference entries (one YAML per source family)
│   ├── it1961_sections.yaml
│   ├── it1962_rules.yaml
│   ├── icai_guidance.yaml
│   ├── standards_on_auditing.yaml
│   └── secondary_coraa.yaml
└── packs/
    ├── it1961/
    │   ├── pack.yaml            # id, version, supported FYs, release notes
    │   ├── params/              # one file per topic: sec44ab.yaml, sec40a3.yaml, tds.yaml …
    │   └── inputs/              # input definitions: materiality.yaml, books.yaml …
    └── selftest/                # loaded only when AUDIT_ENABLE_SELFTEST=true
```

### 5.2 `pack.yaml` fields
`pack_id` (`it1961`), `version` (semver, e.g. `1.0.0`), `title`, `act` (citation id),
`supported_fy` (`from: 2025-04-01`, `to: 2026-03-31` — the previous years this version has
complete values for), `release_notes` (list), `review` (`status: draft|ca_reviewed`, `reviewer`,
`reviewed_on`).

### 5.3 Parameter entries (`params/*.yaml`)
Each entry:

| Field | Meaning |
|---|---|
| `key` | Dotted, stable, lower-case: `sec44ab.business_turnover_limit` |
| `type` | `money` \| `integer` \| `percent` \| `days` \| `date` \| `boolean` \| `text` \| `enum` \| `list` \| `table` |
| `scope` | `fy` (one value per previous year) or `transaction_date` (value depends on the date of the transaction, e.g. TDS rates changed mid-year) |
| `values` | List of `{value, effective_from, effective_to (null = open), citations: [law_ref ids], note}` |
| `verify_status` | `unverified` \| `ca_reviewed` (+ `reviewer`, `reviewed_on`) |
| `description` | Plain-English meaning |
| `table_columns` | For `type: table` (e.g. TDS rate table: section, payee_type, rate, threshold_single, threshold_aggregate) |

**Hard rules for the loader** (violations fail loading with a clear message):
1. **No YAML floats.** Decimals must be quoted strings (`"5.0000"`, `"10000.00"`); integers allowed
   for `integer`/`days`. A bare `0.05` is rejected (YAML would make it a float).
2. Every value has ≥ 1 citation that exists in `rules/law/`.
3. For one key, effective windows must not overlap. Gaps are allowed but asking for a date in a gap
   raises `ParamNotDefined`.
4. For every key, the values must cover the pack's whole `supported_fy` range (so a run never hits a
   gap inside a supported FY).
5. Immutability: the loader computes a checksum of the pack directory. If `(pack_id, version)` already
   exists in the DB with a **different** checksum → refuse ("bump the version"). Same checksum → no-op.

### 5.4 Initial `it1961` v1.0.0 content (M3 ships only these; later modules add theirs)

All `[VERIFY]` — `verify_status: unverified` until the CA reviewer signs.

| Key | Value (FY 2025-26) | Scope | Citation |
|---|---|---|---|
| `sec44ab.business_turnover_limit` | `"10000000.00"` (₹1 crore) | fy | Sec 44AB(a) |
| `sec44ab.business_turnover_limit_low_cash` | `"100000000.00"` (₹10 crore) | fy | Sec 44AB(a) proviso |
| `sec44ab.cash_ratio_limit_pct` | `"5.0000"` | fy | Sec 44AB(a) proviso |
| `sec44ab.profession_receipts_limit` | `"5000000.00"` (₹50 lakh) | fy | Sec 44AB(b) |
| `sec44ad.turnover_limit` / `_low_cash` | `"20000000.00"` / `"30000000.00"` | fy | Sec 44AD(1) & proviso |
| `sec44ada.receipts_limit` / `_low_cash` | `"5000000.00"` / `"7500000.00"` | fy | Sec 44ADA(1) & proviso |
| `form3cd.report_due_date` | `2026-09-30` (one month before the Sec 139(1) due date) | fy | Sec 44AB Explanation (specified date); watch CBDT extensions |

Each later module plan lists the parameter keys it adds (e.g. M6: `sec40a3.*`, `sec269st.*`;
M10: `tds.*`). A module **must not** reuse another module's key for a different meaning.

### 5.5 Parameter resolver (behaviour)
* Built per run from the pinned pack version; read-only.
* `get(key)` — only for `scope: fy`; returns the value effective on the engagement's `fy_end`.
* `get_on(key, date)` — required for `scope: transaction_date` keys; calling `get()` on such a key
  raises an error (forces rule authors to think about dates).
* Returns typed values (`Decimal`, `int`, `date`, `bool`, list/table rows with Decimals).
* Records every key it served → stored as the finding's `parameters` and the run's `params_used`.

## 6. Rule & stage registry (code)

### 6.1 Stage
A stage is a named step of the pipeline owned by one module.

| Field | Example |
|---|---|
| `key` | `m4.trial_balance`, `m4.opening_balances`, `m6.scrutiny`, `m7.jet`, `m8.statements`, `m9.gst`, `m10.tds`, `m11.form3cd`, `framework.selftest` |
| `module` | `M4` |
| `title`, `description` | for UI |
| `depends_on` | list of stage keys (e.g. `m6.scrutiny` → `m4.trial_balance`) |
| `optional_depends_on` | stages whose **current heads** are used if present and not stale, never auto-planned (e.g. `m11.form3cd` uses `m9.gst`, `m10.tds` if run); the consuming stage records which heads it used and marks dependent outputs `source_missing`/`source_stale` otherwise |
| `requires` | declarative prerequisites checked at run start: `mapping_version` (M5 approved mapping exists), `inputs: [keys]`, `portal_files: [kinds]` (M9/M10), `params: [keys]` |
| `runner` | the stage function (receives `StageContext`) — default runner = "execute all rules registered for this stage in rule-id order" |
| `output_tables` | the module's own result tables keyed on `audit_run_id` (for partial-output cleanup and checksum) |

Registration: `@register_stage(...)` in each module's package; all registrations are imported from
one place (`app/audit/registry_loader.py`) so the registry is complete at worker start.

### 6.2 Rule
| Field | Meaning |
|---|---|
| `rule_id` | Stable, unique: `M6.CASH.40A3_SINGLE_DAY`, `M7.JET.WEEKEND_POSTING` |
| `version` | Semver; bump on any logic change |
| `stage` | Stage key |
| `title`, `description` | Plain English, auditor-facing |
| `citations` | law_reference ids |
| `params` | Declared parameter keys used (validated against the pack at run start; undeclared access raises) |
| `inputs` | Declared engagement input keys used |
| `mapping_refs` | Declared M5 heads/tags used (added by M5; lets the mapping impact preview list affected stages) |
| `review_status` | `draft` \| `ca_reviewed` (+ reviewer, date, test-case reference) |
| `default_severity` | `high` \| `medium` \| `low` \| `info` |
| `run(ctx) → list[FindingDraft]` | Pure read: no DB writes, no network |

**CA gate**: setting `AUDIT_ALLOW_UNREVIEWED_RULES` (default `true` in dev, `false` in prod). When
false, `draft` rules are skipped and listed in the stage summary. When true, their findings carry
`rule_review_status = draft` and the UI shows a "rule not yet CA-reviewed" badge.

### 6.3 Rule context (what a rule may use)
* `engagement` facts (FY dates, constitution, rule pack, profile) — read-only DTOs, not ORM objects.
* `snapshot_id`, `mapping_version_id`.
* `params` (resolver §5.5) and `inputs` (frozen copy of engagement inputs at run start).
* `db` — a session opened **read-only** (`SET TRANSACTION READ ONLY`) for queries.
* `population.standard_vouchers()` — the default population (master C2: `in_period AND NOT
  is_cancelled AND NOT is_optional`) as a reusable SQL fragment/CTE; rules state if they deviate.
* `evidence` builder — creates evidence refs with display fields (§7.3).
* `log` — IDs/counts only.

### 6.4 FindingDraft (what a rule returns)
`rule_id`, `title`, `detail` (rendered from a fixed template + values — deterministic, no
timestamps), `severity`, `amount` (Decimal or null), `population` (`description`, `filters`,
`count`, `amount`), `evidence` (list), `natural_keys` (for the fingerprint, §7.2), `category`
(free label within the module, e.g. `cash_payment`), `extra` (small JSON for module-specific data,
e.g. clause number candidate).

## 7. Findings

### 7.1 Status model (overrides master C3 wording — master updated accordingly)

```
open ──► investigating ──► closed (conclusion required)
  │            │              ▲
  └────────────┴──► escalated ┘      closed ──► open (reopen, note required)
```
`conclusion` (required when closing): `no_exception` (explained, not an exception) ·
`exception_reportable` (confirmed; flows to reporting/3CD remarks) · `exception_not_reportable`
(confirmed but immaterial / not reportable — reason required).
Every change writes a `finding_event`. Notes are required for `escalated`, `closed`, reopen.

### 7.2 Fingerprint and carry-forward
* `fingerprint = sha256(rule_id + sorted natural_keys)`, where natural keys are **snapshot-independent**
  identifiers: voucher `tally_guid` (fallback: voucher type name + number + date), ledger `name_key`,
  portal document keys (GSTIN + invoice no + date). **Never** canonical UUIDs (they change per snapshot).
  Rule **version is not** in the fingerprint (so a bug-fix version keeps dispositions).
* After a stage completes, for each new finding: find the most recent finding with the same
  `engagement_id` + `fingerprint` in an earlier completed run. If it was closed/escalated/investigating,
  copy `status`, `conclusion`, and link `carried_from_finding_id`; if `amount` differs, set
  `needs_reconfirmation = true` and status back to `investigating` (with an automatic event).
* Findings from earlier runs are **never edited** by later runs.

### 7.3 Evidence
`finding_evidence` row: `evidence_type` (`voucher`, `voucher_line`, `ledger`, `ledger_group`,
`source_record`, `portal_record`, `engagement_input`, `fs_line`, `stage_output`), `ref_id` (UUID in
the pinned snapshot / table), `natural_key`, `role` (`primary` | `related`), `amount`, and
`display` (JSON with what the UI needs **without** another call: e.g. voucher date, type, number,
party/ledger name, debit, credit, narration excerpt ≤ 200 chars). Max evidence rows per finding =
setting `AUDIT_MAX_EVIDENCE_PER_FINDING` (default 1000); beyond that store
`evidence_truncated = n` and keep the population filters so the full list can be regenerated (M4
drill-down).

### 7.4 Determinism and checksum
* Rules must return findings and evidence in a deterministic order (sort by natural keys).
* Stage checksum = sha256 over the canonical JSON of (sorted findings without UUIDs/timestamps) +
  each module output table's deterministic serialization (module provides a `serialize_outputs(run_id)`).
* Run checksum = sha256 of stage checksums in stage-key order.
* `POST /audit-runs/{id}/reproduce` creates a new run with **identical pins** and reports
  `reproducible: true|false` by comparing checksums — evidence for the reproducibility principle.

## 8. Data model

All new tables carry `firm_id`; UUID PKs; timestamps `timestamptz`; money `NUMERIC(18,2)`.
ORM in `app/models/audit_framework.py` (do **not** confuse with M1's `app/models/audit.py`
which holds `AuditEvent`).

| Table | Key columns (beyond id/firm_id/timestamps) | Constraints / indexes |
|---|---|---|
| `rule_pack` | `pack_id`, `version`, `title`, `supported_fy_from`, `supported_fy_to`, `checksum`, `review_status`, `release_notes` jsonb, `loaded_at` | unique (`pack_id`, `version`); **no firm_id** (global reference data) |
| `rule_param` | `rule_pack_id` FK, `key`, `type`, `scope`, `value` jsonb (typed, decimals as strings), `effective_from`, `effective_to`, `citations` text[], `verify_status`, `description` | index (`rule_pack_id`, `key`); no overlap enforced by loader |
| `law_reference` | `ref_id` (e.g. `ITA1961:S44AB`), `source_type` (`act`,`rule`,`notification`,`circular`,`icai_gn`,`sa`,`as`,`secondary`), `authority_level` 1–4 (master §6), `title`, `citation_text`, `summary` (our words, short), `url`, `effective_from`, `effective_to`, `version`, `search_tsv` tsvector | unique `ref_id`+`version`; GIN index on `search_tsv`; global |
| `input_definition` | `rule_pack_id` FK, `key`, `label`, `type` (`text`,`enum`,`boolean`,`money`,`date`,`table`,`file`), `options`, `table_columns`, `default` jsonb (optional; served as the value until the user saves one, and frozen into runs like a saved value; may be the token `"$derived"` meaning the owning module computes it through a function registered with `@register_input_default(key)`, e.g. M4 `prior_year.source`), `applies_to_constitutions` text[], `required_for_stages` text[], `help`, `citations` | unique (`rule_pack_id`, `key`) |
| `engagement_input_value` | `engagement_id`, `key`, `value` jsonb, `file_id` (FK `source_file`, for `file` type), `version` int, `is_current` bool, `note`, `entered_by`, `entered_at` | append-only; partial unique (`engagement_id`,`key`) where `is_current` |
| `audit_run` | `engagement_id`, `snapshot_id` FK, `mapping_version_id` uuid null (FK added in M5), `rule_pack_id` FK, `params_resolved` jsonb, `params_digest`, `inputs_frozen` jsonb, `inputs_digest`, `code_version`, `stages_requested` text[], `stages_planned` text[], `status` (`queued`,`running`,`completed`,`partial`,`failed`,`cancelled`), `checksum`, `reproduces_run_id` null, `reproducible` bool null, `triggered_by`, `queued_at`, `started_at`, `finished_at`, `error_summary` | index (`engagement_id`, `queued_at` desc); partial unique (`engagement_id`) where status in (`queued`,`running`) → one active run per engagement |
| `audit_run_stage` | `audit_run_id`, `stage_key`, `seq`, `status` (`pending`,`running`,`completed`,`failed`,`skipped`), `skipped_reason`, `rules_executed` jsonb (`[{rule_id, version, review_status, finding_count, duration_ms}]`), `finding_count`, `checksum`, `started_at`, `finished_at`, `error` | unique (`audit_run_id`, `stage_key`) |
| `finding` | `engagement_id`, `audit_run_id`, `stage_key`, `module`, `rule_id`, `rule_version`, `rule_review_status`, `fingerprint`, `category`, `severity`, `title`, `detail`, `amount`, `population` jsonb, `parameters` jsonb, `citations` text[], `extra` jsonb, `evidence_count`, `evidence_truncated`, `status`, `conclusion`, `needs_reconfirmation`, `carried_from_finding_id`, `assigned_to`, `last_event_at` | index (`audit_run_id`, `stage_key`), (`engagement_id`, `fingerprint`), (`engagement_id`, `status`) |
| `finding_evidence` | `finding_id`, `seq`, `evidence_type`, `ref_id`, `natural_key`, `role`, `amount`, `display` jsonb | index (`finding_id`, `seq`) |
| `finding_event` | `finding_id`, `event_type` (`created`,`carried_forward`,`status_changed`,`comment`,`assigned`,`reconfirmation_required`), `from_status`, `to_status`, `conclusion`, `note`, `actor_id`, `at` | index (`finding_id`, `at`) |
| `suggestion` | `engagement_id`, `audit_run_id` null, `kind` (`ledger_mapping`,`tax_tag`,`finding_lead`,`query_plan`,`draft_text`,`triage_rank`), `target_type`, `target_ref`, `payload` jsonb (the proposed change, in the owning module's schema), `rationale`, `cited_evidence` jsonb, `confidence` numeric(5,4), `provider`, `model_id`, `task_alias`, `prompt_version`, `inputs_digest`, `verifier_status` (`not_required`,`passed`,`failed`), `verifier_report` jsonb, `status` (`pending`,`accepted`,`rejected`,`superseded`,`expired`), `decided_by`, `decided_at`, `decision_note`, `applied_ref` | index (`engagement_id`, `kind`, `status`) |
| `engagement` (extend) | `status` gains `in_audit`, `under_review`, `signed_off` (column already text); add `status_changed_at` | — |

**Purge**: `audit_run.snapshot_id` keeps the default `ON DELETE RESTRICT`. **Do not** add M3 tables
to `cleanup.py::_PURGE_SQL`; M1 only purges snapshots of unfinished jobs, which can never have runs.
The restrict FK makes any future mistake fail loudly instead of deleting audit evidence.
M3's own `audit/cleanup.py` deletes partial outputs of a **failed/cancelled stage** only (findings,
evidence, events of that stage + module `output_tables`), never of completed stages.

## 9. Logic & algorithms

### 9.1 Loading packs and law references
CLI `audit rules load [--path rules/]` and automatic load on API/worker start (idempotent):
law references first, then each pack (validate §5.3 rules → insert pack, params, input definitions
in one transaction). Report: loaded / unchanged / refused (with reason).

### 9.2 Starting a run — `POST /engagements/{id}/audit-runs`
Request: `stages` (list of stage keys), `include_dependencies` (default true), optional
`rule_pack_version` (default latest loaded version of `engagement.rule_pack`).

Gate checks, all evaluated and returned together (409 with a list on failure):
1. Engagement editable (status not `signed_off`/`archived`) — lifecycle guard.
2. M2 readiness: every `blocking` item `ok` (call the service, not HTTP).
3. Active snapshot exists with status `ready`, or `ready_with_warnings` and **every** warning issue
   of its job has a disposition.
4. Rule pack loaded and `supported_fy` covers the engagement FY (else: "Rule pack it1961 v1.0.0
   supports FY 2025-26 only").
5. Stage plan: add missing/stale dependencies when `include_dependencies`; topological sort; cycle →
   500-level configuration error (caught in tests).
6. Each planned stage's `requires` satisfied (mapping version, inputs present, portal files, params
   declared by its rules exist in the pack).
7. No other queued/running run for the engagement (partial unique index; map violation to 409).

Then: freeze pins (resolve params for the FY window → `params_resolved` + digest; copy current
inputs → `inputs_frozen` + digest; `code_version` = `app.__version__` + env `AUDIT_BUILD_SHA`),
create `audit_run` (`queued`) + `audit_run_stage` rows (`pending`), move engagement `active →
in_audit` on the first run, record audit event, enqueue Dramatiq actor `run_audit(audit_run_id)`
(add to `app/worker/tasks.py`; same stub-broker/Windows notes as M1). Return `202 {audit_run_id}`.

### 9.3 Executing a run (worker)
For each stage in `seq` order:
1. If a dependency stage in this run failed → mark `skipped` (reason) and continue.
2. Mark `running`; open a **read-only** session for rules and a separate write session for results.
3. Execute the runner; collect FindingDrafts; validate each (severity enum, evidence types, amounts
   Decimal); persist findings/evidence in bulk (`db/bulk.py`), write `created` events.
4. Carry-forward (§7.2); compute stage checksum (§7.4); mark `completed` with rule stats.
5. On exception: rollback the stage's writes (cleanup helper), mark `failed` with error type only
   (no client data), continue to the next stage.
6. Cancellation: checked between stages (and by long rules via `ctx.check_cancelled()`).
Run status: all completed → `completed`; some failed/skipped → `partial`; none completed → `failed`.
Run checksum computed from completed stages.

### 9.4 "Current" results and staleness — `GET /engagements/{id}/stage-status`
For every registered stage: the **head** = latest *completed* `audit_run_stage` for the engagement.
The head is **stale** when any is true: its run's snapshot ≠ current active snapshot; its
`mapping_version_id` ≠ current approved mapping (once M5 exists); `inputs_digest` ≠ digest of current
inputs restricted to keys the stage's rules declare; a dependency stage has a newer head.
Also report `newer_rule_pack_available`.

**Digest providers (extension point, used by M8, M9, M10, M11)**: some engagement-level data that
rules depend on is not an engagement input (audit adjustments register, portal files, match
decisions, 3CD clause edits). A module registers `@register_digest_provider(name, stages=[...])`
returning a deterministic digest (and a frozen copy/ID list) of that data. At run start the frozen
copies are stored in `inputs_frozen[name]` and digests in `inputs_digest`; staleness reason
`INPUTS_CHANGED` also fires when a provider's current digest differs for the stages it lists. Finding list endpoints default to **head findings**
(`?scope=current`), or a specific run (`?audit_run_id=`).

### 9.5 Engagement lifecycle & edit guard
`active` (setup, data) → `in_audit` (automatic on first run) → `under_review` → `signed_off`
(both set by M12) → `archived`. `reopen` (`signed_off → in_audit`) is an M12 action with a required
note. Guard `assert_engagement_editable(engagement)` raises `ConflictError` in `signed_off`/`archived`;
**every** write service in M2–M13 for engagement-scoped data calls it (M3 adds the calls to the M2
engagement profile and member services). Client-level data (client profile, GST registrations) is
shared across years and is **not** locked by one engagement's sign-off. M2's `has_audit_runs()`
placeholder is now implemented.

### 9.6 Engagement inputs
* Definitions come from the pinned pack (`input_definition`), filtered by the client's constitution.
* `PUT /engagements/{id}/inputs/{key}` validates against the definition (type, enum options, table
  columns, money as strings), appends a new version, flips `is_current`, records audit event.
* `file` type: upload via `POST /engagements/{id}/input-files` (reuses M1 `upload_service` with a
  new optional `kind` argument, `kind = 'input_document'`; **no ingestion is triggered**), then set
  the input's `file_id`. Parsing such files belongs to the owning module.
* M3 ships these cross-cutting definitions (others come with their modules):

| key | type | why |
|---|---|---|
| `materiality.overall` | money | SA 320; used for severity/triage |
| `materiality.performance` | money | SA 320 |
| `materiality.basis_note` | text | documentation |
| `engagement.team` | table (`user_id`, `role`: preparer/reviewer/partner) | SA 230 who-performed / reviewed |

### 9.7 Suggestions (M13 hook)
* Created only by M13 code (or tests) through `suggestion_service.create(...)`.
* Modules register an **applier** per `kind` (`@register_applier("ledger_mapping")` in M5 etc.):
  `validate(payload)` and `apply(db, suggestion, edits) -> applied_ref`. No applier → accept returns 422.
* `POST /suggestions/{id}/accept` (optional `edits` — the human may modify the payload) runs the
  applier inside one transaction, sets `accepted`, `applied_ref`, event in `audit_event`.
  `reject` requires a note. A suggestion whose `verifier_status = failed` cannot be accepted (409).
* Suggestions older than the target's current version are marked `superseded` by the owning module.

### 9.8 Bulk disposition of M1 ingestion issues (closes gap G4)
`POST /ingestion-jobs/{job_id}/issues/bulk-disposition` `{issue_ids? | filter: {severity, code},
disposition, note}` — reuses `issue_service.set_disposition` rules (no waiving blocking issues;
per-issue failures returned in a list). One audit event per call with counts.

### 9.9 Self-test stage (dev/test only)
Pack `selftest` + stage `framework.selftest` with two rules: `SELFTEST.TB_NET_ZERO` (re-checks the
FY trial balance nets to zero from `ledger_period_balance`) and `SELFTEST.LARGE_VOUCHER` (vouchers
above `selftest.large_voucher_threshold`, param scoped `transaction_date`). Registered only when
`AUDIT_ENABLE_SELFTEST=true`. Used by every M3 integration test and by later modules as a template.

### 9.10 Single-LLM-file guard (master C8)
Add `tests/test_llm_boundary.py`: scans `app/` for `import anthropic`, `import openai`,
`from anthropic`, `claude-`, `gpt-` and fails if found outside `app/llm/llm_service.py`.
(The file itself is created in M13; until then the test passes trivially.)

## 10. API endpoints & CLI

Routers: `app/api/audit_runs.py`, `findings.py`, `rule_packs.py`, `engagement_inputs.py`,
`suggestions.py`. All require firm context (M2 `get_current_firm_id`); paged lists use master C9.

| Method | Path | Purpose | Success |
|---|---|---|---|
| GET | `/api/v1/rule-packs` | packs + versions + review status | 200 |
| GET | `/api/v1/rule-packs/{pack_id}/{version}/params?prefix=` | parameters with values, windows, citations, verify status | 200 |
| GET | `/api/v1/rules?stage=&module=` | registered rules (id, version, title, citations, params, review status) | 200 |
| GET | `/api/v1/stages` | stage registry (key, module, title, depends_on, requires) | 200 |
| GET | `/api/v1/law-references?search=&source_type=` | FTS search | 200 |
| GET | `/api/v1/law-references/{ref_id}` | one reference | 200 |
| GET | `/api/v1/engagements/{id}/input-definitions` | applicable definitions | 200 |
| GET | `/api/v1/engagements/{id}/inputs` | current values (+ missing required list per stage) | 200 |
| PUT | `/api/v1/engagements/{id}/inputs/{key}` | `{value, note}` or `{file_id, note}` | 200 |
| GET | `/api/v1/engagements/{id}/inputs/{key}/history` | versions | 200 |
| POST | `/api/v1/engagements/{id}/input-files` | multipart upload for `file` inputs | 201 |
| GET | `/api/v1/engagements/{id}/stage-status` | heads, staleness, counts per stage | 200 |
| POST | `/api/v1/engagements/{id}/audit-runs` | start run | 202 |
| GET | `/api/v1/engagements/{id}/audit-runs` | paged history | 200 |
| GET | `/api/v1/audit-runs/{run_id}` | run + stages + pins summary | 200 |
| POST | `/api/v1/audit-runs/{run_id}/cancel` | request cancel | 202 |
| POST | `/api/v1/audit-runs/{run_id}/reproduce` | re-run with identical pins | 202 |
| GET | `/api/v1/engagements/{id}/findings` | filters: `scope=current|all`, `audit_run_id`, `stage`, `module`, `rule_id`, `severity`, `status`, `conclusion`, `needs_reconfirmation`, `search`, `sort` | 200 |
| GET | `/api/v1/findings/{finding_id}` | finding + evidence (paged `?evidence_offset=`) + events + citations | 200 |
| POST | `/api/v1/findings/{finding_id}/transition` | `{to_status, conclusion?, note?}` | 200 |
| POST | `/api/v1/findings/bulk-transition` | `{finding_ids, to_status, conclusion?, note}` | 200 (per-id results) |
| POST | `/api/v1/findings/{finding_id}/comments` | `{note}` | 201 |
| POST | `/api/v1/findings/{finding_id}/assign` | `{user_id}` | 200 |
| GET | `/api/v1/engagements/{id}/suggestions?kind=&status=` | list | 200 |
| POST | `/api/v1/suggestions/{id}/accept` | `{edits?, note?}` | 200 |
| POST | `/api/v1/suggestions/{id}/reject` | `{note}` | 200 |
| POST | `/api/v1/ingestion-jobs/{job_id}/issues/bulk-disposition` | §9.8 | 200 |
| POST | `/api/v1/engagements/{id}/archive` | lifecycle → archived (not from `in_audit` without note) | 200 |

Errors: 409 gate failure returns `{"detail": "Audit run cannot start", "errors": [{"code":
"READINESS_MEMBERS", "message": "..."}, {"code": "SNAPSHOT_WARNINGS_OPEN", ...}]}`. Codes:
`ENGAGEMENT_LOCKED`, `READINESS_<ITEM_KEY>`, `SNAPSHOT_MISSING`, `SNAPSHOT_WARNINGS_OPEN`,
`RULE_PACK_NOT_LOADED`, `RULE_PACK_FY_UNSUPPORTED`, `STAGE_UNKNOWN`, `STAGE_REQUIREMENT_<KIND>`,
`RUN_IN_PROGRESS`, `INVALID_TRANSITION`, `CONCLUSION_REQUIRED`, `NOTE_REQUIRED`,
`SUGGESTION_VERIFIER_FAILED`, `NO_APPLIER`.

**CLI**: `audit rules load`, `audit rules list`, `audit run start <engagement> --stage <key>...`,
`audit run status <run_id>`, `audit findings <engagement> [--stage] [--status]`,
`audit run reproduce <run_id>`.

## 11. Integration contracts for later modules (how M4–M13 plug in)

A module plan only needs to say:
1. **Stages** it registers (key, depends_on, requires) and its **output tables** (keyed on
   `audit_run_id`) with a `serialize_outputs` function for checksums.
2. **Rules** (rule_id, version, params, inputs, citations, severity logic, natural keys).
3. **Parameter keys** it adds to `rules/packs/it1961/params/<module>.yaml`, with citations.
4. **Input definitions** it adds to `rules/packs/it1961/inputs/<module>.yaml`.
5. **Appliers** for suggestion kinds it owns (M5: `ledger_mapping`, `tax_tag`; M3 core:
   `finding_lead` creates a manual finding).
6. Its API reads results through `stage-status` heads (never "latest run" by timestamp).

Adding a parameter or input definition = **new pack version** (bump `pack.yaml`), never an edit of
a loaded version.

## 12. DO's and DON'Ts (M3-specific)

**DO**
1. Keep rules pure: read via the read-only session, return drafts; the framework writes.
2. Make every serialisation used in checksums canonical (sorted keys, Decimals as strings, no
   UUIDs/timestamps).
3. Validate the pack strictly at load time; fail loudly with file/key/line info.
4. Treat `audit_run` rows and their findings as immutable after completion (only status/conclusion
   via events).
5. Return all gate failures at once with stable codes.
6. Write a `finding_event` for every finding change and an `audit_event` for runs, inputs,
   suggestions and lifecycle changes.

**DON'T**
1. Don't put thresholds, rates, dates or materiality in code — pack params or engagement inputs only.
2. Don't accept YAML floats; don't let rules see floats anywhere.
3. Don't use canonical UUIDs in fingerprints.
4. Don't let rules write to the DB, call the network, or read another engagement's data.
5. Don't run two runs for one engagement concurrently.
6. Don't edit or delete findings of completed runs; don't edit a loaded pack version.
7. Don't auto-conclude a finding (carry-forward copies the auditor's own earlier conclusion and
   forces reconfirmation when the amount changed).
8. Don't add LLM calls here; don't let anything but an applier turn a suggestion into data.
9. Don't add M3 tables to M1's `_PURGE_SQL`.

## 13. Tests

| Layer | Cases |
|---|---|
| Pack loader | valid pack loads; float rejected; missing citation; overlapping windows; gap inside supported FY; same version different checksum refused; same checksum no-op |
| Param resolver | fy vs transaction_date scope; `get` on transaction-scoped key raises; date in gap raises; typed Decimal outputs; served-keys recording |
| Registry | duplicate rule_id; undeclared param access raises; stage cycle detected; dependency inclusion & topological order |
| Gate | each gate failure code individually and combined; readiness integration with M2; warnings-open snapshot; unsupported FY (M1 test FY 2024-25 → `RULE_PACK_FY_UNSUPPORTED` for it1961 v1) |
| Orchestrator (db) | selftest stage end-to-end on `minimal_valid` golden file; failure in one stage → dependents skipped, run `partial`; cancellation between stages; concurrency 409 |
| Determinism | same pins twice → identical checksum; `reproduce` endpoint returns `reproducible: true`; shuffled insertion order still same checksum |
| Fingerprint & carry-forward | re-ingest same data (new snapshot, new UUIDs) → same fingerprints; closed finding carried; amount change → `needs_reconfirmation` + investigating |
| Status model | valid/invalid transitions; conclusion/note requirements; reopen; bulk transition partial failures |
| Staleness | new active snapshot → heads stale; input change on a declared key → stale; undeclared key → not stale |
| Inputs | type validation (money strings, enum, table columns); versioning/history; file input via upload with `kind` |
| Suggestions | fake applier accept/reject; edits applied; verifier-failed blocked; no applier → 422 |
| Lifecycle | first run → `in_audit`; signed_off blocks writes (simulate status) in M2 & M3 services |
| Bulk issue disposition | mixed severities, waiving blocking rejected per-item |
| LLM boundary | grep test passes; a planted `import anthropic` in a temp module under `app/` makes it fail |
| Migration | upgrade/downgrade `0003` on DB with M1+M2 data |

Synthetic data: extend `tests/factories.py` with `make_audit_run`, `make_finding`; add
`tests/golden_files/minimal_valid_fy2025.xml` (same books dated FY 2025-26) so it1961 v1 supports it.

## 14. Task breakdown

| # | Task | Exit criterion |
|---|---|---|
| T1 | `rules/` skeleton, law references (initial set from §4 and §5.4), it1961 v1.0.0 pack + selftest pack; add `pyyaml` | Files lint-clean; every value cited |
| T2 | Migration `0003` + ORM `audit_framework.py` (+ `models/__init__.py`) | upgrade/downgrade OK; `create_all` matches |
| T3 | Pack/law loader + param resolver + CLI `audit rules load/list` | Loader & resolver tests green |
| T4 | Stage/rule registry, rule context (read-only session, population helper, evidence builder) | Registry tests green |
| T5 | Gate checks + run creation + pins freezing + lifecycle transition + Dramatiq actor | Gate tests green; run row created with pins |
| T6 | Orchestrator execution, persistence, checksums, cancellation, partial-output cleanup | Selftest end-to-end; failure/skip tests |
| T7 | Fingerprint + carry-forward + finding status model + events | Carry-forward & transition tests |
| T8 | Stage-status/staleness service | Staleness tests |
| T9 | Engagement inputs (definitions, values, history, file inputs) | Input tests |
| T10 | Suggestions + applier registry + `finding_lead` applier | Suggestion tests |
| T11 | Bulk issue disposition; lifecycle guard wired into M2 services; implement M2 `has_audit_runs` | Tests; M1+M2 suites green |
| T12 | API routers + schemas for all endpoints; CLI run/findings commands | API tests incl. error codes |
| T13 | Reproduce endpoint; LLM-boundary test; README "Audit framework (M3)" + "How to add a stage/rule" guide | Docs + tests |
| T14 | Merge §16 into `FRONTEND_API_CONTRACT.md` (already pre-filled as PLANNED — mark LIVE when shipped) | Contract matches implementation |

## 15. Definition of done & open questions

**Done when**
- [ ] it1961 v1.0.0 and selftest packs load; tampering with a loaded version is refused.
- [ ] A selftest run on an FY 2025-26 snapshot completes, produces findings with evidence, and
      `reproduce` returns `reproducible: true`.
- [ ] Gate refuses runs with exact, combined error codes.
- [ ] Re-ingesting the same books keeps fingerprints; dispositions carry forward correctly.
- [ ] Stage heads and staleness are correct after snapshot / input changes.
- [ ] Suggestions can be accepted/rejected through a registered applier; nothing else writes them.
- [ ] M1, M2, M3 suites green; migration up/down verified.

| # | Open question | Default |
|---|---|---|
| Q1 | Should the it1961 pack also carry FY 2024-25 values (late audits)? | No for v1; add in pack v1.1 if needed |
| Q2 | Who may close `escalated` findings — any user or only reviewer/partner role? | Any user now; M12 restricts to `engagement.team` reviewer/partner |
| Q3 | Default `AUDIT_MAX_EVIDENCE_PER_FINDING` | 1000 |
| Q4 | CBDT extension of the 3CD due date for AY 2026-27 | Keep 30-Sep-2026 `[VERIFY]`; new pack version if extended |

## 16. API additions (merged into `FRONTEND_API_CONTRACT.md` §6A)

Screens enabled: **Audit pipeline board** (stage cards from `stage-status`: not run / running /
current / stale, finding counts by severity, "Run" / "Re-run" buttons, gate errors shown with links
to fix), **Run history** (pins, checksum, reproducible badge), **Findings workbench** (filterable
table; detail drawer with evidence table, citations, event timeline, transition buttons,
comments, bulk actions), **Engagement inputs** form (generated from input definitions),
**Suggestions inbox** (accept/edit/reject; empty until M13), **Rules & law library** (read-only).

Key payloads:

`POST /engagements/{id}/audit-runs` → `{"stages": ["m4.trial_balance"], "include_dependencies": true}`
→ `202 {"audit_run_id": "uuid", "stages_planned": ["m4.trial_balance"]}`

`GET /audit-runs/{id}` →
```
{ "id": "uuid", "engagement_id": "uuid", "status": "running", "snapshot_id": "uuid",
  "mapping_version_id": null, "rule_pack": {"pack_id": "it1961", "version": "1.0.0"},
  "params_digest": "hex", "inputs_digest": "hex", "code_version": "0.3.0+abc123",
  "checksum": null, "reproduces_run_id": null, "reproducible": null,
  "queued_at": "...", "started_at": "...", "finished_at": null,
  "stages": [ {"stage_key": "m4.trial_balance", "seq": 1, "status": "completed", "finding_count": 3,
               "rules_executed": [{"rule_id": "...", "version": "1.0.0", "review_status": "draft", "finding_count": 3}]} ] }
```

`GET /engagements/{id}/stage-status` →
```
{ "stages": [ {"stage_key": "m4.trial_balance", "module": "M4", "title": "Trial balance & tie-outs",
   "depends_on": [], "head": {"audit_run_id": "uuid", "finished_at": "...", "finding_counts": {"high": 0, "medium": 1, "low": 2, "info": 0}},
   "stale": true, "stale_reasons": ["SNAPSHOT_CHANGED"], "running": false, "newer_rule_pack_available": false } ] }
```

Finding (list item) →
```
{ "id": "uuid", "audit_run_id": "uuid", "stage_key": "m6.scrutiny", "module": "M6",
  "rule_id": "M6.CASH.40A3_SINGLE_DAY", "rule_version": "1.0.0", "rule_review_status": "draft",
  "severity": "high", "category": "cash_payment", "title": "Cash payments above the daily limit to one person",
  "detail": "...", "amount": "45000.00", "status": "open", "conclusion": null,
  "needs_reconfirmation": false, "evidence_count": 3, "citations": ["ITA1961:S40A(3)"],
  "population": {"description": "Payment vouchers with cash ledger, FY 2025-26", "count": 812, "amount": "1534000.00"},
  "parameters": {"sec40a3.cash_limit_per_day": "10000.00"} }
```
Evidence item → `{"evidence_type": "voucher", "ref_id": "uuid", "role": "primary", "amount": "15000.00",
"display": {"date": "2025-06-12", "voucher_type": "Payment", "number": "PV-118", "party": "Ramesh Kumar",
"debit": "15000.00", "credit": "0.00", "narration": "Cash paid for labour"}}`

`POST /findings/{id}/transition` → `{"to_status": "closed", "conclusion": "no_exception", "note": "..."}`
Allowed transitions table and statuses/conclusions as in §7.1 (UI shows only valid next actions).

**END OF M3 PLAN**
