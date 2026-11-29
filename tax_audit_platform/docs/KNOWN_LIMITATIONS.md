# ArthAI backend: known limitations and open items

**Purpose.** Everything that is known to be incomplete, unverified or deferred, with its effect on the app and what is needed to close it. None of these stops the app from working; each one is a place to come back to.
**Status values:** `open` (nothing done), `partial` (some done), `blocked` (needs an input from outside the code), `decided` (a decision is waiting), `closed` (kept for history).
**Last updated:** 2026-11-28 (after M13 and the e-filing JSON baseline work). Update the row, not the history: change `status` and add a dated note.

How to read a row: **Effect** is what a user sees today; **Needs** is what closes it.

---

## A. E-filing JSON (Form 3CA-3CD / 3CB-3CD, schema Ver2.5, AY 2026-27)

Source files used: the CBDT schema and Schema Change Documents (changelogs only), the official Forms 3CA, 3CB and 3CD (Form 3CD as amended up to the IT (Eighth Amdt.) Rules 2025), rule 6G, and one file written by the portal utility (`DownloadJSON_F3CA-3CD.json`, kept outside the repo because it holds a PAN).

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| A1 | Form3cdFlags | partial | 25 of the 30 flags are derived from the clause answers (table confirmed by the CA, see `FLAGS` in `app/m12/efiling_sections.py`); a flag stays unset until its clause is resolved, and X only where the flag allows it | `SharesOfMem`, `SubClauseeofClause22`, `SalesTax` and the two legacy flags `Form3cdSec562viiaFlag` / `Form3cdSec562viibFlag` have no confirmed clause and are never written (they are optional in the schema). Clauses 11(a), 13(d), 14(b), 27(a), 34(a)-(c) feed flags but their sections are not mapped (A2) |
| A2 | Clause sections | partial | **Mapped (28 sections):** 9(a), 9(b), 12, 15, 17, 20(a), 20(b), 21(c), 21(e)-(i), 23, 27(b), 29A, 29B, 30, 30A, 30B, 30C, 32(a), 32(c)-(e), 33, 36A, 36B, 37-39, 41, 42. Each has typed row fields (`entry` in the catalogue) and is checked against the schema in a test. **Not mapped**, with the reason: 21(a), 21(b), 21(d), 31(ba)-(e): rows come from findings, so the clause value holds only titles and amounts, not the date, payee, PAN or address the utility needs; 31(a), 31(b), 31(c): the same, plus the utility's mode-of-payment codes; 18: our block names to the utility's numeric block list; 22 and 26: aggregation and the four 43B sections (A)(a)/(A)(b)/(B)(a)/(B)(b); 25: the section 41 sub-codes; 34(a)-(c), 35, 40, 44: import-based, their rows are not yet in the utility's shape; 10(a), 11(a)-(c), 13(a)-(e), 14(a), 14(b), 16, 19, 24, 27(a), 43: the entry shape is not settled; 13(f): no clause in our catalogue (A10) | per clause: the row mapping decision, then about half a day each. Until then the clause shows in `unmapped_clauses` when it carries data, so the file is a labelled incomplete draft |
| A3 | Input-table clauses | partial | the mapped input clauses (A2) have typed rows; the other input clauses accept any table | their row schemas, with A2 |
| A16 | Amount rounding | decided | amounts are written as whole rupees, rounded half up (the schema is integer); the Excel and PDF outputs keep paise | confirm the rounding rule |
| A17 | Incomplete draft file | decided | `form3cd_json` is written only when the schema accepts it and no row has a problem; with `options.allow_incomplete` it is also written while clauses are unresolved or unmapped and is named `...-INCOMPLETE-DRAFT.json` | none; the CA loads it in the utility, which flags the rest |
| A18 | 20(b) fund codes | open | `pf` -> PROVIDENT, `esi` -> PROV1948 (read as the ESI Act, 1948), `other` -> OTHERWELFARE; the actual amount paid is the amount deducted when a deposit date exists | CA confirmation of the codes |
| A19 | 21(c) rows | open | the utility wants one row per particular (Interest, Remuneration) with Section 40b (40ba for an AOP or BOI), summed over the partners; the remark is fixed text | CA review |

| A4 | `CreationInfo` identifiers | blocked | `SWCreatedBy`, `JSONCreatedBy` are `ArthAI`; the utility writes a software registration id (`SW9...`). The portal may refuse a file with an unregistered id | whether ArthAI must be registered with the Department as a software developer, and the id; or confirmation that the file is only a draft the CA opens in the official utility |
| A5 | `IntermediaryCity` | blocked | we write the place of the report as text; the utility wrote the code `154` | the utility's city code list (not in the schema) or the rule for the value |
| A6 | `filingType` | decided | always `O` (original) | what a revised report under rule 6G(3) needs (`R`?) |
| A7 | Form 3CA `other_law` and `other_auditor` | partial | stored in free-form JSON; read keys: `other_law.act_code` (utility code 01-67, 67 = Others with `other_act`), `other_law.audit_report_date`, `other_auditor.firm_name`. Nothing enforces them | typed fields and a screen (API contract change) |
| A8 | Form 3CB paragraph 3(a) (observations on the accounts) | open | the report prints "None recorded"; our observations list goes to paragraph 5 (observations on Form 3CD) only | a second list in the report particulars |
| A9 | Observation codes | decided | every observation is sent with code 17 (Others); the 16 standard codes are not chosen | a classification of observation text, by the CA |
| A10 | Clause 13(f) (ICDS disclosures) | open | the catalogue has 13(a)-(e) but no 13(f) | confirmation which schema section holds 13(f) (`Form3cdDisclVal` is used by 13(e) today) |
| A11 | `OtherInformation1` name split | decided | the signing member's name is split by words (first word first name, last word last name, the rest middle name) because the firm member has one name field | separate first/middle/last name fields on the firm member, if wanted |
| A12 | The firm's address must have the client address shape (`line1`, `line2`, `city`, `state_code` (GST), `pincode`) | open | `OtherInformation1` reports the address as missing otherwise | a typed firm-profile address |
| A13 | Another indirect tax (not GST) in clause 4 | open | only GST registrations held on the client are exported | a field for other registrations |
| A14 | 44AB limbs `44ABc*` and `44AB3` | open | clause 8 computes only (a), (b), (d), (e); the export maps these | the computation of the other limbs (profit below presumptive for 44AE and 44BBB) |
| A15 | Forms 3CE (rule 6GA) and 6GB conditions | closed | out of scope: they apply to non-residents | none |

## B. Reports and documents

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| B1 | PDF output | blocked | PDF needs WeasyPrint and its system libraries; they are installed only in the Docker image. On a machine without them the PDF export fails with a clear message, or `html_only` gives HTML | run the Docker image |
| B2 | DOCX output | open | not offered | decide whether it is wanted |
| B3 | Form 3CB / 3CA wording | closed | 3CB wording agrees with the official form (Appendix II); 3CA with the current form (includes the Aadhaar alternative) | re-check when the forms change |
| B4 | SA 230 assembly deadline reminder (60 days after the report date) | open | no reminder | a scheduler decision |
| B5 | Signed download URLs | open | downloads go through the API with the user header | storage choice |
| B6 | Prior-engagement source reading signed-off pins | open | the next year's opening data is not read from the signed-off set | M4 change |
| B7 | M11 work tables for related parties and ratios, `form3cd_catalog` table, `SOURCE_STALE` notice, suggestion hook, review CSV | open | the work tables for these two clauses have no endpoint of their own; the clause view still shows the values | small additions |

## C. Law and rule packs

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| C1 | FY 2026-27 rule pack (`it2025`) | blocked | only FY 2025-26 (Income-tax Act 1961, pack `it1961`) can be audited | the Income-tax Rules made under the 2025 Act and the new forms |
| C2 | Parameters marked `[VERIFY]` (M10 rates and thresholds, 44AB cash-ratio denominators, 44AB(d)/(e) conditions) | open | the app uses the stored values and says they are unverified | CA verification |
| C3 | Lower-deduction certificates and TAN matching (M10) | decided | not applied; rows needing them are flagged | CA decision |
| C4 | Depreciation: custom block rates and additional depreciation | partial | handled through inputs; the common blocks come from Appendix I | CA review of the block list |
| C5 | CARO 2020 | open | not in any module plan; no report | a plan (the CA's evidence list is the starting point) |

## D. Input files and parsers

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| D1 | M9 portal-file parsers (GSTR-1, 2B, 3B, 9) built to the documented formats only | blocked | real downloads may differ | synthetic or anonymised files in the exact portal format (never real client data) |
| D2 | M10 Form 26AS and AIS parsers | blocked | same | same |
| D3 | M1 Tally formats | partial | parsed per the M1 plan | more sample exports |

## E. Agent layer (M13)

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| E1 | The Anthropic adapter, the structured-output call and the server-side refusal fallback were never run against the live API | blocked | only the fake provider is tested; with no key the app reports "ANTHROPIC_API_KEY is not set" | an API key and a live smoke test on synthetic data; `AUDIT_LLM_SERVER_FALLBACK=1` stays off until verified |
| E2 | Batch API path | blocked | `complete_batch` works with the fake provider; the live provider refuses it | live verification |
| E3 | Price table | open | budgets use an estimate | the provider's price list |
| E4 | Encrypted debug capture | open | the `debug_capture` switch stores nothing | key management and a 7-day purge |
| E5 | Model summary of "ask your books" rows | open | rows are returned without a summary | the verifier on summary numbers |
| E6 | Golden sets and live eval runners for mapping, narration, drafting and triage | blocked | only the `verifier` and `query_plan` evals run (free) | CA-reviewed synthetic examples |
| E7 | Automatic runs after `m6.scrutiny` or a mapping draft | open | agents run only on request | firm settings and triggers |
| E8 | Verifier word amounts | decided | `1.23 lakh` style amounts fail the deterministic check (digits are required) | plan question Q4 |
| E9 | `anthropic` is an optional dependency (`pip install .[llm]`); minimum version unverified | open | none until E1 | check the SDK release notes |

## F. Platform

| ID | Item | Status | Effect | Needs |
|---|---|---|---|---|
| F1 | Authentication and roles | open | the `X-User-Id` header; roles come from the engagement team input; there is no firm-admin role (AI settings are open to any user of the firm) | real authentication |
| F2 | Full test suite | open | the last full run (527 passed) predates M5; later work was checked with targeted runs | run it before release |
| F3 | Migration parity | closed | the ORM and the migrations differ only by 5 cosmetic constraint names that existed before M12 | none |
| F4 | Windows development database | open | tests use a scratch Postgres on port 55432 | CI setup |

## G. Review and sign-off decisions awaiting the CA

1. Findings of severity `info` do not block a stage review.
2. Sign-off blocks on clauses in `needs_input` or `source_stale`; `source_missing` clauses do not block.
3. The report particulars must be complete and a current `full_pack_zip` must exist before sign-off.
4. Documents are built in Python (not Jinja2 templates).
