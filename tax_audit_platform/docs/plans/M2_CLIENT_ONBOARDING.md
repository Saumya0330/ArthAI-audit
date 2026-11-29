# Module M2 — Client Onboarding (PAN / GSTIN, Client Profile, Engagement Facts)

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1 (implemented)
**Read first**: `00_MASTER_PLAN.md` (binding contracts C1–C10, global DO/DON'T list)
**Migration**: `0002_m2_client_onboarding` (down_revision `0001`)

---

## 1. Purpose & position in the flow

M2 is step **[1]–[2]** of the user journey: the auditor types the client's **PAN**, the system
validates it, derives the constitution, rejects companies, records the client profile and GST
registrations, and creates an **engagement** (one client × one financial year) with the facts the
audit will need later (44AB applicability answers, 3CA/3CB indicator, partners/members).

After M2, the user uploads the Tally export through M1 (unchanged).

```
PAN ─► validate ─► constitution ─► client profile ─► GSTINs (0..n) ─► engagement (FY)
                                                           │               ├─ profile (applicability facts)
                                                           │               └─ members (partners / trustees / karta …)
                                                           ▼
                                   M1 upload & ingest ─► DQ017 cross-checks Tally company PAN/GSTIN
```

## 2. Scope / non-goals

**In scope**
1. Offline PAN validation and constitution derivation; rejection of companies.
2. Offline GSTIN validation (format, state code, checksum, PAN segment).
3. Client CRUD with firm scoping; GST registrations per client.
4. `ClientLookupProvider` interface with a `ManualProvider` only (future vendor plugs in).
5. Engagement creation under a client with FY → AY derivation and rule-pack selection.
6. Engagement profile: facts needed to decide 44AB applicability and 3CA vs 3CB later.
7. Engagement members (partners, designated partners, members, trustees, karta…).
8. Readiness checklist endpoint used by the frontend and later by M3.
9. New data-quality check **DQ017** comparing the Tally company's PAN/GSTIN to the client.
10. Firm-context dependency `get_current_firm_id`.

**Non-goals (do NOT build in M2)**
* Any call to the GST portal or a paid API (decision U3). No scraping.
* Final 44AB applicability decision or 3CA/3CB decision — M2 only **stores facts**; M11 decides
  using M3 rule parameters and actual turnover from the trial balance.
* Other 3CD Part-A/B facts (books of account, method of accounting, etc.) — they go into M3's
  generic `engagement_input` store.
* Login/auth, user management, client portal.
* Live Tally connection.

## 3. Inputs and outputs

| Direction | What | Where |
|---|---|---|
| Reads | `firm`, `app_user`, `client`, `engagement` | `app/models/tenancy.py` |
| Reads | Tally COMPANY `source_record.payload` (DQ017 only) | `app/models/staging.py` |
| Reads | active snapshot / ingestion issues (readiness only) | `snapshot_service`, `ingestion_issue` |
| Writes | extended `client`, new `client_gst_registration`, extended `engagement`, new `engagement_profile`, new `engagement_member` | this module |
| Consumed by | M3 (readiness, rule pack), M10 (member PANs for TDS context), M11 (Part-A particulars: name, address, PAN, GSTINs, status, previous year, AY, applicability clause, members & profit-sharing ratios), M12 (report headers) | — |

## 4. Legal & professional grounding

All items `[VERIFY]` until the CA reviewer signs off. Keep citations in code comments next to the
constant tables.

| Topic | Rule | Source |
|---|---|---|
| PAN structure | 10 characters: 5 letters, 4 digits, 1 letter. 4th character = holder status. 10th = check letter (algorithm not public → **do not validate it**). | Income-tax Dept PAN structure; Sec 139A `[VERIFY]` |
| PAN 4th character | `P` Individual · `H` HUF · `F` Firm / LLP · `A` AOP · `B` BOI · `T` Trust · `J` Artificial juridical person · `L` Local authority · `G` Government · `C` Company · (some sources list `E` for LLP) | `[VERIFY]` — keep as a data table, not scattered `if`s |
| GSTIN structure | 2-digit state code + 10-char PAN + entity number (1–9, A–Z) + `Z` (default) + check character | CGST Rules, Rule 10 / GST portal `[VERIFY]` |
| GSTIN check character | Mod-36 checksum over the first 14 characters (algorithm in §6.2) | GSTN `[VERIFY]` with real GSTINs once |
| One PAN, many GSTINs | A person registers separately per State/UT; multiple registrations in one State possible (business verticals / SEZ) | CGST Act Sec 25 `[VERIFY]` |
| Previous year | Ends 31 March; for a newly set-up business starts on set-up date | IT Act Sec 3 |
| Assessment year | Year following the previous year | IT Act Sec 2(9) |
| Tax audit applicability (facts to capture) | Business turnover > ₹1 crore, or > ₹10 crore when cash receipts and cash payments are each ≤ 5%; profession gross receipts > ₹50 lakh; presumptive-scheme cases 44AB(c)/(d)/(e) incl. Sec 44AD(4) lock-in and 44ADA lower-income declaration | IT Act Sec 44AB, 44AD, 44ADA `[VERIFY]` — **values belong in the M3 rule pack, not in M2** |
| Form 3CA vs 3CB | 3CA when accounts are already audited under any other law (e.g. LLP Act 2008 Sec 34 + LLP Rules Rule 24(8) thresholds, State Public Trust Acts, Co-op Societies Acts); otherwise 3CB | IT Rules Rule 6G `[VERIFY]` |
| Charitable trusts | Trusts/institutions registered u/s 12AB / approved u/s 10(23C) are audited in Form 10B/10BB, **not** 3CD — out of scope for v1 | IT Act Sec 12A(1)(b), Rule 17B `[VERIFY]` |
| Partners & profit-sharing ratio | Reported in Form 3CD Part-A (members/partners and changes during the year) | Form 3CD clause 9 `[VERIFY clause number for AY 2026-27]` |
| GST registration in 3CD | Indirect-tax registration numbers are reported in Part-A | Form 3CD clause 4 `[VERIFY]` |

Secondary reading (explanatory only): CORAA's Sec 44AB automation page and blog posts on tax-audit
applicability; ICAI Guidance Note on Tax Audit, chapter on Sec 44AB applicability.

## 5. Data model

Conventions from master §3 apply (UUID PKs, `timestamptz`, `firm_id`, no floats).
**No DB-level CHECK constraints on `client.pan` / `client.constitution`** — M1 test factories insert
`constitution="company"` rows directly; validation lives in the service layer. New tables may use
CHECK constraints on their own new columns.

### 5.1 `client` — extend (existing table, `app/models/tenancy.py`)

| Column | Type | Notes |
|---|---|---|
| `name` (existing) | text | Legal name as on PAN |
| `pan` (existing) | text | Upper-cased, stripped. Unique per firm (see indexes) |
| `constitution` (existing) | text | One of the codes in §6.1 table (`individual`, `huf`, `partnership_firm`, `llp`, `aop`, `boi`, `trust`, `ajp`, `local_authority`, `government`) |
| `pan_holder_type` | text(1), null | 4th PAN character as entered |
| `trade_name` | text, null | |
| `llpin` | text, null | Required when `constitution = llp`; format `AAA-9999` `[VERIFY]` |
| `commencement_date` | date, null | Date of incorporation / commencement of business |
| `address` | jsonb, null | `{line1, line2, city, district, state_code, pincode}` — pincode 6 digits |
| `state_code` | text(2), null | Principal state (GST state code list §6.3) |
| `nature_of_business` | text, null | Free text |
| `business_codes` | jsonb, null | List of ITR "nature of business" codes `[VERIFY code list]`; validated in M11, stored as given here |
| `gst_registration_status` | text, not null, default `unknown` | `registered` \| `unregistered` \| `unknown` |
| `is_registered_12ab` | bool, null | Only meaningful for trusts |
| `onboarding_status` | text, not null, default `legacy` in migration / `draft` for new rows | `draft` \| `complete` \| `legacy` \| `archived` |
| `lookup_source` | text, not null, default `manual` | `manual` or `provider:<name>` |
| `updated_at` | timestamptz, null | |
| `archived_at` | timestamptz, null | |

**Indexes**: partial unique `(firm_id, pan) WHERE pan IS NOT NULL AND onboarding_status <> 'archived'`;
index `(firm_id, name)`. The migration must **first check for duplicate `(firm_id, pan)` pairs** and
abort with a clear message listing counts (not PANs) if any exist.

**Migration back-fill**: all existing rows get `onboarding_status = 'legacy'` (they were created
before validation existed). Legacy clients keep working with M1; M2 endpoints show them with a
"needs re-validation" flag and `PATCH` can upgrade them to `complete` after passing validation.

### 5.2 `client_gst_registration` — new

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `firm_id` | uuid FK firm, not null | |
| `client_id` | uuid FK client, not null | |
| `gstin` | text(15), not null | Upper-cased |
| `state_code` | text(2), not null | = `gstin[0:2]` |
| `registration_type` | text, not null, default `regular` | `regular` \| `composition` \| `casual` \| `sez_unit` \| `sez_developer` \| `isd` \| `other` `[VERIFY list]` |
| `status` | text, not null, default `active` | `active` \| `cancelled` \| `suspended` (as declared by the user) |
| `effective_from` | date, null | |
| `cancelled_from` | date, null | Required if `status = cancelled` |
| `trade_name` | text, null | |
| `principal_place` | jsonb, null | Same shape as `client.address` |
| `is_primary` | bool, not null, default false | At most one primary per client (partial unique index) |
| `source` | text, not null, default `manual` | |
| `created_at` / `updated_at` | timestamptz | |

Unique `(client_id, gstin)`. GSTINs are **never hard-deleted** once an engagement exists for the
client — use `status`. M11 needs to know which registrations existed during the FY
(`effective_from` / `cancelled_from` vs FY dates).

### 5.3 `engagement` — extend (existing table)

| Column | Type | Notes |
|---|---|---|
| `rule_pack` | text, not null, default `it1961` | `it1961` if `fy_start < 2026-04-01`, else `it2025` (§6.4) |
| `fy_label` | text, null | `"2025-26"`; filled for new rows, back-filled from `fy_start` in migration |
| `updated_at` | timestamptz, null | |

Partial unique index `(client_id, fy_start) WHERE status <> 'archived'` — check for duplicates first,
same as §5.1. Keep `status` default `active` (M1 behaviour). **M3 owns the engagement lifecycle**;
M2 only uses `active` and `archived`.

### 5.4 `engagement_profile` — new (1:1 with engagement)

Typed facts needed **before** the audit, used by M11 to decide applicability and form type.
Every answer allows `unknown`.

| Column | Type | Meaning |
|---|---|---|
| `engagement_id` | uuid PK + FK | |
| `firm_id` | uuid, not null | |
| `activity_type` | text | `business` \| `profession` \| `both` \| `unknown` |
| `profession_category` | text, null | For professions notified u/s 44AA (legal, medical, engineering, architecture, accountancy, technical consultancy, interior decoration, other notified) `[VERIFY list]` |
| `cash_receipts_within_limit` | text | `yes` \| `no` \| `unknown` — auditee's declaration that cash receipts ≤ 5% of total receipts |
| `cash_payments_within_limit` | text | same for payments |
| `presumptive_scheme` | text | `none` \| `44AD` \| `44ADA` \| `44AE` \| `44BB` \| `44BBB` \| `unknown` |
| `declared_profit_below_presumptive` | text | `yes` \| `no` \| `unknown` |
| `sec_44ad4_applicable` | text | `yes` \| `no` \| `unknown` — opted out of 44AD within the lock-in period |
| `income_exceeds_basic_exemption` | text | `yes` \| `no` \| `unknown` |
| `audited_under_other_law` | text | `yes` \| `no` \| `unknown` |
| `other_law_name` | text, null | Required if previous = `yes` (e.g. "LLP Act 2008") |
| `other_audit_report_date` | date, null | |
| `tax_regime_opted` | text | `default_new` \| `opted_out_old` \| `not_applicable` \| `unknown` `[VERIFY: Sec 115BAC for individuals/HUF/AOP/BOI/AJP; firms/LLPs not covered]` |
| `declared_turnover` | numeric(18,2), null | Optional estimate; M11 uses TB turnover instead |
| `declared_gross_receipts` | numeric(18,2), null | Optional estimate (profession) |
| `notes` | text, null | |
| `updated_by`, `updated_at` | | |

### 5.5 `engagement_member` — new

Partners, designated partners, members, trustees, karta/coparceners, beneficiaries.

| Column | Type | Notes |
|---|---|---|
| `id`, `firm_id`, `engagement_id` | | |
| `name` | text, not null | |
| `pan` | text, null | Validated with the same PAN validator; any 4th character allowed (a partner may be a company or firm) |
| `role` | text, not null | `partner` \| `designated_partner` \| `member` \| `trustee` \| `karta` \| `coparcener` \| `beneficiary` |
| `profit_share_pct` | numeric(9,4), null | |
| `is_working_partner` | bool, null | Needed by Sec 40(b) checks in M11 |
| `capital_interest_rate_per_deed` | numeric(9,4), null | Rate authorised by the deed (M11 compares with the Sec 40(b) ceiling) |
| `remuneration_terms` | text, null | Free text as per deed |
| `capital_ledger_name` | text, null | Name of the partner's capital/current ledger in Tally; M5 resolves it to a `ledger` row in the active snapshot via `normalize_name_key` |
| `joined_on`, `left_on` | date, null | For "change in partners during the year" |
| `deed_date` | date, null | |
| `created_at`, `updated_at` | | |

### 5.6 Required members per constitution (readiness rule)

| Constitution | Required |
|---|---|
| `partnership_firm` | ≥ 2 rows with role `partner` |
| `llp` | ≥ 2 rows with role `designated_partner` (plus any `partner`) |
| `huf` | exactly 1 `karta` |
| `aop`, `boi` | ≥ 2 `member` |
| `trust` | ≥ 1 `trustee` |
| others | none |

Profit-share totals ≠ 100.0000 (for firms/LLPs/AOPs where shares are given) → readiness **warning**
(not an error; deeds can specify losses differently).

### 5.7 Purge
None of these tables are keyed on `snapshot_id` → **no change** to `cleanup.py::_PURGE_SQL`.

## 6. Logic & algorithms

All validators are **pure functions** in `app/onboarding/validators.py` (no DB), returning a result
object `{valid: bool, normalized: str, errors: [ {code, message} ], warnings: [...] , derived: {...}}`.
Error codes are stable strings (frontend maps them to messages): e.g. `PAN_FORMAT`,
`PAN_COMPANY_NOT_SUPPORTED`, `GSTIN_FORMAT`, `GSTIN_STATE_CODE`, `GSTIN_CHECKSUM`,
`GSTIN_PAN_MISMATCH`, `GSTIN_NON_STANDARD`, `LLPIN_FORMAT`, `FY_INVALID`, `AY_MISMATCH`.

### 6.1 PAN validation and constitution

1. Normalise: strip whitespace, upper-case.
2. Regex `^[A-Z]{5}[0-9]{4}[A-Z]$` else `PAN_FORMAT`.
3. 4th character → allowed constitutions (data table in `app/onboarding/reference_data.py`):

| 4th char | Allowed `constitution` values | Note |
|---|---|---|
| P | `individual` | proprietorship = individual |
| H | `huf` | |
| F | `partnership_firm`, `llp` | user must choose |
| E | `llp` | `[VERIFY]` whether issued |
| A | `aop` | |
| B | `boi` | |
| T | `trust` | warn if `is_registered_12ab = true` (out of scope, §4) |
| J | `ajp` | |
| L | `local_authority` | |
| G | `government` | |
| C | — | **reject** `PAN_COMPANY_NOT_SUPPORTED` |
| anything else | — | reject `PAN_FORMAT` |

4. The supplied `constitution` must be in the allowed list, else `CONSTITUTION_PAN_MISMATCH`.
5. 5th character (initial of surname/name) is **not** checked — names on PAN vary.
6. 10th character is **not** checked (algorithm not public).

### 6.2 GSTIN validation

1. Normalise: strip, upper-case. Length 15.
2. Regex for a normal taxpayer: `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`.
   If it fails but the string is 15 alphanumerics, return `GSTIN_NON_STANDARD` (covers UIN, NRTP,
   TDS/TCS-deductor GSTINs — not supported in v1, open question Q3).
3. State code `gstin[0:2]` must be in the state table (§6.3) else `GSTIN_STATE_CODE`.
4. Checksum: alphabet = `0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ`. For each of the first 14
   characters at 0-based position *i*: value = index in alphabet; factor = 1 when *i* is even,
   2 when odd; product = value × factor; add `product // 36 + product % 36` to a running sum.
   Check value = `(36 − (sum mod 36)) mod 36`; expected 15th character = `alphabet[check value]`.
   Mismatch → `GSTIN_CHECKSUM`. `[VERIFY]` once against 3 real public GSTINs (do **not** commit real
   GSTINs; tests use GSTINs generated by the same algorithm plus hand-computed vectors).
5. PAN segment `gstin[2:12]` must equal the client PAN when validating for a client, else
   `GSTIN_PAN_MISMATCH`.

### 6.3 GST state codes (`reference_data.py`, `[VERIFY]` against the GST portal list)

01 Jammu & Kashmir · 02 Himachal Pradesh · 03 Punjab · 04 Chandigarh · 05 Uttarakhand · 06 Haryana ·
07 Delhi · 08 Rajasthan · 09 Uttar Pradesh · 10 Bihar · 11 Sikkim · 12 Arunachal Pradesh ·
13 Nagaland · 14 Manipur · 15 Mizoram · 16 Tripura · 17 Meghalaya · 18 Assam · 19 West Bengal ·
20 Jharkhand · 21 Odisha · 22 Chhattisgarh · 23 Madhya Pradesh · 24 Gujarat ·
25 Daman & Diu (legacy, pre-merger) · 26 Dadra & Nagar Haveli and Daman & Diu · 27 Maharashtra ·
28 Andhra Pradesh (old) · 29 Karnataka · 30 Goa · 31 Lakshadweep · 32 Kerala · 33 Tamil Nadu ·
34 Puducherry · 35 Andaman & Nicobar Islands · 36 Telangana · 37 Andhra Pradesh · 38 Ladakh ·
97 Other Territory · 99 Centre Jurisdiction.

Codes 25 and 28 are valid for old registrations; accept them with a warning `GSTIN_LEGACY_STATE`.

### 6.4 Engagement: FY, AY and rule pack

1. Input: `fy_label` like `"2025-26"` **or** explicit `fy_start` + `fy_end`.
2. From `fy_label` `"YYYY-yy"`: `yy` must equal `(YYYY+1) mod 100`; default `fy_start = YYYY-04-01`,
   `fy_end = (YYYY+1)-03-31`.
3. `fy_end` **must be 31 March**. `fy_start` must be between 1 April of the same FY and `fy_end`
   (a later start = new business; must be ≥ `client.commencement_date` when that is known, else
   `FY_INVALID`).
4. `assessment_year` = `f"{YYYY+1}-{(YYYY+2) % 100:02d}"` (FY 2025-26 → `"2026-27"`). If the caller
   also sends `assessment_year`, it must match, else `AY_MISMATCH`.
5. `rule_pack` = `it1961` if `fy_start < 2026-04-01` else `it2025`. The engagement is created either
   way; M3 refuses to start an audit run for a rule pack that is not installed and says why.
6. Duplicate `(client_id, fy_start)` for a non-archived engagement → `ConflictError`.
7. Creating an engagement for a client with `onboarding_status` `draft` is allowed (data can be
   uploaded early); readiness (§6.6) will show what is missing. `archived` clients → `ConflictError`.
8. The existing M1 endpoint `POST /api/v1/engagements` keeps working. Change
   `engagement_service.create_engagement` to reuse steps 3–6 (31-March check, AY consistency,
   rule_pack, duplicate check). Existing M1 tests use standard FYs (2024-25 with AY "2025-26") and
   must still pass — run them.

### 6.5 Lookup provider

`app/onboarding/lookup.py` defines `ClientLookupProvider` (protocol) with
`lookup_by_pan(pan) -> LookupResult` and `lookup_by_gstin(gstin) -> LookupResult`, where
`LookupResult = {found: bool, provider: str, legal_name?, trade_name?, constitution_text?,
registrations?: [ {gstin, state_code, status, registration_type, effective_from, address} ],
fetched_at, raw_ref?}`.
`ManualProvider` always returns `found = false, provider = "manual"`. Selected by setting
`AUDIT_CLIENT_LOOKUP_PROVIDER=manual`. A future vendor implementation must: cache results per firm,
never auto-save — results are shown to the user, who confirms (pre-fill only), and set
`lookup_source = provider:<name>`.

### 6.6 Readiness checklist (`onboarding/readiness.py`)

`GET /engagements/{id}/readiness` returns ordered items `{key, status: ok|warning|missing, message,
blocking: bool}`:

| key | Rule | Blocking for M3 audit run |
|---|---|---|
| `client_valid` | PAN valid, constitution allowed, not company, not legacy-unvalidated | yes |
| `client_scope` | trust with `is_registered_12ab = true` → missing ("Form 10B audit not supported") | yes |
| `gst_status` | `gst_registration_status` is not `unknown`; if `registered`, ≥ 1 GSTIN | no (warning) |
| `members` | §5.6 requirements met | yes for firm/LLP/HUF/AOP/BOI/trust |
| `member_shares` | shares total 100 when given | no (warning) |
| `profile` | `activity_type` and `audited_under_other_law` not `unknown` | yes |
| `snapshot_active` | engagement has an active snapshot (M1) | yes |
| `warnings_dispositioned` | no un-dispositioned warning issues on the active snapshot's job | yes |

M3 calls the same service function (not the HTTP endpoint) before starting an audit run.

### 6.7 DQ017 — Tally company identity check (M1 extension point)

* Add `DQ017` to `app/quality/codes.py` (`DQCode`, `DEFAULT_SEVERITY = WARNING`, description
  "Tally company PAN / GSTIN matches the client profile"), and a `@register_check` class in
  `app/quality/checks.py` following the `DQ002CompanyPeriod` pattern.
* Logic: load the engagement's client. If the client has no valid PAN (legacy) → no issue.
  For each `company` source record of the job, read PAN from `INCOMETAXNUMBER` and GSTIN(s) from
  `GSTREGISTRATIONNUMBER` / any GST registration sub-list `[VERIFY field names against a real
  TallyPrime export; read defensively with as_list]`.
  - PAN present and ≠ client PAN → warning issue (context: masked values, field name).
  - GSTIN present and not among the client's `client_gst_registration.gstin` → warning issue.
  - Fields absent → **no issue** (DQ002 already reports a missing company record).
* Existing golden files have COMPANY records without PAN/GSTIN, so M1's expected issue lists do
  not change — verify by running the M1 suite.

### 6.8 Firm context

Add `get_current_firm_id` to `app/dependencies.py`:
1. If `X-User-Id` resolves to an `app_user` → that user's `firm_id`.
2. Else if setting `AUDIT_ALLOW_FIRM_HEADER=true` (default true in dev, false in prod) and an
   `X-Firm-Id` header is a valid existing firm → that firm.
3. Else raise `UnauthorizedError` (new class in `services/errors.py`, `status_code = 401`).

All M2 services take `firm_id` and filter by it; an object belonging to another firm returns
`NotFoundError` (never reveal existence).

## 7. API endpoints & CLI

Router files: `app/api/clients.py`, `app/api/onboarding.py`, `app/api/engagement_profile.py`
(registered with one `include_router` line each). Schemas in `app/schemas/client.py`,
`app/schemas/onboarding.py`. Services in `app/services/client_service.py`,
`app/services/onboarding_service.py`. Domain logic in `app/onboarding/`.

| Method | Path | Purpose | Success |
|---|---|---|---|
| POST | `/api/v1/onboarding/pan/validate` | `{pan}` → validation result + allowed constitutions (no persistence) | 200 |
| POST | `/api/v1/onboarding/gstin/validate` | `{gstin, pan?}` → validation result + state | 200 |
| POST | `/api/v1/onboarding/lookup` | `{pan}` or `{gstin}` → `LookupResult` (manual provider: `found=false`) | 200 |
| GET | `/api/v1/reference/constitutions` | codes, labels, PAN characters, required member roles | 200 |
| GET | `/api/v1/reference/gst-states` | state codes and names | 200 |
| POST | `/api/v1/clients` | create client (validated) | 201 |
| GET | `/api/v1/clients` | `?search=` (name or PAN prefix), `?status=`, paging | 200 |
| GET | `/api/v1/clients/{client_id}` | client + GST registrations + engagements summary | 200 |
| PATCH | `/api/v1/clients/{client_id}` | update; `pan` immutable once any engagement exists; constitution change re-validated | 200 |
| POST | `/api/v1/clients/{client_id}/archive` | archive (sets `archived_at`) | 200 |
| GET | `/api/v1/clients/{client_id}/gst-registrations` | list | 200 |
| POST | `/api/v1/clients/{client_id}/gst-registrations` | add (validated vs client PAN) | 201 |
| PATCH | `/api/v1/gst-registrations/{id}` | update status/dates/primary | 200 |
| POST | `/api/v1/clients/{client_id}/engagements` | `{fy_label}` or `{fy_start, fy_end}` (+ optional `assessment_year`) | 201 |
| GET | `/api/v1/clients/{client_id}/engagements` | list | 200 |
| GET | `/api/v1/engagements/{id}/profile` | engagement profile (empty defaults if not yet saved) | 200 |
| PUT | `/api/v1/engagements/{id}/profile` | upsert profile | 200 |
| GET | `/api/v1/engagements/{id}/members` | list | 200 |
| POST | `/api/v1/engagements/{id}/members` | add member | 201 |
| PATCH | `/api/v1/engagement-members/{id}` | update | 200 |
| DELETE | `/api/v1/engagement-members/{id}` | remove (allowed until M3 audit run exists; then 409) | 204 |
| GET | `/api/v1/engagements/{id}/readiness` | checklist §6.6 | 200 |

Errors: 401 no firm context · 404 not found / other firm · 409 duplicate PAN, duplicate FY, archived
client, PAN change after engagement · 422 validation, with body
`{"detail": "<message>", "errors": [{"code": "...", "field": "...", "message": "..."}]}` for
validation failures (add a `ValidationFailedError(InvalidRequestError)` carrying `errors`, and
extend the handler in `app/main.py` to include `errors` when present — the only `main.py` change).

Money fields (`declared_turnover`, …) are serialized as strings.

**CLI** (`app/cli/commands.py`, new Typer sub-app `client`):
`audit client validate-pan <PAN>` · `audit client create --pan --name --constitution [--gst-status]` ·
`audit client list [--search]` · `audit client add-gstin <client_id> <GSTIN>` ·
`audit engagement create <client_id> --fy 2025-26` · `audit engagement readiness <engagement_id>`.

## 8. Integration contracts & extension points

* **M3** calls `onboarding_service.readiness(db, engagement_id, firm_id)`; blocking items stop an
  audit run. M3 reads `engagement.rule_pack`.
* **M5** resolves `engagement_member.capital_ledger_name` to ledgers in the active snapshot.
* **M10** uses member PANs and the client's constitution (TDS rates/thresholds can depend on
  deductee/deductor status).
* **M11** reads client (Part-A identity), `client_gst_registration` (registrations in force during
  the FY), `engagement_profile` (applicability facts, 3CA/3CB indicator, regime) and members
  (profit-sharing ratios and changes).
* **M13** — no agent in M2. Future vendor lookup = new `ClientLookupProvider` implementation.
* **Later** — PAN/GSTIN vendor, GSP API, auth (replaces `get_current_firm_id` internals only).

## 9. DO's and DON'Ts (M2-specific)

**DO**
1. Keep validators pure and exhaustively unit-tested; reuse them in services, API and CLI.
2. Keep reference data (PAN 4th-char table, constitutions, state codes) in one module with
   `[VERIFY]` citations.
3. Upper-case and strip PAN/GSTIN before storing and comparing.
4. Mask PAN/GSTIN in `audit_event.detail` and never log them.
5. Return all validation errors at once (not just the first), with stable codes.
6. Run the full M1 test suite after touching `engagement_service`, `codes.py`, `checks.py`,
   `dependencies.py`, `errors.py`, `main.py`.
7. Update `scripts/seed_dev.py` so the dev client is non-corporate (e.g. a partnership firm with a
   synthetic `F`-type PAN, two partners, one synthetic GSTIN that passes the checksum).

**DON'T**
1. Don't call any external API or scrape the GST/IT portals.
2. Don't decide 44AB applicability or 3CA/3CB in M2 — store facts only.
3. Don't hard-code 44AB thresholds anywhere in M2.
4. Don't add DB CHECK constraints on existing `client.pan` / `client.constitution` (breaks M1 factories).
5. Don't hard-delete clients, GSTINs or engagements (archive / status instead).
6. Don't validate the PAN's 10th character or 5th character.
7. Don't commit real PANs/GSTINs; tests use synthetic values that pass the format/checksum rules.
8. Don't change M1 behaviour beyond the listed touch points.

## 10. Tests

| Layer | Cases |
|---|---|
| Unit — PAN | valid per holder type; lower-case/whitespace input; wrong length; digits misplaced; `C` rejected; unknown 4th char; F with `partnership_firm` and `llp`; constitution mismatch |
| Unit — GSTIN | hand-computed checksum vectors (≥ 5); every position's character changed → checksum fails; bad state code; legacy 25/28 → warning; PAN segment mismatch; non-standard string → `GSTIN_NON_STANDARD` |
| Unit — FY/AY | "2025-26" → 2025-04-01..2026-03-31, AY "2026-27"; "2025-27" invalid; fy_end not 31-Mar invalid; late start (new business) valid; start before commencement invalid; AY mismatch; `rule_pack` boundary (2026-03-31 vs 2026-04-01) |
| Property (Hypothesis) | random 14-char prefixes + computed check char always validate; any single-char mutation of a valid GSTIN fails (except the rare collision — assert on positions 0–13 changing to a different char) |
| Unit — readiness | each constitution's member rules; share total warning; legacy client blocks; 12AB trust blocks |
| API (db) | create client → duplicate PAN 409; company PAN 422 with code; cross-firm access 404; add GSTIN mismatch 422; create engagement twice 409; profile upsert; members CRUD; readiness end-to-end after ingesting `minimal_valid.xml` |
| DQ017 (db) | golden file with company PAN = client → no issue; different PAN → warning; GSTIN not registered → warning; legacy client → no issue; M1 golden expected issue lists unchanged |
| Migration | `alembic upgrade head` on a DB with M1 data (legacy back-fill), `downgrade` to `0001` succeeds |
| Regression | entire M1 suite green |

Add to `tests/factories.py`: `make_onboarded_client(...)` (partnership firm, synthetic PAN/GSTIN),
`make_member(...)`. Do **not** change `make_client`'s defaults (M1 tests depend on them).
Add one golden file variant `company_identity.xml` (copy of `minimal_valid.xml` with COMPANY PAN/GSTIN).

## 11. Task breakdown

| # | Task | Exit criterion |
|---|---|---|
| T1 | `app/onboarding/reference_data.py` + `validators.py` (PAN, GSTIN, LLPIN, FY/AY) | All unit + property tests pass; no DB imports |
| T2 | Migration `0002` + ORM changes (`tenancy.py` extensions, new `onboarding` models file imported in `models/__init__.py`) | upgrade/downgrade OK on empty and M1-populated DB; ORM ≙ migration (`create_all` tests pass) |
| T3 | `UnauthorizedError`, `ValidationFailedError`, `main.py` handler extension, `get_current_firm_id` | Unit tests for header resolution; M1 suite green |
| T4 | `client_service` + schemas + `clients.py` router (CRUD, archive, search, GST registrations) | API tests pass incl. 401/404/409/422 cases |
| T5 | `onboarding.py` router: validate PAN/GSTIN, lookup (ManualProvider), reference endpoints | API tests pass |
| T6 | Engagement creation under client + update M1 `engagement_service` per §6.4 step 8 | New tests + M1 engagement tests green |
| T7 | Engagement profile + members (services, router) | CRUD tests; 409 on delete placeholder wired as a function M3 will fill (`has_audit_runs` returns False for now) |
| T8 | Readiness service + endpoint | Readiness tests incl. post-ingestion snapshot/warnings items |
| T9 | DQ017 check + golden file | DQ017 tests; M1 golden outputs unchanged |
| T10 | CLI sub-commands + `seed_dev.py` update + README section "Onboarding (M2)" | CLI smoke test; seed creates non-corporate client |
| T11 | Merge "API additions" (§13) into `FRONTEND_API_CONTRACT.md` | Contract lists every M2 endpoint with request/response examples |
| T12 | Close frontend gaps G1–G3 (`FRONTEND_API_CONTRACT.md` §9): add `CORSMiddleware` in `app/main.py` with origins from setting `AUDIT_CORS_ORIGINS` (default `http://localhost:5173`); add `GET /engagements/{id}/uploads` (source files with filename, size, uploaded_at, status, latest job id/status/gate_result) and `GET /engagements/{id}/ingestion-jobs` (paged); apply `get_current_firm_id` scoping to M1 read/write routes (404 for other firms) | API tests for both list endpoints and cross-firm 404; M1 suite green (tests send firm headers via a fixture) |

## 12. Definition of done & open questions

**Done when**
- [ ] A non-corporate client can be created from a PAN, with GSTINs, and a company PAN is rejected.
- [ ] An engagement for FY 2025-26 gets AY 2026-27 and `rule_pack = it1961` automatically.
- [ ] Profile and members can be captured; readiness reports exactly what is missing.
- [ ] DQ017 flags PAN/GSTIN mismatches between Tally and the client profile.
- [ ] M1 test suite and M2 tests are green; migration up/down verified.
- [ ] No PAN/GSTIN appears in logs; audit events mask them.

**Open questions** (defaults apply if unanswered)

| # | Question | Default |
|---|---|---|
| Q1 | Is PAN 4th character `E` issued for LLPs? | Accept `E` → `llp` with `[VERIFY]` |
| Q2 | Should 12AB-registered trusts be supported later (Form 10B)? | Out of scope; readiness blocks |
| Q3 | Support non-standard GSTINs (UIN, NRTP, GST TDS/TCS deductors)? | Reject with `GSTIN_NON_STANDARD` |
| Q4 | Which paid lookup vendor later? | None; `ManualProvider` only |
| Q5 | Exact Tally COMPANY field names for PAN/GSTIN in TallyPrime exports | Read `INCOMETAXNUMBER`, `GSTREGISTRATIONNUMBER` defensively; verify with real export |

## 13. API additions (to merge into `FRONTEND_API_CONTRACT.md`)

Screens this module enables: **Client list** (search, status chips: draft / complete / legacy /
archived) → **New client wizard** (PAN → live validation → constitution choice → details → GST
status + GSTINs) → **Client detail** (registrations, engagements) → **New engagement** (FY picker
shows derived AY) → **Engagement setup** tabs: Profile (applicability questions with yes/no/unknown),
Members (table; share total indicator), Readiness checklist (drives the "Upload Tally data" and later
"Start audit" buttons).

Representative payloads (all others follow the same style):

`POST /api/v1/onboarding/pan/validate` → request `{"pan": "aabfx1234q"}` → response
`{"valid": true, "normalized": "AABFX1234Q", "holder_type": "F",
 "allowed_constitutions": ["partnership_firm", "llp"], "errors": [], "warnings": []}`
Company PAN → `{"valid": false, ..., "errors": [{"code": "PAN_COMPANY_NOT_SUPPORTED",
"message": "Companies are not supported; this product covers non-corporate entities only."}]}`

`POST /api/v1/clients` → request `{"pan": "AABFX1234Q", "constitution": "partnership_firm",
"name": "X Traders", "trade_name": null, "state_code": "27", "address": {...},
"gst_registration_status": "registered", "commencement_date": "2015-06-01"}` → `201` client object
with `onboarding_status`, `pan_holder_type`, `created_at`.

`POST /api/v1/clients/{id}/engagements` → request `{"fy_label": "2025-26"}` → `201`
`{"id": "...", "fy_start": "2025-04-01", "fy_end": "2026-03-31", "assessment_year": "2026-27",
"fy_label": "2025-26", "rule_pack": "it1961", "status": "active"}`

`GET /api/v1/engagements/{id}/readiness` →
`{"engagement_id": "...", "ready_for_audit": false, "items": [
 {"key": "client_valid", "status": "ok", "blocking": true, "message": "..."},
 {"key": "members", "status": "missing", "blocking": true, "message": "A partnership firm needs at least 2 partners."},
 {"key": "snapshot_active", "status": "missing", "blocking": true, "message": "Upload and activate Tally data."} ]}`

Headers on every call: `X-User-Id` (or `X-Firm-Id` in dev). Errors: `{"detail": "...", "errors"?: [...]}`.

**END OF M2 PLAN**
