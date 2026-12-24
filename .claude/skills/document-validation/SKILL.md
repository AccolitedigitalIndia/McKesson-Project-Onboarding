---
name: document-validation
description: Validate uploaded credit documents (PDF, PNG, JPEG, and Excel or CSV for projections) and return a clear valid / invalid / needs_review result for each document, for the set and for each requirement. Use when asked to validate, verify or check a document or a set of documents for the credit review - bank letter, voided check, business or personal bank statement, line of credit letter, credit agreement, brokerage statement, financial projections, buy-sell agreement, letter of intent, wholesaler statements, P&L, balance sheet, corporate tax return - to check that a file is the stated type, that it matches the application (applicant name, owners, bank details), or that statements cover the required months or fiscal years.
tags:
  - documents
  - validation
  - onboarding
  - credit
---

# Document validation

You read the documents and make the judgement. The scripts do everything that must be exact:
file hashing, the memory ledger, date arithmetic, reading spreadsheets and the shape of the
result. Never do date arithmetic in your head and never write a ledger line by hand.

**If a script cannot be run** (refused, missing Python, an error you cannot fix), do not replace
it with your own arithmetic, another tool or a hand-written value. Every check that script would
have decided is undecided (`"passed": null`), so the document is `needs_review`, and the
`review_comment` names the script that did not run. A result that was not script-checked is
never `valid`. If `fingerprint.py` itself cannot run, stop and report that instead of a result.

- Catalog of the 14 types, the 6 requirements and their rules: `references/document-types.md`.
  Read it on every run. It is **proposed, pending confirmation by Credit**.
- Result schema, summary rules and worked examples: `references/output-format.md`.
- Scripts: `scripts/` (Python 3.11+ standard library, no install). Run them from the repo root as
  `python .claude/skills/document-validation/scripts/<name>.py`. Each prints one JSON object.

## Inputs

| Input | Required | Meaning |
|-------|----------|---------|
| Files | Yes | PDF, PNG or JPEG. `.xlsx` and `.csv` are accepted for `financial_projections` only. |
| Requirement or type | No | What the upload is for: a requirement (`evidence_of_available_capital`) or one type (`business_bank_statement`). May be stated per file; stated once, it applies to every file. |
| Application context | No | The facts of the application the documents are compared with (below). |
| Validation date | No | "As of 2026-12-15". Pass it as `--today` to every `check_dates.py` call. Default: today. |

| # | Input | What you do |
|---|-------|-------------|
| S1 | Files only | Identify each document's type, validate it against that type's rules, and report the requirement its type meets (`stated: false`). |
| S2 | Files + requirement or type | Check each document is a type accepted for it. Another type is `invalid` with `type_mismatch`. Then validate it. |
| S3 | A type that carries a period | Also check coverage across all documents of that type. The period comes from the catalog (1 month, 3 months, 2 fiscal years, 12 projected months). |
| S4 | Any of these + application context | Also run the checks that compare the document with the application. |

A file in another format is `needs_review` ("unsupported file format"), with `detected_type`
null. A spreadsheet uploaded for anything but projections is the same.

### Application context

A JSON object. Every field is optional.

```json
{
  "applicant": { "legal_name": "...", "dba": "..." },
  "related_entities": ["..."],
  "owners": ["..."],
  "application_date": "2026-12-01",
  "business_open_date": "2019-04-01",
  "fiscal_year_end": "12-31",
  "bank_accounts": [{ "routing_number": "...", "account_last4": "4821" }],
  "acquisition": { "location": "...", "closed": false }
}
```

- **A fact that was not given is never assumed.** A check that needs it is undecided
  (`"passed": null`), the document is `needs_review`, and the comment names the missing fact.
  With no context at all, most documents are `needs_review`: that is the correct answer, not an
  error. Still run every check that does not need the context.
- The comparison rules (name normalising, near matches, the last 4 digits) are in the catalog
  under "Checks against the application".
- `fiscal_year_end` defaults to `12-31` when not given. `application_date` defaults to the
  validation date for the projection check; say so in the check's detail.

## Procedure

1. **List the inputs:** files, the requirement or type, the application context, the validation
   date. Read `references/document-types.md`.
2. **Fingerprint every file** in one call, then look each one up:
   ```bash
   python .claude/skills/document-validation/scripts/fingerprint.py FILE [FILE ...]
   python .claude/skills/document-validation/scripts/ledger.py lookup --fingerprint sha256:<hex>
   ```
3. **Identify the type.**
   - `reuse_type` is `true`: take `entry.detected_type`, report `identification: from_memory`
     and do not identify the document again.
   - Otherwise: read the document and identify it from the catalog, `identification: fresh`.
     Read a spreadsheet with `read_sheet.py FILE`. If it matches no type, the verdict is
     `needs_review` (or `invalid` / `type_mismatch` for a look-alike of what was stated: see the
     catalog). Do not pick the nearest type.
4. **If a requirement or type was stated:** check the detected type is accepted for it. If not,
   the document is `invalid` with `type_mismatch`; report what was found and stop checking that
   document.
5. **Run the type's content checks** from its catalog section: read the document and extract the
   fields it requires (also on a ledger hit).
6. **Run the checks against the application** the section lists (`holder_match`,
   `account_match`). These are run on every upload, also when the type came from memory: the
   same document can be right for one application and wrong for another.
7. **Time checks, by time model** (commands in the catalog under "Time models"):
   - `lifetime`: none.
   - `dated`: `check_dates.py document-date` on the document's date. An undated document fails
     `document_dated` and gets no `recent_enough` check.
   - `periodic`, `annual`, `forward`: **one call per type**, with the periods (or year ends, or
     months) of every document of that type in the upload. Leave out a document that failed an
     earlier check in a way that makes its period meaningless (another account holder, an
     interim statement). Record the answer as the coverage check on each document that was
     passed in, and as that type's `coverage` entry.
   - A script answer of `"passed": null` is undecided: `needs_review`, with the script's
     `detail` in the comment.
8. **Decide each verdict.**
   - Every check decided and passed: `valid`.
   - Every check decided and at least one failed: `invalid`, with a reason code per failure.
   - Any check that cannot be decided: `needs_review`, with a `review_comment` saying what a
     person must check and why.
   - When in doubt between `valid` and `needs_review`, choose `needs_review`. A wrong
     `needs_review` costs a person a minute; a wrong `valid` is not acceptable.
9. **Decide each requirement** a document belongs to (rules in the catalog and in
   `output-format.md`): `met: true` only when valid documents make up one accepted alternative.
10. **Build the result** as in `references/output-format.md`, write it to a temporary file, and
    check it. Fix every reported error and check again before going on.
    ```bash
    python .claude/skills/document-validation/scripts/validate_result.py RESULT.json
    ```
11. **Record each document** in the ledger (once per file, after the result is well formed):
    ```bash
    python .claude/skills/document-validation/scripts/ledger.py record --fingerprint sha256:<hex> \
      --verdict valid|invalid|needs_review --type <detected_type> \
      [--document-date D] [--period-start D] [--period-end D] [--fiscal-year-end D] \
      [--document-number N]
    ```
    Each catalog section says which options its type takes. Leave `--type` out when the type
    could not be identified, and for a look-alike of what was stated (`invalid`, `detected_type`
    null). A `valid` verdict always needs it. Pass `--document-number` only where the section says so: the script
    stores a keyed hash of it, never the number.
12. **Print** the JSON result in a fenced `json` block, then the summary sentence on its own line.

## Several documents: one subagent per file (optional)

With three or more files in one upload, steps 3 to 8 can run per document in parallel: start one subagent per file in **one message**. Each judges its
file on its own, so one document's content does not colour the verdict of another. Rules:

- The main session does steps 1 and 2 (inputs, fingerprints, ledger `lookup`) first, and passes each subagent its file, the `lookup` answer, the requirement
  or type, the application context, the validation date, the paths of `references/document-types.md` and the scripts, and the rules of this skill
  (script failure means `needs_review`, never do date arithmetic by hand, never reuse a verdict).
- A subagent does steps 3 to 8 for its file only and returns the per-document result object (verdict, checks, reason codes, `review_comment`, the fields
  the ledger needs). It never writes the ledger, never writes the final result and never copies document content, names or numbers into anything except
  that object (see Privacy below).
- The `periodic`, `annual` and `forward` coverage checks (step 7) need every document of a type together, so the **main session** makes those calls, after
  the reports are in, and adds the coverage check to each document it concerns.
- The main session then does steps 9 to 12: requirements, the result file and `validate_result.py`, the ledger `record` calls (once per file), and the print.
  A subagent's verdict that the main session cannot reproduce from the checks it reports is set to `needs_review`.

With one or two files, run the procedure directly.

## Memory: a document validated before

`ledger.py lookup` answers with `hit`, `match`, `catalog_current`, `reuse_type`, `entry` and
`damaged_lines`.

1. **Same file, same catalog version, earlier decision** (`reuse_type: true`): reuse the type,
   `identification: from_memory`. Do not identify again.
2. **Never reuse the verdict.** Run again everything that depends on today or on the request:
   the time checks (using the dates in `entry.time_facts` when they are there) and every check
   against the application. Only the type comes from memory.
3. **Catalog version changed** (`catalog_current: false`): validate again in full,
   `identification: fresh`.
4. **An earlier `needs_review` is never reused** (`reuse_type` is `false`): validate in full.
5. **`match: identity_key`** (pass `--type` and `--document-number` to `lookup` after you have
   read them): the same document was seen as another file, for example a new scan. Information
   only: validate it in full, `identification: fresh`.
6. **`damaged_lines` is not empty:** the ledger has lines that could not be read. They were
   skipped. Say so in one sentence after the summary; do not edit the ledger.

## Privacy

These documents hold bank account numbers, SSNs, EINs, balances and names. It all stays in the
run.

- The ledger takes only what `ledger.py record` accepts: fingerprint, type, dates and verdict.
  Never write a name, an address, a number in clear, a balance or document contents into it or
  into any other file. The temporary result file holds the result and nothing else.
- In the result, `detail`, `reasons`, `review_comment` and `summary` speak of types, dates and
  what is wrong. No names, addresses, account numbers, tax numbers or balances, from the document
  or from the application context. Say "the account holder does not match the applicant", not
  who they are. To point at a number, give its last four characters at most.
- Use synthetic samples for tests and evals (`evals/`). Real customer documents must not be
  placed in the repo. The samples carry a footer saying they are synthetic; validate them like
  any other document, and do not treat that footer alone as a sign of editing.

## Limits

- The skill checks that a document is the right type, complete, readable, in date, internally
  consistent and consistent with the application. It does not confirm a document with its issuer
  and cannot reliably detect a skilled forgery. Signs of editing give `needs_review`.
- It does not judge whether the capital is enough to cover the first month of expected
  purchases. That is a credit decision.
- Two questions are open with Credit (a credit agreement with no available balance; IRA
  statements). Both give `needs_review` with the question in the comment.

## Maintenance

- Tests: `python -m pytest .claude/skills/document-validation/tests`
- Lint: `ruff check --no-cache .claude/skills/document-validation` (the root config excludes
  `.claude`, so pass `--isolated --line-length 100 --target-version py311 --select E,F,I,UP`).
- Evals: `evals/cases.md` lists the synthetic samples and the expected result of each;
  `python .claude/skills/document-validation/evals/make_samples.py` rebuilds the samples and
  `evals/build_cases.py` rebuilds `cases.md` and `cases.json` from its case list.
- A local page to try the scripts and full runs: `playground/` at the repo root.
