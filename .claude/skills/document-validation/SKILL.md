---
name: document-validation
description: Validate uploaded documents (PDF, PNG, JPEG) and return a clear valid / invalid / needs_review result for each document and for the set. Use when asked to validate, verify or check a document or a set of documents, to check that a file is the stated type (PAN card, Aadhaar, W-9, DEA registration, state pharmacy licence, bank statement), to check that a licence or registration has not expired, or to check that bank statements cover a period such as 3 or 6 months.
tags:
  - documents
  - validation
  - onboarding
---

# Document validation

You read the documents and make the judgement. The scripts do everything that must be exact:
file hashing, the memory ledger, date arithmetic and the shape of the result. Never do date
arithmetic in your head and never write a ledger line by hand.

**If a script cannot be run** (refused, missing Python, an error you cannot fix), do not replace
it with your own arithmetic, another tool or a hand-written value. Every check that script would
have decided is undecided (`"passed": null`), so the document is `needs_review`, and the
`review_comment` names the script that did not run. A result that was not script-checked is
never `valid`. If `fingerprint.py` itself cannot run, stop and report that instead of a result.

- Catalog of types and their rules: `references/document-types.md`. Read it on every run.
- Result schema, summary rules and worked examples: `references/output-format.md`.
- Scripts: `scripts/` (Python 3.11+ standard library, no install). Run them from the repo root as
  `python .claude/skills/document-validation/scripts/<name>.py`. Each prints one JSON object.

## Inputs and scenarios

| # | Input | What you do |
|---|-------|-------------|
| S1 | Files only | Identify each document's type from its contents, then validate it against that type's rules. |
| S2 | Files + expected type | Check the document is that type, then validate it. Another type is `invalid` with reason `type_mismatch` and the detected type. |
| S3 | Files + expected type + duration (months) | As S2, and check that the `periodic` documents together cover the period. |

Optional: a **validation date** ("as of 2026-12-10"). Pass it as `--today` to every
`check_dates.py` call. Without one the scripts use the current date.

Accepted files are PDF, PNG and JPEG. Anything else is `needs_review` ("unsupported file
format"), with `detected_type` null.

In a mixed upload the expected type applies to the documents it was stated for. If the request
does not say which, it applies to every file.

## Procedure

1. **List the inputs:** the files, the expected type (if given), the duration (if given), the
   validation date (if given). This fixes the scenario. Read `references/document-types.md`.
2. **Fingerprint every file** in one call, then look each one up:
   ```bash
   python .claude/skills/document-validation/scripts/fingerprint.py FILE [FILE ...]
   python .claude/skills/document-validation/scripts/ledger.py lookup --fingerprint sha256:<hex>
   ```
3. **Identify the type.**
   - `reuse_type` is `true`: take `entry.detected_type`, report `identification: from_memory`
     and do not identify the document again.
   - Otherwise (miss, catalog version changed, or an earlier `needs_review`): read the document
     and identify it from the catalog, `identification: fresh`. If it matches no type in the
     catalog the verdict is `needs_review`; do not pick the nearest type.
4. **S2 and S3: compare** the detected type with the expected type. If they differ, the document
   is `invalid` with reason `type_mismatch`; report the detected type and stop checking that
   document.
5. **Run the type's checks.** Read the document and extract the fields the catalog requires
   (also on a ledger hit: field checks are cheap and the request may differ). Time checks follow
   the type's time model and nothing else:
   - `lifetime`: no time check at all.
   - `expiring`:
     `check_dates.py expiry --expiry-date D [--valid-from D] [--today D]`
   - `periodic`, no duration:
     `check_dates.py recency --period-end D [--today D]`
6. **If a duration was given:** take the `periodic` documents only and pass all their periods in
   one call. Every other document is left out and can never fail because of the duration.
   ```bash
   python .claude/skills/document-validation/scripts/check_dates.py coverage --months N \
     --period START:END [--period START:END ...] [--today D]
   ```
   Use the output for the `duration` block and for the `period_covered` check of each of those
   documents (the same result on each). Recency is then judged on the set: run `recency` once on
   the latest period end and record that result as `recent_enough` on each of them. If no uploaded document is `periodic`, the duration is
   not applicable: `duration` is `{"applicable": false}`, nothing fails, and the summary says so.
7. **Decide each verdict.**
   - Every check decided and passed: `valid`.
   - Every check decided and at least one failed: `invalid`, with a reason code per failure.
   - Any required check that cannot be decided: `needs_review`, with a `review_comment` saying
     what a person must check and why. Record that check with `"passed": null`.
   - When in doubt between `valid` and `needs_review`, choose `needs_review`. A wrong
     `needs_review` costs a person a minute; a wrong `valid` is not acceptable.
8. **Build the result** as in `references/output-format.md`, write it to a temporary file, and
   check it. Fix every reported error and check again before going on.
   ```bash
   python .claude/skills/document-validation/scripts/validate_result.py RESULT.json
   ```
9. **Record each document** in the ledger (once per file, after the result is well formed):
   ```bash
   python .claude/skills/document-validation/scripts/ledger.py record --fingerprint sha256:<hex> \
     --verdict valid|invalid|needs_review --type <detected_type> \
     [--document-number N] [--issue-date D] [--expiry-date D] [--period-start D] [--period-end D]
   ```
   The catalog says what the document number of each type is. The script stores only a keyed hash
   of it. Leave `--type` out when the type could not be identified.
10. **Print** the JSON result in a fenced `json` block, then the summary sentence on its own line.

## Memory: a document validated before

`ledger.py lookup` answers with `hit`, `match`, `catalog_current`, `reuse_type`, `entry` and
`damaged_lines`.

1. **Same file, same catalog version, earlier decision** (`reuse_type: true`): reuse the type,
   `identification: from_memory`. Do not identify again.
2. **Re-run what depends on today or on the request**, by time model: expiry for `expiring`;
   recency and the duration asked for `periodic`, using the dates in `entry.time_facts` when
   they are there. A `lifetime` document has no time check to repeat: a PAN card approved last
   time is confirmed from memory.
3. **Catalog version changed** (`catalog_current: false`): validate again in full,
   `identification: fresh`.
4. **An earlier `needs_review` is never reused** as a decision (`reuse_type` is `false`):
   validate in full.
5. **`match: identity_key`** (pass `--type` and `--document-number` to `lookup` after you have
   read them): the same document was seen as another file, for example a new scan. This is
   information only. A new scan can be unreadable where the old one was not, so validate it in
   full, `identification: fresh`.
6. **`damaged_lines` is not empty:** the ledger has lines that could not be read. They were
   skipped. Say so in one sentence after the summary; do not edit the ledger.

## Privacy

Documents hold personal data. It stays in the run.

- The ledger takes only what `ledger.py record` accepts: fingerprint, type, dates and verdict.
  Never write a name, an address, document contents or a number in clear into it or into any
  other file.
- In the result, `detail`, `reasons`, `review_comment` and `summary` speak of types, dates and
  what is wrong. Do not put names, addresses or full document numbers in them. To point at a
  number, give the last four characters at most.
- Use synthetic samples for tests and evals (`evals/`). Real customer documents must not be
  placed in the repo. The samples carry a footer saying they are synthetic; validate them like
  any other document, and do not treat that footer alone as a sign of editing.

## Limits

The skill checks that a document is the right type, complete, readable, in date and internally
consistent. It does not confirm a document with its issuer and cannot reliably detect a skilled
forgery. Signs of editing give `needs_review` with a comment, never `valid`.

## Maintenance

- Tests: `python -m pytest .claude/skills/document-validation/tests`
- Lint: `ruff check --no-cache .claude/skills/document-validation` (the root config excludes
  `.claude`, so pass `--isolated --line-length 100 --target-version py311 --select E,F,I,UP`).
- Evals: `evals/cases.md` lists the synthetic samples and the expected result of each;
  `python .claude/skills/document-validation/evals/make_samples.py` rebuilds them.
- A local page to try the scripts and full runs: `playground/` at the repo root.
