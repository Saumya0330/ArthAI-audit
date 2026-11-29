# ArthAI Frontend — Implementation Plan (FRONTEND_PLAN.md)

> Approved 2026-11-28. Canonical location: `tax_audit_platform/docs/plans/FRONTEND_PLAN.md`.
> Audience: a coding agent (possibly a smaller model). Follow it literally; where it says "exactly", do not improvise.

## 0. Context

The ArthAI backend (M1–M13: Tally ingestion → onboarding → audit runs → TB/explorer → mapping → scrutiny → JET →
financial statements → GST → TDS → Form 3CD → review/exports → AI agents) is built and documented in
`docs/plans/FRONTEND_API_CONTRACT.md` (v2.8, every section LIVE). There is no UI. This plan specifies a complete,
clean, easy-to-navigate web app for Indian CAs doing Sec 44AB tax audits of non-corporate entities, wired to that API.

Confirmed decisions (user, 2026-11-28):
| # | Decision |
|---|---|
| F1 | Stack: React 18 + TypeScript + Vite SPA (details §2) |
| F2 | Add small backend endpoints first (§3): dev login, `me`, firm users, firm-wide engagements, dashboard |
| F3 | Visual identity from an aidesigner 3×3 brand board (generated 2026-11-28, image `https://cdn.aidesigner.ai/image-generations/f352a59187eb3154/0ddd5258-43a7-4653-b6e4-7c56ac70f4d5.webp`). **User chose Tile 1** ("ink navy + ledger red", Satoshi + Source Serif 4) **for now, and wants colours and fonts easy to change later** → theme presets (§4.2a) |
| F4 | Light-first with a full dark theme (follows OS, user toggle) |
| F5 | Reference screenshots (a competitor's "new engagement" stepper modal and an "audit journey" overview with a phase rail) are inspiration only — do not copy their look |

### Sources of truth (read before coding, in this order)
1. This plan. 2. `docs/plans/FRONTEND_API_CONTRACT.md` (exact payloads; section refs like "§6A" below point there).
3. `docs/KNOWN_LIMITATIONS.md` (things the UI must explain, not hide). 4. `GET /openapi.json` (generated types).
If the contract and the running API disagree, the running API wins; note the difference in `frontend/CONTRACT_NOTES.md`.

### Tools the implementing agent must use
| Tool | Use |
|---|---|
| `frontend-design` skill | Load before writing any UI code; follow its type/colour/restraint rules |
| aidesigner MCP | (a) brand board → saved brand kit (done during planning or at F0); (b) `generate_design` reference mock-ups for the 4 key screens listed in §4.8 with the saved `brand_kit_id`; treat output as visual reference, re-implement in our component system (never paste generated HTML) |
| Playwright plugin (MCP browser tools) | After each phase: open the running app, take screenshots of every new page in light and dark, check console errors, review against §4; also used by the E2E suite (§13) |
| LSP (if available in the agent's environment) | Prefer LSP go-to-definition / references over reading whole files to save tokens; otherwise use targeted grep + partial reads. Never read the whole backend |

---

## 1. Users, jobs and information architecture

Users: CA partner (signs), reviewer, preparer (article/staff). Desktop-first (≥1280 px), works on 1024 px tablets,
read-only usable on phones.
Primary jobs: (1) onboard a client + year, (2) load Tally data, (3) run audit procedures and resolve findings,
(4) produce statements + Form 3CD, (5) review, sign off and export.

Two navigation contexts:
* **Firm context** (top bar + left nav): Home, Engagements, Clients, Library, Settings.
* **Engagement workspace** (`/e/:engagementId/...`): a left **phase rail** with the audit journey grouped in phases
  and per-phase progress; a header with client name, FY/AY, status, lock state, and a "Run" button.

---

## 2. Stack, project setup and conventions

Location: `C:\Users\saumy\Desktop\ArthAI(final)\frontend\` (sibling of `tax_audit_platform`).
Package manager: npm. Node ≥ 20. Pin exact versions in `package.json` (no `^`).

| Concern | Library (major version) |
|---|---|
| Build | Vite 5, TypeScript 5 (strict), `@vitejs/plugin-react` |
| UI primitives | Tailwind CSS 3.4 + shadcn/ui components (generated with the shadcn CLI for Tailwind v3, then owned in `src/components/ui`) on Radix UI |
| Routing | react-router-dom 6 (data routers: `createBrowserRouter`) |
| Server state | @tanstack/react-query 5 (+ devtools in dev) |
| Tables | @tanstack/react-table 8 + @tanstack/react-virtual 3 |
| Forms | react-hook-form 7 + zod 3 + @hookform/resolvers |
| API types | openapi-typescript 7 (generate `src/api/schema.d.ts` from `http://localhost:8000/openapi.json`) + openapi-fetch 0.13 |
| Decimals | big.js 6 (only where the UI must add/compare money; never JS number arithmetic on money) |
| Dates | date-fns 3 |
| Icons | lucide-react |
| Toasts | sonner |
| Command palette | cmdk |
| Charts | recharts 2 (Benford bars, monthly mini-charts, cash grid sparkline) |
| Fonts | @fontsource packages (self-hosted; no Google CDN) |
| Tests | vitest 2, @testing-library/react 16, msw 2, @playwright/test 1.48, @axe-core/playwright |

Scripts: `dev`, `build`, `preview`, `typecheck`, `lint` (eslint + prettier), `test`, `e2e`, `gen:api`.
Env (`.env.development`): `VITE_API_BASE_URL=` (empty → use Vite proxy), Vite `server.proxy` maps `/api` and
`/health` to `http://localhost:8000`. Backend CORS already allows `http://localhost:5173`.

Folder layout (feature-first; one folder per area):
```
src/
  api/        client.ts (openapi-fetch + headers + error normaliser), schema.d.ts (generated), queryKeys.ts, download.ts
  app/        router.tsx, providers.tsx, AppShell.tsx, EngagementShell.tsx, theme.ts
  components/ ui/ (shadcn), data/ (DataTable, Money, DrCr, StatusChip...), feedback/ (EmptyState, ErrorPanel, FixList...), overlays/ (VoucherDrawer, FindingDrawer...)
  features/   auth, home, clients, engagements, wizard, setup, data, books, mapping, procedures, statements, gst, tds, form3cd, findings, review, exports, runs, inputs, assistant, library, settings
  lib/        format.ts (money/date/enum labels), enums.ts (label + tone tables), stages.ts (stage→page map), gateFix.ts (error code→route), decimal.ts
  styles/     tokens.css (CSS variables light/dark), globals.css
  test/       msw handlers, fixtures (copied from contract examples)
```

Conventions: every page component lives in `features/<area>/pages/*Page.tsx`; data hooks in
`features/<area>/api.ts` (one hook per endpoint, named `useXxx` / `useXxxMutation`); no fetch calls inside components.
Route params validated with zod. All text in sentence case. No `any`.

---

## 3. Backend prerequisites (build FIRST, in `tax_audit_platform`, migration-free)

Follow the backend's existing layering (router → service → model), firm scoping via `get_current_firm_id`, error
classes in `app/services/errors.py`, tests in `tests/test_api/`. Add a contract section **§6L** and changelog row.

| # | Endpoint | Behaviour |
|---|---|---|
| B1 | `POST /api/v1/session/dev-login` `{email}` | Only when setting `AUDIT_ALLOW_DEV_LOGIN=true` (default true in dev, false in prod → 404). Finds `app_user` by email (case-insensitive) → `200 {user: {id, email, role}, firm: {id, name}}`; unknown → 404 `{detail: "No user with this e-mail"}`. No password: placeholder until real auth (KNOWN_LIMITATIONS F1). Record an audit event. |
| B2 | `GET /api/v1/me` | From `X-User-Id` → `{user: {id, email, role}, firm: {id, name}}`; 401 without context |
| B3 | `GET /api/v1/firm/users` · `POST /api/v1/firm/users` `{email, role}` | List users of the firm `[{id, email, role, created_at}]`; create (409 duplicate email, 422 bad email; role ∈ existing `app_user.role` values, default `auditor`) |
| B4 | `GET /api/v1/engagements?search=&status=&fy_label=&limit=&offset=` | Firm-wide paged list, newest updated first: `{items: [{id, client_id, client_name, client_pan, constitution, fy_label, assessment_year, status, rule_pack, active_snapshot: {id, status} \| null, updated_at}], total, limit, offset}`; `search` matches client name or PAN prefix |
| B5 | `GET /api/v1/dashboard` | `{counts: {clients, engagements_by_status: {status: n}}, open_findings_by_severity: {high, medium, low, info}, attention: [{engagement_id, client_name, fy_label, reason_code, message}] (max 20; reasons: READINESS_BLOCKED, SNAPSHOT_WARNINGS_OPEN, STAGES_STALE, MAPPING_DRAFT_PENDING, REVIEW_NOTES_OPEN), recent_activity: [{action, object_type, object_id, engagement_id?, actor_email, at}] (last 20 from audit_event; IDs/counts only)}` |

Exit: API tests green for B1–B5 incl. cross-firm 404 and B1 disabled → 404; contract §6L written.

---

## 4. Design system

### 4.1 Direction ("the audited ledger")
Ground the identity in the Indian account book (bahi-khata) and the auditor's craft, not in generic fintech:
* **Paper and ink**: cool paper-white surfaces, ink-navy text; dense, ruled tables that feel like ledger paper.
* **The margin rule**: a single deep-red vertical rule is the brand's signature. It appears in exactly three places:
  the left edge of the engagement phase rail, the left edge of the logo lock-up, and the left border of the
  currently open drawer. Nowhere else.
* **Tick marks**: completed steps, vouched/closed items and passed tie-outs use a custom red-ink "audit tick" glyph
  (an SVG check drawn with a slight pen stroke), instead of generic green check circles. Green is reserved for
  "matched / balanced" numeric states only.
* **Serif for documents**: financial statements, notes and Form 3CD previews render in the serif face like a printed
  report; the rest of the UI uses the sans face with tabular figures.
Avoid (explicitly): cream + terracotta, black + neon, purple AI gradients, identical rounded cards with soft grey
shadows everywhere, all-caps eyebrow labels, "→" appended to buttons, sparkle/robot AI icons, monospace for small labels.

### 4.2 Tokens — preset "ledger-navy" (brand Tile 1)
Tile 1 swatches: ink navy #0D1B2A, ledger red #B71C1C, ink blue #1E3A8A, rule grey #E2E5E9, paper #FAFAF8.
Defined as CSS variables (`:root` light, `[data-theme="dark"]`, and `@media (prefers-color-scheme: dark)` when the
user has not chosen), mapped in `tailwind.config` to semantic names (`bg-paper`, `text-ink`, `border-rule`, …).
Components use **only semantic token names — never a hex value or a raw Tailwind colour** (enforced by an eslint
rule / grep check in CI).

| Token | Light | Dark | Use |
|---|---|---|---|
| `--paper` | #F7F8F6 | #0B1320 | app background (Tile 1 paper, very slightly cooled) |
| `--surface` | #FFFFFF | #121C2B | panels, tables |
| `--surface-sunk` | #F0F2F4 | #18243A | table header, inputs |
| `--rule` | #E2E5E9 | #263248 | borders, ledger rules |
| `--ink` | #0D1B2A | #E7EBF1 | primary text |
| `--ink-muted` | #56627A | #9BA6BA | secondary text |
| `--ledger-red` | #B71C1C | #E5534B | brand margin rule, audit ticks only |
| `--ink-blue` | #1E3A8A | #8AA8F0 | primary buttons, links, focus ring |
| `--ok` | #1E7A52 | #4CC38A | matched, balanced, passed |
| `--warn` | #B7791F | #E3A84A | stale, warnings, needs input |
| `--danger` | #B42318 | #F07167 | blocking, failed, high severity (distinct from brand red by use, label and icon) |
| `--info` | #4A5878 | #9BA6BA | info severity, neutral chips |
| `--font-ui` | "Satoshi", system-ui, sans-serif | same | UI text, tables (tabular figures) |
| `--font-doc` | "Source Serif 4", Georgia, serif | same | statements, notes, report previews |

### 4.2a Theme presets (the user wants to experiment with colours and fonts later)
* All brand values live in **one place per preset**: `src/styles/themes/<preset>.css` (colour + font variables for
  light and dark) and a registry `src/styles/themes/index.ts` (`{id, label, fonts: [...], previewSwatches}`).
  First preset: `ledger-navy` (above). Add a second preset only when asked.
* Active preset = `<html data-preset="ledger-navy">`; default from `VITE_THEME_PRESET`; switchable in
  Settings → Appearance (preset list with swatches) and stored per user in localStorage.
* Fonts are loaded per preset (only the active preset's font files are imported, via dynamic `import()` of a small
  `fonts-<preset>.ts`). Satoshi is self-hosted from Fontshare's downloadable files (ITF Free Font License; keep the
  licence file in `public/fonts/satoshi/`), Source Serif 4 via `@fontsource-variable/source-serif-4`.
* Radius, spacing and density are also variables (`--radius-input`, `--radius-panel`, `--radius-dialog`,
  `--row-height`), so a preset can change them.
* Changing a preset must never require touching components. Acceptance test: switching preset in Settings changes
  colours and fonts everywhere with no reload, and the Playwright screenshot run covers each preset × theme.

Radius hierarchy (not one radius everywhere): inputs/chips 4 px, panels/tables 6 px, dialogs 10 px, avatars full.
Elevation: borders do the work; only dialogs/drawers/popovers get a shadow.
Spacing scale: Tailwind default (4 px base). Density: tables default "compact" (row 36 px), toggle "comfortable" (44 px),
stored per user in localStorage.

### 4.3 Typography (Tile 1)
* UI: **Satoshi** (400/500/700) via `--font-ui`; all numeric cells use `font-variant-numeric: tabular-nums` and right
  alignment.
* Documents: **Source Serif 4** for statement/note/report previews.
* Scale (px): 12 meta, 13 table, 14 body, 16 lead, 20 section title, 24 page title, 32 dashboard greeting.
  Line length ≤ 80 ch for prose. Sentence case everywhere; no all-caps labels.

### 4.4 Formatting rules (implement once in `lib/format.ts`, unit-tested)
| Data | Rule |
|---|---|
| Money (decimal string) | Format by **string manipulation** (no `Number()`): Indian grouping `12,34,567.89`, prefix ₹ only in KPI/summary contexts, not in table cells; negative as `(1,234.00)` only where the API returns signed nets (e.g. `difference_net`) |
| Dr/Cr | Two columns "Dr" / "Cr"; zero shown as an en-dash; nets shown as amount + small "Dr"/"Cr" suffix |
| Rounded statement amounts | Show `current_rounded`/`previous_rounded` on statements; unrounded in drill-downs |
| Dates | `12 Jun 2025`; timestamps `12 Jun 2025, 14:05` (local); FY as `FY 2025-26`, AY as `AY 2026-27` |
| Percent strings | `12.5%` (trim trailing zeros) |
| Enums | Labels/tones from `lib/enums.ts` (one table per contract enum); unknown values → humanised raw string + neutral tone |
| PAN/GSTIN | Uppercase, letter-spaced slightly, copy button |

### 4.5 Components (build in `components/data`, `components/feedback`, `components/overlays`)
* `Money`, `DrCr`, `NetAmount`, `Pct`, `DateText`, `EnumChip` (tone from enum table), `SeverityBadge`, `AuditTick`.
* `DataTable` (server-side paging `{items,total,limit,offset}`, cursor paging `{items,next_cursor}` with "Load more" +
  infinite scroll, column sort where the API supports `sort`, sticky header, virtualization above 200 rows, row click,
  column visibility menu, CSV-download slot, density toggle, empty/loading/error states built in).
* `KeyValue` (renders unknown JSON objects as label/value pairs; nested → collapsible), `JsonViewer` (raw payloads).
* `EmptyState` (title + one sentence + primary action), `ErrorPanel` (shows `detail`, field errors, retry),
  `FixList` (gate errors → actionable links, §6.4), `LockedBanner` (engagement signed off/archived),
  `StaleBanner` (stage stale with reasons + "Re-run"), `ReadOnlyNote` (e.g. "Estimate", "Lead", "AI suggestion — requires review").
* Overlays opened by URL search param so they are linkable and survive reload:
  `?voucher=<id>` → `VoucherDrawer` (GET explorer voucher detail; lines, bills, inventory, flags, "View raw" → JsonViewer),
  `?finding=<id>` → `FindingDrawer` (§8.11), `?ledger=<id>` navigates to the ledger statement page.
* `Stepper` (wizard), `ConfirmDialog` (typed confirmation for sign-off and force re-ingest), `FilePicker`
  (drag-and-drop, progress via XHR upload, size shown), `JobProgress` (stepper of ingestion statuses).
* `InputField` generator for engagement inputs by `type`: `text`, `enum` (select), `boolean` (switch), `money`
  (text input with decimal-string mask), `integer`, `percent`, `date`, `table` (editable grid: add/remove rows, typed
  cells from `table_columns`; no empty cells allowed — show inline error), `file` (upload to `/input-files` then PUT
  `{file_id}`). Shows `source` (entered/default/missing), help text, citations, history drawer.
* `AiLabel` + `VerifierBadge` (passed/failed/not required; click → verifier report).

### 4.6 Motion & interaction
One orchestrated moment only: the journey map on the Overview animates node ticks in sequence on first load (≤ 600 ms,
disabled under `prefers-reduced-motion`). Everything else: instant, or 120 ms fades for drawers/dialogs. No hover
lifts on cards. Keyboard: `Ctrl/Cmd+K` command palette (jump to client/engagement/page/ledger), `g` then letter
shortcuts inside an engagement (`g o` overview, `g b` books, `g f` findings, `g m` mapping, `g s` statements,
`g t` tax, `g r` review), `Esc` closes drawers, `j/k` move in tables, `Enter` opens.

### 4.7 Accessibility & responsiveness
WCAG 2.2 AA contrast in both themes; visible focus ring (`--ink-blue`, 2 px); all icon buttons labelled; tables have
captions; status never by colour alone (chip text + icon). Breakpoints: ≥1280 full; 1024–1279 phase rail collapses to
icons; <768 rail becomes a top sheet, tables scroll horizontally, editing actions hidden behind "Open on desktop" note.

### 4.8 Visual references via aidesigner
* **Done during planning**: Engagement overview reference (`generate_design` run id
  `5b1894a6-82bc-492a-8591-a7676682a784`, Tile 1 tokens in the prompt). Saved at
  `frontend/design-refs/engagement-overview.html`; at F0 open it with the Playwright MCP and screenshot it.
* A saved brand kit could not be created from the board (the tool needs an editor canvas); pass the Tile 1 tokens
  and fonts explicitly in every prompt instead.
* At F0 (credits permitting, ~2 left after planning): generate (1) Home dashboard + Login and (2) Findings workbench
  with drawer, using the same token block and the real content from §8. Use `refine_design` on the overview run for
  changes rather than new generations.
* References are visual guidance only: re-implement with our components and tokens; never paste generated HTML,
  CDN Tailwind, or its icon set (we use lucide-react).

---

## 5. App shell, routes and navigation

### 5.1 Routes (all under `AppShell` except `/login`; `EngagementShell` wraps `/e/:engagementId/*`)
| Path | Page | Section |
|---|---|---|
| `/login` | Dev login | §8.1 |
| `/` | Home dashboard | §8.2 |
| `/engagements` | All engagements | §8.3 |
| `/engagements/new` | New engagement wizard (full-screen dialog over current page) | §8.4 |
| `/clients` · `/clients/:clientId` | Clients list · client detail | §8.3 |
| `/e/:id` | Engagement overview (journey) | §8.5 |
| `/e/:id/setup/{profile,members,team,readiness}` | Setup tabs | §8.6 |
| `/e/:id/data` · `/e/:id/data/jobs/:jobId` · `/e/:id/data/snapshots` | Tally data | §8.7 |
| `/e/:id/books/{tb,ledgers/:ledgerId,daybook,stock}` | Books explorer | §8.8 |
| `/e/:id/mapping` · `/e/:id/mapping/:versionId[/diff/:otherId]` | Mapping | §8.9 |
| `/e/:id/procedures/{opening,parties,stock,cash,scrutiny,jet}` | Audit procedures | §8.10 |
| `/e/:id/findings` | Findings workbench | §8.11 |
| `/e/:id/statements/{bs,pl,notes,tieouts,adjustments}` | Financial statements | §8.12 |
| `/e/:id/tax/gst/{data,itc,outward,summary,clause44}` | GST | §8.13 |
| `/e/:id/tax/tds/{overview,payees,deposits,clause34,credits}` | TDS | §8.14 |
| `/e/:id/tax/form3cd` · `/e/:id/tax/form3cd/clauses/:clause` · `/e/:id/tax/form3cd/particulars` | Form 3CD | §8.15 |
| `/e/:id/review` · `/e/:id/review/notes` | Review & sign-off | §8.16 |
| `/e/:id/exports` | Exports | §8.17 |
| `/e/:id/runs` · `/e/:id/runs/:runId` | Audit runs | §8.18 |
| `/e/:id/inputs` | All engagement inputs | §8.19 |
| `/e/:id/assistant/{suggestions,ask,runs}` | AI assistant (hidden when AI off) | §8.20 |
| `/library/{rules,packs,law}` | Rules & law library | §8.21 |
| `/settings/{firm,users,ai}` | Settings | §8.22 |
| `*` | Not found | — |

Route guard: no stored user → redirect to `/login?next=…`. Clause param in URLs is URL-encoded (`21(d)` → `21%28d%29`).

### 5.2 Top bar (firm context)
Logo lock-up (margin rule + wordmark), primary nav (Home, Engagements, Clients, Library), command palette trigger,
"New engagement" button, theme toggle, user menu (email, firm name, switch user → /login, settings).

### 5.3 Engagement shell
Header: client name (link to client), PAN, FY/AY chips, engagement status chip, lock icon when signed off, active
snapshot chip (status), primary button **Run procedures** (opens the run dialog, §6.3).
Left **phase rail** (with the red margin rule on its left edge), phases and items — each item shows a status glyph
(tick / running / stale / needs attention / not started) derived per §6.2; each phase shows "n of m complete":
1. **Setup** — Overview, Profile & members, Team & materiality, Tally data
2. **Books** — Trial balance, Ledgers, Day book, Stock
3. **Classification** — Ledger mapping
4. **Procedures** — Opening balances, Parties & ageing, Cash, Transaction scrutiny, Journal entry testing
5. **Statements** — Balance sheet, Profit & loss, Notes, Adjustments
6. **Tax** — GST, TDS, Form 3CD
7. **Close** — Findings, Review, Exports
8. **Assistant** (only when AI enabled) — Suggestions, Ask your books
Footer of rail: Inputs, Runs, rule pack version.

---

## 6. Cross-cutting behaviour

### 6.1 API client (`src/api/client.ts`)
* openapi-fetch client with `baseUrl = VITE_API_BASE_URL || ""`, middleware adding `X-User-Id` from the session store.
  All header logic lives here (later replaced by bearer tokens in one place).
* Error normaliser → `ApiError {status, detail: string, fieldErrors: {code, field, message}[], code?}` handling both
  shapes (contract §1.3: `{detail, errors[]}` and FastAPI `{detail: [{loc,msg,type}]}`) plus M13 `{detail, code}`.
* Global handling: 401 → clear session, go to `/login`; 400 bad header → same; 404 → page-level "Not found" for the
  primary resource; 409/422 → shown inline by the caller; 503/502 → toast "The server is busy. Try again." with retry;
  network error → offline banner.
* Downloads (`src/api/download.ts`): CSV, exports, templates need the header, so always `fetch` → `Blob` →
  `URL.createObjectURL` → temporary `<a download>`; filename from `Content-Disposition`.
* Uploads: XHR with progress (fetch has no upload progress), same headers, multipart.

### 6.2 Stage → page map and status derivation (`lib/stages.ts`)
Source: `GET /stages` and `GET /engagements/:id/stage-status` (never hard-code the list of stages; this map only
says where a known stage's results are shown; unknown stages appear in Runs only).

| stage_key | Rail item / page |
|---|---|
| `m4.trial_balance` | Books → Trial balance (run view tab) |
| `m4.opening_balances` | Procedures → Opening balances |
| `m4.inventory` | Procedures → Stock |
| `m4.party_balances` | Procedures → Parties & ageing |
| `m5.mapping_review` | Classification → Ledger mapping (review findings tab) |
| `m6.scrutiny` | Procedures → Transaction scrutiny (+ Cash) |
| `m7.jet` | Procedures → Journal entry testing |
| `m8.statements` | Statements |
| `m9.gst` | Tax → GST |
| `m10.tds`, `m10.credits` | Tax → TDS |
| `m11.form3cd` | Tax → Form 3CD |
| `framework.selftest`, `manual.leads` | not on rail |

Item status: running (`running: true`) → spinner; no head → "Not started"; head + `stale` → "Needs re-run" (warn,
reasons in tooltip); head current → audit tick, plus a small count badge of open high/medium findings.
Non-stage items: Profile & members = readiness items `client_valid`, `members`, `profile`; Tally data = active
snapshot exists and `warnings_dispositioned` ok; Mapping = `coverage_ok` with approved version (draft only → "In
progress"); Review = engagement status (`under_review` in progress, `signed_off` tick); Exports = latest
`full_pack_zip` completed.

### 6.3 Running procedures
"Run procedures" dialog: checklist of stages from `GET /stages` grouped by module, each with its stage-status
(current / stale / not run) and dependencies shown; "Include dependencies" on by default; preselect stale + not-run
stages of the current page's area. POST `/engagements/:id/audit-runs`. On 202 → toast "Run started" + poll
`GET /audit-runs/:runId` (2 s → back off to 10 s) showing per-stage progress in a bottom-right run tray; on terminal
status invalidate stage-status, findings and the affected pages' queries. "Cancel" calls `/cancel`.
On 409 render `FixList` from `errors[]`.

### 6.4 Gate / error code → fix link (`lib/gateFix.ts`)
| Code (prefix) | Message shown | Fix link |
|---|---|---|
| `ENGAGEMENT_LOCKED` | Engagement is signed off | `/e/:id/review` |
| `READINESS_<KEY>` | readiness item message | `/e/:id/setup/readiness` |
| `SNAPSHOT_MISSING` | Upload and activate Tally data | `/e/:id/data` |
| `SNAPSHOT_WARNINGS_OPEN` | Acknowledge data warnings | latest job issues page |
| `STAGE_REQUIREMENT_MAPPING_VERSION` / `_COVERAGE` | Approve a ledger mapping covering all ledgers | `/e/:id/mapping` |
| `STAGE_REQUIREMENT_INPUT` | (message names the input) | `/e/:id/inputs?focus=<key>` (parse key from message) |
| `STAGE_REQUIREMENT_*` other | message | `/e/:id/inputs` |
| `RUN_IN_PROGRESS` | A run is already in progress | `/e/:id/runs` |
| `RULE_PACK_*`, `STAGE_UNKNOWN` | message + "contact your administrator" | none |
| `EXPORT_STAGE_MISSING` / `_STALE` | Run or re-run the stage | open run dialog preselected |
| `TRANSITION_CONDITION` | message list | `/e/:id/review` |

### 6.5 Query keys, polling and invalidation (`api/queryKeys.ts`)
Key shape `[area, engagementId, ...params]`. Polling: ingestion job and audit run and export job and agent run →
2 s doubling to max 10 s, stop on terminal status. Stage-status refetches every 15 s while any stage `running`.
After mutations invalidate exactly:
| Mutation | Invalidate |
|---|---|
| upload/ingest/activate snapshot | uploads, jobs, snapshots, readiness, stage-status, explorer/*, mapping summary |
| issue disposition | issues of job, readiness, dashboard |
| profile/members/team/input PUT | readiness, inputs, stage-status |
| run finished | stage-status, findings, run outputs of finished stages, review |
| finding transition/comment/assign | findings list + detail, stage-status counts, review |
| mapping edits/approve | mapping summary, versions, entries, head-totals, stage-status |
| fs adjustment / clause edit / report particulars | that area + stage-status + review |
| suggestion accept/reject | suggestions + the target area (mapping, findings, statements notes, form3cd) |

### 6.6 Locking
When engagement `status` ∈ {`signed_off`, `archived`}: show `LockedBanner` in the engagement header; disable every
write control (buttons disabled with tooltip "Engagement is signed off"); downloads remain enabled.
Still handle 409 `ENGAGEMENT_LOCKED` defensively.

---

## 7. Flows (step-by-step)

### 7.1 Login (dev)
`/login`: product name + one sentence ("Tax audit workbench for chartered accountants"), e-mail field,
"Continue" → B1. On success store `{userId, email, firmId, firmName}` in localStorage (`arthai.session`), go to `next`
or `/`. Note under the form: "Development sign-in — password sign-in arrives with real authentication."
Show the recent users list (from localStorage) as one-click buttons.

### 7.2 New engagement wizard (`/engagements/new`, also opened from client detail with client preselected)
Full-screen dialog with a 6-step stepper; each step validates before "Continue"; state kept in a reducer and in
`sessionStorage` (restored on reload); "Back" never loses data.
1. **Client** — PAN input (live validation, debounced 400 ms, `POST /onboarding/pan/validate`) or search existing
   clients (`GET /clients?search=`). Existing client → step 3. New: show holder type; if company → error
   "Companies are not supported…". If `allowed_constitutions` has 2 options show a choice (Partnership firm / LLP).
   `POST /onboarding/lookup` silently; if `found` prefill step 2.
2. **Details** — name, trade name, commencement date, LLPIN (llp only), address (line1, line2, city, district, state
   from `GET /reference/gst-states`, pincode), nature of business. On Continue → `POST /clients` (or PATCH if created
   earlier in this wizard).
3. **GST** — registration status (registered / unregistered / not known); if registered, add one or more GSTINs
   (live `POST /onboarding/gstin/validate` with the PAN; show state name; mark primary). Save each via
   `POST /clients/:id/gst-registrations`.
4. **Year** — FY picker (current and previous 3 FYs, default FY 2025-26); show derived AY and rule pack
   ("IT Act 1961"); warn if FY ≥ 2026-27 that audits for it are not yet supported (KNOWN_LIMITATIONS C1).
   `POST /clients/:id/engagements` (409 duplicate → offer "Open existing").
5. **Team & profile** — engagement team grid (user picker from B3 + role preparer/reviewer/partner → input
   `engagement.team`), materiality inputs (`materiality.*` from input definitions), and the profile questionnaire
   (§6.5 contract; tri-state segmented controls; conditional fields). Members table for firms/LLPs/HUF/AOP/trust
   with share total indicator (required roles from `GET /reference/constitutions`).
6. **Tally data** — export instructions (contract §8) + `FilePicker` → upload → ingest → `JobProgress` inline; when
   finished show gate result and either "Activate and open engagement" or "Review issues". "Skip for now" allowed.
Finish → `/e/:id`.

### 7.3 Data load, issues and activation — contract §4.3 exactly (re-ingest with typed confirmation; snapshot
activation confirm "This replaces snapshot #n as the data used for the audit").

### 7.4 Resolve a finding
Findings table → row → drawer → actions limited to valid transitions (§8.11) → note/conclusion form → submit →
toast "Finding closed" etc. Bulk: select rows → bulk bar → same form → per-item results summary.

### 7.5 Mapping → approve; 7.6 Statements → adjustments; 7.7 Form 3CD clause edit; 7.8 Review → sign-off → export
(specified on their pages in §8).

---

## 8. Page specifications

Format per page: **Data** (endpoints), **Layout**, **Actions**, **States/edge cases**. Every page has loading
skeletons that match final layout, an error panel, and an empty state with one action.

### 8.1 Login — see §7.1.

### 8.2 Home dashboard (`/`)
Data: B5, B4 (`limit=8`), `GET /firm/ai-settings` (to show assistant entry).
Layout: greeting "Good morning, <email local part>" + firm name; left column: **Needs attention** list (B5
`attention`, each row → fix link), **Recent engagements** table (client, FY, status, snapshot, updated); right column:
open findings by severity (four numbers, each links to Engagements filtered), engagements by status (small horizontal
bar), recent activity feed. Primary action "New engagement".
Empty (no clients): illustration-free empty state "Start by adding your first client" + button.

### 8.3 Engagements and clients
* `/engagements`: B4 table — client (name + PAN), constitution, FY, AY, status chip, data chip, updated; filters
  (search, status, FY); row → `/e/:id`.
* `/clients`: `GET /clients?search=&status=` table (name, PAN, constitution, GST status, onboarding status chip,
  `needs_revalidation` warning) + "New engagement".
* `/clients/:clientId`: header (name, PAN, constitution, trade name, address), tabs: Engagements (list + new),
  GST registrations (table; add via validated dialog; edit status/dates/primary via PATCH; no delete), Details (edit
  form → PATCH; PAN read-only once an engagement exists), Archive (confirm).

### 8.4 New engagement wizard — §7.2.

### 8.5 Engagement overview (`/e/:id`)
Data: engagement, readiness, stage-status, mapping summary, findings counts (`GET /findings?scope=current&status=open`
with `limit=1` per severity or aggregate from stage-status counts), review summary, latest snapshot.
Layout:
* **Audit journey** (signature element): a horizontal ledger-ruled band with nodes in this order — Tally data →
  Setup → Mapping → Opening balances → Scrutiny → Journal entries → Statements → GST → TDS → Form 3CD → Review →
  Exports. Node glyph per §6.2 (audit tick for done). Click → that page. Below each node one line of status text
  ("Stale: data changed", "3 high findings"). Wraps to two rows under 1280 px.
* **Next step** panel: the first incomplete node's single recommended action (e.g. "Approve the ledger mapping").
* **Readiness** checklist (contract §6.7 items with fix links), **Findings summary** (by severity and status, link to
  workbench), **Recent runs** (last 3), **Team** (from `engagement.team`).

### 8.6 Setup
* Profile: contract §6.5 form, helper text "These are the client's declarations; applicability is computed from the
  books in Form 3CD." Conditional fields as contract.
* Members: table + dialog (PAN validated; role options by constitution; share total running indicator ≠ 100 warning;
  `capital_ledger_name` as a ledger combobox fed by explorer ledger search once a snapshot exists, else free text).
* Team & materiality: inputs `engagement.team` (grid with user picker from B3) and `materiality.*`.
* Readiness: checklist, each item with status chip and fix link.

### 8.7 Tally data
* `/data`: instructions panel (collapsible, contract §8), `FilePicker` (XML/JSON, ≤500 MB), uploads table (§5.12:
  filename, size, uploaded, status, latest job status/gate; actions: Ingest / Re-ingest (typed confirm) / View
  report). Jobs list (§5.13).
* `/data/jobs/:jobId`: `JobProgress` while running (statuses stepper); when done: KPI strip (vouchers, total Dr/Cr,
  TB net with tick when `0.00`, duration), voucher-type table, status breakdown, `parsed_vs_stored` pairs highlighted
  when unequal, other control totals via `KeyValue`. **Issues** table (filters severity/code; columns code + title
  from contract table, severity badge, message, context via KeyValue, disposition); row actions acknowledge /
  waive (not for blocking) / needs fix with note; bulk disposition (§6A). Activate snapshot button when gate allows.
* `/data/snapshots`: table (#, status, active, created, job link); Activate (confirm); "Compare" two snapshots →
  diff counts + truncated lists (contract §5.11).

### 8.8 Books (explorer; live active snapshot)
Toggles in page header: "Include optional", "Include cancelled" (default off), snapshot selector (active by default).
* Trial balance: tree view (groups → ledgers) from `explorer/groups` with roll-ups, and flat view from
  `explorer/ledgers` (search, nature, non-zero); columns Opening Dr/Cr, Debit, Credit, Closing Dr/Cr, vouchers;
  footer totals (big.js); tab "Audit run view" shows `m4/trial-balance` of the head run with `optional_effect_net`.
* Ledger statement (`ledgers/:ledgerId`): header (name, group path, PAN/GSTIN, bill-wise), 12-month mini bar chart,
  opening balance row, cursor-paged rows (date, type, number, counter ledgers, narration, Dr, Cr, running balance +
  side, flags), CSV download; row → `?voucher=`.
* Day book: filters (type, date range, ledger, amount range, narration, flags) → cursor table; CSV.
* Stock: stock items table.

### 8.9 Ledger mapping
* `/mapping`: summary card (approved version, draft, `coverage_ok`, uncovered ledgers), versions table, actions:
  "Create draft from approved" / "Create draft from scratch" (409 `MAP_DRAFT_EXISTS` → open draft).
* Workbench `/mapping/:versionId` (draft editable, others read-only):
  left: filter chips (Unmapped / Needs review / Mapped / All with counts), group tree, provenance filter, search;
  centre: entries grid (ledger, group path, closing Dr/Cr, head + sub-head, tags chips, provenance badge, confidence,
  reviewed tick); multi-select → bulk edit; right: entry editor panel — head picker (tree from taxonomy filtered by
  ledger nature; sub-head optional), tag picker grouped by category (exclusive groups as radios), party form (party
  object fields; MSME status never prefilled except by user), classification basis + current portion, reviewed
  switch, override note, note. PATCH on save (422 field errors inline).
  Top bar: Auto-map (scope choice), Preview (before any bulk save show impact modal: head totals before/after,
  ledgers moved, stages that would become stale), Validate (blockers list linked to entries, warnings),
  Approve (note; 409 shows blockers), Discard, Export CSV / Import CSV (all-or-nothing; row errors table),
  version switcher, Diff, Head totals tab (BS/PL tree + `ties_to_trial_balance` tick), Change log tab.

### 8.10 Procedures (run-pinned pages; get run id from stage head; header shows run time + `StaleBanner` + "Run"
when not run → `EmptyState` "Run opening balance procedures" opening the run dialog preselected)
* Opening balances: comparison table (status chips matched/differs/py_only/cy_only/pl_ledger_with_opening),
  difference column; "Link ledgers" helper using `GET /prior-year/candidates` writing input `prior_year.ledger_links`;
  PY source input panel (`prior_year.*`, template download).
* Parties & ageing: receivable/payable tabs, party balances with bucket columns → open bills table.
* Stock: `m4/stock-summary` totals + items.
* Cash: `m4/cash-day-balances` (negative days highlighted; calendar heat strip) + `m6/cash-summary` month × head grid.
* Transaction scrutiny: family cards (Cash & statutory, Duplicates, Patterns, Entry integrity, Substance) with counts
  by status → findings workbench filtered by `stage=m6.scrutiny&rule_id=` prefix; settings tab = M6 inputs
  (keyword tables, holiday picker from `GET /calendars/india/{year}` (404 → note "No calendar for this year")).
* Journal entry testing: reconciliation banner (green tick if reconciled, red with differences otherwise), attribute
  count chips, notes list (not-computable attributes), scored entries table (filters min score, attribute, user,
  date; sort score/amount), Benford chart per head (observed vs expected bars, MAD, conforms chip), settings tab.

### 8.11 Findings workbench (`/e/:id/findings`)
Data: `GET /engagements/:id/findings` (paged, filters: scope current/all, stage, module, rule, severity, status,
conclusion, needs reconfirmation, search, sort), `GET /findings/:id`, `GET /engagements/:id/review-order` (if a triage
suggestion was accepted, offer "Sort by suggested review order").
Layout: filter bar + saved filter chips; table (severity, title, rule id + "draft rule" badge when
`rule_review_status=draft`, stage, amount, status, conclusion, evidence count, needs-reconfirmation icon);
**FindingDrawer**: title, severity, status, detail, amount, population (description, count, amount), parameters
(KeyValue), `extra` chips (clause candidate, Rule 6DD possible, payee not identified, mode), citations (open law
reference side panel), evidence table (from `display`, paged; row → `?voucher=`), event timeline (status changes,
comments, assignments), actions.
Valid transitions only (contract §6A as implemented): open → investigating | escalated; investigating → escalated |
closed; escalated → closed; closed → open. Note required for escalated, closed, reopen; conclusion required (and only
allowed) for closed. Assign (user picker B3), comment. Bulk bar for selected rows. Show
`needs_reconfirmation` prominently: "Amount changed since your earlier conclusion — reconfirm."

### 8.12 Financial statements (head run of `m8.statements`)
* Balance sheet / P&L: document-style page in the serif face: vertical format, columns label | note | current |
  previous, levels indented per `level`, totals ruled; amounts `current_rounded`; `tie_outs_ok` banner; click a line →
  drill drawer (`/lines/:code/drill`: components with ledger links and adjustment numbers).
* Notes: numbered list; each note renders `content.columns/rows` as a table + text; partners capital note,
  appropriation (`by_ratio` labelled "Not booked in the accounts"), MSE unknown list; "Show suppressed notes" toggle.
* Tie-outs: three checks with tick/difference.
* Adjustments register: table (no., type, description, Dr/Cr balance, status, source finding link); create/edit dialog
  with balanced-lines editor (ledger combobox or head picker per line; running Dr/Cr totals must match before save);
  decide dialog (accept / reject with note, client acknowledged). Settings tab = `fs.*` inputs.

### 8.13 GST
* Data: upload by kind (gstr2b/2a/1/3b) + period; coverage matrix (kinds × months; cell → file documents); file list
  with status/error.
* ITC reconciliation: bucket tabs with counts, supplier filter, side-by-side books vs portal columns, differences;
  probable rows have Accept/Reject (POST decisions; note optional) — "Decisions apply on the next run".
* Outward reconciliation: same pattern. Monthly summary: table per period (books / GSTR-1 / 3B / 2B per source,
  `null` → "Not uploaded"). Clause 44: table + party detail + excluded list. Settings tab = `m9.*` inputs.

### 8.14 TDS
Overview (totals row with ESTIMATE / LEAD labels), payee × section table (filters section/status/search; issues
chips; flags) → events drawer (vouchers), deposits (items + calendar by month of deduction with status chips),
clause 34 tabs (34a/34b/34c), 26AS/AIS: upload, files, reconciliation buckets. Settings = `tds.*` inputs.

### 8.15 Form 3CD
* Workspace: form chip (3CA/3CB/unknown + reason), progress bar (`resolved/total`), status filter chips, clause list
  grouped (Part A 1–8a, Part B 9–44) with status chip, `baseline_changed` warning dot.
* Clause page: title, status, help, baseline value (read-only render by `shape`), lineage panel (source, findings
  links incl. pending/concluded, used heads), edit area: if `entry.type="rows"` a typed grid from `entry.fields`
  (`kind` → control: text, amount, number, date, yn, enum(options), pan, aadhaar, address); if
  `entry.type="answer"` radio of `answers` + optional amount/details; else (computed/unmapped) remarks only.
  Actions: Save as edited, Mark reviewed, Mark not applicable (reason required); history list;
  `baseline_changed` banner "The computed value changed after your edit — reconfirm." AI "Draft remark" button when
  AI enabled (runs `clause_draft`, result lands in Suggestions).
* Particulars: form (form 3CA/3CB, signing member from `GET /firm-members`, place, report date, UDIN, observations
  list with linked findings, other law / other auditor for 3CA, report options style I/We, head office, branches,
  account type).

### 8.16 Review & sign-off
`GET /review`: stage table (title, required, head, stale, open findings, needs reconfirmation, sign-off status and
who/when) with actions Prepare / Review (carry-open note dialog when needed); notes summary; transition panel showing
readiness for `under_review` and `signed_off` with error lists; buttons "Send for review", "Sign off" (partner;
typed confirmation dialog listing pins), "Reopen" (partner; note). Review notes page: threads by object with
replies, assignee, status changes; "Add note" from any finding/clause/statement line via a "Comment for review" menu.

### 8.17 Exports
Type cards (workpapers, statements Excel/PDF, Form 3CD Excel/PDF, e-filing JSON, findings register, full pack) with
options (allow stale → "Draft — stale data", HTML only (explain: "PDF needs the server image with WeasyPrint"),
allow incomplete for JSON); jobs list polling; artefacts (filename, size, checksum, superseded) with download;
JSON `validation_report` view (schema errors, unresolved clauses, unmapped clauses, row problems linking to clauses).
Note from KNOWN_LIMITATIONS A2/A4 shown as an info panel on the JSON card.

### 8.18 Runs
History table (status, stages, started/finished, checksum, reproducible badge); run detail (pins: snapshot,
mapping version, rule pack, digests, code version; stages with rules executed table); Cancel, Reproduce.

### 8.19 Inputs (`/e/:id/inputs?focus=<key>`)
All definitions from `input-definitions` merged with `inputs`; grouped by key prefix with these labels:
`engagement`/`materiality` "Engagement", `prior_year`/`m4`/`inventory` "Opening balances & stock", `m6` "Scrutiny",
`m7` "Journal entries", `fs` "Statements", `m9` "GST", `tds` "TDS", `c*`/`sec*`/`dep` "Form 3CD computations",
other → "Other". `missing_required` shown at top per stage. Each field = `InputField` (§4.5); save per field;
history drawer. `focus` scrolls to and highlights the field.

### 8.20 Assistant (AI) — only if `GET /firm/ai-settings` `enabled`
* Suggestions inbox: filters kind/status; cards → detail panel: payload rendered per kind (mapping change diff,
  finding lead, draft text with claims), confidence, rationale, evidence links, `VerifierBadge` + report; Accept
  (optional edits for text), Reject (note). Every item labelled "AI suggestion — requires review".
* Ask your books: question box → response shows plan explained in plain words, validation errors (plan not run),
  results table, truncated note; "Save as report"; saved queries list with Run (no model call).
* Agent runs: list + status; "Run" buttons for aliases with scope forms (mapping suggest needs a draft mapping).
Errors: 403 LLMDisabled → "AI is switched off for this firm" + link to settings; 429 budget; 422 refusal;
502/503 generic.

### 8.21 Library
Rules (filter stage/module; table with citations, review status, params; rule metrics drawer from
`/rules/:id/metrics`), rule packs & params (windows table, verify status), law references (search, source type;
detail panel).

### 8.22 Settings
Firm (`/firm-profile` name, FRN, address in client-address shape — KNOWN_LIMITATIONS A12; CA members list via
`/firm-members` PUT replace, 409 on removing a signing member), Users (B3 list + add), AI (`/firm/ai-settings` toggles,
budget, style guide, alias flags; usage table from `/firm/ai-usage` with month cost). Appearance (theme, density).

---

## 9. Copy guidelines
Plain verbs, sentence case, action names consistent across flow ("Run procedures" → toast "Run started").
Errors say what happened and how to fix. Statutory caveats verbatim: interest = "Estimate", 40(a) = "Lead",
findings = "Exception for review", AI = "AI suggestion — requires review". Never say "fraud", "disallowed",
"non-compliant".

## 10. Performance
Route-level code splitting (`lazy`), React Query `staleTime` 30 s for reference data (stages, constitutions, states,
taxonomy, tags, catalog: 1 h), virtualization for tables > 200 rows, debounce search 300 ms, no request waterfalls on
the overview (parallel queries).

## 11. Do's and don'ts (agent)
DO use the contract's exact field names; render unknown keys generically; keep money as strings; show units and
labels; handle every error code listed; make every overlay URL-addressable; test in both themes.
DON'T convert money to numbers for arithmetic; invent endpoints (only §3 additions); hard-code stage lists, clause
lists, input lists or rule ids; show write controls on locked engagements; auto-accept anything; use placeholder lorem
ipsum; paste aidesigner HTML into the app.

## 12. Build phases (each ends with typecheck, lint, tests green and Playwright screenshots reviewed)
| Phase | Scope | Exit |
|---|---|---|
| F0 | Tile 1 preset `ledger-navy` (§4.2/4.2a), fonts self-hosted, aidesigner refs saved/generated (§4.8); Vite project, Tailwind, shadcn, providers, router skeleton, theme + preset switch | App boots; light/dark and preset switch work with no component edits; refs saved in `design-refs/` |
| B | Backend §3 | tests + contract §6L |
| F1 | API client, error normaliser, download/upload helpers, generated types, formatters + unit tests, core data components | formatter tests incl. Indian grouping edge cases |
| F2 | Login, app shell, home, engagements, clients, client detail | E2E: login → home |
| F3 | Wizard (§7.2) | E2E: create client + engagement from PAN |
| F4 | Engagement shell, rail, overview journey, setup, inputs page | Overview reflects readiness |
| F5 | Tally data: upload, jobs, issues, snapshots | E2E: upload sample XML → activate |
| F6 | Books explorer + VoucherDrawer | Statement running balance matches TB |
| F7 | Run dialog, run tray, runs pages, findings workbench + drawer | E2E: run m4 → close a finding |
| F8 | Mapping workbench | E2E: draft → approve |
| F9 | Procedures pages (M4 outputs, M6, M7) | Pages render seeded run |
| F10 | Statements + adjustments | BS/PL render, drill works |
| F11 | GST, TDS, Form 3CD | Clause edit round trip |
| F12 | Review, exports, assistant, library, settings, command palette, polish, accessibility audit | Full E2E suite + axe clean |

## 13. Testing & verification
* Unit (vitest): `format.ts` (money grouping incl. `-0.00`, large values beyond 2^53, rounding untouched), enum
  tables, gate-fix mapping, error normaliser (both shapes).
* Component (RTL + msw, fixtures copied from contract examples): DataTable paging, InputField per type, FindingDrawer
  transitions, mapping editor validation.
* E2E (Playwright, real backend): start backend per README with scratch Postgres (`AUDIT_DATABASE_URL` on port 55432
  as in the backend notes), `AUDIT_USE_STUB_BROKER` or a worker, `python scripts/seed_dev.py --fy 2025-26`, upload
  `docs/sample_data/practice_masters.xml` + vouchers. Flows: login; wizard; upload→ingest→activate; run stages;
  finding close; mapping approve; statements view; form 3CD clause edit; review transitions; export job + download.
* Visual review: Playwright MCP screenshots of every route in light and dark at 1440×900 and 1024×768; check
  console has no errors; axe scan zero serious violations.
* Final manual walkthrough against §4.1 "avoid" list.

## 14. Known limitations surfaced in the UI (from KNOWN_LIMITATIONS)
FY 2026-27 not auditable yet (wizard warning); PDF exports need Docker (HTML only option); e-filing JSON incomplete
(validation report + incomplete draft option); AI unverified live (settings note); `[VERIFY]` parameters (library
shows `verify_status`); no real authentication (login note); downloads go through the API.
