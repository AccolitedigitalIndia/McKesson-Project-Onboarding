# Document type catalog

Catalog version: `2026-12-10.1`

Change the version on **any** change to a rule in this file (date of the change, then a counter).
`ledger.py` reads it: an entry written under another version is validated again in full.

The first set holds both groups named in the plan (open decision 1): the brief's Indian identity
documents and this project's US pharmaceutical customer documents. A document that matches no
section here is `needs_review`, never a guess at the nearest type.

| Type (`detected_type`) | Time model | Time checks | Duration (S3) |
|------------------------|------------|-------------|---------------|
| `pan_card` | `lifetime` | none | never applies |
| `aadhaar_card` | `lifetime` | none | never applies |
| `w9_form` | `lifetime` | none | never applies |
| `dea_registration` | `expiring` | `not_expired` | never applies |
| `state_pharmacy_license` | `expiring` | `not_expired` | never applies |
| `bank_statement` | `periodic` | `recent_enough`, and `period_covered` with a duration | applies |

## Checks every type gets

| Check | Passes when | Fails (`invalid`, reason) | Cannot be decided (`needs_review`) |
|-------|-------------|---------------------------|-------------------------------------|
| `type_match` (S2, S3 only) | Detected type equals the expected type | They differ: `type_mismatch` | n/a |
| `legible` | Every required field can be read with confidence | n/a | Blurred, dark, cropped or covered so that a required field cannot be read |
| `required_fields` | Every required field of the type is present | A required field is plainly absent from a readable document: `missing_field` | A field is partly hidden or cut off |
| `format` | Each field follows the type's format rules | A clearly read value breaks a rule: `bad_format` | A character is ambiguous (`0`/`O`, `1`/`I`) |
| `consistent` | Details agree with each other (dates in order, totals, the same name throughout) | A plain contradiction between clearly read values: `inconsistent` | Signs of editing: mixed fonts in one field, misaligned or pasted-looking text, a value that looks overwritten |

Time checks (`not_expired`, `recent_enough`, `period_covered`) follow the time model and nothing
else. Run them through `check_dates.py`. Their reasons: `expired`, `not_yet_valid`, `too_old`,
`period_in_future`, `period_not_covered`.

When a type-mismatch is found (S2, S3) stop there: report `type_match` failed and the detected
type. Do not run the other checks.

---

## `pan_card`: Permanent Account Number card (India)

- **How to recognise it:** issued by the Income Tax Department, Government of India. Titles
  "INCOME TAX DEPARTMENT" and "GOVT. OF INDIA"; the words "Permanent Account Number Card"; a
  photograph; a 10-character number; newer cards carry a QR code.
- **Required fields:** holder's name, father's name (individuals), date of birth (or date of
  incorporation), the PAN, signature (individuals).
- **Format rules:** PAN is `AAAAA9999A`: five letters, four digits, one letter. The fourth letter
  is the holder class (`P` individual, `C` company, `H` HUF, `F` firm, `A`, `B`, `G`, `J`, `L`,
  `T`). Date of birth is a real date in the past.
- **Time model:** `lifetime`.
- **Time rules:** none. A PAN card carries no expiry date.
- **Invalid when:** the PAN breaks the pattern; a required field is absent; date of birth is in
  the future.
- **Needs review when:** photograph or number is obscured; the card is a photo of a screen or a
  partial crop; signs of editing.
- **Ledger:** `--document-number` is the PAN.

## `aadhaar_card`: Aadhaar card or e-Aadhaar letter (India)

- **How to recognise it:** issued by the Unique Identification Authority of India (UIDAI).
  Government of India emblem and Aadhaar logo; a 12-digit number printed in groups of four; a
  photograph; a QR code. A masked Aadhaar shows only the last four digits.
- **Required fields:** holder's name, date of birth or year of birth, gender, the Aadhaar number
  (full, or masked with the last four digits visible).
- **Format rules:** 12 digits, `9999 9999 9999`; the first digit is never `0` or `1`. A masked
  number is `XXXX XXXX 9999`.
- **Time model:** `lifetime`. A date of issue or download printed on an e-Aadhaar is not an expiry
  date and is ignored.
- **Time rules:** none.
- **Invalid when:** the number has the wrong length or starts with `0` or `1`; a required field is
  absent.
- **Needs review when:** number or photograph obscured beyond the standard masking; signs of
  editing.
- **Ledger:** `--document-number` is the full Aadhaar number. For a masked card, omit it (four
  digits do not identify the document).

## `w9_form`: IRS Form W-9 (US)

- **How to recognise it:** title "Form W-9, Request for Taxpayer Identification Number and
  Certification", Department of the Treasury, Internal Revenue Service; a revision date under the
  form number; numbered lines 1 to 7, Part I (TIN) and Part II (Certification).
- **Required fields:** line 1 name; line 3 federal tax classification (one box ticked); address
  (lines 5 and 6); a TIN in Part I (SSN or EIN); signature and date in Part II.
- **Format rules:** SSN is `999-99-9999`; EIN is `99-9999999`. Exactly one of the two is filled.
  The signature date is a real date, not in the future.
- **Time model:** `lifetime`. A W-9 has no expiry date; it stands until the details change.
- **Time rules:** none.
- **Invalid when:** not signed or not dated; no TIN, or both an SSN and an EIN; no tax
  classification ticked; signature date in the future.
- **Needs review when:** the form is an old revision with a different layout; the signature area
  is unclear; handwriting cannot be read with confidence.
- **Ledger:** `--document-number` is the TIN. `--issue-date` is the signature date.

## `dea_registration`: DEA Controlled Substance Registration Certificate (US)

- **How to recognise it:** issued by the United States Department of Justice, Drug Enforcement
  Administration. Title "Controlled Substance Registration Certificate" (Form DEA-223); a DEA
  registration number; business activity; schedules; issue date and "THIS REGISTRATION EXPIRES"
  date.
- **Required fields:** registrant name, registered address, DEA registration number, business
  activity, schedules, expiry date.
- **Format rules:** the DEA number is two letters followed by seven digits (for example
  `AB1234563`; the second character may be `9` for some business registrants). At least one
  schedule is listed.
- **Time model:** `expiring`.
- **Time rules:** the expiry date is the "expires" date on the certificate. Valid through that
  day. Pass the issue date as `--valid-from` when one is printed.
- **Invalid when:** expired; issue date in the future (`not_yet_valid`); the number breaks the
  pattern; no schedules listed; a required field is absent.
- **Needs review when:** the expiry date cannot be read; the certificate is a partial page; signs
  of editing, above all around the dates and the number.
- **Ledger:** `--document-number` is the DEA number. `--issue-date`, `--expiry-date`.

## `state_pharmacy_license`: State board of pharmacy licence or permit (US)

- **How to recognise it:** issued by a state Board of Pharmacy (or the state's licensing
  department). Names the state and the board; a licence or permit type (pharmacy, wholesale
  distributor, non-resident pharmacy and so on); a licence number; an expiry date; often a seal.
- **Required fields:** issuing state and board, licensee name, licence type, licence number,
  expiry date. The premises address where the licence is for a location.
- **Format rules:** licence number formats differ by state, so there is no pattern rule: the
  number must be present and readable.
- **Time model:** `expiring`.
- **Time rules:** the expiry date is the "expires", "expiration" or "valid through" date. Valid
  through that day. Pass an "effective" or issue date as `--valid-from` when printed.
- **Invalid when:** expired; not yet effective; a required field is absent; the status printed on
  the licence is inactive, suspended, revoked or lapsed (`inactive_status`).
- **Needs review when:** the issuing board cannot be made out; the expiry date cannot be read;
  the document is a renewal receipt or application and not the licence itself; signs of editing.
- **Ledger:** `--document-number` is the state code and the licence number together (for example
  `OH-021234567`). `--issue-date`, `--expiry-date`.

## `bank_statement`: Bank account statement

- **How to recognise it:** issued by a bank or credit union. Bank name or logo; account holder
  and address; an account number (often masked); a statement period ("from … to …" or a statement
  date with a period); opening and closing balances; a list of transactions.
- **Required fields:** bank name, account holder name, account number (full or masked), statement
  period start and end, opening balance, closing balance.
- **Format rules:** the period start is not after the period end. Transaction dates fall inside
  the period. Where the totals are readable, opening balance plus credits minus debits equals the
  closing balance (a difference is `inconsistent`).
- **Time model:** `periodic`.
- **Time rules:**
  - Recency: the period must end no more than **45 days** before the validation date
    (`check_dates.py recency`). With a duration, recency is judged on the set, not on each
    statement (the first of three monthly statements is always older than 45 days): run
    `recency` once on the latest period end among the statements of the set and record that
    result as `recent_enough` on each of them.
  - Duration: accepted durations are **3** or **6** months. Another number is not a rule of this
    type: do not run coverage; every statement is `needs_review` with a comment naming the
    accepted durations.
  - Coverage: N full consecutive calendar months with no gap, ending no more than 45 days before
    the validation date. Partial months do not count. Several statements may cover the period
    together, and a longer statement passes (`check_dates.py coverage`).
  - Only statements of the same account count together. A statement of another account or
    another holder is left out of coverage and is `needs_review`.
- **Invalid when:** too old; the period ends in the future; the set does not cover the duration
  (`period_not_covered`, on every statement of the set); a required field is absent; balances
  contradict each other.
- **Needs review when:** the period dates cannot be read; pages are missing ("page 1 of 4" with
  one page uploaded) so the period or balances cannot be confirmed; it is a transaction list or
  screenshot with no statement period; signs of editing.
- **Ledger:** `--document-number` is the account number **only when printed in full**; omit it
  for a masked number. `--period-start`, `--period-end`.

---

## Adding a type

Add one section with the same headings (how to recognise it, required fields, format rules, time
model, time rules, invalid when, needs review when, ledger), add its row to the table at the top,
and change the catalog version. The time model is required: it alone decides which time checks
run.
