# Module M13 — Agent Layer (LLM Service, Agents, Verifier, Law Pack)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M3 (suggestions, law references), M4 (explorer helpers), M5/M8/M11 appliers
**Read first**: `00_MASTER_PLAN.md` **C8 (LLM boundary)** and §8, `M3_AUDIT_RUN_FRAMEWORK.md` §9.7 (suggestions), `M5_LEDGER_MAPPING.md` §9, `M11_FORM_3CD.md` §8
**Migration**: `0013_m13_agents` (down_revision `0012`)

---

## 1. Purpose & principle

The product's technical innovation: **a deterministic core with an agentic shell**. Rules compute
every number and flag (M3–M11). Agents help the auditor **around** the rules — they propose
mappings, surface leads hidden in narrations, answer questions over the books with stored, validated
query plans, draft remarks, and rank work — and an independent **verifier** checks every drafted
sentence against the evidence before a human can accept it.

Hard boundary (master C8), restated because everything in M13 depends on it:
1. Agents **read** through typed, read-only tools pinned to one engagement and snapshot/run.
2. Agents **write only** to `suggestion` (M3). A human accepts; the owning module's applier turns it
   into normal versioned data (draft mapping entry, proposed adjustment, clause edit, manual finding).
3. Agents **never** produce numbers that become data, never change statuses or conclusions, never
   approve, never call external services other than the LLM provider through `llm_service`.
4. **All** model selection, provider SDK imports and API calls live in **one file:
   `app/llm/llm_service.py`**. Nothing else may import a provider SDK or name a model ID (CI guard from
   M3 §9.10).
5. AI features are **off by default per firm**; the firm admin enables them.

## 2. Scope / non-goals

**In scope**: `app/llm/llm_service.py` (+ `app/llm/prompts/`), the tool layer, seven agents (§6),
the verifier, law-pack retrieval, LLM call logging and budgets, evaluation harness, firm settings,
API endpoints.
**Non-goals**: autonomous multi-step agents that act without review; fine-tuning; vector databases
(Postgres full-text first — v0.1 principle 7); cross-firm learning; chat about anything outside the
engagement; Managed Agents hosting (not needed — all agents here are bounded single calls or short
tool loops we host).

## 3. The LLM service file — `app/llm/llm_service.py`

The single module that knows about providers and models. Everything else imports from it.

### 3.1 Responsibilities
| Concern | Behaviour |
|---|---|
| **Model registry** | A table `TASK_MODELS` mapping **task alias → provider, model ID, effort, max output tokens, timeout, structured-output schema name**. Aliases: `mapping_suggest`, `narration_leads`, `query_plan`, `clause_draft`, `verifier`, `triage`, `py_ledger_link`, `law_answer`. Default model for **every** alias: `claude-opus-5-5` (current default Claude model). |
| **Swapping models** | Change one registry entry, or set env `AUDIT_LLM_MODEL__<ALIAS>` (e.g. `AUDIT_LLM_MODEL__TRIAGE=claude-haiku-5-5`), or the global `AUDIT_LLM_DEFAULT_MODEL`. Callers never change. The firm may later choose cheaper models per alias after measuring with the eval harness (§9) — that is a product decision, not a code change. |
| **Provider abstraction** | `AUDIT_LLM_PROVIDER` = `anthropic` (default) \| `fake` (tests, deterministic canned responses keyed by prompt-version + input digest). A future provider is another adapter **inside this file**. |
| **Public API** | `complete(task, *, system, messages, schema=None, firm_id, engagement_id, purpose) -> LLMResult` and `is_enabled(firm_id) -> bool`. `LLMResult`: `text` or validated `data` (Pydantic object when `schema` given), `model_id`, `provider`, `usage` (input/output/cache tokens), `latency_ms`, `request_id`, `stop_reason`, `fallback_used`. |
| **Structured output** | When `schema` is given, use the API's structured outputs (JSON schema from the Pydantic model; Anthropic SDK `messages.parse` / `output_config.format`) and validate again locally; invalid → one retry, then `LLMOutputError`. **Do not** rely on forced `tool_choice` (not supported on current models). |
| **Thinking & effort** | Adaptive thinking (default on current models); set `output_config.effort` explicitly per alias (e.g. `high` for `verifier`/`clause_draft`, `medium` for `mapping_suggest`, `low` for `triage`) — tuned with the eval harness. Never send `temperature`/`top_p` (rejected on current API versions). |
| **Refusals** | Always check `stop_reason` before reading content. Enable the API's **server-side refusal fallback** by default for the Opus 5.5 aliases (beta `server-side-fallback-2026-07-01`, `fallbacks: "default"`); record `fallback_used`. A refusal that still stands → `LLMRefusal` → the agent records "no suggestion" (never retries with altered prompts). |
| **Reliability** | SDK retries for 429/5xx (max 2) + our timeout per alias; stream for large outputs; idempotency by `(task, prompt_version, inputs_digest)` cache (§3.3). |
| **Prompt caching** | Stable prefix first (system prompt + tool definitions + law-pack snippets), volatile engagement data last; `cache_control` on the stable prefix. Never put timestamps/IDs in the system prompt. |
| **Bulk** | `complete_batch(task, items)` uses the Message Batches API (50% cost) for non-interactive bulk work (e.g. mapping suggestions for 2,000 ledgers); results keyed by `custom_id`, never by position. |
| **Privacy** | `redact()` helper applied by callers' context builders: PAN/GSTIN masked (`ABCPX****F`) unless the task needs them (verifier gets the masked forms too); no client addresses, phone numbers, emails. Firm setting `ai.allow_party_names` (default true — names are needed for narration understanding). Data-residency and retention settings documented for the firm admin `[VERIFY provider options]`. |
| **Logging** | Insert one `llm_call` row per request: alias, provider, model, prompt version, inputs digest, token usage, cost estimate (price table in this file), latency, stop reason, request id, firm/engagement ids, purpose. **No prompt or completion content** unless firm setting `ai.debug_capture` is on (off by default; content then encrypted at rest and auto-deleted after 7 days). |
| **Budgets** | Per-firm monthly token/cost budget (`firm_ai_settings`); `complete` refuses with `LLMBudgetExceeded` beyond it; per-engagement soft cap warning. |

### 3.2 Prompts — `app/llm/prompts/<alias>/<version>.md`
Versioned text files with a header (alias, version, output schema name, changelog). Prompt changes =
new version; `prompt_version` is stored on every suggestion and `llm_call`. Prompts are
**instructions + output contract**, never examples containing real client data.

### 3.3 Determinism & caching
Agents produce suggestions; repeated identical requests (same alias, prompt version, inputs digest)
return the cached suggestion set instead of calling the model again (table `llm_result_cache`,
firm-scoped). This keeps reviews stable and costs low.

## 4. Tool layer (read-only) — `app/agents/tools/`

Typed Python functions (Pydantic in/out) that wrap existing services — **not** HTTP calls and not
raw SQL from the model. Every tool takes an `AgentContext` (firm, engagement, snapshot, run head,
mapping version) and enforces scoping and row limits (default 200 rows, truncated flag).

| Tool | Wraps |
|---|---|
| `get_ledger(ledger_key)`, `search_ledgers(text, group, nature)` | M4 explorer |
| `ledger_statement(ledger_key, from, to, limit)` | M4 explorer |
| `get_voucher(voucher_key)`, `search_vouchers(filters)` | M4 explorer |
| `tb_lines(filters)` | M4 run output |
| `mapping_of(ledger_key)`, `ledgers_with_tag(tag)` | M5 `ctx.mapping` |
| `findings(filters)`, `finding_detail(id)` | M3 |
| `clause_view(clause)` | M11 |
| `law_search(query, source_types)`, `law_get(ref_id)` | §7 law pack |
| `firm_mapping_examples(ledger_name, group_path, k)` | approved mapping entries of **this firm's** other engagements (retrieval for few-shot context; names only, no amounts) — only if firm setting `ai.use_firm_history` is on |

## 5. Suggestion lifecycle (uses M3 tables)

`agent run` → candidate outputs (schema-validated) → **verifier** (§6.5, for text outputs and
evidence-citing leads) → `suggestion` rows (`pending`, `verifier_status`) → UI inbox → human
`accept` (optionally edited) / `reject` → applier in the owning module. Every agent run is recorded in
`agent_run` (alias, trigger, scope, counts, llm_call ids, status). Suggestions become `superseded`
when their target changes (owning module) and `expired` after the engagement is signed off.

## 6. Agents

All agents: bounded inputs, one model call (or a short, capped tool loop ≤ 6 steps for the query
planner), structured output schema, citations to evidence ids, confidence, rationale ≤ 3 sentences.

### 6.1 Mapping agent (`mapping_suggest`) → kinds `ledger_mapping`, `tax_tag`, `party_attribute`
* **When**: on demand from the mapping workbench ("Suggest for unmapped / needs review"), or batched
  after a draft is created (firm setting).
* **Input per ledger**: name, group path, nature, closing & movement magnitude buckets (not exact
  amounts), top counter-ledgers (names + heads), 5 sample narrations (redacted), posting rhythm
  (monthly/irregular), voucher types used; allowed heads (filtered by nature) and tags (taxonomy +
  pack, with descriptions); optional firm examples (§4).
* **Output**: head, sub-head, tags, party attributes (never `msme_status` other than `unknown`),
  confidence, rationale, evidence (voucher keys used).
* **Guards**: codes must exist in the pinned taxonomy/pack (validated before storing); nature
  compatibility (M5 §6.5); suggestions only for draft versions; MSME/related-party suggestions always
  `needs_review` on apply.

### 6.2 Narration-intelligence agent (`narration_leads`) → kind `finding_lead`
* **When**: after `m6.scrutiny` completes (firm setting) or on demand per ledger/head.
* **Input**: batches of vouchers (date, type, amount bucket, ledgers, narration — redacted) for P&L
  heads and loans/capital; the M6 keyword findings already raised (to avoid duplicates).
* **Output**: leads with category (`personal_expense`, `capital_in_revenue`, `cash_loan`,
  `related_party_payment`, `income_not_in_revenue`, `other`), voucher keys, one-sentence reason.
* **Apply**: M3 `finding_lead` applier creates a **manual finding** (`rule_id = AI.NARRATION.<category>`,
  severity `low`, `rule_review_status = draft`) linked to the suggestion; numbers in the finding come
  from the vouchers (computed by the applier), never from the model.

### 6.3 Query planner (`query_plan`) → kind `query_plan` (+ answer)
* **Purpose**: "Show me all cash payments above ₹50,000 to parties without PAN in Q4" etc.
* **Flow**: question → model produces a **query plan** in a fixed JSON grammar (entity: vouchers |
  voucher_lines | ledgers | tb_lines | findings; filters from an allow-list of fields and operators;
  group-by from an allow-list; aggregates sum/count/min/max; sort; limit ≤ 500) → **validator**
  (grammar, allow-lists, engagement scoping, snapshot/run pinned, row limit) → executor translates
  the plan into SQLAlchemy over the same helpers as M4 explorer (read-only session) → rows → optional
  model call to summarise **only** using the returned rows, with row citations; numbers in the summary
  must pass the verifier.
* **Storage**: `query_plan` table (question, plan JSON, validator result, execution stats, result
  digest, actor). Plans can be saved as "custom reports" and re-run deterministically **without** the
  model.
* **Never** free-form SQL from the model.

### 6.4 Clause-drafting agent (`clause_draft`) → kind `draft_text`
* **Targets**: M11 clause remarks, 3CA/3CB observations, M8 accounting-policy notes, finding
  observations.
* **Input**: the clause/finding data (values, statuses, lineage), relevant law-pack snippets (§7),
  firm style guide (firm setting text).
* **Output**: draft text + **claims list** (each claim: text span, type `amount|date|section|party|
  count|percentage`, value, cited source id).
* Always passes through the verifier; failed drafts are stored with `verifier_status = failed` and
  cannot be accepted.

### 6.5 Verifier (`verifier`) — the key safeguard
Two layers, both must pass:
1. **Deterministic check** (no model): extract every number, date, PAN-like token, section reference
   (regex for `Sec(tion)? \d+[A-Z]*(\(\w+\))*`, clause refs), and party name from the draft; each must
   equal a value in the cited sources (findings, clause values, statement lines, law-pack entries) —
   numbers compared as Decimals after normalising Indian grouping and ₹/Rs; dates in any common
   format; party names by normalized key. Any unmatched token → `failed` with the list.
2. **Model check** (`verifier` alias, separate prompt, sees only the draft + cited sources, not the
   drafting prompt): judges whether each sentence is supported, whether it concludes on the auditor's
   behalf (forbidden phrases: "is disallowed", "is fraudulent", "violates" → must be phrased as
   observations), and whether any statement lacks a source. Output schema: per-sentence
   `supported | unsupported | conclusory` + reason.
`verifier_report` stored on the suggestion. Pass = deterministic all-matched **and** no
`unsupported`/`conclusory` sentences.

### 6.6 Triage agent (`triage`) → kind `triage_rank`
* Groups near-duplicate findings (same rule family, same party, same root cause) and proposes a review
  order using amount vs materiality, severity, rule precision metrics (M6 §8), attributes (M7).
* Output: groups + ordered finding ids + one-line reason each. Applying stores a **review order**
  (view preference), never changes severities or statuses.

### 6.7 PY ledger-link agent (`py_ledger_link`) → kind `py_ledger_link`
Proposes PY↔CY links for unlinked ledgers (M4 §7.4) with reasons (rename patterns, same group, similar
balances). Applier appends to `prior_year.ledger_links` input (M4 §11).

## 7. Law pack retrieval

* Source: M3 `law_reference` rows (Act, Rules, notifications, circulars, ICAI GN, SAs; CORAA blogs as
  `secondary`, authority level 4) with our **short summaries** and citations — not full copyrighted
  texts unless licensed/public (statutes and notifications are public; ICAI GN text: store summaries +
  paragraph references `[VERIFY licensing]`).
* Search: Postgres full-text (`search_tsv`) with ranking boosted by authority level and effective date
  overlap with the engagement FY. No vector DB until measured recall is insufficient.
* Used by: clause drafting (snippets in context), verifier (section claims must map to a
  `law_reference`), "Ask the law pack" (`law_answer` alias): answers only from retrieved entries with
  citations; if nothing relevant is retrieved, it says so.
* Maintenance: `rules/law/*.yaml` versioned with the packs; a quarterly review task (CA) for new
  notifications/circulars.

## 8. Data model

| Table | Notes |
|---|---|
| `firm_ai_settings` | `firm_id`, `enabled` (default false), `use_firm_history`, `allow_party_names`, `debug_capture`, `monthly_budget_usd`, `style_guide`, per-alias enable flags |
| `llm_call` | per request (§3.1 Logging); no content by default |
| `llm_result_cache` | `firm_id`, `task`, `prompt_version`, `inputs_digest`, `result` jsonb, `created_at` |
| `agent_run` | `firm_id`, `engagement_id`, `alias`, `trigger`, `scope` jsonb, `status`, `suggestion_count`, `llm_call_ids`, timestamps |
| `query_plan` | §6.3 |
| `suggestion` | M3 table (no change) |

## 9. Evaluation harness — `tests/evals/` (+ CLI `audit eval <alias>`)

* **Golden sets** per alias built from synthetic companies and CA-reviewed examples: mapping (ledger →
  expected head/tags), narration leads (labelled vouchers), query plans (question → expected plan /
  rows), drafting (inputs → acceptable drafts + forbidden content), verifier (drafts with planted
  wrong numbers/sections must fail; correct drafts must pass).
* **Metrics**: mapping head accuracy and tag F1; lead precision/recall; plan validity rate and result
  equality; verifier catch rate on planted errors (target 100% for deterministic layer) and false
  rejection rate; cost and latency per item.
* **Production signals**: suggestion acceptance rate, edit distance on accepted drafts, verifier
  failure rate — per alias and model (from `suggestion` + `llm_call`).
* Every model or prompt change runs the eval before release; results stored under
  `tests/evals/results/<alias>/<date>.json`. Running evals spends real money — gated behind an explicit
  CLI flag and budget.

## 10. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET/PUT | `/api/v1/firm/ai-settings` | Firm AI settings (admin) |
| POST | `/api/v1/engagements/{id}/agents/{alias}/run` | Start an agent run `{scope}` → 202 `{agent_run_id}` (403 if AI disabled) |
| GET | `/api/v1/agent-runs/{id}` | Status, counts, cost |
| POST | `/api/v1/engagements/{id}/ask` | Query planner: `{question}` → `{plan, validation, rows, summary?, verifier_report?}` |
| GET/POST | `/api/v1/engagements/{id}/saved-queries` · `POST /saved-queries/{id}/run` | Saved plans (no model on re-run) |
| POST | `/api/v1/law/ask` | Law-pack answer with citations |
| GET | `/api/v1/firm/ai-usage?from=&to=` | Usage & cost by alias/model |

Suggestions are reviewed via M3 endpoints (`/engagements/{id}/suggestions`, accept/reject).

## 11. DO's and DON'Ts

**DO**
1. Route every model call through `llm_service.complete`/`complete_batch` with a task alias.
2. Validate every model output against its schema and the pinned code lists before storing.
3. Run the verifier on every text output; store its report.
4. Redact identifiers; send the minimum context; log usage, not content.
5. Make agents idempotent via the result cache; record prompt versions.
6. Measure with the eval harness before changing models, prompts or effort.

**DON'T**
1. Don't import `anthropic` (or any provider SDK) or write a model ID outside `app/llm/llm_service.py`.
2. Don't let an agent write anything but suggestions; don't let it accept/approve/close.
3. Don't execute model-written SQL or code.
4. Don't put real client data in prompt files, tests or eval sets (synthetic/consented only).
5. Don't auto-retry refusals with modified prompts; don't hide failures — record them.
6. Don't enable AI for a firm by default.

## 12. Tests

`llm_service`: registry overrides via env, fake provider determinism, schema validation & retry,
refusal handling, budget enforcement, logging without content, redaction. Tool layer: scoping (other
engagement → error), row limits, read-only session. Each agent with the fake provider: outputs →
suggestions; invalid codes rejected; MSME never auto-set. Verifier: planted wrong amount/date/section/
party → fail; Indian number formats (₹1,23,456.00 / 123456 / 1.23 lakh `[decide: lakh/crore words
supported]`) → pass when equal; conclusory language → fail. Query planner: grammar validation,
allow-list violations, row limits, saved-plan re-run equality. LLM boundary grep test (M3 §9.10)
enabled now that the file exists. Eval harness smoke run with fake provider.

## 13. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | `app/llm/llm_service.py` (registry, anthropic + fake providers, structured outputs, refusal fallback, caching, batches, budgets, logging, redaction) + `firm_ai_settings`, `llm_call`, `llm_result_cache` (migration `0013`) | Unit tests with fake provider; one live smoke test behind a flag |
| T2 | Prompts folder + versioning conventions | Lint test (headers present) |
| T3 | Tool layer | Scoping tests |
| T4 | Verifier (deterministic + model layer) | Planted-error tests |
| T5 | Mapping agent + batch path | Tests + eval set |
| T6 | Narration agent + `finding_lead` applier integration | Tests |
| T7 | Query planner (grammar, validator, executor, saved queries) | Tests |
| T8 | Clause-drafting agent | Tests (verifier gating) |
| T9 | Triage + PY ledger-link agents | Tests |
| T10 | Law-pack search + `law_answer` | Tests |
| T11 | Eval harness + CLI; endpoints; README; contract | Eval smoke; API tests |

## 14. Definition of done & open questions

Done: AI can be enabled per firm; every agent produces schema-valid suggestions only; verifier blocks
planted errors; query plans stored and re-runnable without the model; all model use goes through
`llm_service.py` (grep test green); usage/cost visible; eval harness runs.

| # | Question | Default |
|---|---|---|
| Q1 | Cheaper models for high-volume aliases (e.g. triage, mapping batches) | All aliases on `claude-opus-5-5` until the eval shows a cheaper model holds quality; then change the registry/env only |
| Q2 | Data-residency / retention requirements of client firms (DPDP Act 2023) | Firm-level disclosure + opt-in; provider settings documented `[VERIFY]` |
| Q3 | ICAI GN text licensing for the law pack | Summaries + paragraph references |
| Q4 | Lakh/crore word forms in verifier number parsing | Support digits with Indian grouping first; words later |

## 15. API additions (merged into `FRONTEND_API_CONTRACT.md` §6K)

Screens: **AI settings** (firm admin: enable, budget, toggles, usage chart), **Suggestions inbox**
(already in §6A — now populated: kind filter, confidence, rationale, evidence links, verifier badge
with report drawer, accept/edit/reject), **Ask your books** (question box → plan preview (fields/
filters in plain words) → results table with drill-down → optional summary with citations; save as
report), **Law library Q&A** (answer + citations), **Agent run status** toasts. AI-generated content is
always labelled "AI suggestion — requires review".

**END OF M13 PLAN**
