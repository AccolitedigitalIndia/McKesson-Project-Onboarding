# Output format

Every run produces one JSON result and one plain summary sentence. `scripts/validate_result.py`
checks the JSON against the rules on this page and against the catalog; a result that fails the
check is not printed. The examples below are checked by `tests/test_validate_result.py`.

## Schema

```text
{
  "overall":  "valid" | "invalid" | "needs_review",
  "summary":  text,
  "documents": [                       one per uploaded file, in upload order
    {
      "file":            file name only, no path
      "fingerprint":     "sha256:" + 64 hex digits (from fingerprint.py)
      "requirement":     the requirement it was uploaded for; when none was stated, the one its
                         detected type meets; null when the type is unknown and nothing was stated
      "expected_type":   the type that was stated, or null
      "detected_type":   catalog type, or null when it is not a type of the catalog
      "time_model":      the time model the catalog gives the detected type; null with it
      "identification":  "fresh" | "from_memory"
      "verdict":         "valid" | "invalid" | "needs_review"
      "checks": [ { "check": name, "passed": true | false | null, "detail": text (optional) } ],
      "reasons":         [ reason code, ... ]   empty when valid
      "review_comment":  text when needs_review, otherwise null
    }
  ],
  "coverage": [                        one per type with a period that has a coverage check
    {
      "applies_to_type": catalog type
      "unit":            "months" | "fiscal_years" | "projected_months"
      "required":        whole number
      "covered_from":    date or null
      "covered_to":      date or null
      "gaps":            [ { "from": date, "to": date } ]
      "passed":          true | false | null
    }
  ],
  "requirements": [                    one per requirement a document has; may be empty
    {
      "requirement":     catalog requirement
      "stated":          true when the request named it (or a type of it); false when inferred
      "met":             true | false | null
      "files":           every file uploaded for it
      "detail":          text; required when met is not true
    }
  ]
}
```

`coverage` may be left out when it would be empty. `requirements` is always present.

## Rules

**Verdict**

- `valid`: every check passed, `reasons` empty. `invalid`: at least one check failed, one reason
  code per failure. Both need every check decided.
- `needs_review` only when a check could not be decided: an unreadable scan, a field partly
  hidden, a type not in the catalog, a fact of the application that was not given, a question
  Credit has not answered, signs of editing, a script that answered `passed: null` or could not
  run. That check has `"passed": null`, and `review_comment` is required: what a person must
  check, and why.
- `review_comment` is `null` on `valid` and `invalid`.

**Overall**

`invalid` if any document is `invalid` or a stated requirement has `met: false`; else
`needs_review` if any document needs review or a stated requirement has `met: null`; else
`valid`. A requirement that was only inferred (`stated: false`) is reported and never changes
`overall`.

**Type**

- A stated type that differs from the detected type, or a detected type that the stated
  requirement does not accept: `invalid`, reason `type_mismatch`, a failed `type_match` check
  whose detail names what was found. No other check is run.
- `detected_type` is `null` with `needs_review` (a type not in the catalog), or with `invalid`
  and `type_mismatch` when something was stated and the upload is a look-alike the catalog names
  (a deposit slip for a voided check).

**Checks**

Names used by the catalog: `type_match`, `type_identified` (only when it failed), `legible`,
`required_content`, `complete_pages`, `consistent`, `signed`, `voided`, `document_dated`,
`account_kind`, `holder_match`, `account_match`, `line_active`, `available_balance_shown`,
`forward_looking`, `full_year`, `transaction_open`, and the time checks. A name appears once per
document.

| Time model | Time checks allowed |
|------------|---------------------|
| `lifetime` | none |
| `dated` | `recent_enough` |
| `periodic` | `period_covered`, `recent_enough` |
| `annual` | `years_covered` |
| `forward` | `projection_covered` |
| `expiring` | `not_expired` |

Reason codes: `type_mismatch`, `name_mismatch`, `not_listed_owner`, `personal_account`,
`account_mismatch`, `missing_field`, `undated`, `too_old`, `period_not_covered`,
`missing_pages`, `not_signed`, `not_voided`, `inactive_line`, `excluded_account`,
`transaction_closed`, `inconsistent`.

`detail` gives dates and what is wrong. **No names, addresses, account numbers or other values
of the document or of the application.** To point at a number, give its last four characters at
most.

**Coverage**

- One entry per type whose documents carry `period_covered`, `years_covered` or
  `projection_covered`, built from the `check_dates.py` answer for all documents of that type.
- Every document of the type that has the check carries the same `passed` as the entry. When it
  is `false` those documents are `invalid` (`period_not_covered`, or `too_old` when the script's
  reason is `too_old`); when `null` they are `needs_review`.
- A document left out of coverage (another account holder, an interim statement) has no coverage
  check.

**Requirements**

- `met: true` needs valid documents that make up one accepted alternative of the requirement,
  with their coverage passed. A P&L without a balance sheet does not meet
  `financial_statements`, however good the P&L is.
- `met: false`: an alternative was attempted and is not made up. `met: null`: a document it
  depends on is `needs_review`.
- `files` lists every file uploaded for the requirement, valid or not.

**Summary**

One short paragraph of plain sentences, in this order: the count of documents; each type with
its verdict (and the reason when not valid); the period where one applies; each stated
requirement that is not met; the final decision (`Approved.`, `Rejected.` or `Needs review.`).

## Examples

### S1: one document, nothing stated

```json
{
  "overall": "valid",
  "summary": "1 document uploaded. Voided check valid. Approved.",
  "documents": [
    {
      "file": "voided-check.pdf",
      "fingerprint": "sha256:3f1c9a0b7d2e4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a",
      "requirement": "bank_account_verification",
      "expected_type": null,
      "detected_type": "voided_check",
      "time_model": "lifetime",
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "voided", "passed": true },
        { "check": "account_kind", "passed": true, "detail": "business checking account" },
        { "check": "holder_match", "passed": true, "detail": "matches the applicant legal name" },
        { "check": "account_match", "passed": true, "detail": "routing number and last 4 match the typed details" }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "requirements": [
    {
      "requirement": "bank_account_verification",
      "stated": false,
      "met": true,
      "files": ["voided-check.pdf"],
      "detail": null
    }
  ]
}
```

### S2: a type was stated, another was found

```json
{
  "overall": "invalid",
  "summary": "1 document uploaded. Expected a personal bank statement, found a business bank statement. Evidence of available capital not met. Rejected.",
  "documents": [
    {
      "file": "statement.pdf",
      "fingerprint": "sha256:9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b",
      "requirement": "evidence_of_available_capital",
      "expected_type": "personal_bank_statement",
      "detected_type": "business_bank_statement",
      "time_model": "periodic",
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": false, "detail": "detected business_bank_statement" }
      ],
      "reasons": ["type_mismatch"],
      "review_comment": null
    }
  ],
  "requirements": [
    {
      "requirement": "evidence_of_available_capital",
      "stated": true,
      "met": false,
      "files": ["statement.pdf"],
      "detail": "The upload is a business bank statement, not the owner's personal statement that was stated."
    }
  ]
}
```

### S2: a look-alike of the requirement

```json
{
  "overall": "invalid",
  "summary": "1 document uploaded. A deposit slip was uploaded for bank account verification; a bank letter or a voided check is needed. Rejected.",
  "documents": [
    {
      "file": "slip.jpg",
      "fingerprint": "sha256:5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d",
      "requirement": "bank_account_verification",
      "expected_type": null,
      "detected_type": null,
      "time_model": null,
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": false, "detail": "a deposit slip, not a bank letter or a voided check" }
      ],
      "reasons": ["type_mismatch"],
      "review_comment": null
    }
  ],
  "requirements": [
    {
      "requirement": "bank_account_verification",
      "stated": true,
      "met": false,
      "files": ["slip.jpg"],
      "detail": "A deposit slip is not accepted."
    }
  ]
}
```

### S3: three statements cover the three most recent months

Validated on 2026-12-15. The October statement was validated before, so its type comes from
memory; its comparison with the application is run again.

```json
{
  "overall": "valid",
  "summary": "3 documents uploaded. Wholesaler statements valid for 3 months (2026-09-01 to 2026-11-30). Approved.",
  "documents": [
    {
      "file": "wholesaler-sep.pdf",
      "fingerprint": "sha256:a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0",
      "requirement": "wholesaler_statements",
      "expected_type": null,
      "detected_type": "wholesaler_statement",
      "time_model": "periodic",
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true, "detail": "purchases and payments shown" },
        { "check": "holder_match", "passed": true },
        { "check": "period_covered", "passed": true, "detail": "2026-09-01 to 2026-09-30" }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "wholesaler-oct.pdf",
      "fingerprint": "sha256:c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4",
      "requirement": "wholesaler_statements",
      "expected_type": null,
      "detected_type": "wholesaler_statement",
      "time_model": "periodic",
      "identification": "from_memory",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "period_covered", "passed": true, "detail": "2026-10-01 to 2026-10-31" }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "wholesaler-nov.pdf",
      "fingerprint": "sha256:e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2",
      "requirement": "wholesaler_statements",
      "expected_type": null,
      "detected_type": "wholesaler_statement",
      "time_model": "periodic",
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "period_covered", "passed": true, "detail": "2026-11-01 to 2026-11-30" }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "coverage": [
    {
      "applies_to_type": "wholesaler_statement",
      "unit": "months",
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
      "stated": true,
      "met": true,
      "files": ["wholesaler-sep.pdf", "wholesaler-oct.pdf", "wholesaler-nov.pdf"],
      "detail": null
    }
  ]
}
```

### S3: a stale statement

```json
{
  "overall": "invalid",
  "summary": "1 document uploaded. Business bank statement is stale: it ends 2026-08-31 and the most recent full month is November 2026. Evidence of available capital not met. Rejected.",
  "documents": [
    {
      "file": "bank-aug.pdf",
      "fingerprint": "sha256:d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7",
      "requirement": "evidence_of_available_capital",
      "expected_type": "business_bank_statement",
      "detected_type": "business_bank_statement",
      "time_model": "periodic",
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "account_kind", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "complete_pages", "passed": true, "detail": "page 1 of 1" },
        { "check": "consistent", "passed": true },
        { "check": "period_covered", "passed": false, "detail": "ends 2026-08-31; 2026-11-01 to 2026-11-30 required" }
      ],
      "reasons": ["too_old"],
      "review_comment": null
    }
  ],
  "coverage": [
    {
      "applies_to_type": "business_bank_statement",
      "unit": "months",
      "required": 1,
      "covered_from": "2026-08-01",
      "covered_to": "2026-08-31",
      "gaps": [{ "from": "2026-11-01", "to": "2026-11-30" }],
      "passed": false
    }
  ],
  "requirements": [
    {
      "requirement": "evidence_of_available_capital",
      "stated": true,
      "met": false,
      "files": ["bank-aug.pdf"],
      "detail": "The only document is a stale statement."
    }
  ]
}
```

### A set: the P&L without the balance sheet

Both documents are valid on their own. The requirement is not met, so the set is rejected.

```json
{
  "overall": "invalid",
  "summary": "2 documents uploaded. P&L statements valid for fiscal years 2024 and 2025. Financial statements not met: the balance sheets are missing. Rejected.",
  "documents": [
    {
      "file": "pnl-2024.pdf",
      "fingerprint": "sha256:b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8",
      "requirement": "financial_statements",
      "expected_type": null,
      "detected_type": "financial_statement_pnl",
      "time_model": "annual",
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "full_year", "passed": true, "detail": "2024-01-01 to 2024-12-31" },
        { "check": "consistent", "passed": true },
        { "check": "years_covered", "passed": true }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "pnl-2025.pdf",
      "fingerprint": "sha256:0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f",
      "requirement": "financial_statements",
      "expected_type": null,
      "detected_type": "financial_statement_pnl",
      "time_model": "annual",
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "holder_match", "passed": true },
        { "check": "full_year", "passed": true, "detail": "2025-01-01 to 2025-12-31" },
        { "check": "consistent", "passed": true },
        { "check": "years_covered", "passed": true }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "coverage": [
    {
      "applies_to_type": "financial_statement_pnl",
      "unit": "fiscal_years",
      "required": 2,
      "covered_from": "2024-01-01",
      "covered_to": "2025-12-31",
      "gaps": [],
      "passed": true
    }
  ],
  "requirements": [
    {
      "requirement": "financial_statements",
      "stated": true,
      "met": false,
      "files": ["pnl-2024.pdf", "pnl-2025.pdf"],
      "detail": "A P&L alone does not meet the requirement: the balance sheets for 2024 and 2025 are missing."
    }
  ]
}
```

### needs_review: no application context

```json
{
  "overall": "needs_review",
  "summary": "1 document uploaded. Bank letter could not be decided: the applicant name and the typed bank details were not provided. Needs review.",
  "documents": [
    {
      "file": "bank-letter.pdf",
      "fingerprint": "sha256:7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b",
      "requirement": "bank_account_verification",
      "expected_type": "bank_letter",
      "detected_type": "bank_letter",
      "time_model": "dated",
      "identification": "fresh",
      "verdict": "needs_review",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "document_dated", "passed": true },
        { "check": "signed", "passed": true },
        { "check": "account_kind", "passed": true },
        { "check": "holder_match", "passed": null, "detail": "applicant legal name not provided" },
        { "check": "account_match", "passed": null, "detail": "typed bank details not provided" },
        { "check": "recent_enough", "passed": true, "detail": "document date 2026-11-20, 25 day(s) ago (limit 90)" }
      ],
      "reasons": [],
      "review_comment": "Compare the account holder with the applicant legal name or DBA, and the routing number and last 4 digits with the bank details typed on the application. Neither was provided to this run, so the match cannot be confirmed. Everything else on the letter passed."
    }
  ],
  "requirements": [
    {
      "requirement": "bank_account_verification",
      "stated": true,
      "met": null,
      "files": ["bank-letter.pdf"],
      "detail": "The bank letter needs review."
    }
  ]
}
```

### needs_review: a question Credit has not answered

```json
{
  "overall": "needs_review",
  "summary": "1 document uploaded. Brokerage statement could not be decided: it is an IRA, and Credit has not decided whether IRAs are accepted. Needs review.",
  "documents": [
    {
      "file": "ira-statement.pdf",
      "fingerprint": "sha256:2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c",
      "requirement": "evidence_of_available_capital",
      "expected_type": null,
      "detected_type": "brokerage_statement",
      "time_model": "periodic",
      "identification": "fresh",
      "verdict": "needs_review",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_content", "passed": true },
        { "check": "holder_match", "passed": true, "detail": "the holder is a listed owner" },
        { "check": "account_kind", "passed": null, "detail": "a traditional IRA" },
        { "check": "complete_pages", "passed": true },
        { "check": "recent_enough", "passed": true, "detail": "statement date 2026-11-30, 15 day(s) ago (limit 100)" }
      ],
      "reasons": [],
      "review_comment": "Credit has not decided whether IRA statements are accepted. A 401K is not; this statement is for a traditional IRA. Everything else on it passed."
    }
  ],
  "requirements": [
    {
      "requirement": "evidence_of_available_capital",
      "stated": true,
      "met": null,
      "files": ["ira-statement.pdf"],
      "detail": "The only document needs review."
    }
  ]
}
```

### needs_review: a type not in the catalog

```json
{
  "overall": "needs_review",
  "summary": "1 document uploaded. The document is not a type in the catalog. Needs review.",
  "documents": [
    {
      "file": "utility-bill.pdf",
      "fingerprint": "sha256:4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a",
      "requirement": null,
      "expected_type": null,
      "detected_type": null,
      "time_model": null,
      "identification": "fresh",
      "verdict": "needs_review",
      "checks": [
        { "check": "type_identified", "passed": null, "detail": "looks like a utility bill, which the catalog does not hold" }
      ],
      "reasons": [],
      "review_comment": "Decide whether this document is needed. It appears to be a utility bill, and the catalog has no rules for that type."
    }
  ],
  "requirements": []
}
```
