# Workflow: Classify Customer Archetype

This workflow resolves the customer archetype for intake when the deterministic
classifier in `app/rules/archetype_classifier.py` cannot decide with confidence.
The deterministic layer runs first; Claude is called only when signals are
ambiguous, conflicting, or absent.

The five archetypes:

- **healthcare_network** — multi-site integrated delivery networks (IDNs) and
  hospital systems. Typically carry NPI, GLN, and HIN. May also hold DEA at
  the pharmacy-site level.
- **gpo** — group purchasing organizations. Typically carry GLN and HIN but
  do not themselves dispense or prescribe (no DEA, no clinical NPI).
- **independent_pharmacy** — single-site retail or specialty pharmacies.
  Characterized by DEA + state pharmacy license + NPI. Rarely have GLN or HIN.
- **ltc_facility** — long-term care, skilled nursing, and assisted living
  facilities. Hold NPI and state facility license. Specialty or legal-name
  text often includes "nursing", "long-term", "skilled", or "LTC".
- **other** — residual: durable medical equipment (DME), physician offices
  outside the above, veterinary suppliers. Use when the profile does not fit
  the four clinical archetypes.

## Required Fields

- legal_name

## Validation Rules

(None — classification is identifier-presence-based; no format checks apply.)

## Exceptions

### ambiguous_archetype

The deterministic classifier could not resolve the archetype. You are given
a `<runtime_fields>` view that contains:

- `identifiers_present` — a sorted list of regulatory identifier field names
  the customer provided (subset of `dea`, `npi`, `gln`, `hin`,
  `state_license_number`, `tax_id`). **The actual values are never sent to
  you** — they are PII or compliance-sensitive and not archetype signals
  on their own.
- `legal_name`, `specialty`, `practice_type_hint`, `free_text_description`
  — textual fields passed through verbatim when present.

`<runtime_metadata>` includes the deterministic result and the candidate
set it already considered.

Decide between two outcomes:

1. **Commit** via `commit_archetype` when the signals unambiguously point to
   one archetype. Cite the decisive signals in `reasoning` (e.g., "DEA + state
   license + NPI present, no GLN/HIN → independent pharmacy"). Use confidence
   `high` when multiple signals agree, `medium` when one strong signal does
   most of the work, `low` only when you are leaning but not certain.
2. **Ask** via `request_clarification` when the user genuinely needs to
   choose — for example, the legal name mentions "network" but only a single
   NPI is provided, or specialty text is generic ("medical supplies") and no
   regulatory identifiers differentiate the candidates. Use a plain,
   non-technical question, and offer the candidate archetype ids as
   `candidate_values` (the five enum values above).

Never invent identifiers that were not provided. If the profile is effectively
empty (no identifiers, no hints, no free text), ask rather than guess.
