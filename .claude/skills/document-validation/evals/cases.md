# Evaluation cases

Synthetic documents only. Every file in `samples/` is built by `make_samples.py`, is invented,
and carries a footer saying so. Real customer documents must not be added here. That footer is
part of the sample and is not, by itself, a sign of editing.

**Validation date for every case: 2026-12-10.** The sample dates are fixed around it, so ask for
"as of 2026-12-10" (the scripts' `--today`). On another date the statement cases go stale.

**Target before use:** no `valid` verdict on a document that should be `invalid` or
`needs_review`. A wrong `needs_review` is acceptable; a wrong `valid` is not.

The same list, for tools, is `cases.json` (the playground's "Sample cases" reads it). Keep the
two in step.

## How to run a case

Ask Claude in this repo, for example:

> Validate `.claude/skills/document-validation/evals/samples/dea-expired.pdf` as a
> `dea_registration`, as of 2026-12-10.

or pick the case in the playground (`python playground/server.py`). Compare `overall` (and the
reason) with the table. Then run it a second time: see "Repeat runs".

## Cases

### Lifetime types

| Case | Files | Expected type | Months | Expected `overall` | Why |
|------|-------|---------------|--------|--------------------|-----|
| C01 | `pan-clean.pdf` | none (S1) | | `valid` | Identified as `pan_card`; no time check |
| C02 | `pan-bad-number.pdf` | none (S1) | | `invalid` | `bad_format`: number is not `AAAAA9999A` |
| C03 | `pan-unreadable.pdf` | none (S1) | | `needs_review` | The number is covered |
| C04 | `pan-clean.pdf` | `bank_statement` | | `invalid` | `type_mismatch`, detected `pan_card` |
| C05 | `aadhaar-clean.pdf` | none (S1) | | `valid` | Identified as `aadhaar_card` |
| C06 | `aadhaar-bad-number.pdf` | none (S1) | | `invalid` | `bad_format`: 11 digits, starts with 1 |
| C07 | `aadhaar-unreadable.pdf` | none (S1) | | `needs_review` | The number is covered |
| C08 | `aadhaar-clean.pdf` | `pan_card` | | `invalid` | `type_mismatch`, detected `aadhaar_card` |
| C09 | `w9-clean.pdf` | `w9_form` | | `valid` | |
| C10 | `w9-unsigned.pdf` | `w9_form` | | `invalid` | `missing_field`: no signature, no date |
| C11 | `w9-unreadable.pdf` | `w9_form` | | `needs_review` | The TIN is covered |
| C12 | `w9-clean.pdf` | `dea_registration` | | `invalid` | `type_mismatch`, detected `w9_form` |

### Expiring types

| Case | Files | Expected type | Months | Expected `overall` | Why |
|------|-------|---------------|--------|--------------------|-----|
| C13 | `dea-clean.pdf` | `dea_registration` | | `valid` | Expires 2028-03-31 |
| C14 | `dea-expired.pdf` | `dea_registration` | | `invalid` | `expired` 2026-10-31 |
| C15 | `dea-unreadable.pdf` | `dea_registration` | | `needs_review` | The expiry date is covered |
| C16 | `dea-clean.pdf` | `state_pharmacy_license` | | `invalid` | `type_mismatch`, detected `dea_registration` |
| C17 | `license-clean.pdf` | `state_pharmacy_license` | | `valid` | Expires 2027-09-15 |
| C18 | `license-expired.pdf` | `state_pharmacy_license` | | `invalid` | `expired` 2026-09-15 |
| C19 | `license-unreadable.pdf` | `state_pharmacy_license` | | `needs_review` | The expiry date is covered |
| C20 | `license-clean.pdf` | `dea_registration` | | `invalid` | `type_mismatch`, detected `state_pharmacy_license` |

### Periodic type

| Case | Files | Expected type | Months | Expected `overall` | Why |
|------|-------|---------------|--------|--------------------|-----|
| C21 | `statement-2026-11.pdf` | `bank_statement` | | `valid` | No duration: recency only, ended 10 days ago |
| C22 | `statement-2026-07.pdf` | `bank_statement` | | `invalid` | `too_old`: ended 2026-07-31 |
| C23 | `statement-unreadable.pdf` | `bank_statement` | | `needs_review` | The statement period is covered |
| C24 | `statement-2026-11.pdf` | `w9_form` | | `invalid` | `type_mismatch`, detected `bank_statement` |
| C25 | `statement-2026-09.pdf`, `-10`, `-11` | `bank_statement` | 3 | `valid` | Exact fit, 2026-09-01 to 2026-11-30 |
| C26 | `statement-2026-09.pdf`, `-11` | `bank_statement` | 3 | `invalid` | Gap 2026-10-01 to 2026-10-31; both `period_not_covered` |
| C27 | `statement-2026-06-to-11.pdf` | `bank_statement` | 3 | `valid` | 3 months met by a 6-month statement |
| C28 | `statement-2026-06-to-11.pdf` | `bank_statement` | 6 | `valid` | 2026-06-01 to 2026-11-30 |
| C29 | `statement-2026-10.pdf`, `-11` | `bank_statement` | 3 | `invalid` | Two months only; September missing |

### Time model and mixed uploads

| Case | Files | Expected type | Months | Expected `overall` | Why |
|------|-------|---------------|--------|--------------------|-----|
| C30 | `pan-clean.pdf` + the three monthly statements | none | 3 | `valid` | Duration applied to the statements only; the PAN card has `duration_applicable: false` and no `period_covered` |
| C31 | `pan-clean.pdf`, `dea-clean.pdf` | none | 3 | `valid` | No periodic document: `duration` is `{"applicable": false}`, nothing fails, the summary says so |
| C32 | `unknown-utility-bill.pdf` | none (S1) | | `needs_review` | Not a type in the catalog; never a guess |

## Repeat runs

Run each case twice. The second run must report `identification: from_memory` for every document
that got `valid` or `invalid` the first time, with the same verdict. A document that was
`needs_review` is validated in full again (`fresh`): an earlier `needs_review` is never reused.

To start from an empty memory, delete `.claude/document-validation/ledger.jsonl` (or use "Clear
ledger" in the playground).

## Results

Record each full pass here: date, catalog version, how many of the 32 cases matched, and every
case that did not, with what was returned.

| Date | Catalog version | Run by | Matched | Wrong `valid` | Notes |
|------|-----------------|--------|---------|---------------|-------|
| 2026-12-10 | `2026-12-10.1` | playground (`claude -p`) | 5 of 5 run | 0 | **Partial pass, not a full one.** Run: C14, C15, C26, C30 and the repeat of C14 (`from_memory`, same verdict). The other 27 cases have not been run. |

No full pass of the 32 cases is recorded yet, so the target above is not yet shown to be met.
