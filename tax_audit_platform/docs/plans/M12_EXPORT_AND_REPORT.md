# Module M12 — Review, Sign-off, Workpapers and Exports

**Version**: 1.0 · **Status**: Ready for implementation · **Depends on**: M1–M11
**Read first**: `00_MASTER_PLAN.md`, `M3_AUDIT_RUN_FRAMEWORK.md` (lifecycle §9.5, findings, runs), `M8` (statements data), `M11` (form3cd document, report particulars)
**Migration**: `0012_m12_review_export` (down_revision `0011`)

---

## 1. Purpose & position in the flow

Final step "Export / Report". M12 turns the engagement's pinned results into **documents** and
controls the **review and sign-off** that freezes them:

1. **Review workflow** — preparer → reviewer → partner sign-off per stage and for the engagement,
   review notes, engagement status `in_audit → under_review → signed_off`, reopen with reason.
2. **Workpapers (SA 230)** — Excel workbook per stage + an index: population, source, procedure, rule
   and version, parameters, results, exceptions with evidence rows, preparer/reviewer, conclusions,
   timestamps, run pins and checksums.
3. **Report pack** — financial statements (M8) and Form 3CA/3CB + 3CD (M11) as Excel and PDF drafts;
   summary of audit adjustments; findings summary.
4. **E-filing JSON** — Form 3CD data in the income-tax e-filing utility's JSON schema, schema-validated
   (`[VERIFY]` current utility schema version) for the CA to import into the utility.

All exports are **reproducible artefacts**: generated asynchronously from a specified set of run
heads, stored immutably (sha256), with a manifest of pins.

## 2. Scope / non-goals

**In scope**: review/sign-off model, lifecycle transitions and lock, export jobs (Excel workpapers,
FS Excel/PDF, 3CA/3CB+3CD Excel/PDF, e-filing JSON), templates, manifest, file assembly checklist.
**Non-goals**: filing on the portal, UDIN generation, digital signatures (DSC), email delivery, client
portal, letterheads beyond a firm logo/name.

## 3. Inputs and outputs

| Direction | What |
|---|---|
| Reads | M3 runs/stage heads/findings/events/inputs; M4–M11 run outputs; M8 statements/notes; M11 `form3cd_document` + edits + `report_particulars`; M2 client/engagement; firm profile |
| Writes | `review_signoff`, `review_note`, `export_job`, `export_artifact` (files via `FileStore`, kind `export`), engagement status transitions |
| Consumed by | auditors (downloads), M13 (review notes drafting suggestions) |

## 4. Professional grounding (`[VERIFY]` paragraph references)

| Source | Use |
|---|---|
| SA 230 Audit Documentation — form, content, extent; identifying characteristics of items tested; who performed and reviewed and when; assembly of the final audit file within the prescribed period (SQC 1 / SA 230 application material, commonly 60 days) and no deletion after assembly | Workpaper fields; lock on sign-off; post-assembly changes only as additions with reason |
| SA 220 / SQC 1 (SQM 1/2 where applicable) — engagement quality, review responsibilities | preparer/reviewer/partner roles |
| ICAI GN on Tax Audit — reporting format, observations/qualifications in 3CA/3CB | report pack |
| Income-tax e-filing utility for Form 3CA-3CD/3CB-3CD — JSON schema | e-filing JSON export |
| Secondary | QuickAudit (one-click Excel, PDF working-paper packs); CORAA (e-filing JSON "schema-validated", government-format workbook, DOCX, Excel working papers, firm template) | Feature parity |

## 5. Review & sign-off

### 5.1 Roles
From M3 input `engagement.team` (`preparer`, `reviewer`, `partner`). The signing partner for the
report (M11 `report_particulars.signing_member`) must be a `partner` in the team.

### 5.2 Stage sign-off (`review_signoff`)
Per stage head (`audit_run_id` + `stage_key`): `prepared_by/at`, `reviewed_by/at`; sign-off is
**invalidated** automatically if the stage head changes (new run) or becomes stale. Preconditions for
`reviewed`: no findings of that stage in `open`/`investigating`/`escalated` (or explicitly carried as
"open at sign-off" with a note), all `needs_reconfirmation` cleared.

### 5.3 Review notes (`review_note`)
Threaded notes attached to any object (finding, clause, statement line, stage, input): `status`
(`open`, `answered`, `cleared`), author, assignee. Engagement sign-off requires all notes `cleared`.

### 5.4 Engagement transitions (implements M3 lifecycle states owned by M12)
* `in_audit → under_review`: all required stages (configurable list; default: m4.*, m5.mapping_review,
  m6.scrutiny, m7.jet, m8.statements, m11.form3cd; m9/m10 if run) have current, non-stale heads with
  stage sign-off `prepared`.
* `under_review → signed_off`: all required stage sign-offs `reviewed`; review notes cleared; M11
  clauses have no `needs_input`/`source_stale`; report particulars complete (form, signing partner,
  date, place, UDIN); final export set generated. Records the **signed-off pins** (run heads per
  stage) in `review_signoff` (engagement-level row) — M4's prior-engagement source uses these next
  year.
* `signed_off → in_audit` (reopen): partner only, reason required; prior sign-off records kept;
  artefacts remain (marked superseded when regenerated).
* While `signed_off`: M3 guard blocks all engagement writes; exports can still be **downloaded**,
  not regenerated.

## 6. Exports

### 6.1 Export job
`POST /engagements/{id}/exports` `{type, options}` → `202 {export_job_id}`; Dramatiq actor
`run_export`; job pins the current heads it uses (rejects stale heads unless `options.allow_stale`
for drafts, which watermarks outputs "DRAFT — stale data"). Status `queued → running → completed |
failed`. Artefact stored via `FileStore` (kind `export`), sha256, size, manifest JSON.

| `type` | Output | Contents |
|---|---|---|
| `workpapers_xlsx` | One `.xlsx` | Index sheet (engagement, client, FY/AY, pins, checksums, generation time, code version); per stage: summary sheet (procedure, population, rule list with versions/params/citations, result counts), findings sheet (one row per finding: rule, severity, status, conclusion, amount, preparer/reviewer, notes), evidence sheet (raw voucher rows with source references: voucher GUID, date, number, ledger, Dr, Cr, narration, `source_record_id`); M4 TB/PY/stock/party sheets; M6 cash summary; M7 profile & scored entries; M9 recon; M10 tables; M11 computation tables; mapping schedule (M5); audit adjustments; review notes |
| `fs_xlsx` / `fs_pdf` | Statements | BS, P&L, notes, comparatives, firm signatures block (no signature images) |
| `form3cd_xlsx` / `form3cd_pdf` | 3CA or 3CB + 3CD | Report text from template with particulars/observations; 3CD clause-wise tables (final view: baseline ⊕ edits) |
| `form3cd_json` | e-filing JSON | Mapped via catalogue `utility_path`; validated with `jsonschema` against the stored utility schema version; validation errors returned as a report and the artefact is not produced |
| `findings_xlsx` | Findings register | All findings with filters applied |
| `full_pack_zip` | Zip | All of the above + manifest |

### 6.2 Rendering rules
* Excel via `openpyxl`: money as numeric cells with 2-dp number format built from Decimal strings
  (convert exactly; never via float arithmetic — write `Decimal` values), Indian digit grouping
  format, frozen headers, autofilter, defined print areas. Large evidence sheets streamed
  (`write_only` mode).
* PDF via HTML templates (Jinja2) → **WeasyPrint** (runs in the Docker image; on Windows dev, use the
  container or `options.html_only` to get HTML). Fonts embedded (supports ₹ glyph).
* Templates are versioned files under `app/m12/templates/` with firm-level overrides (logo, firm name,
  footer) from `firm_profile`.
* Every artefact carries a footer/metadata: engagement, AY, generation timestamp, export job id,
  manifest checksum, "Generated by ArthAI — auditor's responsibility" disclaimer.
* Deterministic content: same pins + same edits + same template version → identical workbook content
  (timestamps only in the manifest/footer field excluded from the content checksum).

### 6.3 E-filing JSON
* Store the official utility JSON schema file under `rules/packs/it1961/form3cd/utility_schema/`
  `[VERIFY version]`; the catalogue's `utility_path` maps each clause value to schema fields; enums and
  code lists (nature of business codes, state codes, etc.) mapped via data tables.
* Validation report lists missing mandatory fields by clause → links back to the clause editor.
* Never include data that is not in the final 3CD view.

## 7. Data model

| Table | Notes |
|---|---|
| `review_signoff` | `engagement_id`, `scope` (`stage` \| `engagement`), `stage_key`, `audit_run_id`, `prepared_by/at`, `reviewed_by/at`, `partner_signed_by/at`, `pins` jsonb, `status` (`prepared`, `reviewed`, `signed`, `invalidated`), `invalidated_reason` |
| `review_note` | `engagement_id`, `object_type`, `object_id`, `thread_id`, `text`, `author_id`, `assignee_id`, `status`, timestamps |
| `export_job` | `engagement_id`, `type`, `options` jsonb, `pins` jsonb, `status`, `error`, timestamps, `requested_by` |
| `export_artifact` | `export_job_id`, `source_file_id` (kind `export`), `filename`, `content_checksum`, `manifest` jsonb, `superseded` |

## 8. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/engagements/{id}/review` | Review dashboard: stages (head, stale, sign-off state, open findings), notes summary, transition readiness with reasons |
| POST | `/api/v1/engagements/{id}/review/stages/{stage_key}/prepare` · `/review` | Stage sign-offs |
| POST | `/api/v1/engagements/{id}/transitions` | `{to: under_review \| signed_off \| in_audit, note}` → 409 with `errors[]` listing unmet conditions |
| GET/POST | `/api/v1/engagements/{id}/review-notes` | List / create |
| PATCH | `/api/v1/review-notes/{id}` | Reply / status |
| POST | `/api/v1/engagements/{id}/exports` | Start export job |
| GET | `/api/v1/engagements/{id}/exports` | Jobs + artefacts |
| GET | `/api/v1/export-jobs/{id}` | Status / validation report |
| GET | `/api/v1/export-artifacts/{id}/download` | File stream (signed URL later) |

## 9. DO's and DON'Ts

**DO** pin exports to heads and record manifests; invalidate sign-offs when heads change; keep all
sign-off history; block writes after sign-off; validate e-filing JSON strictly; write Decimals to
Excel exactly; label drafts.
**DON'T** regenerate or delete artefacts after sign-off; embed signatures or UDIN automatically;
include unreviewed suggestions or open findings as conclusions; use floats; export cross-firm data.

## 10. Tests

Lifecycle transitions with every unmet condition; sign-off invalidation on new run; reopen. Export
golden: workbook structure (sheet names, headers, row counts) and cell values for the golden
engagement; Decimal precision (e.g. `0.10 + 0.20` cases); deterministic content checksum across runs;
large evidence streaming (100k rows) memory test; PDF render smoke test in Docker; e-filing JSON
validates against schema; validation report on missing fields; stale heads rejected unless draft.

## 11. Task breakdown

| # | Task | Exit |
|---|---|---|
| T1 | Migration `0012` + ORM; roles from `engagement.team` | up/down OK |
| T2 | Stage sign-off + invalidation; review notes | Tests |
| T3 | Engagement transitions + lock integration (M3 guard) | Tests |
| T4 | Export job framework (actor, pins, manifest, storage) | Tests |
| T5 | Workpapers XLSX | Golden workbook |
| T6 | FS XLSX/PDF templates | Golden + render smoke |
| T7 | 3CA/3CB + 3CD XLSX/PDF | Golden |
| T8 | E-filing JSON mapping + schema validation (needs M11 T0 schema) | Schema tests |
| T9 | Findings register, full pack zip, endpoints, README, contract | API tests |

## 12. Definition of done & open questions

Done: an engagement can move to `signed_off` only when all conditions hold; full pack exported,
reproducible, schema-valid JSON; workpapers contain SA 230 fields and raw evidence with source
references; M1–M11 green.

| # | Question | Default |
|---|---|---|
| Q1 | Utility JSON schema version for AY 2026-27 | Obtain in M11 T0; versioned file |
| Q2 | DOCX output (CORAA offers it) | Not in v1 |
| Q3 | Assembly deadline enforcement (e.g. 60 days) | Show reminder only |
| Q4 | PDF engine on Windows dev | Docker / HTML-only fallback |

## 13. API additions (merged into `FRONTEND_API_CONTRACT.md` §6J)

Screens: **Review dashboard** (stage rows with sign-off buttons, stale badges, open-finding counts;
transition panel listing unmet conditions with links), **Review notes** (threads on any object,
assignee, status), **Exports** (choose type/options, job progress, artefact list with checksums and
download, e-filing JSON validation report), **Sign-off** confirmation modal (partner only, shows pins).

**END OF M12 PLAN**
