# ArthAI — Frontend API Contract

**Version**: 1.0 (covers M1 implemented + M2 planned) · **Audience**: the frontend coding agent
**Rule**: a frontend agent must be able to build the UI **from this document alone**, without
reading backend code. If something you need is missing here, it is a backend gap — list it in §9,
do not guess from code.

Each endpoint has a **Status**:
* **LIVE** — implemented in the backend now (M1).
* **PLANNED (Mx)** — specified in module plan `Mx_*.md`; build the screen against this contract,
  use mock data until the backend ships it.

This document is extended after every module (see changelog §10).

---

## 1. Basics

| Item | Value |
|---|---|
| Base URL | `http://localhost:8000` in dev (configurable, e.g. `VITE_API_BASE_URL`) |
| API prefix | `/api/v1` |
| Health check | `GET /health` → `{"status": "ok"}` (no prefix) |
| OpenAPI | `GET /docs` (Swagger UI), `GET /openapi.json` — useful to generate a typed client |
| Content type | JSON (`application/json`), except file upload (`multipart/form-data`) |
| CORS | Enabled since M2 for origins in `AUDIT_CORS_ORIGINS` (default `http://localhost:5173`); any `X-*` header and all methods are allowed. |

### 1.1 Identity headers (placeholder until real auth exists)

| Header | When | Meaning |
|---|---|---|
| `X-User-Id: <uuid>` | Send on **every** request once a user is selected | The acting user; recorded on uploads, dispositions and audit events. M2 derives the firm from it. |
| `X-Firm-Id: <uuid>` | Dev only, when no user is selected (PLANNED M2) | Firm context fallback |

There is no login screen yet. In dev, provide a simple "select user" dropdown (IDs come from
`scripts/seed_dev.py` output). Design the HTTP client so a bearer token can replace these headers later
in one place.

### 1.2 Conventions

| Topic | Rule |
|---|---|
| IDs | UUID strings |
| Dates | `YYYY-MM-DD` strings; timestamps ISO-8601 with timezone |
| **Money** | **Decimal strings** (`"13620.00"`). Never convert to JS `number` for arithmetic; format for display only (Indian grouping: `₹1,36,20,000.00`). Use a decimal library if you must add values. |
| Debit / credit | Always two separate fields; show "Dr"/"Cr" columns, never a signed number |
| Enums | Lower-case strings (tables in §3) |
| Pagination (new endpoints, M2+) | `?limit=` (default 50, max 500) & `?offset=`; response `{ "items": [...], "total": n, "limit": l, "offset": o }` |
| Pagination (M1 endpoints) | Bare JSON arrays; `limit`/`offset` query params where listed |
| Long-running work | `202 Accepted` + an ID; poll the status endpoint (every 2 s, back off to 10 s; stop on a terminal status) |

### 1.3 Errors

All errors return JSON:

```
{ "detail": "Human-readable message",
  "errors": [ { "code": "PAN_COMPANY_NOT_SUPPORTED", "field": "pan", "message": "..." } ] }
```

`errors` is present only for field-level validation failures (M2+). FastAPI's own request-shape
validation (wrong types, missing fields) returns 422 with `detail` as an **array** of
`{loc, msg, type}` — handle both shapes.

| Status | Meaning | UI behaviour |
|---|---|---|
| 400 | Malformed header (e.g. `X-User-Id` not a UUID) | Show error, reset user selection |
| 401 | No firm context (PLANNED M2) | Prompt to select user/firm |
| 404 | Not found **or belongs to another firm** | "Not found" page |
| 409 | Conflict (duplicate upload, already ingested, duplicate PAN/FY, job in progress, snapshot not activatable) | Show `detail` inline; often offer the alternative action |
| 413 | Upload too large (limit 500 MB default) | Show size limit |
| 422 | Validation failed | Map `errors[].field` to form fields; show `errors[].message` |
| 503 | Background queue unavailable | "Try again shortly" with retry button |

---

## 2. Navigation map (screens)

```
Clients (list) ─► New client wizard ─► Client detail ─► New engagement
                                            │
                                            ▼
                              Engagement workspace (tabs)
   ┌──────────┬──────────┬──────────────┬─────────────────┬───────────────┬──────────────────┐
   Setup      Data        Ingestion      Issues            Snapshots       Audit (M3+ — later)
   (profile,  (upload     report         (filter, dispose) (list, activate,
   members,   Tally file) (control                          diff)
   readiness)             totals)
```

The **Readiness checklist** (Setup tab) is the engagement's home widget: it tells the user the next
action (complete profile → add members → upload data → resolve warnings → [later] start audit).

---

## 3. Enumerations

| Enum | Values | Notes |
|---|---|---|
| `ingestion_job.status` | `queued`, `parsing`, `staging`, `resolving`, `loading`, `aggregating`, `checking`, `completed`, `failed` | Terminal: `completed`, `failed`. Show the in-flight ones as a stepper. |
| `ingestion_job.gate_result` | `pass`, `pass_with_warnings`, `fail`, or `null` while running | |
| `data_snapshot.status` | `building`, `ready`, `ready_with_warnings`, `failed` | Only `ready` / `ready_with_warnings` can be activated |
| `source_file.status` | `uploaded`, `ingesting`, `ingested`, `failed` | Not yet exposed by an endpoint (gap G2) |
| `issue.severity` | `blocking`, `warning`, `info` | Colour: red / amber / grey |
| `issue.disposition` | `acknowledged`, `waived`, `needs_fix`, or `null` | `waived` is **rejected for blocking issues** (422) |
| `client.constitution` (M2) | `individual`, `huf`, `partnership_firm`, `llp`, `aop`, `boi`, `trust`, `ajp`, `local_authority`, `government` | Labels from `GET /reference/constitutions` |
| `client.onboarding_status` (M2) | `draft`, `complete`, `legacy`, `archived` | `legacy` = created before validation existed; show "needs re-validation" |
| `client.gst_registration_status` (M2) | `registered`, `unregistered`, `unknown` | |
| `gst_registration.registration_type` (M2) | `regular`, `composition`, `casual`, `sez_unit`, `sez_developer`, `isd`, `other` | |
| `gst_registration.status` (M2) | `active`, `cancelled`, `suspended` | `cancelled` requires `cancelled_from` |
| `engagement.status` | `active`, `archived` (M2); more states arrive with M3 | |
| `engagement.rule_pack` (M2) | `it1961`, `it2025` | Display: "IT Act 1961" / "IT Act 2025" |
| `engagement_member.role` (M2) | `partner`, `designated_partner`, `member`, `trustee`, `karta`, `coparcener`, `beneficiary` | |
| Tri-state answer (M2 profile) | `yes`, `no`, `unknown` | Render as segmented control |
| `profile.activity_type` (M2) | `business`, `profession`, `both`, `unknown` | |
| `profile.presumptive_scheme` (M2) | `none`, `44AD`, `44ADA`, `44AE`, `44BB`, `44BBB`, `unknown` | |
| `profile.tax_regime_opted` (M2) | `default_new`, `opted_out_old`, `not_applicable`, `unknown` | |
| Readiness item `status` (M2) | `ok`, `warning`, `missing` | |

---

## 4. Workflows (state machines)

### 4.1 Client onboarding (PLANNED M2)

```
[PAN input] --(debounced POST /onboarding/pan/validate)--> valid?
   no  → show errors (e.g. companies not supported) and stop
   yes → allowed_constitutions: 1 → preselect; >1 (F → firm / LLP) → user chooses
[Details form] (name, trade name, address, state, commencement date, LLPIN if llp)
[GST step] gst_registration_status: registered → add ≥1 GSTIN (each validated live with
           POST /onboarding/gstin/validate {gstin, pan}); unregistered/unknown → skip
POST /clients  → 201 → (for each GSTIN) POST /clients/{id}/gst-registrations
→ Client detail
```
Optional: call `POST /onboarding/lookup` after PAN validation; with the current manual provider it
returns `found: false` — show nothing. When a vendor is added later, it returns data to **pre-fill**
the form (the user still confirms).

### 4.2 Engagement setup (PLANNED M2)

```
Client detail → "New engagement" → FY picker ("2025-26") → shows derived AY 2026-27 and rule pack
POST /clients/{id}/engagements → 201 → Engagement workspace
Setup tab: Profile form (PUT /engagements/{id}/profile), Members table (CRUD),
           Readiness (GET /engagements/{id}/readiness) — refresh after every save
```

### 4.3 Tally data: upload → ingest → review → activate (LIVE)

```
1. User exports from Tally (XML or JSON) — show an instructions panel (§8).
2. POST /engagements/{eid}/uploads (multipart field "file")          → 201 {file_id, sha256, size_bytes}
      409 "Identical file already uploaded" → offer "re-ingest" (step 3 with force=true) — needs file_id (gap G2)
3. POST /uploads/{file_id}/ingest  body {} or {"force": true}       → 202 {job_id}
      409 "already ingested" → ask user to confirm force re-ingest
      409 "already in progress" → go to polling
      503 → retry
4. Poll GET /ingestion-jobs/{job_id} until status ∈ {completed, failed}
      show stepper: parsing → staging → resolving → loading → aggregating → checking
5. GET /ingestion-jobs/{job_id}/report  (409 if not finished)
      gate_result pass                → "Activate" enabled
      gate_result pass_with_warnings  → Issues tab; warnings must be dispositioned before audit (M3)
      gate_result fail                → show blocking issues; user fixes data in Tally and re-uploads
6. GET /ingestion-jobs/{job_id}/issues?severity=...  → table; POST /ingestion-issues/{id}/disposition
7. GET /engagements/{eid}/snapshots → find the snapshot whose job_id = job_id
   POST /snapshots/{sid}/activate → previous active snapshot is deactivated automatically
8. Optional: GET /snapshots/{a}/diff/{b} to compare two uploads
```

---

## 5. Endpoint reference — M1 (LIVE)

### 5.1 `POST /api/v1/engagements` — create engagement (LIVE; M2 adds stricter validation)
Request
```
{ "client_id": "uuid", "fy_start": "2025-04-01", "fy_end": "2026-03-31", "assessment_year": "2026-27" }
```
Response `201` — `Engagement`
```
{ "id": "uuid", "firm_id": "uuid", "client_id": "uuid", "fy_start": "2025-04-01", "fy_end": "2026-03-31",
  "assessment_year": "2026-27", "status": "active", "created_at": "2026-11-26T10:00:00Z" }
```
M2 adds `fy_label`, `rule_pack`, `updated_at` to this object, requires `fy_end` = 31 March and a
matching AY. Prefer the M2 endpoint `POST /clients/{id}/engagements` in the UI.
Errors: 404 client not found; 422 `fy_end` before `fy_start`.

### 5.2 `GET /api/v1/engagements/{engagement_id}` (LIVE) → `200 Engagement` · 404

### 5.3 `POST /api/v1/engagements/{engagement_id}/uploads` — upload Tally export (LIVE)
`multipart/form-data`, single field **`file`**. Accepts Tally XML or JSON (format detected from
content, not extension). Show upload progress (use XHR/axios `onUploadProgress`).
Response `201`
```
{ "file_id": "uuid", "sha256": "64-hex", "size_bytes": 123456 }
```
Errors: 404 engagement · 409 identical file already uploaded for this engagement · 413 too large ·
422 empty file.

### 5.4 `POST /api/v1/uploads/{file_id}/ingest` — start ingestion (LIVE)
Request body optional: `{}` or `{ "force": true }` (re-ingest an already ingested file).
Response `202` `{ "job_id": "uuid" }`
Errors: 404 file · 409 in progress / already ingested (without force) · 503 queue down.

### 5.5 `GET /api/v1/ingestion-jobs/{job_id}` — job status (LIVE)
```
{ "id": "uuid", "source_file_id": "uuid", "adapter_profile": "tally_xml_v1" | "tally_json_v1" | "pending",
  "parser_version": "1.0.0", "status": "loading", "started_at": "...", "finished_at": null,
  "counts": { "ledger": 120, "voucher": 5400, ... } | null, "gate_result": null }
```

### 5.6 `GET /api/v1/ingestion-jobs/{job_id}/report` — ingestion report (LIVE)
409 until the job has finished. Response:
```
{ "job_id": "uuid", "status": "completed", "gate_result": "pass_with_warnings",
  "counts": { "company": 1, "group": 12, "ledger": 5, "voucher_type": 4, "voucher": 8 },
  "control_totals": {
     "voucher_by_type": {"Journal": 1, "Payment": 2, "Receipt": 2, "Sales": 3},
     "voucher_normal": 8, "voucher_cancelled": 0, "voucher_optional": 0,
     "voucher_post_dated": 0, "voucher_out_of_period": 0,
     "total_debit": "13620.00", "total_credit": "13620.00",
     "debit_by_type": {"Sales": "9440.00", ...}, "credit_by_type": {...},
     "opening_debit_total": "60000.00", "opening_credit_total": "60000.00",
     "closing_debit_total": "69640.00", "closing_credit_total": "69640.00",
     "tb_debit": "69640.00", "tb_credit": "69640.00", "tb_net": "0.00",
     "min_voucher_date": "2024-04-10", "max_voucher_date": "2025-03-10",
     "distinct_ledgers_used": 5,
     "record_counts": {"ledger": 5, "voucher": 8, "...": 0},
     "parsed_vs_stored": {"voucher": [8, 8], "...": [0, 0]},
     "canonical_content_hash": "64-hex" },
  "issue_summary": { "blocking": 0, "warning": 2, "info": 1 },
  "duration_seconds": 3.4 }
```
`parsed_vs_stored` values are `[parsed, stored]` pairs; highlight any pair that differs. Render
unknown future keys generically (key/value). Suggested layout: KPI cards (vouchers, total Dr/Cr, TB net with a green tick when `"0.00"`),
voucher-type table (count, Dr, Cr), status breakdown (normal / cancelled / optional / post-dated /
out-of-period), issue summary chips linking to the Issues tab.

### 5.7 `GET /api/v1/ingestion-jobs/{job_id}/issues` — list issues (LIVE)
Query: `severity` (`blocking|warning|info`), `code` (e.g. `DQ007`), `limit` (default 1000, max 5000),
`offset`. Returns a **bare array**, sorted blocking → warning → info, then code:
```
[ { "id": "uuid", "job_id": "uuid", "severity": "warning", "code": "DQ007",
    "message": "3 vouchers dated outside the engagement period", "source_record_id": null,
    "context": { ... free-form, render as key/value ... },
    "disposition": null, "disposition_by": null, "disposition_at": null, "disposition_note": null } ]
```
Issue codes and their titles (for filters and tooltips):

| Code | Title | Default severity |
|---|---|---|
| DQ001 | File parses; format recognised | blocking |
| DQ002 | Company period covers engagement FY | blocking |
| DQ003 | Every voucher balances | blocking |
| DQ004 | Every reference resolves to a master | blocking |
| DQ005 | Ledgers reference existing groups; no cycles | blocking |
| DQ006 | No duplicate GUIDs in the file | blocking |
| DQ007 | Voucher dates inside engagement period | warning |
| DQ008 | No duplicate voucher numbers | warning |
| DQ009 | Cancelled / optional / post-dated counts | info |
| DQ010 | Opening + movement = closing | blocking |
| DQ011 | Trial balance nets to zero | blocking |
| DQ012 | Closing sign consistent with ledger nature | warning |
| DQ013 | Dates and numbers parse cleanly | warning (blocking where money is affected) |
| DQ014 | Party ledgers carry PAN / GSTIN | info |
| DQ015 | No near-duplicate names | info |
| DQ016 | Parsed count = stored count | blocking |
| DQ017 | Tally company PAN / GSTIN matches client (PLANNED M2) | warning |
| SYS001 | Unexpected pipeline failure | blocking |

The **severity on each issue is authoritative** (some checks downgrade/upgrade per case).

### 5.8 `POST /api/v1/ingestion-issues/{issue_id}/disposition` (LIVE)
Request `{ "disposition": "acknowledged" | "waived" | "needs_fix", "note": "optional text" }`
Response `200` — the updated issue. Errors: 404; 422 when waiving a blocking issue
("Blocking issues cannot be waived; fix the source data and re-ingest."). Support bulk
acknowledge in the UI by calling this per issue (no bulk endpoint yet — gap G4).

### 5.9 `GET /api/v1/engagements/{engagement_id}/snapshots` (LIVE)
Bare array, newest first:
```
[ { "id": "uuid", "engagement_id": "uuid", "job_id": "uuid", "snapshot_no": 2,
    "is_active": false, "status": "ready_with_warnings", "created_at": "..." } ]
```

### 5.10 `POST /api/v1/snapshots/{snapshot_id}/activate` (LIVE)
Response `200` snapshot with `is_active: true`. Errors: 404; 409 if status is not
`ready`/`ready_with_warnings`. Confirm dialog: "This replaces snapshot #n as the data used for the audit."

### 5.11 `GET /api/v1/snapshots/{a}/diff/{b}` (LIVE)
Compares vouchers by Tally GUID + alter ID (b relative to a).
```
{ "snapshot_a": "uuid", "snapshot_b": "uuid",
  "added_count": 4, "removed_count": 1, "changed_count": 12,
  "added": [ {"tally_guid": "...", "alter_id_a": null, "alter_id_b": 812} ],
  "removed": [...], "changed": [ {"tally_guid": "...", "alter_id_a": 700, "alter_id_b": 815} ],
  "list_limit": 200, "vouchers_without_guid_a": 0, "vouchers_without_guid_b": 0 }
```
Lists are truncated to `list_limit`; show counts from the `*_count` fields. 422 if the snapshots
belong to different engagements.

### 5.12 `GET /api/v1/engagements/{engagement_id}/uploads` (LIVE since M2 — closes gap G2)
Paged (`?limit=&offset=`, newest first). `200 {items, total, limit, offset}` with
```
{ "file_id": "uuid", "filename": "export.xml", "size_bytes": 620032, "sha256": "...",
  "uploaded_at": "2026-...Z", "status": "uploaded|ingesting|ingested|failed",
  "latest_job": { "id": "uuid", "status": "completed", "gate_result": "pass" } | null }
```
Use it to rebuild the Data tab after a reload (`file_id` for re-ingest, `latest_job.id` for the report).

### 5.13 `GET /api/v1/engagements/{engagement_id}/ingestion-jobs` (LIVE since M2 — closes gap G2)
Paged, newest first. `200 {items, total, limit, offset}`; each item is the §5.5 job-status object.

> **Firm scoping (M2, closes G3):** every M1 endpoint now requires the identity headers (§1.1) and
> returns **404** for objects of another firm and **401** with no firm context.

---

## 6. Endpoint reference — M2 Client Onboarding (LIVE)

All require identity headers (§1.1). Validation errors use the `errors[]` shape with these codes:
`PAN_FORMAT`, `PAN_COMPANY_NOT_SUPPORTED`, `CONSTITUTION_PAN_MISMATCH`, `GSTIN_FORMAT`,
`GSTIN_NON_STANDARD`, `GSTIN_STATE_CODE`, `GSTIN_CHECKSUM`, `GSTIN_PAN_MISMATCH`,
`GSTIN_LEGACY_STATE` (warning), `TRUST_12AB_OUT_OF_SCOPE` (warning), `LLPIN_FORMAT`, `FY_INVALID`,
`AY_MISMATCH`, `FIELD_REQUIRED` (e.g. `other_law_name` when audited under another law; `cancelled_from`
when a registration is cancelled). `POST /onboarding/pan/validate` also accepts an optional
`constitution` to check the chosen constitution against the PAN. `Client.needs_revalidation` is `true`
for `legacy` clients (created before validation existed).

### 6.1 Validation & reference (no persistence)

| Method & path | Request | Response 200 |
|---|---|---|
| `POST /onboarding/pan/validate` | `{"pan": "aabfx1234q"}` | `{"valid": true, "normalized": "AABFX1234Q", "holder_type": "F", "allowed_constitutions": ["partnership_firm","llp"], "errors": [], "warnings": []}` |
| `POST /onboarding/gstin/validate` | `{"gstin": "27AABFX1234Q1Z?", "pan": "AABFX1234Q"}` (`pan` optional) | `{"valid": true, "normalized": "...", "state_code": "27", "state_name": "Maharashtra", "pan_segment": "AABFX1234Q", "errors": [], "warnings": []}` |
| `POST /onboarding/lookup` | `{"pan": "..."}` or `{"gstin": "..."}` | `{"found": false, "provider": "manual"}` (vendor later: `legal_name`, `trade_name`, `registrations[]`, `fetched_at`) |
| `GET /reference/constitutions` | — | `[{"code": "partnership_firm", "label": "Partnership firm", "pan_chars": ["F"], "required_member_roles": {"partner": 2}}]` |
| `GET /reference/gst-states` | — | `[{"code": "27", "name": "Maharashtra", "legacy": false}]` |

`valid: false` still returns **200** (validation endpoints report, they don't fail).

### 6.2 Clients

`Client` object:
```
{ "id": "uuid", "firm_id": "uuid", "pan": "AABFX1234Q", "pan_holder_type": "F",
  "constitution": "partnership_firm", "name": "X Traders", "trade_name": null, "llpin": null,
  "commencement_date": "2015-06-01",
  "address": {"line1": "...", "line2": null, "city": "Pune", "district": "Pune", "state_code": "27", "pincode": "411001"},
  "state_code": "27", "nature_of_business": "Wholesale trading of hardware", "business_codes": [],
  "gst_registration_status": "registered", "is_registered_12ab": null,
  "onboarding_status": "complete", "lookup_source": "manual",
  "created_at": "...", "updated_at": "...", "archived_at": null }
```

| Method & path | Notes | Success |
|---|---|---|
| `POST /clients` | Body = Client fields (no id/status/timestamps). 409 duplicate PAN in firm; 422 validation | 201 Client |
| `GET /clients?search=&status=&limit=&offset=` | `search` matches name or PAN prefix | 200 paged Clients |
| `GET /clients/{id}` | Client + `gst_registrations[]` + `engagements[]` (summary: id, fy_label, assessment_year, status) | 200 |
| `PATCH /clients/{id}` | Partial update. `pan` cannot change once an engagement exists (409) | 200 Client |
| `POST /clients/{id}/archive` | | 200 Client |

### 6.3 GST registrations

`GstRegistration`: `{ "id", "client_id", "gstin", "state_code", "registration_type", "status",
"effective_from", "cancelled_from", "trade_name", "principal_place", "is_primary", "source",
"created_at", "updated_at" }`

| Method & path | Notes | Success |
|---|---|---|
| `GET /clients/{id}/gst-registrations` | Bare list (small) | 200 |
| `POST /clients/{id}/gst-registrations` | 422 if GSTIN invalid or its PAN ≠ client PAN; 409 duplicate | 201 |
| `PATCH /gst-registrations/{id}` | Status/dates/primary; no delete (use `status`) | 200 |

### 6.4 Engagements under a client

| Method & path | Request | Success |
|---|---|---|
| `POST /clients/{id}/engagements` | `{"fy_label": "2025-26"}` or `{"fy_start": "2025-07-15", "fy_end": "2026-03-31"}` (+ optional `assessment_year`) | 201 Engagement incl. `fy_label`, `rule_pack` |
| `GET /clients/{id}/engagements` | | 200 paged Engagements |

409: an active engagement already exists for that FY, or the client is archived. 422: `FY_INVALID`,
`AY_MISMATCH`.

### 6.5 Engagement profile

`GET /engagements/{id}/profile` → 200 (defaults with `unknown` if never saved);
`PUT /engagements/{id}/profile` (full object) → 200.
```
{ "engagement_id": "uuid", "activity_type": "business", "profession_category": null,
  "cash_receipts_within_limit": "yes", "cash_payments_within_limit": "unknown",
  "presumptive_scheme": "none", "declared_profit_below_presumptive": "unknown",
  "sec_44ad4_applicable": "no", "income_exceeds_basic_exemption": "yes",
  "audited_under_other_law": "no", "other_law_name": null, "other_audit_report_date": null,
  "tax_regime_opted": "not_applicable", "declared_turnover": "12500000.00",
  "declared_gross_receipts": null, "notes": null, "updated_at": "..." }
```
UI copy tip: these are the client's **declarations**; the system computes actual applicability
later from the books (M11). Show helper text per question; hide `profession_category` unless
`activity_type` is `profession`/`both`; require `other_law_name` when `audited_under_other_law = yes`.

### 6.6 Engagement members

`Member`: `{ "id", "engagement_id", "name", "pan", "role", "profit_share_pct": "50.0000",
"is_working_partner": true, "capital_interest_rate_per_deed": "12.0000", "remuneration_terms",
"capital_ledger_name": "Partner A Capital", "joined_on", "left_on", "deed_date", "created_at", "updated_at" }`

| Method & path | Success |
|---|---|
| `GET /engagements/{id}/members` | 200 list |
| `POST /engagements/{id}/members` | 201 Member (422 invalid PAN) |
| `PATCH /engagement-members/{id}` | 200 |
| `DELETE /engagement-members/{id}` | 204 (409 once an audit run exists — M3) |

Show a running total of `profit_share_pct` with a warning when ≠ 100.
`capital_ledger_name` should become a ledger picker once M4 exposes ledger search (until then free text).

### 6.7 Readiness

`GET /engagements/{id}/readiness` → 200
```
{ "engagement_id": "uuid", "ready_for_audit": false,
  "items": [
    {"key": "client_valid", "status": "ok", "blocking": true, "message": "Client PAN and constitution are valid."},
    {"key": "client_scope", "status": "ok", "blocking": true, "message": "..."},
    {"key": "gst_status", "status": "warning", "blocking": false, "message": "GST registration status not stated."},
    {"key": "members", "status": "missing", "blocking": true, "message": "A partnership firm needs at least 2 partners."},
    {"key": "member_shares", "status": "warning", "blocking": false, "message": "Profit shares total 90%."},
    {"key": "profile", "status": "missing", "blocking": true, "message": "Answer activity type and other-law audit questions."},
    {"key": "snapshot_active", "status": "missing", "blocking": true, "message": "Upload and activate Tally data."},
    {"key": "warnings_dispositioned", "status": "ok", "blocking": true, "message": "..."} ] }
```
Each item should link to the place that fixes it (Profile form, Members tab, Data tab, Issues tab).

---

## 6A. Endpoint reference — M3 Audit Run Framework (LIVE)

Concepts for the UI:
* A **stage** is one step of the audit pipeline (`m4.trial_balance`, `m6.scrutiny`, `m7.jet`,
  `m8.statements`, `m9.gst`, `m10.tds`, `m11.form3cd`, …). Stages appear as modules ship;
  always render from `GET /stages`, never hard-code the list.
* An **audit run** executes one or more stages against **pinned** data (snapshot, rule pack version,
  parameters, inputs, code version). Results are immutable; re-running creates a new run.
* The **head** of a stage = its latest completed result; it can be **stale** (data/inputs changed).
* A **finding** is an exception for the auditor to review — never a conclusion.

### 6A.1 Additional enums

| Enum | Values |
|---|---|
| `audit_run.status` | `queued`, `running`, `completed`, `partial`, `failed`, `cancelled` (terminal: last four) |
| `audit_run_stage.status` | `pending`, `running`, `completed`, `failed`, `skipped` |
| `finding.severity` | `high`, `medium`, `low`, `info` |
| `finding.status` | `open`, `investigating`, `escalated`, `closed` |
| `finding.conclusion` | `no_exception`, `exception_reportable`, `exception_not_reportable` (required to close) |
| `finding.rule_review_status` | `draft` (show "not yet CA-reviewed" badge), `ca_reviewed` |
| `stale_reasons[]` | `SNAPSHOT_CHANGED`, `MAPPING_CHANGED`, `INPUTS_CHANGED`, `DEPENDENCY_RERUN` |
| `suggestion.kind` | `ledger_mapping`, `tax_tag`, `finding_lead`, `query_plan`, `draft_text`, `triage_rank` |
| `suggestion.status` | `pending`, `accepted`, `rejected`, `superseded`, `expired` |
| `engagement.status` (full) | `active` → `in_audit` → `under_review` → `signed_off` → `archived` |

Finding transitions (show only valid buttons; **as implemented**, following M3 plan §7.1):
`open → investigating | escalated`; `investigating → escalated | closed`; `escalated → closed`;
`closed → open` (reopen). Anything else returns 422 `INVALID_TRANSITION` (field `to_status`).
Note required for `escalated`, `closed`, reopen (`NOTE_REQUIRED`); `conclusion` required for `closed`
(`CONCLUSION_REQUIRED`) and rejected for any other target. Reopening clears the conclusion.
> Open question for product: the earlier draft of this table also allowed `open → closed` and
> `escalated → investigating`; the M3 plan diagram does not. Changing it is a one-line backend change.
When `engagement.status` is `signed_off`/`archived`, all engagement write actions return 409
`ENGAGEMENT_LOCKED` — disable them in the UI.

### 6A.2 Endpoints

| Method & path | Purpose | Success |
|---|---|---|
| `GET /stages` | Stage registry: `key, module, title, description, depends_on, requires` | 200 |
| `GET /rules?stage=&module=` | Rule catalogue (`rule_id, version, title, citations, params, review_status`) | 200 |
| `GET /rule-packs` · `GET /rule-packs/{pack}/{version}/params?prefix=` | Read-only rule library | 200 |
| `GET /law-references?search=&source_type=` · `GET /law-references/{ref_id}` | Law library (citations open in a side panel) | 200 |
| `GET /engagements/{id}/input-definitions` | Form schema: `key, label, type (text/enum/boolean/money/date/table/file), options, table_columns, required_for_stages, help, citations` | 200 |
| `GET /engagements/{id}/inputs` | Current values + `missing_required: {stage_key: [keys]}` | 200 |
| `PUT /engagements/{id}/inputs/{key}` | `{"value": ..., "note": "..."}` or `{"file_id": "...", "note": "..."}` | 200 |
| `GET /engagements/{id}/inputs/{key}/history` | Versions | 200 |
| `POST /engagements/{id}/input-files` | multipart `file` for `file`-type inputs → `{file_id, sha256, size_bytes}` | 201 |
| `GET /engagements/{id}/stage-status` | Pipeline board data | 200 |
| `POST /engagements/{id}/audit-runs` | `{"stages": [...], "include_dependencies": true}` → `{audit_run_id, stages_planned}`; **409** gate failure with `errors[]` | 202 |
| `GET /engagements/{id}/audit-runs` | Paged run history | 200 |
| `GET /audit-runs/{run_id}` | Run detail; poll while non-terminal | 200 |
| `POST /audit-runs/{run_id}/cancel` | | 202 |
| `POST /audit-runs/{run_id}/reproduce` | New run with identical pins; detail later shows `reproducible: true/false` | 202 |
| `GET /engagements/{id}/findings` | Paged; filters `scope=current|all`, `audit_run_id`, `stage`, `module`, `rule_id`, `severity`, `status`, `conclusion`, `needs_reconfirmation`, `search`, `sort` | 200 |
| `GET /findings/{id}?evidence_offset=&evidence_limit=` | Finding + evidence page + events + citations | 200 |
| `POST /findings/{id}/transition` | `{"to_status", "conclusion"?, "note"?}` | 200 |
| `POST /findings/bulk-transition` | `{"finding_ids": [...], "to_status", "conclusion"?, "note"}` → per-id results | 200 |
| `POST /findings/{id}/comments` · `POST /findings/{id}/assign` | `{"note"}` · `{"user_id"}` | 201 · 200 |
| `GET /engagements/{id}/suggestions?kind=&status=` | Suggestions inbox (empty until M13) | 200 |
| `POST /suggestions/{id}/accept` · `/reject` | `{"edits"?, "note"?}` · `{"note"}` | 200 |
| `POST /ingestion-jobs/{job_id}/issues/bulk-disposition` | `{"issue_ids"? or "filter": {"severity","code"}, "disposition", "note"}` → per-issue results (closes G4) | 200 |
| `POST /engagements/{id}/archive` | Archive engagement | 200 |

**Response shapes as implemented**

* Static lists are **bare arrays**: `GET /stages`, `/rules`, `/rule-packs`, `/rule-packs/{pack}/{version}/params`,
  `/engagements/{id}/input-definitions`, `/engagements/{id}/inputs/{key}/history`. Paged `{items,total,limit,offset}`:
  `/law-references`, `/engagements/{id}/audit-runs`, `/findings`, `/suggestions`.
* `GET /engagements/{id}/inputs` → `{"items": [{key,label,type,value,file_id,source: entered|default|missing,version,note,entered_by,entered_at}], "missing_required": {stage_key: [keys]}}`.
* `GET /rule-packs/{pack}/{version}/params` → `[{key,type,scope,description,verify_status,citations[],windows:[{value,effective_from,effective_to}]}]`
  (`scope: transaction_date` keys have several windows; `value` is a decimal string for money/percent).
* `POST /audit-runs/{id}/cancel` → 202 with the run (`cancel_requested: true`); the worker stops between stages and the run ends `cancelled`.
* `GET /findings/{id}` → `{finding, evidence: [..page..], events: [..], citations: [law refs]}`; `evidence_truncated > 0` means more rows exist than were stored.
* `POST /findings/bulk-transition` and `/ingestion-jobs/{id}/issues/bulk-disposition` return per-item results and always 200:
  `{results: [{finding_id|issue_id, ok, status?, detail?, errors?[]}], updated?, failed?}`.
* `POST /engagements/{id}/archive` body `{note?}`; `note` is required (`NOTE_REQUIRED`) when the engagement is `in_audit` / `under_review`.
* `POST /engagements/{id}/input-files` → `{file_id, sha256, size_bytes}`; those files never appear in `/uploads` and cannot be ingested.
* Finding `parameters` lists every parameter value the rule read; `transaction_date` keys appear as `{ "2025-10-05": "3000.00" }`.
* Manual findings from accepted `finding_lead` suggestions have `module: "MANUAL"`, `stage_key: "manual.leads"` and are always in `scope=current`.
* Engagement writes (profile, members, inputs, finding actions, suggestion decisions) return **409** when the engagement is `signed_off` / `archived`.

Gate error codes on `POST /audit-runs` (map each to a fix link): `ENGAGEMENT_LOCKED`,
`READINESS_<ITEM_KEY>` (→ Setup tab), `SNAPSHOT_MISSING` (→ Data tab), `SNAPSHOT_WARNINGS_OPEN`
(→ Issues tab), `RULE_PACK_NOT_LOADED`, `RULE_PACK_FY_UNSUPPORTED`, `STAGE_UNKNOWN`,
`STAGE_REQUIREMENT_<KIND>` (e.g. missing input → Inputs form), `RUN_IN_PROGRESS` (→ run detail).
Other codes: `INVALID_TRANSITION`, `CONCLUSION_REQUIRED`, `NOTE_REQUIRED`,
`SUGGESTION_VERIFIER_FAILED`, `NO_APPLIER`.

### 6A.3 Key payloads

Run detail:
```
{ "id": "uuid", "engagement_id": "uuid", "status": "running", "snapshot_id": "uuid",
  "mapping_version_id": null, "rule_pack": {"pack_id": "it1961", "version": "1.0.0"},
  "params_digest": "hex", "inputs_digest": "hex", "code_version": "0.3.0+abc123",
  "checksum": null, "reproduces_run_id": null, "reproducible": null,
  "queued_at": "...", "started_at": "...", "finished_at": null,
  "stages": [ {"stage_key": "m4.trial_balance", "seq": 1, "status": "completed", "finding_count": 3,
               "rules_executed": [{"rule_id": "...", "version": "1.0.0", "review_status": "draft", "finding_count": 3}]} ] }
```
Stage status:
```
{ "stages": [ {"stage_key": "m4.trial_balance", "module": "M4", "title": "Trial balance & tie-outs",
   "depends_on": [], "head": {"audit_run_id": "uuid", "finished_at": "...",
   "finding_counts": {"high": 0, "medium": 1, "low": 2, "info": 0}},
   "stale": true, "stale_reasons": ["SNAPSHOT_CHANGED"], "running": false, "newer_rule_pack_available": false } ] }
```
Finding (list item):
```
{ "id": "uuid", "audit_run_id": "uuid", "stage_key": "m6.scrutiny", "module": "M6",
  "rule_id": "M6.CASH.40A3_SINGLE_DAY", "rule_version": "1.0.0", "rule_review_status": "draft",
  "severity": "high", "category": "cash_payment", "title": "Cash payments above the daily limit to one person",
  "detail": "...", "amount": "45000.00", "status": "open", "conclusion": null,
  "needs_reconfirmation": false, "evidence_count": 3, "citations": ["ITA1961:S40A(3)"],
  "population": {"description": "...", "count": 812, "amount": "1534000.00"},
  "parameters": {"sec40a3.cash_limit_per_day": "10000.00"} }
```
Evidence item (render as a table; `display` already has everything needed):
```
{ "evidence_type": "voucher", "ref_id": "uuid", "role": "primary", "amount": "15000.00",
  "display": {"date": "2025-06-12", "voucher_type": "Payment", "number": "PV-118", "party": "Ramesh Kumar",
              "debit": "15000.00", "credit": "0.00", "narration": "Cash paid for labour"} }
```
Show `needs_reconfirmation: true` prominently ("amount changed since your earlier conclusion").

### 6A.4 Screens
**Audit pipeline board** (stage cards in `depends_on` order: not run / running / current / stale,
severity counts, Run/Re-run; gate errors as a fix-list) · **Run history** (pins, checksum,
reproducible badge) · **Findings workbench** (table + detail drawer: evidence, citations, timeline,
transitions, comments, bulk actions) · **Engagement inputs** (form generated from definitions;
`table` type = editable grid; `file` type = upload) · **Suggestions inbox** · **Rules & law library**.

---

## 6B. Endpoint reference — M4 Opening Balances, TB & Explorer (LIVE since M4)

Two kinds of endpoints:
* **Explorer** (`/engagements/{id}/explorer/...`) — live browsing of the **active snapshot** (or
  `?snapshot_id=`); no audit run needed. Defaults to the audit population (excludes cancelled and
  optional vouchers); toggles `include_optional=true`, `include_cancelled=true` for comparison.
* **Run outputs** (`/audit-runs/{run_id}/m4/...`) — pinned results of M4 stages. Get the current
  `run_id` from `stage-status` → stage head (`m4.trial_balance`, `m4.opening_balances`,
  `m4.inventory`, `m4.party_balances`).

Cursor pagination (statement, voucher register): response `{ "items": [...], "next_cursor": "opaque" | null }`;
pass `?cursor=` for the next page. Never construct cursors.

### 6B.1 Explorer

| Method & path | Purpose |
|---|---|
| `GET /engagements/{id}/explorer/groups` | `{snapshot_id, groups: [node]}`; node = `{group_id, name, nature, path, ledger_count, opening_debit, opening_credit, period_debit, period_credit, closing_debit, closing_credit, children: [node]}` (roll-ups include sub-groups) |
| `GET /engagements/{id}/explorer/ledgers?search=&group_id=&nature=&nonzero=&limit=&offset=` | Paged ledgers with TB figures |
| `GET /engagements/{id}/explorer/ledgers/{ledger_id}` | Ledger master (PAN, GSTIN, bill-wise, credit period), FY totals, 12-month summary `[{month: "2025-04", debit, credit, closing, closing_side}]` |
| `GET /engagements/{id}/explorer/ledgers/{ledger_id}/statement?from=&to=&cursor=&limit=` | Ledger account with running balance (cursor-paged) |
| `GET /engagements/{id}/explorer/ledgers/{ledger_id}/statement.csv` | CSV download (same filters) |
| `GET /engagements/{id}/explorer/vouchers?type=&from=&to=&ledger_id=&min_amount=&max_amount=&narration=&flags=&cursor=&limit=` | Voucher register / day book (cursor-paged) |
| `GET /engagements/{id}/explorer/vouchers.csv` | CSV download |
| `GET /engagements/{id}/explorer/vouchers/{voucher_id}` | Voucher detail (header, lines, bills, inventory, cost centres, flags, alter id, entered/altered by, `source_record_id`) |
| `GET /engagements/{id}/explorer/source-records/{source_record_id}` | Raw parsed Tally payload (JSON viewer) |
| `GET /engagements/{id}/explorer/stock-items?search=` | Stock items with opening / inward / outward / closing qty |

Ledger statement row:
```
{ "voucher_id": "uuid", "date": "2025-06-12", "voucher_type": "Payment", "number": "PV-118",
  "counter_ledgers": ["Cash"], "narration": "Rent for June", "debit": "15000.00", "credit": "0.00",
  "running_balance": "45000.00", "running_side": "Dr", "flags": [] }
```
`flags` values: `cancelled`, `optional`, `post_dated`, `out_of_period` (only appear when toggles include them).

Statement envelope (as implemented): `{ledger_id, opening_balance, opening_side, items: [row], next_cursor}`.
Ledger list item = TB line `{ledger_id, ledger_name, group_id, group_name, group_path, nature, is_bill_wise, opening_debit,
opening_credit, period_debit, period_credit, closing_debit, closing_credit, voucher_count, last_voucher_date}`; list envelope
`{items, total, limit, offset}`. Ledger detail: `{ledger: {ledger_id, name, group_path, pan, gstin, state, is_bill_wise,
credit_period_days, source_record_id, attrs}, totals: <TB line>, monthly: [{month, debit, credit, closing_net, closing_side}]}`.
Voucher register item: `{voucher_id, date, voucher_type, number, party, narration, amount, flags}` (`amount` = total debit).

Voucher detail (as implemented):
```
{ "voucher_id": "uuid", "date": "2025-06-12", "voucher_type": "Payment", "number": "PV-118", "party": "...",
  "narration": "...", "reference": null, "tally_guid": "...", "alter_id": 812, "entered_by": null, "altered_by": null,
  "flags": [], "source_record_id": "uuid",
  "lines": [ {"line_no": 1, "ledger_id": "uuid", "ledger": "Rent", "debit": "15000.00", "credit": "0.00",
              "is_party_line": false, "cost_centre": null, "cost_centres": []} ],
  "bill_allocations": [ {"line_id": "uuid", "bill_name": "INV-9", "bill_type": "against_ref", "amount": "15000.00", "credit_period_days": null} ],
  "inventory_lines": [ {"line_no": 1, "item": "...", "qty": "10.0000", "rate": "150.0000", "amount": "1500.00",
                        "godown": null, "batch": null, "side": "debit"} ] }
```
An invalid `cursor` or unknown `flags` value returns 400/422; a snapshot, ledger, voucher or source record outside the
engagement returns 404.

### 6B.2 Run outputs & prior year

| Method & path | Purpose |
|---|---|
| `GET /audit-runs/{run_id}/m4/trial-balance?group_id=&nature=&search=&limit=&offset=` | `{summary, items}`; TB line: `ledger_id, ledger_name, group_path, nature, opening_debit, opening_credit, period_debit, period_credit, closing_debit, closing_credit, voucher_count, optional_effect_net` |
| `GET /audit-runs/{run_id}/m4/opening-comparison?status=` | rows: `cy_ledger_id, cy_ledger_key, py_ledger_key, link_method, cy_opening_net, py_closing_net, difference_net, status` (`matched`, `differs`, `py_only`, `cy_only`, `pl_ledger_with_opening`) |
| `GET /audit-runs/{run_id}/m4/stock-summary` | `{totals, items}` |
| `GET /audit-runs/{run_id}/m4/party-balances?side=receivable|payable&search=` | party balances with bucket totals |
| `GET /audit-runs/{run_id}/m4/open-bills?ledger_id=&bucket=` | open bills (bill date, due date, outstanding, age, bucket, origin) |
| `GET /audit-runs/{run_id}/m4/cash-day-balances?ledger_id=&negative_only=true` | cash day balances |
| `GET /engagements/{id}/prior-year/candidates` | PY engagement candidate(s) + unlinked PY and CY ledgers (to build `prior_year.ledger_links`) |
| `GET /m4/templates/prior-year-tb.csv` | Template: `ledger_name, group_name, closing_debit, closing_credit` |

M4 engagement inputs (edit through §6A inputs endpoints): `prior_year.source`, `prior_year.audited`,
`prior_year.tb_file` (file), `prior_year.ledger_links` (table), `m4.opening_tolerance`,
`m4.arithmetic_tolerance`, `inventory.closing_stock_value`, `inventory.valuation_basis`,
`m4.ageing_buckets` (table). Definitions (labels, help, defaults) come from `input-definitions`.

### 6B.3 Screens
**Trial balance** (tree/flat toggle; click → ledger statement) · **Ledger statement** (infinite
scroll, running balance, monthly mini-chart, row → voucher drawer) · **Day book** (filters) ·
**Voucher drawer** ("view raw" JSON) · **Opening balances** (PY vs CY, status chips, link-ledgers
helper) · **Stock summary** · **Party balances & ageing** (bucket columns → open bills) · **Cash
negative days**. Finding evidence rows (§6A) link to the voucher drawer via `ref_id`.

---

## 6C. Endpoint reference — M5 Ledger Mapping (LIVE since M5)

Concepts: every ledger gets an **FS head** (ICAI non-corporate format line + optional sub-head),
**tax tags** (which law applies, e.g. `tds:194J_b`) and, for parties, **party attributes** (MSME
status, related party, PAN, GST registration type, deductee type, transporter). Mappings are
**versions**: one editable **draft** at a time; **approved** versions are read-only and are what
audit runs use. Stages needing mapping fail to start with `STAGE_REQUIREMENT_MAPPING_VERSION` /
`STAGE_REQUIREMENT_MAPPING_COVERAGE` until an approved version covers all ledgers with activity.

### 6C.1 Enums
| Enum | Values |
|---|---|
| `mapping_version.status` | `draft`, `approved`, `superseded`, `discarded` |
| `mapping_entry.provenance` | `carry_forward`, `member`, `name_rule`, `group_rule`, `party_rule`, `manual`, `suggestion`, `csv` |
| `classification_basis` | `all_current`, `all_non_current`, `split` (needs `current_portion_amount`) |
| `party.party_type` | `customer`, `supplier`, `both`, `employee`, `partner`, `bank`, `government`, `other` |
| `party.gst_registration_type` | `regular`, `composition`, `unregistered`, `sez`, `overseas`, `unknown` |
| `party.deductee_type` | `individual`, `huf`, `firm`, `company`, `aop_boi`, `trust`, `government`, `other`, `unknown` |
| `party.msme_status` | `micro`, `small`, `medium`, `not_msme`, `unknown` |
| `tax_tag.category` | `nature`, `tds`, `disallowance`, `gst`, `party` (tags sharing an `exclusive_group` → radio buttons) |
| Validation codes | blockers `MAP_UNMAPPED_IN_SCOPE`, `MAP_NATURE_CONFLICT`, `MAP_EXCLUSIVE_TAGS`, `MAP_TAG_NATURE`, `MAP_UNKNOWN_CODE`, `MAP_MEMBER_LEDGER_MISSING`, `MAP_PORTION_INVALID` (current portion above the closing balance); warnings `MAP_UNREVIEWED_NEEDS_REVIEW`, `MAP_MSME_UNKNOWN`, `MAP_BASIS_MISSING`, `MAP_SUSPENSE_MAPPED`, `MAP_TDS_REVIEW`; 409 codes `MAP_NOT_DRAFT`, `MAP_DRAFT_EXISTS`, `MAP_NO_SNAPSHOT`, `MAP_NO_RULESET`; CSV row code `MAP_UNKNOWN_LEDGER` |

### 6C.2 Endpoints
| Method & path | Purpose |
|---|---|
| `GET /fs-taxonomies` · `GET /fs-taxonomies/{code}/{version}/heads` | List `{code, version, title, review_status}`; head tree `{code, version, heads: [{code, label, statement (BS/PL), nature, mappable, sort, split_by, note, sub_heads: [...]}]}` - an entry takes a top-level head and optionally one of its sub-heads |
| `GET /tax-tags?category=&pack_version=` | Tag vocabulary of the latest (or given) rule-pack version: `code, label, category, applies_to, exclusive_group, used_by, citations, description, pack` |
| `GET /engagements/{id}/mapping` | `{approved: {id, version_no, approved_at, uncovered_ledgers} \| null, draft: {id, version_no, stats} \| null, coverage_ok}` · `GET /engagements/{id}/mapping-versions` lists all versions |
| `POST /engagements/{id}/mapping-versions` | `{"from": "latest_approved" \| "scratch"}` → 201 draft (409 if a draft exists) |
| `GET /mapping-versions/{id}` | `{id, engagement_id, version_no, status, snapshot_id, taxonomy: {code, version}, rule_pack: {pack_id, version}, ruleset_version, based_on_version_id, stats: {entries, mapped, unmapped, needs_review, reviewed}, warnings, checksum, approved_by, approved_at, note, created_at}` |
| `GET /mapping-versions/{id}/entries?filter=unmapped\|needs_review\|mapped\|all&head=&tag=&group_id=&provenance=&search=&limit=&offset=` | `{items, total, limit, offset}`; `head` matches a head or sub-head code; `needs_review` = flagged and not yet reviewed |
| `PATCH /mapping-entries/{entry_id}` | `{head_code?, subhead_code?, add_tags?, remove_tags?, party?, classification_basis?, current_portion_amount?, reviewed?, override_note?, note?}` |
| `POST /mapping-versions/{id}/entries/bulk` | `{entry_ids, changes}` → `{results: [{entry_id, status: updated\|unchanged\|rejected\|not_found, problems}]}`; one bad entry does not block the others |
| `POST /mapping-versions/{id}/auto-map` | `{"scope": "unmapped" \| "auto_unreviewed"}` → `{created, updated, unchanged}`; also creates entries for new in-scope ledgers; never touches manual, CSV, suggestion or reviewed entries |
| `POST /mapping-versions/{id}/preview` | `{changes: [{entry_id, ...same fields as PATCH}]}` → `{head_totals: [{code, label, before_net, after_net, change_net}], unmapped_before, unmapped_after, ledgers_moved, tag_changes, tag_modules, stages_that_would_become_stale, problems, note}`; saves nothing |
| `POST /mapping-versions/{id}/validate` | `{blockers: [{code, message, entry_ids, ledger_keys}], warnings: [...]}`; warnings are remembered on a draft |
| `POST /mapping-versions/{id}/approve` | `{note}` → approved (409 + `errors[]` on blockers) |
| `POST /mapping-versions/{id}/discard` | Discard draft |
| `GET /mapping-versions/{a}/diff/{b}` | Field-level diff |
| `GET /mapping-versions/{id}/head-totals` | `{heads: [{code, label, statement, nature, closing_net, closing_debit, closing_credit, children}], unmapped: {closing_net, ledgers}, balance_sheet_net, profit_loss_net, mapped_net, trial_balance_net, ties_to_trial_balance}` (Dr positive) |
| `GET /mapping-versions/{id}/export.csv` · `POST /mapping-versions/{id}/import` (multipart field `file`) | Columns `ledger_name, group_path, closing, head_code, subhead_code, tags (;), party_type, pan, gstin, gst_registration_type, deductee_type, msme_status, udyam_number, msme_activity, msme_agreed_days, related_party (yes/no), related_relationship, is_transporter (yes/no), lower_deduction_certificate, classification_basis, current_portion_amount, reviewed, override_note, note`. Import is all-or-nothing (422 with `errors[{code, field: "row N: column", message}]`); an empty cell leaves the value as is (an empty `tags` cell clears the tags); `1,000.00` and `45.0` are accepted |
| `GET /mapping-versions/{id}/changes?ledger_key=&limit=&offset=` | `{items: [{ledger_key, field, old_value, new_value, source (auto\|manual\|bulk\|csv\|suggestion), suggestion_id, actor_id, at}], total}`; an engine-created entry is one line with `field: "entry"` |

Entry example:
```
{ "id": "uuid", "ledger_key": "professional fees", "ledger_name": "Professional Fees",
  "group_path": "Primary > Indirect Expenses", "closing_debit": "240000.00", "closing_credit": "0.00",
  "head_code": "PL.EXP.OTHER", "subhead_code": "PL.EXP.OTHER.LEGAL_PROFESSIONAL",
  "tags": ["tds:194J_b", "gst44:in_scope"], "party": null, "member_id": null,
  "classification_basis": null, "current_portion_amount": null,
  "provenance": "name_rule", "rule_id": "NR.PROFESSIONAL", "confidence": "0.8000",
  "needs_review": false, "reviewed": false, "override_note": null, "note": null }
```
Entry list items also carry `voucher_count` and `in_scope`. Party object (as built; PATCH merges the keys you send):
`{ "party_type": "supplier", "pan": "...", "gstin": "...", "gst_registration_type": "regular", "deductee_type": "firm",
"msme_status": "unknown", "udyam_number": null, "msme_activity": "unknown", "msme_agreed_days": null,
"related_party": {"is_related": false, "relationship": null}, "is_transporter": false, "lower_deduction_certificate": null, "notes": [] }`.
PATCH problems come back as 422 `errors[{code, field, message}]` (for example `MAP_UNKNOWN_CODE`, `MAP_EXCLUSIVE_TAGS`, `party.pan`).
Suggestion kinds `ledger_mapping` (`{ledger_key, head_code, subhead_code?}`), `tax_tag` (`{ledger_key, add, remove}`) and
`party_attribute` (`{ledger_key, party}`) are applied to the draft (created from the latest approved version if none exists).

### 6C.3 Screens
**Mapping workbench** (filter chips, group tree, entries grid with balances/provenance/confidence,
entry editor: head picker filtered by nature, tag picker by category, party form, classification
basis) · **Impact preview** modal before bulk saves · **Validate / Approve** with blocker list
linking to entries · **Version switcher & diff** · **Head totals** preview · **Change log**.
Suggestions of kinds `ledger_mapping`, `tax_tag`, `party_attribute` (M13) appear in the §6A
suggestions inbox and, when accepted, land in the draft.

---

## 6D. Endpoint reference — M6 Transaction Scrutiny (LIVE since M6)

M6 results are **findings** of stage `m6.scrutiny` — use §6A findings endpoints with
`stage=m6.scrutiny` (and `rule_id=` per card). Rule families by `rule_id` prefix:
`M6.CASH.*` / `M6.LOAN.*` / `M6.MODE.*` (cash & statutory: 40A(3), 40A(3A), 43(1), 269SS, 269T, 269ST),
`M6.DUP.*` (duplicates), `M6.PAT.*` (round amounts, weekend/holiday, large items, wrong-direction
postings), `M6.INT.*` (back-dated, altered later, post-dated, narrations), `M6.SUB.*` (personal
expenses, capital in revenue, cash concentration).

Finding `extra` fields to display: `clause_candidate` (e.g. `"21(d)"`, `"31(a)"` — a candidate, final
mapping happens in Form 3CD), `rule_6dd_possible` (bool badge), `payee_identified` (bool; false →
"aggregated by expense ledger" badge), `mode` (`cash` | `journal`).

| Method & path | Purpose |
|---|---|
| `GET /audit-runs/{run_id}/m6/cash-summary?head=&month=` | `{items: [{month ("YYYY-MM"), head_code, cash_payments, cash_receipts, bank_to_cash, cash_to_bank, voucher_count}]}`; `head_code` is the head of the counter ledger, `CONTRA` for cash <-> bank rows (deposits in `cash_to_bank`, withdrawals in `bank_to_cash`) and `UNMAPPED` for a counter ledger without a head |
| `GET /rules/{rule_id}/metrics?from=&to=` | Findings CREATED in the window for the caller's firm: `{rule_id, from, to, findings, by_status: {open, investigating, escalated, closed}, closed_by_conclusion: {no_exception, exception_reportable, exception_not_reportable}, precision, false_positive_rate, median_seconds_to_close}`; ratios are 4-place decimal strings or `null` while nothing is closed; 404 for an unknown rule |
| `GET /calendars/india/{year}` | `{year, source, holidays: [{date, description}]}` for the holiday picker (404 when no calendar file exists for the year). The files list only FIXED-date national holidays; lunar-calendar holidays are added by the auditor in `m6.additional_holidays` |

M6 inputs (edit via §6A inputs endpoints): `m6.round_amount_multiple`, `m6.round_amount_min`,
`m6.duplicate_window_days` (integer), `m6.split_window_days` (integer), `m6.backdate_days` (integer),
`m6.large_txn_threshold` (derived default: performance materiality when entered, else 500000.00),
`m6.weekly_offs` (table of `weekday` MON..SUN), `m6.include_govt_payments` (boolean),
`m6.additional_holidays` (table `date`, `description`), `m6.generic_narrations` (table `phrase`),
`m6.personal_keywords` (table `keyword`), `m6.capital_keywords` (table `keyword`). A new input type `integer`
exists (value is a JSON number). Table values come back as `{columns, rows}` when entered and from derived defaults.

Statutory findings (`M6.CASH.*`, `M6.LOAN.*`) are `high`, list their vouchers in `extra.vouchers` (`{voucher, amount}`) and carry `extra`: `clause_candidate`, `payee_identified`,
`limit` (the limit used, resolved on the voucher date), and per rule `transporter`, `rule_6dd_possible`, `mode`
(`cash` | `journal`), `via_journal`, `outstanding_before`, `basis` (269ST: `single_voucher` | `bill`), `days`. Their
`population.description` always states how the payee was found and the mode-of-payment limitation. Scrutiny leads carry
a severity by materiality with the rule's floor; pattern rules are one finding per ledger or day.

Screens: **Scrutiny dashboard** (family cards with counts by status → workbench) · **Cash dashboard**
(month × head grid) · **Scrutiny settings** (inputs form, keyword tables, holiday picker) · **Rule
metrics** (admin).

---

## 6E. M7 Journal Entry Testing (LIVE since M7)

Findings: §6A with `stage=m7.jet`. Attribute codes (chips): `MANUAL`, `PERIOD_END`, `POST_CLOSING`,
`HIGH_VALUE`, `ROUND`, `ENDING_DIGITS`, `NO_NARRATION`, `UNUSUAL_COMBINATION`, `RARE_PAIR`,
`SELDOM_USED`, `RARE_USER`, `HOLIDAY`, `ALTERED`, `REVERSED`, `RELATED_PARTY`,
`REVENUE_OR_CASH_VIA_JOURNAL`.

| Method & path | Purpose |
|---|---|
| `GET /audit-runs/{run_id}/m7/profile` | `{reconciled, reconciliation: {reconciled, voucher_count, counted_vouchers, population_debit, population_credit, tb_debit, tb_credit, difference_debit, difference_credit}, population: {by_voucher_type, by_month, by_user: {key: {vouchers, debit}}}, attribute_counts: {CODE: n}, notes: [text], benford: {head_code: {lines, digits: [{digit, count, observed, expected}], mad, conforms, most_over_represented_digit} \| {skipped: true, lines, minimum}}}` (shares and MAD are 6-place decimal strings) |
| `GET /audit-runs/{run_id}/m7/entries?min_score=&attribute=&user=&from=&to=&sort=score\|amount&limit=&offset=` | `{items: [{voucher_id, voucher_key, date, voucher_type, amount (largest line), attributes[], score, user}], total, limit, offset}`; only vouchers with at least one attribute are stored |
| `GET /jet/combinations` | `[{code, description, debit: {heads, tags}, credit: {heads, tags}}]` (a head ending in `*` is a prefix) |

Inputs (§6A): `m7.period_end_days`, `m7.books_close_date`, `m7.high_value_threshold`,
`m7.score_threshold`, `m7.seldom_used_max_entries`, `m7.rare_user_max_share_pct`,
`m7.reversal_window_days`, `m7.benford_min_population`, `m7.authorised_journal_users` (table of `user_name`). Types: `integer`, `percent` (a decimal string) and `date` inputs exist; `m7.books_close_date` and `m7.high_value_threshold` have derived defaults (the year end; performance materiality or 500000.00). M7 also reads the M6 inputs `m6.round_amount_multiple`, `m6.round_amount_min`, `m6.generic_narrations`, `m6.weekly_offs` and `m6.additional_holidays`.
CLI: `audit jet <engagement> [--min-score 3]`. Findings are about the entry ("entry with N risk characteristics (SA 240) - examine support and authorisation"); each finding's population description states whether the population reconciled to the trial balance. A not-computable attribute is explained in `notes`, never silently skipped.
Screens: JET overview (reconciliation banner), scored entries, Benford chart, JET settings.

## 6F. M8 Financial Statements (LIVE since M8)

Stage `m8.statements` (depends on `m4.trial_balance`, `m4.opening_balances`; needs an approved mapping and the input `fs.entity_level`).
Amounts are strings with two decimals, in the natural direction of each line (assets, expenses, liabilities and income read positive).
`current_rounded` / `previous_rounded` apply `fs.rounding`; show them on the statements and keep the unrounded amounts for drill-down and exports.

| Method & path | Response |
|---|---|
| `GET /audit-runs/{run_id}/m8/statements` | `{balance_sheet: [Line], profit_and_loss: [Line], tie_outs_ok, tie_outs: [{check_code, ok, difference}]}` in display order |
| `GET /audit-runs/{run_id}/m8/notes?include_suppressed=` | `[Note]`, numbered in order; suppressed notes only when asked |
| `GET /audit-runs/{run_id}/m8/notes/{note_code}` | one `Note` (404 for an unknown code) |
| `GET /audit-runs/{run_id}/m8/tie-outs` | `[{check_code: BS_BALANCE\|TB_TIE\|PROFIT_TO_CAPITAL_TIE, expected, actual, difference, ok, detail}]` |
| `GET /audit-runs/{run_id}/m8/lines/{line_code}/drill` | `{line_code, label, current, previous, components: [{ledger_key, ledger, head, amount, source: ledger\|adjustment\|system, adjustments: [adj_no], reasons: [text]}]}`; a total line returns only its rounding difference, if any |
| `GET /engagements/{id}/fs-adjustments?status=&history=` | the register (current versions; `history=true` lists every version) |
| `POST /engagements/{id}/fs-adjustments` | 201, `{type, description, lines, reason?, source_finding_id?}`; always created `proposed` |
| `PATCH /fs-adjustments/{id}` | edit while `proposed` (writes a new version); 409 once decided |
| `POST /fs-adjustments/{id}/decide` | `{decision: accepted\|rejected, note?, client_acknowledged?}`; a rejection needs a note; 409 when already decided |

`Line`: `{line_code, label, level (0 total, 1 group, 2 line, 3 sub-line), statement, note_ref, note_no, current, previous, current_rounded, previous_rounded, is_total}`.
`previous` is `null` when the engagement has no prior-year data. Lines with no amount in either year are not returned; header lines (`BS.H_EQL`, `BS.H_AS`) carry no amount.
`Note`: `{note_code, note_no, title, content, text, suppressed, suppression_reason}`; `content` is `{columns, rows}` (money as strings) and, by note, also
`partners` (capital note: name, ledgers, opening, movement, closing), `appropriation` (`as_booked`, or `by_ratio` with the label "NOT booked in the accounts"),
`unknown_status` (trade payables: creditors whose MSE status is unrecorded, shown under "others"), `stock` (inventories: how the closing figure was found).
Adjustment: `{id, adj_no, version, type: reclassification|adjustment, description, lines: [{ledger_key|head_code, debit, credit}], reason, source_finding_id, status, client_acknowledged, decision_note, decided_by, decided_at, created_at}`.
Debits must equal credits; each line names a ledger OR a head. Only ACCEPTED adjustments change the statements; any change to the register makes `m8.statements` stale (`INPUTS_CHANGED`).
Adjustments never post to the books.

Findings: `stage=m8.statements`, rule ids `M8.FS.*` (BS_DOES_NOT_BALANCE, TB_TIE, PROFIT_TO_CAPITAL_TIE, UNMAPPED_OR_SUSPENSE, MSE_STATUS_UNKNOWN,
MATURITY_BASIS_MISSING, CAPITAL_MOVEMENT_UNCLASSIFIED, RATIOS_TOTAL_NOT_100, PY_UNCLASSIFIED, PROPOSED_ADJUSTMENTS_OPEN, NEGATIVE_ASSET_OR_LIABILITY_LINE).
Inputs: `fs.entity_level` (I-IV, required), `fs.business_type`, `fs.rounding`, `fs.current_tax`, `fs.profit_appropriation_mode`, `fs.notes_text` (table), `fs.signatories` (table),
and `inventory.closing_stock_value` (needed when the stock ledgers carry no entries in the year; the gate says `STAGE_REQUIREMENT_INPUT`).
Suggestions: kinds `fs_adjustment` (creates a proposed adjustment) and `draft_text` (writes a row of `fs.notes_text`); accepting never accepts the adjustment.
Screens: Balance Sheet, Statement of P&L (current vs previous, note links, drill), Notes, Tie-outs, Audit adjustments, FS settings.

## 6G. M9 GST (LIVE since M9)

Stage `m9.gst` (depends on `m4.trial_balance`, `m4.party_balances`; needs an approved mapping and the input `m9.company_gstin`, which defaults to the client's single active GST registration).
Portal data is engagement-level: files stay when a new snapshot is loaded. Amounts are strings with two decimals.

| Method & path | Response |
|---|---|
| `POST /engagements/{id}/portal-files` | multipart `file`, `kind` (`gstr2b`, `gstr2a`, `gstr1`, `gstr3b`), optional `gstin`, `period` (`2026-08` or `082026`). 201 with `{portal_file_id, kind, gstin, period, format, status: parsed\|failed, is_current, parser_version, row_counts, error, filename, uploaded_at}`. A file that cannot be used is stored with `status: failed` and the reason in `error` (still 201); an identical file is 409; an unknown `kind` or a bad `period` is 422 |
| `GET /engagements/{id}/portal-files?kind=` | `{items: [file], coverage: {kind: {YYYY-MM: {portal_file_id, gstin} \| null}}, periods: [YYYY-MM]}` - the coverage matrix covers the year plus the allowed months after it |
| `GET /portal-files/{id}/documents?section=&limit=&offset=` | `{items: [{id, section, counterparty_gstin, counterparty_name, doc_type, doc_no, doc_date, value, taxable_value, igst, cgst, sgst, cess, itc_available, itc_unavailable_reason, reverse_charge, place_of_supply}], total, limit, offset}` |
| `GET /audit-runs/{run_id}/m9/matches?kind=itc\|outward&bucket=&supplier=&limit=&offset=` | `{items: [Match], total, bucket_counts: {bucket: n}, limit, offset}`; `supplier` searches the party name and GSTIN |
| `GET /audit-runs/{run_id}/m9/summary` | `{gstin, monthly: [{period, rows, sources}], annual: {period: "FY", rows, sources}}` |
| `GET /audit-runs/{run_id}/m9/clause44` | `{table, parties: [...], excluded: [...]}` |
| `POST /engagements/{id}/gst-match-decisions` | 201, `{kind: itc\|outward, books_key, portal_key, decision: accept\|reject, note?}` - a later decision on the same pair replaces the earlier |

`Match`: `{id, kind, tier: exact\|normalized\|amount_differs\|probable\|null, bucket: matched\|matched_with_differences\|probable\|only_in_books\|only_in_portal, books_key, portal_key, differences: {igst\|cgst\|sgst\|cess\|taxable: {books, portal, difference}}, decision_applied: accept\|null, party, gstin, books: {number, date, taxable, tax, doc_type} \| null, portal: {number, date, taxable, tax, period, section, doc_type, itc_available} \| null}`.
`books_key` / `portal_key` are the natural keys to send back with a decision. Only a `probable` row can be decided; `amount_differs` is shown as `matched_with_differences`.
`summary.rows`: `outward {books, gstr1, gstr3b}`, `itc {books, gstr2b, gstr3b}`, `rcm {books, gstr3b}`; each source is `{taxable, igst, cgst, sgst, cess}` (rcm: `{tax}`) or `null` when no return was uploaded for the period. `sources`: `{gstr1, gstr2b, gstr3b, gstr3b_source: [file\|manual]}`.
`clause44.table`: `{total, exempt_nil, composition, other_registered, total_registered, unregistered, unregistered_unknown, registered_no_gst_unclassified}`; `registered_no_gst_unclassified` is a memo INSIDE `other_registered` (registered supplier, no GST on the voucher, ledger not listed as exempt); `unregistered_unknown` is the part of `unregistered` whose registration type is unknown. `parties`: `{party_key, party_name, registration_type, column, amount, vouchers, no_gst_unclassified}`; `excluded`: `{ledger_key, ledger, head, amount, reason}` (ledgers tagged `gst44:out_of_scope` and expenditure that is not a supply).

Supported files in this version: GSTR-2B, GSTR-2A and GSTR-1 as the Excel workbooks (layouts from the sample workbooks, `[VERIFY]` against a real download; amended sections are ignored and listed in `row_counts.ignored`), GSTR-3B as the return JSON (portal / API keys, also wrapped in `data.data`, UTF-8 or UTF-16). The portal JSON of 2B, 2A and GSTR-1, and PDFs, are refused with a reason; for a 3B without a JSON use the input `m9.gstr3b_manual`.
Findings: `stage=m9.gst`, rule ids `M9.ITC.*`, `M9.RCM.*`, `M9.OUT.*`, `M9.GSTIN.*`, `M9.GST.SOURCE_MISSING`, `M9.C44.REGISTRATION_UNKNOWN`, `M9.C44.REGISTERED_NO_GST`. Probable matches are never auto-accepted.
Inputs: `m9.amount_tolerance`, `m9.date_window_days`, `m9.include_2b_periods_after_fy`, `m9.gstr3b_manual` (table: gstin, period, table, field, amount), `m9.company_gstin`, `m9.clause44_exempt_ledgers` (table: ledger_name; the expense ledgers of exempt / nil-rated / non-GST supplies). Params: `gst.itc_time_limit_month_day`, `gst.rule37_days`, `gst.rcm_service_keywords`, `gst.blocked_17_5_keywords`.
Screens: GST data upload and coverage matrix, ITC reconciliation (bucket tabs, supplier filter, accept / reject probable), outward reconciliation, monthly summary, clause 44 with party detail.

## 6H. M10 TDS (LIVE since M10)

Stage `m10.tds` (depends on `m4.trial_balance`; needs an approved mapping, and the input `tds.preceding_year_turnover` for an individual or HUF client or when a ledger is tagged 194Q: the gate says `STAGE_REQUIREMENT_INPUT`).
Every interest figure is an **ESTIMATE** and every 40(a) figure a **LEAD**; show these labels. Section codes are the mapping tags: `194A`, `194C`, `194H`, `194I_a`, `194I_b`, `194J_a`, `194J_b`, `194Q`, `194R`, `194T` (partners; firms and LLPs only), `195` (salary, 192, is not computed).

| Method & path | Response |
|---|---|
| `GET /audit-runs/{run_id}/m10/payee-sections?section=&status=&search=&limit=&offset=` | `{items: [Row], total, totals: {base_total, expected_tds, deducted_tds, short_tds, not_deducted_tds, interest_estimate, lead_amount_40a}, labels, limit, offset}`; `status` is an applicability (`applicable`, `below_threshold`, `not_applicable_entity`, `nil_declared`, `overseas_review`) or one of `not_deducted`, `short`, `excess`, `not_deposited`, `late_deposit`, `has_lead` (else 422); `search` matches name or PAN |
| `GET /audit-runs/{run_id}/m10/events?payee_key=&section=` | `{items: [{payee_key, payee_name, section, event_type: credit\|payment, voucher_id, voucher_key, event_date, base_amount, deductible_base, rate_pct, expected_tds, tds_deducted, deducted_on, allocation_estimated, notes, expense_ledger, narration, parts: [{date, amount, due, paid_on, covered, delay_days}]}], total}` |
| `GET /audit-runs/{run_id}/m10/deposits` | `{items: [{month, section, amount, paid_on, source: books\|input, challan_no, detail: {applied, unapplied}}], calendar: [{month, deducted, covered, uncovered, due_date, paid_on, delay_days, status: in_time\|late\|not_deposited}]}` - the calendar is by month of DEDUCTION |
| `GET /audit-runs/{run_id}/m10/clause34` | `{"34a": [...], "34b": [...], "34c": [...], note}`; 34(a) per section: `total_payment`, `required_to_deduct`, `deducted_at_rate_amount` / `_tax`, `deducted_less_amount` / `_tax`, `deducted_not_deposited`, `expected_tax`; 34(b) per form and quarter: `entered`, `due_date`, `filed_on`, `late_days`, `tds_reported`, `tds_per_books`, `difference`; 34(c): `interest_not_deducted`, `interest_not_paid`, `total_estimate` |

`Row`: `{payee_key, payee_name, pan, deductee_type, section, applicability, base_total, deductible_base, threshold_basis, expected_tds, deducted_tds, short_tds, not_deducted_tds, excess_tds, deposited_tds, max_deposit_delay_days, interest_estimate, lead_base_40a, lead_amount_40a, flags, issues}`; `issues` lists any of `not_deducted`, `short_deducted`, `excess`, `not_deposited`, `late_deposit`, `no_pan`, `lead_40a`; `flags`: `pan_missing`, `lower_certificate`, `transporter_declared`, `allocation_estimated`, `payee_unidentified`, `threshold_category` (the 194A payee category used). The mapping party attribute `payee_category` (`bank_post_office`, `senior_citizen`, `other`, `unknown`) is a new column of the mapping CSV and of the party object.
Deposits are matched to deductions oldest first; a section or a challan is not used to pair them (the challan covers many sections). Rates, thresholds and due dates come from the pack tables `tds.rates`, `tds.thresholds`, `tds.deposit_due_rule`, `tds.statement_due_dates` (every row `[VERIFY]`).
Findings: `stage=m10.tds`, rule ids `M10.TDS.*`; `extra.clause_candidate` is `21(b)` (40(a) lead), `34(b)` (statements) or `34(c)` (interest).
Inputs: `tds.preceding_year_turnover`, `tds.tan`, `tds.statements` (table: form, quarter, filed_on, token_no, tds_reported, includes_all_transactions yes|no|partial), `tds.transporter_declarations` (party_ledger, pan, declaration_received yes|no), `tds.subsequent_payments` (month, section, amount, paid_on, challan_no), `tds.return_due_date` (defaults from the pack).
Deductee side (stage `m10.credits`, no pack parameters; the comparison tolerance is Rs 1):

| Method & path | Response |
|---|---|
| `POST /engagements/{id}/tds-files` | multipart `file`, `kind` (`26as` or `ais`; the AIS / TIS text). 201 `{tds_file_id, kind, pan, financial_year, format, status: parsed\|failed, is_current, parser_version, row_counts, error, filename, uploaded_at}`; a file for another PAN or year, a PDF, or a layout that is not read is stored `failed` with the reason; identical bytes 409; unknown kind 422 |
| `GET /engagements/{id}/tds-files?kind=` | `{items: [file]}` (a newer file of the same kind supersedes the older) |
| `GET /tds-files/{id}/entries?limit=&offset=` | `{items: [{deductor_tan, deductor_name, section, transaction_date, amount_paid_credited, tds_deposited, status, quarter, raw}], total}` |
| `GET /audit-runs/{run_id}/m10/credits?bucket=` | `{items: [{deductor_key, deductor_name, bucket: matched\|variance\|books_only\|26as_only, books: {income, tds, vouchers}, portal: {amount, tds, tan, sections, source: 26as\|ais}, differences: {amount, tds}}], bucket_counts, total}` |

Findings of `m10.credits`: `M10.CR.SOURCE_MISSING` (info), `26AS_INCOME_NOT_IN_BOOKS`, `TDS_NOT_IN_26AS`, `TDS_IN_26AS_NOT_BOOKED`, `AIS_OTHER_INFORMATION` (info; each SFT row is listed, never matched to the books).
A short deduction is `M10.TDS.SHORT_DEDUCTED` ("Short deduction review", `extra.full_base`, `extra.implied_undeducted_base`); it is not part of `M10.TDS.40A_IA_LEAD`.
Screens: TDS dashboard, payee x section table (drill to events and vouchers), deposits calendar, clause 34 preview, TDS settings (inputs); 26AS / AIS upload and reconciliation (bucket tabs).

## 6I. M11 Form 3CD (LIVE since M11; the computed clauses marked below are pending)

Stage `m11.form3cd` (hard dependencies `m4.trial_balance`, `m4.inventory`, `m4.party_balances`, `m8.statements`; optional `m6.scrutiny`, `m9.gst`, `m10.tds`; needs an approved mapping). The baseline is per run;
the auditor's edits are engagement-level and are applied on read, so an edit never needs a new run.

Clause status: `auto`, `needs_input`, `source_missing`, `not_applicable` (baseline) and, once the auditor has acted, `edited`, `reviewed` or `not_applicable`. `baseline_changed: true` means the baseline of the clause is
not what the edit was made against (reconfirm).

| Method & path | Response |
|---|---|
| `GET /form3cd/catalog?version=` | `{form_version, checksum, clauses: [{clause, title, applies_to, source, source_ref, shape, default, utility_sections, entry}]}` (83 clauses, form AY2026-27); `entry` tells the front end how the clause is entered (see below) and is `null` for clauses that are computed or not yet mapped |
| `GET /engagements/{id}/form3cd` | `{form_version, audit_run_id, form: 3CA\|3CB\|unknown\|null, form_reason, counts: {status: n}, resolved, total, clauses: [Clause]}` of the latest completed run |
| `GET /engagements/{id}/form3cd/clauses/{clause}` | one `Clause` plus `history` (404 for an unknown clause) |
| `PUT /engagements/{id}/form3cd/clauses/{clause}` | `{status: edited\|reviewed\|not_applicable, override_value?, remarks?, reason?}`; `not_applicable` needs a `reason`; `edited` needs an `override_value` or `remarks`; the value must have the clause's shape (422) |
| `GET/PUT /engagements/{id}/report-particulars` | `{version, form: 3CA\|3CB, signing_member_id, place, report_date, udin, observations: [{text, finding_ids}], other_law, other_auditor}`; every PUT writes a new version |
| `GET/PUT /firm-profile` | `{firm_name, frn, address}` |
| `GET/PUT /firm-members` | list of `{id?, name, membership_no, is_partner}` (a PUT replaces the list; a member who signs a report cannot be removed: 409) |

`Clause`: `{clause, title, applies_to, source, source_ref, shape, default, utility_sections, entry, baseline: {value, status, note, lineage, used_heads}, value, status, edited, remarks, reason, edit_version, baseline_changed}`.

**Clause entry (`entry`).** Two kinds, both sent as the `override_value` of `PUT /engagements/{id}/form3cd/clauses/{clause}`:
* `{type: "rows", fields: [{key, label, kind, required, options?}]}`: the value is `{"rows": [{<key>: <value>, ...}]}`. `kind` is `text | amount (rupees, rounded half up at export) | number (percent) | date (YYYY-MM-DD) | yn | enum (pick `options[].code`) | pan | aadhaar | address ({line1, line2?, city?, state (utility state code), pincode})`. Clauses: 9(b), 12, 15, 17, 20(a), 21(e)-(i), 23, 27(b), 29A, 29B, 30, 30A, 30B, 30C, 32(a), 33, 36A, 36B, 41, 42. "Nil" or `{"rows": []}` means none.
* `{type: "answer", detail: "amount"|"details", answers: [...]}`: the value is `"Yes"`, `"No"` or `"Not applicable"` (where listed) or `{"answer": "Yes", "amount": 1500}` / `{"answer": "Yes", "details": "..."}`. Clauses: 32(c), 32(d), 32(e), 37, 38, 39.
A clause marked `needs_input` writes nothing and leaves its flag unset until the auditor confirms it (status `edited` or `reviewed`).
`lineage` carries the source (and, for findings-based clauses, `concluded` and `pending_findings` finding ids); `used_heads` the run of each source stage used.
Value shapes: `text`, `object`, `table` (usually `{rows: [...]}`, or the string `Nil` / `Not applicable`), `yes_no`.
Findings `stage=m11.form3cd`: `M11.APPLICABILITY.NOT_INDICATED`, `M11.FORM.SELECTION_UNKNOWN`, `M11.CLAUSE.NEEDS_INPUT` (one per clause, info), `M11.CLAUSE.SOURCE_MISSING` (one per clause, info).
Computed clauses: 18, 20(b), 21(c), 22, 25, 26, 31(a), 31(c) (31(b) is entered). Their inputs are engagement inputs `c18.blocks`, `c20b.deposits`, `c21c.partners`, `c22.vendors`, `c25.items`, `c26.sums` (a table cell cannot be empty: an optional date is empty text, an optional rate or day count is 0). `GET /audit-runs/{run_id}/m11/{depreciation|partners-40b|sec43b|msme|employee-funds}` returns `{table, audit_run_id, items: [row], total}`; unknown name: 404. Findings: `M11.DEP.NEGATIVE_BLOCK`, `M11.36_1_VA.LATE_DEPOSIT`, `M11.43BH.UNPAID_BEYOND_LIMIT`, `M11.43B.NOT_PAID`, `M11.40B.INADMISSIBLE`, `M11.41_1.ITEM`.
Screens: Form 3CD workspace (clause list with status chips and a progress bar from `resolved` / `total`), clause editor (baseline against edit, lineage, remarks, `baseline_changed` banner), report particulars, firm profile.

## 6J. M12 Review, sign-off and exports (LIVE since M12; e-filing JSON mapping incomplete)

Roles come from the engagement input `engagement.team`; send `X-User-Id` (placeholder authentication). Stage sign-off statuses: `prepared`, `reviewed`, `invalidated` (the stage was run again or became stale).

| Method & path | Response |
|---|---|
| `GET /engagements/{id}/review` | `{engagement_status, locked, stages: [{stage_key, title, required, audit_run_id, has_head, stale, stale_reasons, open_findings, needs_reconfirmation, signoff: {status, prepared_by, prepared_at, reviewed_by, reviewed_at, invalidated_reason, note}\|null}], notes: {open, answered, cleared}, readiness: {under_review: {ready, errors[]}, signed_off: {ready, errors[]}}, engagement_signoff}` |
| `POST /engagements/{id}/review/stages/{stage_key}/prepare` | body `{note?}`; roles preparer, reviewer or partner; 409 when the stage has no run or is stale |
| `POST /engagements/{id}/review/stages/{stage_key}/review` | body `{carry_open_note?}`; reviewer or partner who is not the preparer; 409 when findings (not `info`) are open, investigating or escalated, unless `carry_open_note` is given, or when a finding needs reconfirmation |
| `POST /engagements/{id}/transitions` | body `{to: under_review\|signed_off\|in_audit, note?}`; 200 `{from, to}`; 409 `{errors: [{code: TRANSITION_CONDITION, message}]}` lists every unmet condition; signed_off needs the partner role; reopening needs the partner role and a note |
| `GET/POST /engagements/{id}/review-notes` | list threads (`?status=&object_type=`, each with `replies`) / create `{object_type, object_id, text, assignee_id?}` or reply `{thread_id, text}` |
| `PATCH /review-notes/{id}` | `{status: open\|answered\|cleared, assignee_id?}`; clearing needs reviewer or partner |
| `POST /engagements/{id}/exports` | `{type, options?}` -> 202 `{export_job_id, status, draft}`; types `workpapers_xlsx, fs_xlsx, fs_pdf, form3cd_xlsx, form3cd_pdf, form3cd_json, findings_xlsx, full_pack_zip`; options `allow_stale`, `html_only`, and for findings `stages`, `severity`, `status`; 409 with `errors[]` (`EXPORT_STAGE_MISSING`, `EXPORT_STAGE_STALE`) or when the engagement is signed off |
| `GET /engagements/{id}/exports` | jobs with their artefacts |
| `GET /export-jobs/{id}` | `{status: queued\|running\|completed\|failed, error, draft, pins, validation_report, artifacts: [{id, filename, media_type, content_checksum, size_bytes, superseded, manifest}]}` |
| `GET /export-artifacts/{id}/download` | the file |

`form3cd_json` writes the utility file (`{metadata, data}`) only when the schema accepts it and no row has a problem; with `options.allow_incomplete` it is also written while clauses are unresolved or unmapped, named `...-INCOMPLETE-DRAFT.json`. Otherwise the job is `failed` with no artefact and the report says why. `validation_report` is `{form, schema_version, valid, complete, incomplete_draft?, schema_errors: [{path, message, section, clauses}], unresolved_clauses: [{clause, title, status}], unmapped_clauses: [{clause, title, utility_sections}] (clauses that carry data but have no mapping yet), row_problems: [{clause, row, field, message}], note}`. Show `row_problems` next to the clause rows.
`PUT /engagements/{id}/report-particulars` also takes `report_options: {style?: I|We, head_office?, branches?: 0-999, account_type?: profit_and_loss|income_and_expenditure}` (the GET returns it); an empty option is not defaulted in the record, the export pre-fills the style and account type and lists what is still to be entered. The Form 3CD export has a `Report` sheet with the 3CA / 3CB wording.
Screens: Review dashboard (stage rows with sign-off buttons, stale badges, open-finding counts, transition panel listing unmet conditions), Review notes (threads on any object), Exports (type and options, job progress, artefact list with checksums, download, validation report), Sign-off confirmation (partner only, shows the pins).

## 6K. M13 Agent layer (LIVE since M13; the agent layer exists only when a firm switches AI on)

AI is OFF by default for every firm. Errors of this module: 403 `{detail, code: "LLMDisabled"}` (AI off for the firm or for that agent), 429 `LLMBudgetExceeded`, 422 `LLMRefusal` (the model declined), 502 `LLMOutputError`, 503 other model errors.

| Method & path | Response |
|---|---|
| `GET/PUT /firm/ai-settings` | `{enabled, use_firm_history, allow_party_names, debug_capture, monthly_budget_usd (decimal string\|null), style_guide, alias_flags: {alias: false}, aliases: [...], debug_capture_note}`; PUT takes any subset; 422 on a wrong type or an unknown key. No admin role exists yet: any user of the firm can change it |
| `POST /engagements/{id}/agents/{alias}/run` | body `{scope?}`; alias `mapping_suggest` (scope `{ledger_keys?}`; draft mapping version needed), `narration_leads` (`{limit?, narration?}`), `triage`, `py_ledger_link`, `clause_draft` (scope `{target: clause_remark\|finding_observation\|fs_note, clause\|finding_id\|note_code}`); 202 `{agent_run_id, status: queued}`; 403 when AI is off |
| `GET /engagements/{id}/agent-runs` | list of runs |
| `GET /agent-runs/{id}` | `{id, alias, status: queued\|running\|completed\|failed, suggestion_count, llm_call_ids, notes: [text of everything dropped, refused or skipped], error, cost_usd, created_at, finished_at}` |
| `POST /engagements/{id}/ask` | `{question}` -> `{plan_id, plan, validation: {valid, errors: [{code, path, message}]}, explanation, columns, rows, truncated, stats: {row_count, ms, result_digest}}`; an invalid plan is returned with its errors and not executed |
| `GET/POST /engagements/{id}/saved-queries` | list / `{plan_id, name}` -> 201 |
| `POST /saved-queries/{id}/run` | the same shape as ask; NO model call |
| `POST /law/ask` | `{question, engagement_id?}` -> `{answer, citations: [ref_id], found, entries}`; `found: false` and "the law pack has nothing relevant" when nothing is retrieved |
| `GET /firm/ai-usage?from=&to=` | `{items: [{alias, model_id, calls, input_tokens, output_tokens, cost_usd}], month_cost_usd}` |
| `GET /engagements/{id}/review-order` | `{order: [finding ids], groups, reasons, suggestion_id}` of the latest ACCEPTED triage suggestion (empty when none) |

Suggestions appear in the §6A inbox with `verifier_status` (`not_required`, `passed`, `failed`) and `verifier_report` (`{status, deterministic: {passed, unmatched: [{type, token, reason}]}, model: {ran, passed, sentences: [{sentence, verdict, reason}], error}}`); `failed` cannot be accepted.
Kinds written by agents: `ledger_mapping`, `tax_tag`, `party_attribute` (payloads as M5), `finding_lead` (payload `{title, detail, severity: low, category, rule_id: AI.NARRATION.*, amount}`; accepting creates a draft manual finding), `draft_text` (payload `{target, text, claims, ...}`; accepting writes an fs note, a Form 3CD clause remark or a finding comment), `triage_rank`, `py_ledger_link`.
Always label AI content "AI suggestion - requires review". Screens: AI settings (with usage), suggestions inbox (kind filter, confidence, rationale, evidence, verifier badge and report), Ask your books (plan in plain words, results, save), law library Q&A, agent run toasts.

## 6L. Frontend prerequisites: session, firm users, firm-wide engagements, dashboard (LIVE)

Added for the web app (FRONTEND_PLAN §3). No migration. All except dev login need the identity headers (§1.1).

| Method & path | Request | Response |
|---|---|---|
| `POST /session/dev-login` | `{email}` (case-insensitive, trimmed) | 200 `{user: {id, email, role}, firm: {id, name}}`; 404 `{detail: "No user with this e-mail"}`; **404 for every call** when `AUDIT_ALLOW_DEV_LOGIN=false` (prod). No password (KNOWN_LIMITATIONS F1). Records audit event `session.dev_login` |
| `GET /me` | — | 200 same shape as dev login, from `X-User-Id`; 401 when the header names no user |
| `GET /firm/users` | — | bare list `[{id, email, role, created_at}]`, sorted by e-mail |
| `POST /firm/users` | `{email, role?}` | 201 user; 409 duplicate e-mail in the firm (case-insensitive); 422 `errors[]` codes `EMAIL_FORMAT` (field `email`), `ROLE_UNKNOWN` (field `role`). Allowed roles = values already in `app_user.role` plus the default `auditor` |
| `GET /engagements?search=&status=&fy_label=&limit=&offset=` | — | paged `{items: [{id, client_id, client_name, client_pan, constitution, fy_label, assessment_year, status, rule_pack, active_snapshot: {id, status} \| null, updated_at}], total, limit, offset}`, newest updated first; `search` = client name contains / PAN prefix |
| `GET /dashboard` | — | `{counts: {clients, engagements_by_status: {status: n}}, open_findings_by_severity: {high, medium, low, info}, attention: [{engagement_id, client_name, fy_label, reason_code, message}], recent_activity: [{action, object_type, object_id, engagement_id, actor_email, at}]}` |

Dashboard notes (as built): `clients` excludes archived clients. Open findings = status `open`, `investigating` or
`escalated`, in the current scope (stage heads + manual leads), summed over the 50 most recently updated engagements
that are not `signed_off` / `archived`. `attention` (max 20) scans the same engagements; reason codes
`READINESS_BLOCKED` (first blocking readiness item not ok), `SNAPSHOT_WARNINGS_OPEN`, `STAGES_STALE`,
`MAPPING_DRAFT_PENDING`, `REVIEW_NOTES_OPEN`. `recent_activity` = last 20 audit events of the firm (ids only);
`engagement_id` is set when the event object is an engagement or its detail names one, else `null`.

---

## 7. Suggested frontend structure (non-binding)

* React + TypeScript; a typed API client generated from `/openapi.json` (e.g. `openapi-typescript`),
  wrapped in one `apiClient` module that injects identity headers and normalises both error shapes.
* Server-state library with polling support (e.g. TanStack Query `refetchInterval` for job status).
* A `Money` component that takes a decimal string and renders Indian grouping; a `DrCr` pair component.
* Feature folders mirror backend modules: `clients/`, `engagements/`, `ingestion/`, `issues/`,
  `snapshots/`, later `audit/`, `mapping/`, `findings/`, `statements/`, `gst/`, `tds/`, `form3cd/`, `exports/`.

## 8. Static content the UI needs

**Tally export instructions** (Data tab help panel; `[VERIFY]` menu paths against current TallyPrime):
TallyPrime → open the company → *Export* (Alt+E) → *Masters* and *Transactions* (or *All Masters*
+ *Day Book*) → format **XML (Data Interchange)** or **JSON** → period = the engagement FY → export
to a folder → upload that file here. Exporting once with masters and vouchers together is preferred.
One file per company per FY.

---

## 9. Known backend gaps (backend owners: fix in the listed module)

| # | Gap | Impact on UI | Fix in |
|---|---|---|---|
| ~~G1~~ | ~~No CORS middleware~~ **CLOSED in M2** | — | `AUDIT_CORS_ORIGINS` |
| ~~G2~~ | ~~No endpoint to list uploads / jobs~~ **CLOSED in M2** (§5.12, §5.13) | — | — |
| ~~G3~~ | ~~M1 endpoints not firm-scoped~~ **CLOSED in M2** | — | — |
| ~~G4~~ | ~~No bulk disposition endpoint~~ **CLOSED in M3** (`POST /ingestion-jobs/{id}/issues/bulk-disposition`, §6A) | — | — |
| ~~G5~~ | ~~No ledger / voucher browsing endpoints~~ **CLOSED in M4** (explorer endpoints, §6B) | — | — |

## 10. Changelog

| Version | Module | Change |
|---|---|---|
| 1.0 | M1, M2 | Initial contract: M1 live endpoints; M2 planned onboarding endpoints; gaps G1–G5 |
| 1.1 | M3 | §6A audit runs, stages, findings, inputs, suggestions, rule/law library; full engagement lifecycle; G4 planned |
| 1.2 | M4 | §6B explorer (TB, ledger statement, day book, voucher detail, stock), M4 run outputs, prior-year helpers; G5 planned |
| 1.3 | M5 | §6C mapping versions, entries, preview/validate/approve, CSV, taxonomy & tags |
| 2.1 | M7 (implemented) | §6E LIVE: shapes documented as built; input type `percent`; `GET /audit-runs/{id}/m7/profile`, `/m7/entries`, `GET /jet/combinations`; CLI `audit jet` |
| 2.0 | M6 (implemented) | §6D LIVE: shapes documented as built; new input type `integer`; `GET /rules/{rule_id}/metrics`, `GET /calendars/india/{year}`, `GET /audit-runs/{run_id}/m6/cash-summary`; CLI `audit findings --rule` |
| 1.9 | M5 (implemented) | §6C LIVE: shapes documented as built; extra codes `MAP_PORTION_INVALID`, `MAP_DRAFT_EXISTS`, `MAP_NO_SNAPSHOT`, `MAP_NO_RULESET`, warning codes; suggestion kind `party_attribute`; gate code `STAGE_REQUIREMENT_MAPPING_COVERAGE` |
| 1.4 | M6 | §6D scrutiny findings families, cash summary, rule metrics, holiday calendar |
| 1.6 | M2 (implemented) | §5.12–5.13 upload/job listings; CORS enabled; M1 routes firm-scoped; G1–G3 closed; extra codes `TRUST_12AB_OUT_OF_SCOPE`, `FIELD_REQUIRED`; `needs_revalidation` |
| 1.7 | M3 (implemented) | §6A LIVE: finding transitions pinned to the plan diagram, response shapes documented, `missing_required`, `DEPENDENCY_RERUN`, manual leads, archive note rule, input documents; G4 closed |
| 1.8 | M4 (implemented) | §6B LIVE: explorer, run outputs, prior-year candidates/template, `py_ledger_link` suggestions; shapes documented as built; G5 closed |
| 2.9 | Frontend prerequisites | §6L LIVE: dev login, `GET /me`, firm users, firm-wide engagement list, dashboard |
| 2.8 | M12 follow-up | clause `entry` (typed row fields) in the Form 3CD catalogue; e-filing JSON: flags, 3CA/3CB Declaration, signatory, 28 clause sections, `allow_incomplete`, `unresolved_clauses`, `row_problems` |
| 2.7 | M13 (implemented) | §6K LIVE: AI settings and usage, agent runs, ask your books with saved queries, law answers, review order; verifier report on suggestions |
| 2.6 | M12 (implemented) | §6J LIVE: review dashboard, stage sign-off, transitions, review notes, export jobs and downloads; e-filing JSON validates but is not fully mapped |
| 2.5 | M11 (implemented) | §6I LIVE: catalogue, assembly, overlay, report particulars, firm profile, computed clauses 18, 20(b), 21(c), 22, 25, 26, 31(a)/(c) and their work-table endpoint |
| 2.4 | M10 (implemented) | §6H LIVE: deductor side and 26AS / AIS reconciliation as built |
| 2.3 | M9 (implemented) | §6G LIVE: portal files, matches, summary, clause 44, match decisions as built |
| 2.2 | M8 (implemented) | §6F LIVE: statements, notes, tie-outs, drill-down, adjustments register as built |
| 1.5 | M7–M13 | §6E JET, §6F statements & adjustments, §6G GST, §6H TDS, §6I Form 3CD, §6J review & exports, §6K agents |

**END OF FRONTEND API CONTRACT**
