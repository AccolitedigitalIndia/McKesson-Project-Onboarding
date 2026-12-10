# Output format

Every run produces one JSON result and one plain summary sentence. `scripts/validate_result.py`
checks the JSON against the rules on this page; a result that fails the check is not printed.
The examples below are checked by `tests/test_validate_result.py`.

## Schema

```text
{
  "overall":  "valid" | "invalid" | "needs_review",
  "summary":  text,
  "documents": [                       one per uploaded file, in upload order
    {
      "file":                file name only, no path
      "fingerprint":         "sha256:" + 64 hex digits (from fingerprint.py)
      "expected_type":       catalog type, or null when none was stated (S1)
      "detected_type":       catalog type, or null when it could not be identified
      "time_model":          "lifetime" | "expiring" | "periodic", or null with a null detected_type
      "duration_applicable": true | false
      "identification":      "fresh" | "from_memory"
      "verdict":             "valid" | "invalid" | "needs_review"
      "checks": [ { "check": name, "passed": true | false | null, "detail": text (optional) } ],
      "reasons":             [ reason code, ... ]   empty when valid
      "review_comment":      text when needs_review, otherwise null
    }
  ],
  "duration": see below                only when a duration was given
}
```

## Rules

**Verdict**

- `valid` or `invalid` whenever every check could be decided. `valid`: every check passed,
  `reasons` empty. `invalid`: at least one check failed, one reason code per failure.
- `needs_review` only when a check could not be decided (unreadable scan, a field partly hidden,
  a type not in the catalog, conflicting details, signs of editing). That check has
  `"passed": null`, and `review_comment` is required: what a person must check, and why.
- `review_comment` is `null` on `valid` and `invalid`.
- `overall` is `invalid` if any document is `invalid`; else `needs_review` if any document needs
  review; else `valid`.

**Type**

- `expected_type` differs from `detected_type`: verdict `invalid`, reason `type_mismatch`, a
  failed `type_match` check whose detail names the detected type. No other check is run.
- `detected_type` is `null` only with `needs_review`.

**Checks**

Names: `type_match` (S2, S3), `type_identified` (only when it failed), `legible`,
`required_fields`, `format`, `consistent`, and the time checks. A name appears once per document.

| Time model | Time checks allowed |
|------------|---------------------|
| `lifetime` | none |
| `expiring` | `not_expired` |
| `periodic` | `recent_enough`; `period_covered` only with `duration_applicable: true` |

Reason codes: `type_mismatch`, `missing_field`, `bad_format`, `inconsistent`, `inactive_status`,
`expired`, `not_yet_valid`, `too_old`, `period_in_future`, `period_not_covered`.

`detail` gives dates and what is wrong. No names, addresses or full document numbers.

**Duration**

- No duration given: no `duration` key, every `duration_applicable` is `false`.
- Duration given, at least one `periodic` document: the full block, from
  `check_dates.py coverage`. It covers the `periodic` documents only.
  ```text
  "duration": {
    "applies_to_type": catalog type,
    "required_months": whole number,
    "covered_from":    date or null,
    "covered_to":      date or null,
    "gaps":            [ { "from": date, "to": date } ],
    "passed":          true | false
  }
  ```
  Each of those documents has `duration_applicable: true` and a `period_covered` check with the
  same `passed` as the block. When it failed they are `invalid` with reason `period_not_covered`.
- Duration given, no `periodic` document: `"duration": { "applicable": false }`. Nothing fails
  because of it, and the summary says the duration was not applicable.
- A `lifetime` or `expiring` document always has `duration_applicable: false` and no
  `period_covered` check.

**Summary**

One short paragraph of plain sentences, in this order: the count of documents; each type with
its verdict (and the reason when not valid); the period where one applies; the final decision
(`Approved.`, `Rejected.` or `Needs review.`).

## Examples

### S1: one document, no type stated

```json
{
  "overall": "valid",
  "summary": "1 document uploaded. PAN card valid. Approved.",
  "documents": [
    {
      "file": "pan-card.pdf",
      "fingerprint": "sha256:3f1c9a0b7d2e4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a",
      "expected_type": null,
      "detected_type": "pan_card",
      "time_model": "lifetime",
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "format", "passed": true, "detail": "number follows AAAAA9999A" },
        { "check": "consistent", "passed": true }
      ],
      "reasons": [],
      "review_comment": null
    }
  ]
}
```

### S2: expected type stated, another type found

```json
{
  "overall": "invalid",
  "summary": "1 document uploaded. Expected a DEA registration, found a state pharmacy licence. Rejected.",
  "documents": [
    {
      "file": "licence.png",
      "fingerprint": "sha256:9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b",
      "expected_type": "dea_registration",
      "detected_type": "state_pharmacy_license",
      "time_model": "expiring",
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": false, "detail": "detected state_pharmacy_license" }
      ],
      "reasons": ["type_mismatch"],
      "review_comment": null
    }
  ]
}
```

### S2: expiring document, out of date

```json
{
  "overall": "invalid",
  "summary": "1 document uploaded. DEA registration expired on 2026-10-31. Rejected.",
  "documents": [
    {
      "file": "dea.pdf",
      "fingerprint": "sha256:5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d",
      "expected_type": "dea_registration",
      "detected_type": "dea_registration",
      "time_model": "expiring",
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "format", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "not_expired", "passed": false, "detail": "expired 2026-10-31, 40 day(s) ago" }
      ],
      "reasons": ["expired"],
      "review_comment": null
    }
  ]
}
```

### S3: mixed upload, duration applied to the statements only

A PAN card and three monthly statements, 3 months asked, validated on 2026-12-10. The second
statement was validated before, so its type comes from memory.

```json
{
  "overall": "valid",
  "summary": "4 documents uploaded. PAN card valid. Bank statements valid for 3 months (Sep to Nov 2026). Approved.",
  "documents": [
    {
      "file": "pan-card.pdf",
      "fingerprint": "sha256:3f1c9a0b7d2e4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a",
      "expected_type": null,
      "detected_type": "pan_card",
      "time_model": "lifetime",
      "duration_applicable": false,
      "identification": "from_memory",
      "verdict": "valid",
      "checks": [
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "format", "passed": true },
        { "check": "consistent", "passed": true }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "statement-sep.pdf",
      "fingerprint": "sha256:a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0",
      "expected_type": "bank_statement",
      "detected_type": "bank_statement",
      "time_model": "periodic",
      "duration_applicable": true,
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "recent_enough", "passed": true, "detail": "set ends 2026-11-30, 10 day(s) ago (limit 45)" },
        { "check": "period_covered", "passed": true, "detail": "2026-09-01 to 2026-09-30" }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "statement-oct.pdf",
      "fingerprint": "sha256:c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4",
      "expected_type": "bank_statement",
      "detected_type": "bank_statement",
      "time_model": "periodic",
      "duration_applicable": true,
      "identification": "from_memory",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "recent_enough", "passed": true, "detail": "set ends 2026-11-30, 10 day(s) ago (limit 45)" },
        { "check": "period_covered", "passed": true, "detail": "2026-10-01 to 2026-10-31" }
      ],
      "reasons": [],
      "review_comment": null
    },
    {
      "file": "statement-nov.pdf",
      "fingerprint": "sha256:e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2",
      "expected_type": "bank_statement",
      "detected_type": "bank_statement",
      "time_model": "periodic",
      "duration_applicable": true,
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "recent_enough", "passed": true, "detail": "set ends 2026-11-30, 10 day(s) ago (limit 45)" },
        { "check": "period_covered", "passed": true, "detail": "2026-11-01 to 2026-11-30" }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "duration": {
    "applies_to_type": "bank_statement",
    "required_months": 3,
    "covered_from": "2026-09-01",
    "covered_to": "2026-11-30",
    "gaps": [],
    "passed": true
  }
}
```

### S3: a gap between statements

```json
{
  "overall": "invalid",
  "summary": "2 documents uploaded. Bank statements do not cover 3 months: October 2026 is missing. Rejected.",
  "documents": [
    {
      "file": "statement-sep.pdf",
      "fingerprint": "sha256:a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0",
      "expected_type": "bank_statement",
      "detected_type": "bank_statement",
      "time_model": "periodic",
      "duration_applicable": true,
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "recent_enough", "passed": true },
        { "check": "period_covered", "passed": false, "detail": "missing 2026-10-01 to 2026-10-31" }
      ],
      "reasons": ["period_not_covered"],
      "review_comment": null
    },
    {
      "file": "statement-nov.pdf",
      "fingerprint": "sha256:e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2",
      "expected_type": "bank_statement",
      "detected_type": "bank_statement",
      "time_model": "periodic",
      "duration_applicable": true,
      "identification": "fresh",
      "verdict": "invalid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "consistent", "passed": true },
        { "check": "recent_enough", "passed": true },
        { "check": "period_covered", "passed": false, "detail": "missing 2026-10-01 to 2026-10-31" }
      ],
      "reasons": ["period_not_covered"],
      "review_comment": null
    }
  ],
  "duration": {
    "applies_to_type": "bank_statement",
    "required_months": 3,
    "covered_from": "2026-11-01",
    "covered_to": "2026-11-30",
    "gaps": [{ "from": "2026-10-01", "to": "2026-10-31" }],
    "passed": false
  }
}
```

### S3: duration given, no periodic document

```json
{
  "overall": "valid",
  "summary": "1 document uploaded. PAN card valid. The 3-month duration was not applicable: no uploaded document covers a period. Approved.",
  "documents": [
    {
      "file": "pan-card.pdf",
      "fingerprint": "sha256:3f1c9a0b7d2e4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8b0d1f3a",
      "expected_type": "pan_card",
      "detected_type": "pan_card",
      "time_model": "lifetime",
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "valid",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": true },
        { "check": "required_fields", "passed": true },
        { "check": "format", "passed": true },
        { "check": "consistent", "passed": true }
      ],
      "reasons": [],
      "review_comment": null
    }
  ],
  "duration": { "applicable": false }
}
```

### needs_review: a field cannot be read

```json
{
  "overall": "needs_review",
  "summary": "1 document uploaded. State pharmacy licence could not be decided: the expiry date is not readable. Needs review.",
  "documents": [
    {
      "file": "licence-scan.jpg",
      "fingerprint": "sha256:d9f2a4c6e8b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7",
      "expected_type": "state_pharmacy_license",
      "detected_type": "state_pharmacy_license",
      "time_model": "expiring",
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "needs_review",
      "checks": [
        { "check": "type_match", "passed": true },
        { "check": "legible", "passed": null, "detail": "the expiry date is covered by a dark band" },
        { "check": "required_fields", "passed": true },
        { "check": "not_expired", "passed": null, "detail": "no expiry date to check" }
      ],
      "reasons": [],
      "review_comment": "Check the expiry date on the original licence. The scan has a dark band over the date line, so it cannot be confirmed that the licence is in date."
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
      "fingerprint": "sha256:b0d1f3a3f1c9a0b9b2d4f6a8c0e1b3d5f7a9c2e4b6d8f0a1c3e5b7d9f2a4c6e8",
      "expected_type": null,
      "detected_type": null,
      "time_model": null,
      "duration_applicable": false,
      "identification": "fresh",
      "verdict": "needs_review",
      "checks": [
        { "check": "type_identified", "passed": null, "detail": "looks like a utility bill, which the catalog does not hold" }
      ],
      "reasons": [],
      "review_comment": "Decide whether this document is acceptable. It appears to be a utility bill, and the catalog has no rules for that type."
    }
  ]
}
```
