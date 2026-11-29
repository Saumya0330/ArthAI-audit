# ArthAI — Master Plan for Modules M2–M13

**Version**: 1.0 · **Status**: Approved for module-by-module detailing · **Owner**: Product/Architecture
**Applies to**: every module built after M1 (`M1_IMPLEMENTATION_PLAN.md`, already implemented)

> **Read this first.** Every module plan (`M2_*.md` … `M13_*.md`) assumes you have read this
> document. When a module plan and this document disagree, **this document wins** unless the module
> plan explicitly says "overrides master §x" and explains why.

---

## 1. What we are building

An audit-support platform for **Indian Chartered Accountants** performing **tax audits under
Section 44AB of the Income-tax Act, 1961** for **non-corporate entities only**:

| In scope (constitution) | PAN 4th character |
|---|---|
| Individual / Proprietorship | `P` |
| Hindu Undivided Family (HUF) | `H` |
| Partnership firm and LLP | `F` |
| Association of Persons (AOP) | `A` |
| Body of Individuals (BOI) | `B` |
| Trust (non-charitable / business trusts — see M2 for 12AB caveat) | `T` |
| Artificial Juridical Person | `J` |
| Local authority / Government (rare; allowed, low priority) | `L`, `G` |
| **Company — OUT OF SCOPE (reject)** | `C` |

The product ends when the auditor has the **documents**: financial statements, workpapers,
Form 3CA/3CB + 3CD data and exports. Filing on the income-tax portal is done by the CA.

Benchmarks: QuickAudit AI (quickauditai.in) and CORAA (coraa.ai). We match their accounting
coverage and differentiate on the **technical** side (agent layer, verifiability, reproducibility).
**Nothing on the accounting/legal side is invented** — it follows ICAI, the Income-tax law and GST law.

### 1.1 The user journey (source: product owner's flow diagram)

```
[1] Enter client PAN (+ GSTINs)  ──►  client profile (manual, validated)          M2
[2] Create engagement (FY) + applicability facts + partners/members              M2
[3] User exports Tally data (XML/JSON) and uploads it                            M1 (done)
[4] Ingestion → snapshot (ready / ready_with_warnings / failed) → activate       M1 (done)
[5] AUDIT PIPELINE (each step runs inside an audit_run — M3)
      a. Opening balances & mathematical extraction (TB, tie-outs)               M4
      b. Ledger classification & mapping (heads + tax tags)                      M5
      c. Transaction scrutiny / math checks                                      M6
      d. Journal entry testing (SA 240)                                          M7
      e. Balance Sheet (vertical) → Statement of Profit & Loss                   M8
      f. GST                                                                     M9
      g. TDS                                                                     M10
      h. Form 3CD (+ 3CA/3CB)                                                    M11
      i. Review, sign-off, export / report                                       M12
[x] Agent layer (suggestions, drafting, verification) — across all steps        M13
```

### 1.2 Confirmed product decisions

| # | Decision | Consequence for coding agents |
|---|---|---|
| U1 | First statutory target is **FY 2025-26 / AY 2026-27 under the IT Act 1961** (Forms 3CA/3CB/3CD). | All thresholds/sections come from the rule pack `it1961` with effective dates. The **Income-tax Act, 2025** (applies to previous years starting 1 April 2026) will be a second rule pack `it2025`. **Never** write code that assumes one Act. |
| U2 | GST and TDS portal data arrives as **user-uploaded files** (GSTR-1/3B/2B, 26AS/AIS). | Parsers sit behind a `PortalSource` interface so an API source can be added later. |
| U3 | PAN/GSTIN lookup is **manual entry + offline validation**. | A `ClientLookupProvider` interface exists with only a `ManualProvider`. No scraping of the GST portal (it is captcha-protected; scraping is not allowed). |
| U4 | **Backend only** for now. | `FRONTEND_API_CONTRACT.md` must let a frontend agent build the UI **without reading code**. Every module plan has an "API additions" section that is merged into it. |
| U5 | Tally connection = **export + upload** (M1 as built). M1 has **no** live Tally connection. | A live connector (Tally XML-over-HTTP, port 9000, local agent) is a deferred optional module whose only output is a file handed to M1's upload API. Nothing downstream may depend on it. |
| U6 | Ground rules come from primary sources; CORAA blogs are secondary. | See §6. Every statutory number carries a citation and `[VERIFY]` until a CA signs it off. |

---

## 2. Module map

| ID | Module | Depends on | Produces (consumed by) | Doc |
|---|---|---|---|---|
| M1 | Tally ingestion + DB storage (**done**) | — | `data_snapshot`, canonical tables, `ledger_period_balance`, `ingestion_issue` (all) | `M1_IMPLEMENTATION_PLAN.md` |
| M2 | Client onboarding: PAN/GSTIN validation, constitution, client profile, engagement facts, partners/members, DQ017 | M1 tables | client profile (M11 Part A), applicability facts (M11), members (M10, M11) | `M2_CLIENT_ONBOARDING.md` |
| M3 | Audit run framework: `audit_run` pinning, `finding` model, rule & parameter registry, law-pack citations, stage orchestrator, `engagement_input`, `suggestion` table | M1, M2 | the spine used by M4–M13 | `M3_AUDIT_RUN_FRAMEWORK.md` |
| M4 | Opening balances & mathematical extraction: TB, ledger account view, drill-down, prior-year closing tie-out, arithmetic checks | M3 | TB / ledger views (M5, M8), findings (M11, M12) | `M4_OPENING_BALANCES_AND_TB.md` |
| M5 | Ledger classification & mapping: FS heads, tax tags, party attributes; versioned; prior-year carry-forward | M4 | `mapping_version` (M6–M11) | `M5_LEDGER_MAPPING.md` |
| M6 | Transaction scrutiny / math checks | M3, M5 | findings (M11, M12) | `M6_TRANSACTION_SCRUTINY.md` |
| M7 | Journal entry testing (SA 240) | M3, M5 | findings (M12) | `M7_JOURNAL_ENTRY_TESTING.md` |
| M8 | Financial statements: vertical Balance Sheet, Statement of P&L, notes, comparatives | M5 | FS line items (M11, M12) | `M8_FINANCIAL_STATEMENTS.md` |
| M9 | GST: portal parsers, reconciliation, 17(5), RCM, Rule 36(4), clause 44 split | M3, M5 | recon results, findings, clause-44 data (M11) | `M9_GST.md` |
| M10 | TDS: section mapping, thresholds, short/non/late deduction & deposit, 40(a)(ia), 26AS/AIS | M3, M5 | findings, clause-34 data (M11) | `M10_TDS.md` |
| M11 | Form 3CD (+3CA/3CB): clause data model and assembly | M6–M10 | clause data (M12) | `M11_FORM_3CD.md` |
| M12 | Review workflow, sign-off, Excel/PDF/JSON exports | M11 | files | `M12_EXPORT_AND_REPORT.md` |
| M13 | Agent layer (mapping, narration, query planner, drafting, verifier, triage, law pack) | hooks in M3/M5/M11 | suggestions only | `M13_AGENT_LAYER.md` |
| — | `FRONTEND_API_CONTRACT.md` — every endpoint, payload, state machine, screen flow | all | frontend agent | updated after each module |
| later | Live Tally connector · PAN/GSTIN vendor provider · GSP/IT-portal API sources · `it2025` rule pack · auth · hardening (RLS, load, backup, retention) | — | — | not yet planned |

**Order of implementation** = order of the table. M2 and M3 can be built in parallel by two agents
(no shared tables), everything else is sequential.

### 2.1 Data flow between modules

```
                      ┌──────────── M2 client / engagement facts / members ───────────┐
                      │                                                               ▼
Tally file ─► M1 ─► data_snapshot (active) ─► M3 audit_run(pins: snapshot, mapping, rule pack, params)
                                                 │
     ┌───────────────┬──────────────┬────────────┼───────────────┬──────────────┐
     ▼               ▼              ▼            ▼               ▼              ▼
  M4 TB &         M5 mapping ─► M6 scrutiny  M7 JET          M8 FS (BS/P&L)  M9 GST / M10 TDS
  opening bal.     (versioned)      │            │               │              │
     └───────────────┴──────► finding (one table, M3) ◄──────────┴──────────────┘
                                         │
                                         ▼
                              M11 Form 3CD clause data ─► M12 review + exports
                 M13 agents read everything (read-only tools) ─► suggestion (human approves)
```

---

## 3. Shared contracts (binding on every module)

### C1 — Snapshot pinning and reproducibility
* Every audit computation (M4 onwards) runs **inside an `audit_run`** (defined in M3) that pins:
  `snapshot_id`, `mapping_version_id` (null until M5 is used), `rule_pack` + `rule_pack_version`,
  the resolved parameter set, a frozen copy of the engagement inputs, and `code_version`
  (`app.__version__` + git SHA if available).
* Same pins ⇒ **identical outputs**. Each run stores an output checksum. A test in every module
  re-runs and compares checksums.
* Outputs are **never updated in place** after a run completes. A new run creates new rows.

### C2 — Which data a module may read
* Only the engagement's **active** snapshot, obtained through `snapshot_service`
  (`app/services/snapshot_service.py`). Never pick "the latest" snapshot by `created_at`.
* A snapshot with status `ready_with_warnings` may not start an `audit_run` until **every warning
  issue has a disposition** (M1 gate rule, `ingestion_issue.disposition`). M3 enforces this.
* **Never parse Tally files or `source_record.payload` outside M1** — except to read fields M1
  stored in `attrs` JSONB or the `company` source record (M2's DQ017 does this, through M1's
  `DQCheck` extension point).
* Default voucher population for all audit tests: `in_period = true AND is_cancelled = false
  AND is_optional = false`. M1's aggregates include optional vouchers (README note 9); **audit
  modules must exclude them** and must state the population in every finding.

### C3 — One finding model
* All exceptions from M4, M6, M7, M9, M10, M11 go into M3's `finding` table. No module creates
  its own "exceptions" table.
* A finding carries: `audit_run_id`, `module`, `rule_id`, `rule_version`, `parameters` (as used),
  `population` (description + count + amount), `severity` (`high|medium|low|info`), `title`,
  `detail`, `amount`, evidence links (`finding_evidence` rows → `voucher`, `voucher_line`, `ledger`,
  `source_record`, portal rows), `status` and the auditor's `conclusion`.
* Status flow (defined in M3 §7.1): `open → investigating → closed`, with `escalated` as a side
  state and reopen allowed; closing requires a `conclusion` of `no_exception`,
  `exception_reportable` or `exception_not_reportable`. A stable `fingerprint` (snapshot-independent
  natural keys) carries the auditor's earlier conclusion into later runs.
* **A finding is a lead, never a conclusion.** Text must say "requires auditor review", never
  "is disallowed" / "is fraud" / "is non-compliant". The auditor concludes.

### C4 — Rules, thresholds, rates, dates
* Every threshold, rate, section number, due date and limit lives in a **versioned, effective-dated
  parameter pack** (M3 registry), each value with a **citation** (Act/Rule/Notification/Circular +
  paragraph). Examples: 40A(3) cash limit, 269ST limit, TDS thresholds, 44AB turnover limits,
  43B(h) MSME payment days.
* **Never hard-code** these in Python. Code reads `params.get("sec_40A3.cash_limit_per_day")`
  (illustrative) for the engagement's FY.
* Rule logic (the algorithm) lives in code with a `rule_id` and semantic `version`. Changing logic
  bumps the version. Each rule has **CA-reviewed test cases** before it ships (v0.1 principle 5).

### C5 — Money and numbers
* `Decimal` in Python, `NUMERIC(18,2)` for money, `NUMERIC(18,4)` for quantity/rates/percentages.
  **No floats, ever** — including in JSON responses: serialize money as **strings** (`"1234.50"`).
* Separate `debit` / `credit` columns, never one signed column (M1 convention).
* Rounding: only at presentation, `ROUND_HALF_UP` to 2 dp, unless a rule pack says otherwise
  (e.g. Sec 288A/288B rounding to nearest ₹10 for income/tax — applies only where the rule says).

### C6 — Code layering (inherited from M1, enforced)
* `api/` (HTTP only) → `services/` (business logic, transactions) → domain packages
  (`ingestion/`, `quality/`, and new ones like `onboarding/`, `audit/`, `mapping/` …) → `models/`.
* `schemas/` = Pydantic I/O only. No ORM queries in schemas, no business logic in routers.
* Errors: raise `NotFoundError`, `ConflictError`, `InvalidRequestError`, … from
  `app/services/errors.py`; the global handler in `app/main.py` returns `{"detail": "<message>"}`.
* Routers are registered with **one `include_router` line** in `app/api/router.py`.
* Audit trail: every state change calls `services/audit_service.record_audit(...)` with IDs only.
* New ORM models are imported in `app/models/__init__.py` (tests build the schema with
  `Base.metadata.create_all`, so **ORM models must match the Alembic migration exactly**).
* Migrations: one Alembic revision per module, numbered sequentially (`0002_m2_client_onboarding`,
  `0003_m3_audit_framework`, …), `down_revision` = previous. Upgrade **and** downgrade must work.
* Any new table keyed on `snapshot_id` (directly or via a parent) must be added to
  `app/ingestion/cleanup.py::_PURGE_SQL` in child-before-parent order, or snapshot purge breaks.
  Tables keyed on `audit_run_id` are purged by M3's own purge helper, not M1's.

### C7 — Tenancy and identity
* `firm_id` on every new top-level table; every service query filters by the caller's firm.
* Identity remains the placeholder `get_current_user_id` (`X-User-Id` header) in
  `app/dependencies.py`. M2 adds `get_current_firm_id` (see M2 §7.1). Real auth is a later module;
  do not build login/JWT now.

### C8 — The LLM boundary (applies to M13 and any AI feature)
* An LLM may **suggest** (ledger mapping, tax tag, query plan, narration lead, draft text).
  It may **never** produce a number, a flag, or a status that becomes data without human approval.
* LLM output is written **only** to M3's `suggestion` table (with model ID, prompt version,
  inputs digest, rationale, cited evidence IDs). A human `accept`s → the owning module applies it
  through its normal service, creating normal versioned data.
* **Single LLM service file — the only place that knows about models and providers.**
  `app/llm/llm_service.py` is the **one and only** module that:
  - imports a provider SDK (e.g. `anthropic`), holds API keys (read from settings/env), and makes
    network calls to any LLM;
  - defines the **model registry**: a table mapping a *task alias* to provider + model ID + default
    parameters (effort, max output tokens, timeout, output schema), e.g. `mapping_suggest`,
    `narration_leads`, `query_plan`, `clause_draft`, `verifier`, `triage`, `py_ledger_link`,
    `law_answer` (full spec in `M13_AGENT_LAYER.md` §3). Each alias can be
    overridden by env (`AUDIT_LLM_MODEL__<ALIAS>`; global default `AUDIT_LLM_DEFAULT_MODEL`), so
    **swapping a model = changing one registry entry or one env var, never touching callers**;
  - exposes a small, provider-neutral API that everything else imports, e.g.
    `complete(task, messages, *, schema=None) -> LLMResult` (text or JSON validated against a
    Pydantic schema), plus `is_enabled(firm_id)`; `LLMResult` carries `text/json`, `model_id`,
    `provider`, `usage`, `latency_ms`, `request_id`;
  - handles retries/back-off, timeouts, structured-output parsing, token/usage logging (counts and
    IDs only, no content), and a **fake provider** for tests (`AUDIT_LLM_PROVIDER=fake`).
  - Default provider: Anthropic Claude; default model = latest Claude model ID set in the registry.
* **No other file** may import a provider SDK, hard-code a model ID, or call an LLM HTTP endpoint.
  Agents (M13) and any module import `from app.llm.llm_service import complete`. Prompt templates
  live separately in `app/llm/prompts/` (versioned files), but are passed *into* the service.
  A CI check (simple grep test) fails the build if `anthropic`/`openai`/model-ID strings appear
  outside `app/llm/llm_service.py`.
* No client PII in prompts beyond what the task requires; `is_enabled(firm_id)` gates every call on
  a firm-level "AI features enabled" setting (default **off**).
* Every LLM-drafted text passes the **verifier** (M13): every number/date/section/party in the text
  must match a cited finding or law-pack entry, else the draft is rejected.

### C9 — API conventions
* Prefix `/api/v1`. JSON. UUIDs as strings. Dates `YYYY-MM-DD`. Money as decimal strings.
* List endpoints: `?limit=` (default 50, max 500) and `?offset=`; response
  `{ "items": [...], "total": n, "limit": l, "offset": o }` for **new** endpoints (M1's existing
  list endpoints return bare arrays — leave them, document both in the frontend contract).
* Long-running work (ingestion, audit runs, exports) = `202 Accepted` + job/run ID + polling GET.
* Every module plan ends with **"API additions"** in a fixed table format, merged into
  `FRONTEND_API_CONTRACT.md`.

### C10 — Logging, privacy, security
* No client data (names, PANs, amounts, narrations) in logs — IDs and counts only (M1 rule).
* PAN/GSTIN are personal/business identifiers: store as given (upper-cased), never log them, mask
  in audit-event detail (`ABCPX****F`).
* Uploaded portal files are stored like Tally files: immutable, sha256-addressed (`FileStore`).

---

## 4. Global DO's and DON'Ts (every coding agent, every module)

### DO
1. Read this document, the module plan, and the listed M1 files before writing code.
2. Follow the module's task order; finish a task **with its tests** before starting the next.
3. Reuse M1 utilities: `normalize_name_key`, `parse_tally_boolean` (`ingestion/normalizers.py`),
   `record_audit`, `db/bulk.py` multi-row insert helpers, `FileStore`, error classes.
4. Put every threshold/rate/date in the rule pack with a citation (C4).
5. Store lineage for every computed value (snapshot, rule, version, evidence rows).
6. Write golden-file tests with **hand-computed expected values** for every rule.
7. Keep money as `Decimal` end-to-end and serialize as strings.
8. Mark anything legal you are not certain about as `[VERIFY]` in code comments and the rule pack,
   and list it in the module's open-questions section. Ask rather than guess.
9. Keep API responses stable and documented in the module's "API additions".
10. Make every operation idempotent or explicitly versioned (re-running never duplicates rows).

### DON'T
1. **Don't use floats** for money, quantities, rates or percentages.
2. **Don't silently fix data.** Odd signs, missing PANs, mismatches → findings/issues, not corrections.
3. **Don't delete or update canonical (M1) rows.** They are immutable per snapshot.
4. **Don't read a non-active snapshot** for audit work, and don't run on a snapshot with
   un-dispositioned warnings.
5. **Don't hard-code** thresholds, rates, section numbers, due dates or form clause numbers.
6. **Don't let an LLM compute** numbers or write data directly (C8). **Don't import an LLM SDK,
   hard-code a model ID or call an LLM endpoint anywhere except `app/llm/llm_service.py`.**
7. **Don't conclude** on the auditor's behalf ("disallowed", "fraud", "violation") — say
   "exception for review".
8. **Don't put business logic in routers** or ORM queries in schemas.
9. **Don't edit M1 core files** unless the module plan lists the exact change (allowed extension
   points: `quality/checks.py` + `quality/codes.py` for new DQ codes, `api/router.py`,
   `models/__init__.py`, `ingestion/cleanup.py::_PURGE_SQL`, `dependencies.py`).
10. **Don't log client data.** Don't commit real client files; synthetic or consented data only.
11. **Don't scrape** government portals or bypass captchas.
12. **Don't add infrastructure** (vector DB, search cluster, microservices, new queues) unless the
    module plan says so (v0.1 principle 7). Postgres full-text search before any vector DB.
13. **Don't treat CORAA/QuickAudit blog text as law.** Cite the Act/Rule/ICAI text.

---

## 5. Domain primer for coding agents (read once)

| Term | Meaning in this product |
|---|---|
| FY / previous year | 1 April – 31 March. FY 2025-26 = 01-04-2025 to 31-03-2026. A new business's first previous year starts on its set-up date but still ends 31 March (Sec 3). |
| AY | Assessment year = the year after the FY. FY 2025-26 → AY 2026-27. |
| Tax audit | Audit u/s 44AB; report in **Form 3CA** (accounts already audited under another law, e.g. LLP Act) or **Form 3CB** (otherwise), each with the **Form 3CD** statement of particulars. `[VERIFY]` Rule 6G. |
| Form 3CD clause | One item of particulars (e.g. clause 21 inadmissible amounts, clause 26 Sec 43B, clause 34 TDS, clause 44 GST break-up). Clause numbering is version-specific → rule pack. |
| Ledger / group | Tally account / Tally account folder. Groups form a tree ending in 15 reserved primary groups (`ingestion/tally_defaults.py`). |
| Voucher | A Tally transaction (Sales, Purchase, Payment, Receipt, Contra, Journal, Credit/Debit Note…), with debit/credit lines (`voucher_line`). |
| TB | Trial balance: every ledger's opening, debits, credits, closing. Must net to zero. |
| FS head | A line of the financial statements (ICAI non-corporate format), e.g. "Trade payables — MSME", "Finance costs". |
| Tax tag | A label on a ledger saying which law applies (e.g. `tds:194J`, `sec:43B`, `cash`, `capital`). Set by M5. |
| Mapping | Ledger → FS head + tax tags + party attributes (M5). |
| Finding | An exception/lead produced by a rule (C3). |
| Workpaper | Audit documentation per SA 230 (M12). |
| Disposition | The auditor's recorded decision on an issue/finding. |
| GSTR-1 / 3B / 2B | GST outward-supply return / summary return with tax payment / auto-drafted ITC statement. |
| 26AS / AIS | Annual tax credit statement / Annual Information Statement from the IT portal. |
| MSME (43B(h)) | Payments due to micro/small enterprises allowed only when paid within MSMED Act Sec 15 time limits. `[VERIFY]` |

---

## 6. Sources of truth (grounding)

Priority order — a lower source never overrides a higher one:

1. **Statute & subordinate law**: Income-tax Act 1961 + Income-tax Rules 1962 (Rule 6G, Forms
   3CA/3CB/3CD), Finance Acts (esp. Finance Act 2025 for FY 2025-26 thresholds), CBDT
   notifications/circulars; CGST Act 2017 + CGST Rules 2017, CBIC notifications/circulars;
   MSMED Act 2006 (Sec 15, 16, 22). For the later `it2025` pack: Income-tax Act 2025 and its Rules.
2. **ICAI pronouncements**: Guidance Note on Tax Audit u/s 44AB (latest revision applicable to the
   AY), Guidance Note on Financial Statements of Non-Corporate Entities (applicable from FY
   2024-25 `[VERIFY]`), Accounting Standards (AS) for non-company entities, Standards on Auditing
   (SA 230, 240, 315, 320, 500, 520, 530, 580).
3. **Official utilities/schemas**: income-tax e-filing utility schema for Form 3CD, GST portal
   JSON formats for GSTR-1/2B/3B, TRACES/AIS formats.
4. **Secondary (explanatory only)**: CORAA blogs (coraa.ai), QuickAudit guides, ICAI journal
   articles. Use them to understand practice and to find edge cases, then cite (1)–(3).

Each module plan has a **"Legal & professional grounding"** section listing the exact provisions
it relies on, each marked `[VERIFY]` until the CA reviewer signs off (v0.1 decision D3).

---

## 7. Template every module plan follows

1. **Purpose & position in the flow**
2. **Scope / non-goals**
3. **Inputs** (exact M1/M2/… tables, services) and **outputs** (who consumes them)
4. **Legal & professional grounding** (provisions, ICAI paras, CORAA references, `[VERIFY]` list)
5. **Data model** (tables/columns in table form, constraints, indexes, purge order) — prose, no full DDL
6. **Logic & algorithms** (numbered steps, edge cases, worked examples)
7. **API endpoints & CLI**
8. **Integration contracts & extension points** (including M13 agent hooks)
9. **Module-specific DO's and DON'Ts**
10. **Tests** (unit, golden, property, integration) and synthetic-data additions
11. **Task breakdown** (ordered, each with exit criterion, sized for one agent session)
12. **Definition of done & open questions**
13. **API additions** (merged into `FRONTEND_API_CONTRACT.md`)

---

## 8. The agent layer — the innovation (detailed in M13)

Principle: **deterministic core, agentic shell.** Rules compute; agents assist humans around the
rules. Every agent uses read-only typed tools over the pinned snapshot and writes only to
`suggestion`. Every agent reaches the model **only** through `app/llm/llm_service.py` using its
task alias (C8), so models can be swapped per task without code changes.

| Agent | What it does | Hook reserved in |
|---|---|---|
| Mapping agent | Suggests FS head + tax tags for unmapped ledgers using name, group path, counterpart ledgers, narrations, posting rhythm; learns from the **same firm's** approved mappings (retrieval, no fine-tuning, no cross-firm data). | M5 |
| Narration-intelligence agent | Reads narrations to raise leads rules can't see (cash loan from relative, capital item booked as repairs, personal expense). Output = suggestion to create a finding. | M3, M6 |
| Query planner | Plain-English question → structured query plan → validator (allow-list, read-only, row limit, snapshot pinned) → execute → answer citing rows; plan stored. | M3 (tools), M13 |
| Clause-drafting agent | Drafts remarks for judgement clauses of 3CD and finding observations from computed findings. | M11 |
| **Verifier agent** | Independent pass over every drafted text: extracts each number/date/section/party and checks it against cited findings / law pack; rejects anything uncited or mismatched. | M13 (used by M11, M12) |
| Triage agent | Groups duplicate findings and ranks by materiality/risk so the CA reviews a short list first. Advisory ordering only. | M3 |
| Law pack | Curated, versioned, cited legal snippets (Act, Rules, ICAI GN; CORAA as secondary) searched with Postgres full-text search. | M3 (citations), M13 |

---

## 9. Verification of this planning set

* Each module plan is checked against §7; every input names a real table/service from M1 or an
  earlier plan, and every output names its consumer.
* Table and column names used in a later plan must match the plan that defines them.
* Every statutory figure has a citation and `[VERIFY]` or CA sign-off.
* `FRONTEND_API_CONTRACT.md` endpoints match the module plans' "API additions".

**END OF MASTER PLAN**
