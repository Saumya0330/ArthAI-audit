# ArthAI user guide

ArthAI is a workbench for chartered accountants doing tax audits under section 44AB for non-corporate
clients (firms, LLPs, HUFs, AOPs, trusts, individuals). You load the client's Tally data, the app runs the
audit procedures, and you review the results, prepare the financial statements and Form 3CD, sign off and
export.

This guide follows the order in which you would normally work, starting from signing in.

---

## Contents

1. [Before you start](#1-before-you-start)
2. [Signing in](#2-signing-in)
3. [Finding your way around](#3-finding-your-way-around)
4. [One-time firm setup](#4-one-time-firm-setup)
5. [Starting a new engagement](#5-starting-a-new-engagement)
6. [The engagement workspace](#6-the-engagement-workspace)
7. [Loading and checking Tally data](#7-loading-and-checking-tally-data)
8. [Browsing the books](#8-browsing-the-books)
9. [Ledger mapping](#9-ledger-mapping)
10. [Running the audit procedures](#10-running-the-audit-procedures)
11. [Working through findings](#11-working-through-findings)
12. [Procedure results](#12-procedure-results)
13. [Financial statements](#13-financial-statements)
14. [GST](#14-gst)
15. [TDS](#15-tds)
16. [Form 3CD](#16-form-3cd)
17. [Review and sign-off](#17-review-and-sign-off)
18. [Exports](#18-exports)
19. [AI assistant (optional)](#19-ai-assistant-optional)
20. [Library](#20-library)
21. [Troubleshooting](#21-troubleshooting)
22. [Current limitations](#22-current-limitations)

---

## 1. Before you start

ArthAI has two parts that must both be running:

| Part | Address | What it is |
|---|---|---|
| Backend (API) | http://localhost:8000 | Stores data and runs the procedures |
| Web app | http://localhost:5173 | What you use in the browser |

To start them on Windows (PowerShell, two terminals):

```powershell
# Terminal 1: backend
cd "C:\Users\saumy\Desktop\ArthAI(final)\tax_audit_platform"
$env:AUDIT_DATABASE_URL="postgresql+asyncpg://audit:audit@localhost:55432/arthai_dev"
$env:AUDIT_DATABASE_URL_SYNC="postgresql+psycopg://audit:audit@localhost:55432/arthai_dev"
.venv\Scripts\python scripts\dev_server.py

# Terminal 2: web app
cd "C:\Users\saumy\Desktop\ArthAI(final)\frontend"
npm run dev
```

Use the project's own Python (`.venv\Scripts\python`) and set both `AUDIT_DATABASE_URL…` lines, otherwise the
backend cannot reach the database and every screen shows errors (see [Troubleshooting](#21-troubleshooting)).

Then open **http://localhost:5173** in Chrome or Edge.

---

## 2. Signing in

### How sign-in works today

ArthAI does not have passwords yet. Sign-in is a **development sign-in**: you type the e-mail address of a
user who already exists in your firm, and the app lets you in as that user. The login page says so:
*"Development sign-in — password sign-in arrives with real authentication."*

Behind the scenes:

1. The web app sends your e-mail to the backend (`POST /session/dev-login`). The match ignores capital
   letters and spaces at the ends.
2. If a user with that e-mail exists, the backend returns your user record and your firm.
3. The browser remembers you (in its local storage) until you sign out. Every request the app makes after
   that carries your user id, and the backend uses it to work out which firm's data you may see.
4. You only ever see your own firm's clients and engagements. Anything belonging to another firm simply
   reports "Not found".

Because there is no password, **run ArthAI only on a trusted computer or network** until real
authentication is added. An administrator can switch the e-mail sign-in off entirely on a server with the
setting `AUDIT_ALLOW_DEV_LOGIN=false`.

### First user of a new installation

There is no self-registration page. The first firm and user are created by the setup script:

```powershell
cd "C:\Users\saumy\Desktop\ArthAI(final)\tax_audit_platform"
# with the two AUDIT_DATABASE_URL lines set as above
.venv\Scripts\alembic upgrade head          # creates the tables (empty database only)
.venv\Scripts\python scripts\seed_dev.py --fy 2025-26
```

This creates the firm **Dev CA Firm** with the user **auditor@dev.local** (plus a sample client and
engagement). Sign in with that e-mail.

### Adding a new colleague (new user)

A new person cannot sign up on their own; someone already in the firm adds them:

1. Sign in, open the account menu (your initial, top right) and choose **Settings**, then the **Users** tab.
2. Type the colleague's work e-mail and choose **Add user**.
   - The same e-mail cannot be added twice in one firm.
   - The e-mail must look like a real address.
3. Tell the colleague to open the app and sign in with that e-mail.

What a person may do inside an engagement (prepare, review, sign off) is decided per engagement in its
**team** (see [Team and materiality](#team-and-materiality)), not on the user record.

### Signing in again (returning user)

1. Open http://localhost:5173. If you never signed out, you go straight to the home page.
2. If you signed out, the login page shows a **Recent on this computer** list. Click your e-mail to sign
   in with one click, or type it and choose **Continue**.
3. If you opened a link to a page (for example a finding) while signed out, you land on that page after
   signing in.

### Switching user and signing out

Open the account menu (top right):

- **Switch user** signs you out and takes you to the login page, so a colleague can sign in on the same
  computer.
- **Sign out** forgets you on this browser.

### When you are signed out automatically

If the backend no longer recognises your user (for example the database was reset), the app signs you out
and returns you to the login page. Sign in again; if your e-mail is no longer known, ask a colleague to add
you again.

### If sign-in fails

| Message | Meaning | What to do |
|---|---|---|
| "No user with this e-mail" | The e-mail is not a user of any firm | Check the spelling, or ask a colleague to add you (Settings → Users) |
| "The server is busy. Try again." or a request failed | The backend is down or cannot reach its database | See [Troubleshooting](#21-troubleshooting) |

---

## 3. Finding your way around

### Top bar (always visible)

- **ArthAI** logo: back to the home page.
- **Home**: your dashboard (things needing attention, recent engagements, open findings, recent activity).
- **Engagements**: every audit in the firm, with search and filters.
- **Clients**: every client, with search.
- **Library**: the rules, rule-pack parameters and law references the procedures use.
- **Search or jump to…** (or **Ctrl K**): type a client, engagement, page or, inside an engagement, a ledger
  name, and press Enter to go there.
- **New engagement**: starts the new engagement wizard.
- The sun / moon / screen icon switches between light, dark and "follow my computer" themes.
- The account menu: settings, switch user, sign out.

### Keyboard shortcuts

| Keys | Does |
|---|---|
| Ctrl K | Open the search / jump box |
| g then o / b / f / m / s / t / r | Inside an engagement: Overview, Books, Findings, Mapping, Statements, Form 3CD, Review |
| j / k, Enter | Move up and down a table and open the highlighted row |
| Esc | Close a drawer or dialog |

### Status marks you will see everywhere

| Mark | Meaning |
|---|---|
| Red pen tick | Done, current, or checked |
| Spinning circle | Running now |
| Amber triangle | Needs a re-run (something it depends on changed) |
| Red octagon | Needs your attention (for example a blocking item) |
| Dashed circle | In progress |
| Empty circle | Not started |

Status is never shown by colour alone; every chip also has a word.

### Tables

Most tables can be searched and filtered, page with **Previous / Next** or load more as you scroll, hide
columns (columns icon), switch between compact and comfortable rows (rows icon), and download as CSV where
offered. Click a row to open it.

---

## 4. One-time firm setup

Open **Settings** from the account menu.

### Firm

- **Firm profile**: firm name, firm registration number and address. These are printed on the audit report
  and the e-filing file.
- **CA members**: the chartered accountants who can sign reports (name, 6-digit membership number,
  partner). A member who has already signed a report cannot be removed.

### Users

Add colleagues as described in [Adding a new colleague](#adding-a-new-colleague-new-user).

### AI

AI is **off** by default. Switching it on adds an **Assistant** section to every engagement. You can also
set a monthly budget, a style guide for drafted text, and switch individual agents off. Every AI output is a
suggestion that changes nothing until a person accepts it. This page also shows the month's AI usage and
cost.

### Appearance

Theme (light, dark, follow the computer), colour and font preset, and table density. These are remembered
per browser.

---

## 5. Starting a new engagement

Choose **New engagement** (top bar or home page). A full-screen wizard opens with six steps on the left.
Completed steps get a tick, and you can go back at any time without losing what you entered. If you close
the browser, the wizard resumes where you were.

### Step 1: Client

- **New client**: type the client's **PAN**. It is checked as you type.
  - The 4th letter tells the holder type. Companies are refused: ArthAI covers non-corporate entities only.
  - If a PAN fits more than one constitution (for example partnership firm or LLP), choose one.
  - If the PAN already belongs to one of your clients, the wizard offers to use that client instead.
- **Existing client**: search by name or PAN and pick the client. You skip straight to step 3.

### Step 2: Details

Legal name, trade name, date of commencement, LLPIN (LLPs only), address with state and PIN code, and
nature of business. **Create client and continue** saves the client.

### Step 3: GST

Choose **Registered**, **Unregistered** or **Not known**. If registered, add at least one GSTIN. Each GSTIN
is checked (format, check digit, state, and that it contains the client's PAN). Mark one as primary.

### Step 4: Year

Pick the financial year (default FY 2025-26). The assessment year and rule pack are shown. FY 2026-27
onwards falls under the Income-tax Act 2025, which is not supported yet; the wizard warns you. If an
engagement for that year already exists, you can open it instead. **Create engagement** saves it.

### Step 5: Team and profile

- **Engagement team**: add rows of person + role (**preparer**, **reviewer**, **partner**). Every cell must be
  filled. These roles control who can prepare, review and sign off later.
- **Materiality**: overall and performance materiality, with a note on how you arrived at them.
- **Profile**: the client's declarations, such as activity, presumptive scheme, tax regime, declared turnover,
  cash limits and audit under another law (if yes, name the law). These are declarations; actual
  applicability is computed from the books for Form 3CD.
- **Members** (firms, LLPs, HUFs, AOPs, BOIs, trusts): add partners or members with PAN, role, profit
  share, interest on capital, and the **capital ledger** as it appears in Tally. The running total of profit
  shares should be 100%.

### Step 6: Tally data

Follow the export instructions shown, choose the file, then **Upload and check**. The file is checked in
stages (parsing, staging, resolving, loading, aggregating, checking). When it finishes:

- **Activate and open engagement** makes this upload the data used for the audit.
- **Skip for now** opens the engagement without data; you can upload later.

---

## 6. The engagement workspace

Open an engagement from Home, Engagements or the client's page.

### Header

Client name (click to open the client), PAN, FY and AY, the engagement status, the Tally snapshot in use,
and **Run procedures**. A lock appears once the engagement is signed off.

### The audit program (left rail)

The rail lists the whole audit in phases, each with a status mark and an "n of m complete" count:

| Phase | Items |
|---|---|
| Setup | Overview, Profile and members, Team and materiality, Tally data |
| Books | Trial balance, Ledgers, Day book, Stock |
| Classification | Ledger mapping |
| Procedures | Opening balances, Parties and ageing, Cash, Transaction scrutiny, Journal entry testing |
| Statements | Balance sheet, Profit and loss, Notes, Adjustments |
| Tax | GST, TDS, Form 3CD |
| Close | Findings, Review, Exports |
| Assistant | Only when AI is switched on |

A small red number next to an item is the count of high and medium findings from that procedure. At the
bottom: **Inputs** (every engagement input in one place) and **Runs** (history of procedure runs).

On narrower screens the rail shrinks to icons; on a phone it opens from the menu button.

### Overview

- **Audit journey**: the twelve stages from Tally data to Exports, each with its status. Click a stage to
  open it.
- **Next step**: the single most useful thing to do now, with a button.
- **Findings** by severity and by status; **Readiness** checklist with a **Fix** link on every open item;
  **Recent runs**; **Team**.

### Setup tabs

- **Profile**, **Members**, **Team and materiality** as in the wizard.
- **Readiness**: what must be done before procedures can run (client details valid, members, profile, Tally
  data active, data warnings dispositioned), each with a link to the place that fixes it.

### Team and materiality

Edit the team and materiality at any time under **Setup → Team and materiality**. Every input shows whether
it was **entered**, is a **default**, **derived** from other data, or **not entered**, and has a history
(clock icon).

---

## 7. Loading and checking Tally data

Open **Tally data** in the rail.

### Export from TallyPrime

1. Open the company in TallyPrime.
2. Choose Export (Alt+E), then Masters and Transactions (or All Masters and Day Book).
3. Format: **XML (Data Interchange)** or **JSON**.
4. Period: the engagement's financial year.
5. Export to a folder. One file per company per year; masters and vouchers together is best.

### Upload

Drop the file on the upload box (or choose it) and select **Upload and check**. Files up to 500 MB are
accepted. Each upload is checked and becomes a **snapshot**.

### Read the ingestion report

Open a job (**View report**). You will see:

- Vouchers, total debit and credit, and the trial balance net (a tick when it is 0.00).
- Vouchers by type, voucher status (normal, cancelled, optional, post-dated, out of period), and parsed
  against stored counts (highlighted if they differ).
- **Issues** found by the data checks (DQ001–DQ017), each with severity:
  - **Blocking**: must be fixed in Tally and re-uploaded. Cannot be waived.
  - **Warning**: must be dispositioned (acknowledged, waived or marked needs fix) before procedures run.
  - **Info**: for your information.

To disposition, choose **Disposition** on a row, or tick several rows and choose **Disposition n selected**.
Add a note.

### Activate a snapshot

**Activate snapshot** makes this file the data the audit uses. It replaces the previously active snapshot;
results based on the old data are then marked as needing a re-run.

- **Re-ingest** re-checks an already uploaded file (you type "re-ingest" to confirm).
- Uploading the identical file twice is refused; export a fresh file instead.
- **Snapshots** tab: every snapshot, which one is active, and **Compare two snapshots** to see vouchers
  added, removed or changed between two uploads.

---

## 8. Browsing the books

Open **Trial balance**, **Ledgers**, **Day book** or **Stock** in the rail. These read the active snapshot
directly, so no procedure run is needed. Switches at the top let you include optional or cancelled
vouchers, or look at an older snapshot.

- **Trial balance → By group**: expand groups down to ledgers, with opening, movement and closing Dr/Cr. The
  footer total shows a tick when debits equal credits.
- **Trial balance → All ledgers**: a flat searchable list.
- **Trial balance → Audit run view**: the trial balance as pinned by the last trial-balance procedure.
- **Ledger** (click any ledger): details, a month-by-month chart, and the statement with running balance.
  A tick next to the closing balance confirms the running balance agrees with the trial balance. Download as
  CSV.
- **Day book**: every voucher, filtered by type, dates, amount, narration or flag. Download as CSV.
- Click any voucher row to open the **voucher drawer**: ledger lines, bill allocations, inventory, flags, and
  **View raw** for the original Tally data.

---

## 9. Ledger mapping

Every ledger with activity must be classified before most procedures can run. Open **Ledger mapping**.

1. **Start mapping** (first time) or **Create draft from approved** (later years / changes). Only one
   draft exists at a time; approved versions are read-only.
2. ArthAI pre-fills heads and tags from rules (name rules, group rules, partner ledgers). The **Source** and
   **confidence** columns show where each came from.
3. Use the chips **Unmapped**, **Needs review**, **Mapped**, **All** to work through the list.
4. Click a ledger to edit it on the right:
   - **Statement head** (and sub-head), from the ICAI format for non-corporate entities. The list is
     narrowed to heads that suit the ledger's balance; tick **Show heads of every nature** to see all.
   - **Current / non-current** for balance sheet heads (with the current portion when split).
   - **Tax tags** grouped by category (TDS section, GST scope, disallowances, nature). Tags in the same
     group are mutually exclusive.
   - **Party details**: party type, PAN, GSTIN, GST registration, deductee type, payee category, MSME
     status (only from the party's declaration or Udyam certificate), related party, transporter.
   - **Override note** (why you changed a suggestion), **Note**, and **Reviewed**.
   - **Save entry**.
5. To change many at once, tick rows and choose **Edit n selected**. You always see an **impact preview**
   (head totals before and after, procedures that will need a re-run) before saving.
6. **Auto-map** fills new or unmapped ledgers again without touching anything you edited.
7. **Validate** lists **blockers** (must fix) and **warnings**, each linking to the ledgers concerned.
   For partnership firms and LLPs, every partner's capital ledger must be in the mapping.
8. **Approve** (with a note) when there are no blockers. Procedures always use the approved version.

Other tools: **Head totals** (statement heads with a tie-to-trial-balance check), **Change log**, **CSV**
export and **Import** (all or nothing; any bad row stops the whole import and is listed), and **Compare**
between versions.

---

## 10. Running the audit procedures

Choose **Run procedures** in the engagement header (or the **Run** button on any empty results page).

1. The dialog lists every procedure grouped by module, with its status: current, needs a re-run (and why),
   or not run.
2. Procedures that are stale or not yet run are ticked for you. **Include dependencies** adds anything they
   need.
3. Choose **Run procedures**.
4. If something is missing, the dialog lists what to fix, each with a link. For example
   *"input 'fs.entity_level' has no value"* with **Enter input** takes you straight to that input.
5. While running, a tray at the bottom right shows progress step by step; you can cancel. You get a
   **Run finished** message when it ends, and every page refreshes.

Every run is a permanent record pinned to the exact data, mapping, rule pack and inputs it used. See
**Runs** in the rail for the history; open a run to see its pins, each step and the rules executed, and
**Reproduce** it to confirm the same result.

---

## 11. Working through findings

A **finding** is an exception raised by a procedure for you to review, never a conclusion. Open
**Findings** in the rail.

- Filter by severity, status, stage, module, conclusion or text; **Current** shows findings of the latest
  results, **All runs** includes older runs. Quick filters: Open high, Needs reconfirmation, Escalated,
  Closed. **Save this filter** keeps your own.
- Click a finding to open its drawer: detail, amount and population, the parameters the rule used,
  evidence (click a voucher to open it), law and standards cited, and the timeline.

### Moving a finding along

| From | You can |
|---|---|
| Open | Start investigating, Escalate |
| Investigating | Escalate, Close finding |
| Escalated | Close finding |
| Closed | Reopen |

- Escalating, closing and reopening need a note.
- Closing needs a **conclusion**: no exception, exception (reportable), or exception (not reportable).
- **Assigned to** gives the finding to a colleague. Add comments at the bottom.
- **Comment for review** raises a review note on the finding.
- To act on many at once, tick rows and choose **Update n selected**; you get a result for each.

If a finding says **"Amount changed since your earlier conclusion — reconfirm"**, the data changed after you
closed it. Review it again.

---

## 12. Procedure results

Open **Procedures** in the rail (or the items under it). Each page shows the run its results come from, and
an amber banner with **Re-run** if they are out of date.

- **Opening balances**: this year's opening balances against last year's closing, with status per ledger
  (matched, differs, prior year only, current year only). **Link prior-year ledgers** fixes renamed
  ledgers. The **Prior-year source** tab sets where last year's figures come from (an earlier engagement or
  an uploaded trial balance, with a template to download).
- **Parties and ageing**: receivables and payables with ageing buckets; click a party for its open bills.
- **Stock**: the stock roll-forward against the stock ledgers. Enter the closing stock value under
  **Closing stock**.
- **Cash**: days ending with a negative cash balance, and cash payments and receipts by month and head.
- **Transaction scrutiny**: five families (cash and statutory limits, duplicates, patterns, entry integrity,
  substance) with counts by status; click one to open its findings. **Settings** holds the thresholds,
  keyword lists, weekly offs and holidays.
- **Journal entry testing**: whether the journal population reconciles to the trial balance, risk
  characteristics found (click to filter), characteristics that could not be computed and why, scored
  entries, and the first-digit (Benford) test by head.

---

## 13. Financial statements

Open **Statements**. These need an approved mapping and the **entity level** input (Settings tab).

- **Balance sheet** and **Profit and loss** are laid out as printed statements. Click any line to see the
  ledgers, adjustments and rounding that make it up. A tick confirms all tie-outs agree.
- **Notes**: numbered notes to accounts, including partners' capital and profit appropriation. Allocation by
  profit-sharing ratio is labelled *"Not booked in the accounts"*. **Show suppressed notes** reveals notes
  hidden for the entity level.
- **Tie-outs**: balance sheet balances, statements tie to the trial balance, profit carried to capital.
- **Adjustments**: propose reclassifications or audit adjustments with balanced Dr/Cr lines (against a
  ledger or a head). Only **accepted** adjustments change the statements, and they never post to the books.
  **Decide** accepts or rejects (a rejection needs a note). Re-run statements afterwards.
- **Settings**: entity level, rounding, current tax, appropriation, notes text, signatories.

---

## 14. GST

Open **GST**.

1. **Portal data**: upload portal files by return type: GSTR-2B, 2A and 1 as the portal Excel workbook,
   GSTR-3B as the return JSON. Give the period if the file does not say. The **Coverage** grid shows which
   months each return covers; click a tick to see its documents. Portal files stay when you load new Tally
   data.
2. Run the GST procedure.
3. **Input tax credit** and **Outward supplies**: results in buckets (matched, matched with differences,
   probable, only in books, only in portal). **Probable** matches are never accepted automatically; use
   **Accept** or **Reject**. Decisions apply on the next run.
4. **Monthly summary**: books against GSTR-1 / 3B / 2B per month ("Not uploaded" where a return is missing).
5. **Clause 44**: break-up of expenditure by registration type, party detail and ledgers left out.
6. **Settings**: tolerance, date window, company GSTIN, exempt ledgers, manual 3B figures.

---

## 15. TDS

Open **TDS**. TDS works from the **TDS section tags** in the ledger mapping, so tag expense ledgers first.

- **Overview** and **Payees**: per payee and section, what should have been deducted, what was deducted and
  deposited, and issues (not deducted, short, late deposit, no PAN, 40(a)(ia) lead). Interest figures are
  labelled **Estimate** and 40(a)(ia) amounts **Lead**. Click a row for the underlying entries.
- **Deposits**: deposits matched to deductions, by month of deduction, with due dates and delays.
- **Clause 34**: the 34(a), 34(b) and 34(c) tables.
- **26AS and AIS**: upload the text download of Form 26AS or AIS from the portal, then see TDS credits
  against the income in the books (matched, variance, books only, 26AS only).
- **Settings**: TAN, preceding year turnover, TDS statements filed, transporter declarations, later
  payments.

If no ledger has a decided TDS section, the TDS pages say so and point you to the mapping.

---

## 16. Form 3CD

Open **Form 3CD**.

- The top shows the form (3CA or 3CB, with the reason) and progress (clauses resolved out of 83).
- Filter clauses by status: auto, needs input, source missing, not applicable, edited, reviewed, or changed
  since your edit. Clauses are listed in Part A and Part B.
- Click a clause to open it:
  - **Computed value** from the books, procedures and inputs, and **Where it comes from** (findings used or
    still open, runs used).
  - **Your entry**: a table to fill for row-type clauses, or a Yes / No answer with amount or details, and
    remarks.
  - **Save as edited**, **Mark reviewed**, or **Mark not applicable** (with a reason).
  - If the computed value changes after your edit, a banner asks you to reconfirm.
  - **Comment for review**, and **Draft remark with AI** when AI is on.
  - Edits apply on top of the computed values immediately; no new run is needed.
- **Report particulars**: form, signing member, place, report date, UDIN, report wording (I / We, accounts
  type, head office, branches), audit under another law (Form 3CA), and observations.

---

## 17. Review and sign-off

Open **Review**. Who may do what comes from the engagement **team**:

| Action | Who |
|---|---|
| Prepare a procedure | Preparer, reviewer or partner |
| Review a procedure | Reviewer or partner who did not prepare it |
| Send for review | Team member, when every condition is met |
| Sign off | Partner only |
| Send back from "under review" to "in audit" | Any team member, with a note |
| Reopen after sign-off | Partner only, with a reason |

Steps:

1. In the table, **Prepare** each procedure, then **Review** it. Procedures that are not run or are stale
   show **Run** / **Re-run** instead. Reviewing with open findings asks for a note explaining why they can be
   carried.
2. Clear review notes (**Review notes** tab): threads on findings, clauses or the engagement, with replies,
   assignees and status (open, answered, cleared).
3. The **Engagement status** panel lists every unmet condition for **Send for review** and for
   **Sign off**.
4. **Send for review**, then the partner chooses **Sign off** and types "sign off" to confirm.

After sign-off the engagement is **locked**: editing is switched off everywhere, downloads stay available.

---

## 18. Exports

Open **Exports**. Choose a type and **Export**:

| Type | Contains |
|---|---|
| Audit workpapers | Excel workbook of every procedure's results |
| Financial statements (Excel / PDF) | Balance sheet, profit and loss and notes |
| Form 3CD (Excel / PDF) | All clauses with the 3CA / 3CB report sheet |
| E-filing JSON | The utility file for the income-tax portal |
| Findings register | Every finding with its conclusion and evidence |
| Full audit pack | All of the above in one zip |

Options: **Allow stale results** (the file is watermarked "Draft — stale data"), **HTML only** for PDFs, and
**Allow an incomplete draft** for the e-filing JSON. Jobs appear below with their files, size and checksum;
choose **Download**. The e-filing job has a **Validation report** listing schema errors, unresolved clauses
and row problems with links to the clauses.

---

## 19. AI assistant (optional)

Visible only when AI is switched on in Settings.

- **Suggestions**: proposals from the agents (mapping, tax tags, finding leads, drafted text, review order),
  each labelled *"AI suggestion — requires review"*, with confidence, rationale, evidence and a check
  result. **Accept** (you can edit drafted text first) or **Reject** with a note. A suggestion whose check
  failed cannot be accepted.
- **Ask your books**: ask a question in plain words. It is turned into a query plan, checked, then run on
  your data; you see what was run and the result. **Save** it as a report to run again later without the AI.
- **Agent runs**: start an agent (suggest ledger mapping, narration leads, review order, prior-year ledger
  links) and see its history.

---

## 20. Library

**Library** in the top bar:

- **Rules**: every rule the procedures apply, its citations, parameters, review status (draft rules are not
  yet CA-reviewed) and how it has performed in your firm (precision, time to close).
- **Rule packs and parameters**: the thresholds, rates and dates in each rule pack, with the dates they apply
  from. Values not yet confirmed by a CA are marked **[VERIFY]**.
- **Law references**: search the law pack and read the summary of each reference.

---

## 21. Troubleshooting

| What you see | Likely cause | What to do |
|---|---|---|
| Every page shows errors, sign-in fails | The backend is not running, or cannot reach its database | Start it exactly as in [Before you start](#1-before-you-start): the project's `.venv` Python and both `AUDIT_DATABASE_URL…` lines |
| "You appear to be offline" | The browser lost the connection | Check the network; the page retries |
| "The server is busy. Try again." | The backend was briefly unavailable | Try again |
| Run dialog: "Audit run cannot start" with a list | Something a procedure needs is missing | Follow each **Fix** / **Enter input** link |
| A results page says "Nothing to show" | That run produced no output for this view (for example no TDS-tagged ledgers) | Read the message; usually a mapping or input change and a re-run |
| Amber "These results are out of date" | Data, mapping or inputs changed since the run | Choose **Re-run** |
| Mapping approve refused | Validation blockers | Choose **Validate** and fix each blocker |
| "Engagement is signed off" | The engagement is locked | A partner can reopen it from Review |
| "No user with this e-mail" | Not a user of the firm | Ask a colleague to add you under Settings → Users |

---

## 22. Current limitations

- **No passwords yet.** Sign-in is by e-mail only (see [Signing in](#2-signing-in)). There is no firm
  administrator role: any user of the firm can change firm and AI settings.
- **FY 2026-27 onwards** (Income-tax Act 2025) cannot be audited yet.
- **PDF exports** need the server image with WeasyPrint; use **HTML only** otherwise.
- **E-filing JSON** is not fully mapped to the utility; the validation report lists what remains, and the file
  should be completed in the official utility.
- **Rates and thresholds marked [VERIFY]** await CA confirmation.
- **AI** has not been verified against the live model service.
- Uploaded files and exports are downloaded through the app, never by direct links.

The full list is in `tax_audit_platform/docs/KNOWN_LIMITATIONS.md`.
