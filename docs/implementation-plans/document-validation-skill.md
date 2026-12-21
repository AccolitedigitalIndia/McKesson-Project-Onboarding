# Document Validation Skill: Implementation Plan

**Date:** 2026-12-10, revised 2026-12-11 (revision 2)
**Status:** Revision 2 is built on branch `worktree-document-validation-skill` (the six proposals of 2026-12-11 were confirmed as proposed). The catalog and its limits are still **pending confirmation by Credit**. Not done: a full run of the 80 evaluation cases (see `evals/cases.md`, Results, for the cases that were run).

**Goal:** A Claude skill that takes one or more uploaded documents and returns a clear valid / invalid result for each one and for the set, with a comment for human review when it cannot decide.

**What it is:** A project skill in `.claude/skills/document-validation/`, in the same form as `add-logging` and `github-security-fixer`. Claude reads the documents and does the judgement. Small Python scripts do everything that must be exact: file hashing, the memory ledger, date arithmetic and checking the output shape.

**What it is not (this plan):** It does not replace the simulated validation in `apps/bff-customer/src/app/routes/documents.py` (`_compute_status`, filename triggers). Wiring the skill's logic into the upload route is Phase 6, listed as a follow-up and not designed here.

---

## Revision 2: what changes and why

**Source:** `20261210_OnBoard_Credit Document Criteria (Criteria checklist).csv`, received 2026-12-11. It lists the 14 documents a customer can upload for the credit review, with what is known from requirements, the criteria to accept each one, and the failure cases to test. The column "Credit: confirm / correct criteria" is empty, so **the criteria are proposed and not yet confirmed by Credit**. The catalog will say so.

Revision 1 was built before this list existed, on the types named in the brief (PAN card, Aadhaar, W-9, DEA registration, state pharmacy licence, bank statement). The list changes five things:

| # | Change | Why the checklist needs it |
|---|--------|----------------------------|
| 1 | **The catalog becomes the 14 credit documents.** The six revision 1 types are removed (the bank statement becomes two types). | The checklist is the set of documents users can upload. None of PAN, Aadhaar, W-9, DEA or state licence is on it. |
| 2 | **A new input: the application context.** Applicant legal name and DBA, listed owners, related entities, typed bank details, application date, business open date, acquired location, whether the transaction has closed. | 13 of the 14 documents have a criterion that compares the document with the application ("account holder matches the applicant legal name or DBA", "last 4 matching typed bank details", "holder is an owner listed on the application"). The skill cannot decide these from the document alone. |
| 3 | **Requirements with alternatives.** A document is uploaded for a requirement (for example Evidence of Available Capital), and several types can meet it. Some requirements need a set (P&L and balance sheet, two years each). | The "Document Type" column: bank letter *or* voided check; five options for available capital; a letter of intent in place of a buy-sell agreement; a tax return in place of financial statements. |
| 4 | **New time rules.** "Most recent full month", "three consecutive most recent months", "two most recent fiscal years", "12 months, starting near the application date", "undated or old letter". The required period comes from the catalog, not from the request. | Revision 1 knows only "N months ending within 45 days" and "not expired". No document on the list carries an expiry date. |
| 5 | **Spreadsheet files.** Excel and CSV are accepted for financial projections. | "Excel, PDF or any standard accounting software export." |

What does **not** change: the architecture (Claude judges, scripts do the exact work), the three verdicts and the `overall` rule, the ledger and its privacy rule, the rule that a script which cannot run gives `needs_review`, and the playground.

---

## Architecture

Claude does the reading and the judgement. The scripts do the exact work. The ledger is the only state kept between runs.

```mermaid
flowchart LR
    user["User<br/>files + optional requirement or type<br/>+ optional application context"]

    subgraph skill["Skill: .claude/skills/document-validation"]
        direction TB
        skillmd["SKILL.md<br/>procedure and output rules"]
        subgraph refs["references"]
            catalog["document-types.md<br/>catalog of types, requirements and rules"]
            format["output-format.md<br/>result schema and examples"]
        end
        subgraph scripts["scripts (Python standard library)"]
            fp["fingerprint.py<br/>SHA-256 of the file"]
            ledgerpy["ledger.py<br/>lookup and record"]
            dates["check_dates.py<br/>recency, months, fiscal years, projections"]
            sheet["read_sheet.py (new)<br/>cells of an .xlsx or .csv file"]
            vr["validate_result.py<br/>checks the result shape"]
        end
    end

    claude["Claude<br/>reads documents, identifies type,<br/>extracts fields, compares with the application,<br/>decides verdict"]
    ledger[("ledger.jsonl<br/>git-ignored<br/>hashes, type, dates, verdict")]
    result["Result<br/>JSON + summary sentence"]
    human["Human reviewer<br/>needs_review items only"]

    user --> claude
    skillmd --> claude
    catalog --> claude
    format --> claude
    claude --> fp
    claude --> ledgerpy
    claude --> dates
    claude --> sheet
    claude --> vr
    ledgerpy <--> ledger
    claude --> result
    result --> user
    result -. "review_comment" .-> human
```

| Part | Responsibility | Holds personal data? |
|------|----------------|----------------------|
| `SKILL.md` | The procedure and the rules for a verdict | No |
| `references/document-types.md` | What each type looks like, which requirement it meets and when it is valid | No |
| Claude | Reads the document, identifies it, extracts fields, compares with the application, decides | Only during the run |
| Application context | The facts of the application a document is compared with | Yes, during the run only: never written to the ledger or the result |
| `scripts/` | Hashing, ledger access, date arithmetic, spreadsheet reading, result check | No |
| `ledger.jsonl` | Memory of earlier validations | No: hashes, type, dates and verdict only |

## Flow

```mermaid
flowchart TD
    start(["Files received<br/>+ optional requirement or type<br/>+ optional application context"]) --> loop["For each file"]
    loop --> hash["Fingerprint the file"]
    hash --> hit{"In the ledger?"}
    hit -- "No" --> ident["Read the document<br/>and identify its type"]
    hit -- "Yes, same catalog version" --> reuse["Reuse the stored type<br/>identification: from_memory"]
    hit -- "Yes, catalog changed" --> ident
    ident --> known{"Type in the catalog?"}
    known -- "No" --> review["needs_review<br/>+ review_comment"]
    known -- "Yes" --> typed{"Requirement or type stated?"}
    reuse --> typed
    typed -- "Yes, and the type is not accepted for it" --> mismatch["invalid<br/>type_mismatch + detected type"]
    typed -- "No, or it is accepted" --> checks["Extract required fields<br/>Run the type's content checks"]
    checks --> ctx{"Does a check need<br/>the application context?"}
    ctx -- "Yes, and the fact was given" --> match["Compare with the application"]
    ctx -- "Yes, and the fact is missing" --> review
    ctx -- "No" --> tm
    match --> tm{"Time model of the type?"}
    tm -- "lifetime" --> decide
    tm -- "dated" --> dated["Document date recent enough"]
    tm -- "periodic / annual / forward" --> keep["Keep the period for coverage"]
    dated --> decide
    keep --> decide{"Every check decided?"}
    decide -- "No" --> review
    decide -- "Yes, all pass" --> valid["valid"]
    decide -- "Yes, one fails" --> invalid["invalid + reasons"]
    review --> more{"More files?"}
    mismatch --> more
    valid --> more
    invalid --> more
    more -- "Yes" --> loop
    more -- "No" --> cover["Per type with a period:<br/>coverage across its documents"]
    cover --> reqs["Per requirement:<br/>is it met by the valid documents?"]
    reqs --> overall["Set the overall result<br/>invalid > needs_review > valid"]
    overall --> shape["validate_result.py"]
    shape --> record["Record each document in the ledger"]
    record --> out(["Print JSON + summary sentence"])
```

The repeat-upload behaviour (section 3) is unchanged from revision 1.

## 1. Inputs and scenarios

| Input | Required | Meaning |
|-------|----------|---------|
| Files | Yes | One or more documents. |
| Requirement or type | No | What the upload is for: a requirement (`evidence_of_available_capital`) or one type (`business_bank_statement`). May be stated per file. |
| Application context | No | The facts of the application the documents are compared with (below). |
| Validation date | No | "As of" date; passed to the scripts as `--today`. Default: today. |

| # | Input | What the skill does |
|---|-------|---------------------|
| S1 | Files only | Identifies each document's type from its contents, validates it against that type's rules, and reports which requirement each one would meet. |
| S2 | Files + requirement or type | Checks that each document is a type accepted for it. Another type is `invalid` with reason `type_mismatch` and the detected type. Then validates it. |
| S3 | S2 for a type that carries a period | Also checks coverage across the documents of that type (1 month, 3 consecutive months, 2 fiscal years, 12 projected months). The period comes from the catalog. |
| S4 | Any of the above + application context | Also runs the checks that compare the document with the application. |

The request no longer states a duration: revision 1's "duration" input is replaced by the period each type declares in the catalog. A request may still override it ("6 months of wholesaler statements"), for types that carry a period only.

### Application context

A JSON object. Every field is optional; give what is known.

```json
{
  "applicant": { "legal_name": "…", "dba": "…" },
  "related_entities": ["…"],
  "owners": ["…"],
  "application_date": "2026-12-01",
  "business_open_date": "2019-04-01",
  "fiscal_year_end": "12-31",
  "bank_accounts": [{ "routing_number": "…", "account_last4": "4821" }],
  "acquisition": { "location": "…", "closed": false }
}
```

Rules:

- A check that needs a fact which was not given **cannot be decided**: `"passed": null`, verdict `needs_review`, and the `review_comment` names the missing fact ("applicant legal name not provided"). The skill never assumes a match. This follows the rule that a wrong `valid` is not acceptable (open decision 2).
- Names are compared after normalising case, punctuation and company suffixes (LLC, Inc., Corp.). A clear match passes, a clearly different name fails (`name_mismatch`), and a near match (abbreviation, missing middle initial, a trading name not given as DBA) is `needs_review`.
- The context is personal data. It is used during the run only: never written to the ledger, and never repeated in `detail`, `reasons`, `review_comment` or `summary` (which say "the account holder does not match the applicant", not the names).

### Time models

Whether and how time matters is a property of the type, set in the catalog:

| Time model | Meaning | Check | Types |
|------------|---------|-------|-------|
| `lifetime` | No date rule. | none | Voided check, credit agreement, buy-sell agreement, letter of intent |
| `dated` | Carries one date, which must be recent. | `recent_enough` on the document date | Bank letter, line of credit letter |
| `periodic` | Covers a period of months, which must be the most recent. | `period_covered` across the documents of the type | Business and personal bank statements, brokerage statement, wholesaler statement |
| `annual` | Covers a fiscal year. | `years_covered` across the documents of the type | P&L, balance sheet, corporate tax return |
| `forward` | Covers a future period. | `projection_covered` | Financial projections |
| `expiring` | Carries an expiry date. | `not_expired` | None on the checklist. The check stays in `check_dates.py`, unused, for types added later. |

A document is never checked against a time rule its type does not declare.

## 2. The catalog: 14 credit documents

**Catalog status: proposed, pending confirmation by Credit.** Catalog version changes to `2026-12-11.1`, so every ledger entry of revision 1 is validated again in full.

### Requirements

| Requirement | Accepted types | Met when |
|-------------|----------------|----------|
| `bank_account_verification` | `bank_letter` (preferred), `voided_check` | One valid document per bank account paying McKesson. Own-bank-account paths only. |
| `evidence_of_available_capital` | `business_bank_statement` (preferred), `line_of_credit_letter`, `credit_agreement`, `personal_bank_statement`, `brokerage_statement` | At least one valid option. More than one file is allowed. |
| `financial_projections` | `financial_projections` | One valid document covering 12 months. |
| `buy_sell_agreement` | `buy_sell_agreement`; `letter_of_intent` as an exception when the transaction has not closed | One valid document. A letter of intent meets it with a note that it is an exception. |
| `wholesaler_statements` | `wholesaler_statement` | Valid statements covering the 3 most recent consecutive months. |
| `financial_statements` | `financial_statement_pnl` **and** `financial_statement_balance_sheet`, or `corporate_tax_return` in their place | Two most recent fiscal years (or since opening) of both the P&L and the balance sheet, or of the tax return. A P&L alone, or a balance sheet alone, does not meet it. |

### Types

"Context" lists the application facts a type's checks need. Every type also gets `legible`.

| # | Type | Time model | Accepted when (criteria from the checklist) | Context |
|---|------|------------|----------------------------------------------|---------|
| 1 | `bank_letter` | `dated` | On bank letterhead; business account; shows account holder, routing number and account number (or last 4); signed or stamped by the bank; dated and recent; holder matches the applicant legal name or DBA; account matches the typed bank details. | Applicant name, DBA, bank details |
| 2 | `voided_check` | `lifetime` | A check (not a deposit slip) from the applicant's business account; marked VOID; shows holder name, routing and account numbers; legible, not cut off; numbers match the typed bank details. | Applicant name, DBA, bank details |
| 3 | `business_bank_statement` | `periodic`, 1 month | Business checking or savings account; holder matches the applicant or a listed related entity; all pages; period of at least 1 month that is the most recent full month. | Applicant name, DBA, related entities |
| 4 | `line_of_credit_letter` | `dated` | Issued by a bank or lender; borrower matches the applicant; shows credit limit, available balance, account holder and date; the line is active (not expired or frozen). | Applicant name, DBA |
| 5 | `credit_agreement` | `lifetime` | Names the applicant as borrower; executed; all pages and signatures. | Applicant name, DBA |
| 6 | `personal_bank_statement` | `periodic`, 1 month | Personal account whose holder is an owner listed on the application; all pages; period of at least 1 month that is the most recent full month. | Owners |
| 7 | `brokerage_statement` | `periodic`, most recent statement | Stock, bond, mutual fund or investment account; **not a 401K**; holder is a listed owner or the applicant; shows holder name, current balance and statement date; all pages. | Applicant name, owners |
| 8 | `financial_projections` | `forward`, 12 months | Forward-looking, not historical; by month, all 12 months; all four lines (revenue, cost of goods, operating expenses, net income); entity or location identified; starts near the application date. Need not be audited. PDF, Excel or CSV. | Applicant name, application date |
| 9 | `buy_sell_agreement` | `lifetime` | Parties include the applicant as buyer and the acquired location; all pages; signatures of all parties; price, assets and liabilities stated. | Applicant name, acquisition |
| 10 | `letter_of_intent` | `lifetime` | Names the applicant and the location being acquired; signed by the parties; states price and key terms; dated; the transaction has not closed. | Applicant name, acquisition |
| 11 | `wholesaler_statement` | `periodic`, 3 months | Issued by a wholesaler; account statements, not invoices; holder matches the applicant; purchases and payments visible; three consecutive, most recent months. | Applicant name, DBA |
| 12 | `financial_statement_pnl` | `annual`, 2 years | Income statement of the applicant legal entity for each of the two most recent fiscal years (or since opening, with the open date noted); full-year, not interim; all pages. | Applicant name, business open date, fiscal year end |
| 13 | `financial_statement_balance_sheet` | `annual`, 2 years | Balance sheet of the applicant legal entity as of each of the two most recent year-ends (or since opening); assets, liabilities and equity shown; the period is labelled; totals balance; all pages. | Applicant name, business open date, fiscal year end |
| 14 | `corporate_tax_return` | `annual`, 2 years | Return of the applicant business entity (not a personal return); two most recent years; all pages and schedules. Contains SSNs and EINs: see Privacy. | Applicant name, business open date |

### Failure cases to reason codes

Every failure case in the checklist is covered. They become the evaluation cases of Phase 5.

| Reason code | Failure cases in the checklist |
|-------------|--------------------------------|
| `type_mismatch` | Deposit slip instead of a check; invoices instead of statements; business account uploaded as an owner's personal statement; personal return instead of a business return; historical figures instead of projections |
| `name_mismatch` | Name mismatch; different entity; wrong borrower; different account holder; parties do not match the applicant; wrong entity |
| `not_listed_owner` | Holder is not a listed owner |
| `personal_account` | Personal account or personal check where a business account is required |
| `account_mismatch` | Last 4 differ from the typed details; numbers do not match the typed details |
| `missing_field` | No account number; no available balance shown; no balance shown; no entity name; missing line items; annual total only; no period labelled |
| `undated` | Undated letter; undated line of credit letter |
| `too_old` | Old letter; stale period; stale statement; stale months |
| `period_not_covered` | Fewer than 3 months; non-consecutive months; fewer than 12 months; one year for a business of 2 or more years; interim statement only |
| `missing_pages` | Missing pages; missing signature page; missing schedules |
| `not_signed` | Unsigned agreement, draft or letter of intent; letter not signed or stamped by the bank |
| `not_voided` | Unvoided check |
| `inactive_line` | Expired or frozen line of credit |
| `excluded_account` | 401K statement |
| `transaction_closed` | Letter of intent used when the deal has already closed |
| `inconsistent` | Totals that do not balance |
| (set level) requirement not met | P&L only; balance sheet only |

"Illegible phone photo" gives `needs_review`, not `invalid`: the skill cannot decide what it cannot read.

### Open questions in the checklist

Until Credit answers, the skill does not decide these: the document is `needs_review` and the comment states the question.

1. **Credit agreement** that shows the limit but not the available balance: is that enough?
2. **Brokerage statement** of an IRA: accepted or not?

### Privacy additions

- Corporate tax returns hold SSNs and EINs, and bank documents hold full account and routing numbers. None of them is written to the ledger, the result or any temporary file. To point at a number, the result gives the last four characters at most.
- The ledger's `identity_key` (a keyed hash of type + document number) is recorded only when a document carries a full number that identifies it (a bank account number printed in full). It is left out otherwise.

## 3. Output

One JSON result and one plain sentence, as in revision 1. Changes:

```json
{
  "overall": "valid | invalid | needs_review",
  "summary": "4 documents uploaded. Bank letter valid. Wholesaler statements valid for Sep to Nov 2026. Evidence of available capital not met: the bank statement is for a personal account. Rejected.",
  "documents": [
    {
      "file": "statement-nov.pdf",
      "fingerprint": "sha256:…",
      "requirement": "wholesaler_statements",
      "expected_type": null,
      "detected_type": "wholesaler_statement",
      "time_model": "lifetime | dated | periodic | annual | forward | expiring",
      "identification": "fresh | from_memory",
      "verdict": "valid | invalid | needs_review",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "complete_pages", "passed": true },
        { "check": "period_covered", "passed": true, "detail": "2026-11-01 to 2026-11-30" }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "coverage": [
    {
      "applies_to_type": "wholesaler_statement",
      "unit": "months | fiscal_years | projected_months",
      "required": 3,
      "covered_from": "2026-09-01",
      "covered_to": "2026-11-30",
      "gaps": [],
      "passed": true
    }
  ],
  "requirements": [
    {
      "requirement": "wholesaler_statements",
      "met": true,
      "files": ["statement-sep.pdf", "statement-oct.pdf", "statement-nov.pdf"],
      "detail": null
    }
  ]
}
```

| Field | Change from revision 1 |
|-------|------------------------|
| `documents[].requirement` | New. The requirement the document was uploaded for, or the one its type meets when none was stated. |
| `documents[].duration_applicable` | Removed. Whether a period applies follows from `time_model`. |
| `duration` | Replaced by `coverage`, a list: one upload can now hold several types with a period (a bank statement, three wholesaler statements and two years of financial statements). One entry per such type present. |
| `requirements` | New. One entry per requirement that was stated or that an uploaded document meets. `met` is `true`, `false` or `null` (a document it depends on is `needs_review`). |

Rules that stay: `needs_review` requires `review_comment`; `overall` is `invalid` if any document is `invalid`, else `needs_review` if any needs review, else `valid`. Added: `overall` is also `invalid` when a stated requirement has `met: false`, and `needs_review` when it is `null`. A requirement nobody stated is reported and does not change `overall`.

Check names added: `holder_match`, `account_match`, `business_account`, `complete_pages`, `signed`, `document_dated`, `required_content`, `years_covered`, `projection_covered`.

## 4. Memory of earlier validations

Unchanged from revision 1: the ledger at `.claude/document-validation/ledger.jsonl` (git-ignored), the repeat-upload rules, and the privacy rule.

One addition: the checks that compare a document with the application are **always run again**, on every upload, even when the type comes from memory. The same bank letter is valid for one applicant and invalid for another, so an earlier verdict is never reused across applications. `time_facts` gains the document date, the fiscal year end and the projection period.

## 5. Files

```
.claude/skills/document-validation/
  SKILL.md                      -- changed: inputs, requirements, application context, procedure
  references/
    document-types.md           -- rewritten: the 14 types and 6 requirements
    output-format.md            -- changed: requirement, coverage, requirements; new examples
  scripts/
    fingerprint.py              -- unchanged
    ledger.py                   -- small change: new time facts
    check_dates.py              -- changed: document date, most recent months, fiscal years, projections
    read_sheet.py               -- new: prints the cells of an .xlsx or .csv file as text
    validate_result.py          -- changed: new fields, time models and check names
  tests/                        -- updated for every script change
  evals/
    make_samples.py             -- rewritten: synthetic samples of the 14 types
    samples/                    -- regenerated
    cases.md, cases.json        -- rewritten from the checklist's failure cases
playground/
  index.html, server.py         -- application context form; requirement picker; new date checks
```

Scripts stay on the Python 3.11 standard library. An `.xlsx` file is a zip of XML, so `read_sheet.py` needs no install.

## 6. Tasks

### Phases 1 to 4 (revision 1): done

- [x] `SKILL.md`, `references/output-format.md`, `scripts/validate_result.py` with tests.
- [x] Catalog of six types; S1, S2, S3; `scripts/check_dates.py` with tests; time models; multiple uploads.
- [x] `scripts/fingerprint.py`, `scripts/ledger.py` with tests; `.gitignore`; repeat-upload rules; privacy test.
- [x] Synthetic samples and 32 cases. **Only 4 of the 32 cases were run** (plus one repeat). They are replaced in Phase 5, so the rest will not be run.
- [x] Playground: `playground/index.html` and `playground/server.py`.

### Phase 5 (revision 2): the credit document checklist

Catalog and contract:

- [x] Rewrite `references/document-types.md`: the 6 requirements and 14 types of section 2, each with how to recognise it, required fields, time model, context needed, invalid when, needs review when. Mark it "pending confirmation by Credit". New catalog version.
- [x] Remove the six revision 1 types and their samples and cases.
- [x] Update `references/output-format.md` and `scripts/validate_result.py` for `requirement`, `coverage`, `requirements`, the new time models and check names. Tests for each rule, and for every example in the document.

Application context:

- [x] Add the application context to `SKILL.md`: the fields, the comparison rules, and the rule that a missing fact gives `needs_review` and names the fact.
- [x] Tests that no context value (name, owner, account digits) appears in a result example or a ledger line.

Time rules (`scripts/check_dates.py`, with tests):

- [x] `document-date`: undated, recent, too old, dated in the future.
- [x] `months`: the N most recent consecutive full months: exact fit, gap, non-consecutive, stale, too few, several files.
- [x] `fiscal-years`: the two most recent fiscal years, a business open for less than two years, an interim period, a non-calendar fiscal year.
- [x] `projection`: 12 consecutive months, by month, starting near the application date; fewer than 12; historical months.

Files:

- [x] `scripts/read_sheet.py` and its tests; accept `.xlsx` and `.csv` for `financial_projections` in `SKILL.md` and the playground.

Requirements:

- [x] Requirement rules (in the catalog's Requirements table and `output-format.md`; `SKILL.md` step 9 points to them): accepted types, alternatives, the letter of intent as an exception, P&L and balance sheet together, one bank document per account.
- [x] Tests in `validate_result.py` for `met` true, false and null, and for the `overall` rule with a stated requirement.

Evaluation:

- [x] Rewrite `evals/make_samples.py`: for each of the 14 types one clean sample, plus one sample per failure case of the checklist (about 60), all synthetic.
- [x] Rewrite `evals/cases.md` and `cases.json`: every failure case with its expected verdict and reason, each requirement met and not met, a run with no application context, and the two open questions.
- [ ] Run every case, then every case a second time, and record the pass in `cases.md`. Target unchanged: no `valid` on a document that should be `invalid` or `needs_review`.

Playground:

- [x] Application context form (with a synthetic example to fill it), requirement picker in place of the duration field, the new date checks, and the `coverage` and `requirements` blocks in the result view.

### Phase 6 (follow-up, not in this plan): Product integration

Use the same catalog and checks behind `POST /documents/upload` in `bff-customer` through the existing Claude client in `apps/bff-customer/src/app/llm/`, with the application context read from the onboarding session, ledger data in PostgreSQL, authorization on every route (ADR-0007), logging (ADR-0005), and `needs_review` items sent to staff in `web-internal`. This needs its own design.

## 7. Procedure the skill follows

1. List the inputs: files, the requirement or type (if given), the application context (if given), the validation date. Read the catalog.
2. For each file: fingerprint it and look it up in the ledger.
3. Ledger miss: read the document (a spreadsheet through `read_sheet.py`) and identify its type from the catalog. Ledger hit: reuse the type.
4. If a requirement or type was stated: check the detected type is accepted for it.
5. Extract the fields the catalog requires and run the type's content checks.
6. Run the checks that compare the document with the application. A missing fact leaves the check undecided.
7. Time checks by time model, through `check_dates.py`: document date for `dated`; nothing for `lifetime`.
8. Per type with a period: pass the periods of all its documents to `check_dates.py` for coverage.
9. Decide each verdict. Any check that cannot be decided gives `needs_review` with a comment.
10. Per requirement: decide whether the valid documents meet it.
11. Build the result, run `validate_result.py` on it, record each document in the ledger, and print the JSON and the summary sentence.

## 8. Open decisions

Decisions 1 to 6 need an answer before Phase 5 starts. The proposed answer is what will be built if confirmed.

1. **Replace the catalog.** Proposed: the catalog holds exactly the 14 checklist documents, and PAN card, Aadhaar, W-9, DEA registration and state pharmacy licence are removed. Alternative: keep DEA registration and state pharmacy licence beside the 14, as licensing documents outside the credit review.
2. **No application context given.** Proposed: every check that needs it is undecided, so the document is `needs_review`, never `valid`. Alternative: report those checks as "not checked" and let the document be `valid` on its other checks; this is more convenient for a quick test and unsafe as a decision.
3. **Limits the checklist does not state.** Proposed values, each to be confirmed by Credit:
   - "Old letter" (bank letter, line of credit letter): dated more than **90 days** before the validation date.
   - "Most recent full month" (bank statements): the last full calendar month before the validation date. In the **first 10 days** of a month the month before that is also accepted, because the newest statement may not be issued yet.
   - "Most recent 3 months" (wholesaler statements): the same rule, for three consecutive months.
   - "Stale" brokerage statement: statement date more than **100 days** before the validation date (brokerage statements are often quarterly).
   - "Starts near the application date" (projections): the first month is within **3 months** before or after the application date.
   - "Two most recent fiscal years": the last two fiscal years that ended before the validation date. In the **first 3 months** after a year end, the two years before it are also accepted.
4. **Whether the capital is enough.** The checklist says capital must cover the first month of expected purchases. Proposed: out of scope here. The skill checks that the evidence is a valid document and does not judge the amount, which needs the expected purchases and a credit decision. It also keeps balances out of the result.
5. **Spreadsheets.** Proposed: `.xlsx` and `.csv` are accepted for `financial_projections` only. Alternative: also for P&L and balance sheet, which are often exported from accounting software.
6. **The two open questions of the checklist** (credit agreement without an available balance; IRA statements). Proposed: `needs_review` with the question in the comment, until Credit answers.
7. **Where the ledger lives.** Unchanged: a local git-ignored file, per machine. Shared memory needs the database and belongs to Phase 6.
8. **Authenticity.** Unchanged: the skill checks type, completeness, legibility, dates, consistency and the match with the application. It does not confirm a document with its issuer and cannot reliably detect a skilled forgery. Signs of editing give `needs_review`.
9. **Real documents in development.** Unchanged: synthetic samples only. This matters more now: tax returns and bank documents must never be placed in the repo or the ledger.
