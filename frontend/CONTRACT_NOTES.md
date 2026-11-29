# Contract notes (frontend)

Differences between `tax_audit_platform/docs/plans/FRONTEND_API_CONTRACT.md` and the running API, and
decisions the frontend made where the plan left room (FRONTEND_PLAN "Sources of truth": the running API wins).

## API typing
- The OpenAPI spec types most JSON responses as `{[key: string]: unknown}` (114 of 116), so generated types only
  check request paths and query parameters. `src/api/client.ts` keeps openapi-fetch for typed paths and middleware;
  response payloads are typed by hand from the contract in `src/api/types.ts`, checked against live responses.
  Regenerate `src/api/schema.d.ts` with `npm run gen:api` while the backend runs.

## Shapes as observed (differ from or add to the contract)
| Endpoint | Observed |
|---|---|
| `POST /audit-runs` gate | Missing inputs use code `STAGE_REQUIREMENT_INPUTS` (plural) with message `"<stage>: input '<key>' has no value"`; `lib/gateFix.ts` handles both spellings |
| `POST /uploads/{id}/ingest` 409 | Text is "This file has already been ingested; pass force=true…" |
| `GET /findings/{id}` | Finding carries `assigned_to` (not `assignee_id`); events have `event_type`, `at`; citations have `citation_text`, `summary` |
| `GET /engagements/{id}/inputs` | `source` can also be `derived`; table columns are `{name, type, options}` |
| `GET /suggestions` | Items carry `cited_evidence`, `target_type`, `target_ref`, `task_alias` |
| `GET /saved-queries` | Items are `{id, name, question, plan}`; run with `POST /saved-queries/{id}/run` |
| `GET /exports` | Bare list of jobs (`type`, `queued_at` included) |
| `GET /audit-runs/{id}/m4/party-balances` | No bucket totals; the page builds ageing columns from `/m4/open-bills` (big.js sums) |
| `GET /audit-runs/{id}/m8/notes` | Appropriation note: `content.appropriation = {mode: by_ratio, label, rows, total_ratio}` |
| Mapping approve | 409 with `errors[{code, message, entry_ids}]` listing blockers; shown in the approve dialog |

## Decisions
- Home "Open findings" numbers link to the engagements list unfiltered: the firm-wide engagements endpoint (§6L B4) has no findings filter.
- Rail badges count high + medium findings of the stage head (`finding_counts`), which includes closed ones; the label says "high or medium findings".
- Mapping head picker filters heads by the ledger's closing side (Dr: asset/expense, Cr: liability/equity/income) because entries carry no ledger nature; "Show heads of every nature" lifts the filter.
- Form 3CD address fields take the e-filing utility state code as text: the utility's code list is not available (KNOWN_LIMITATIONS A5/A12), and it differs from the GST state codes.
- `msme_activity` on the party form is free text: the contract does not list its values.
- Development servers on Windows: `tax_audit_platform/scripts/dev_server.py` runs the API with an in-process Dramatiq worker on the stub broker.
