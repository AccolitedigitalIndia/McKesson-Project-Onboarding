# Workflow: Verify Customer Data

This workflow validates the customer's regulatory identity before advancing to
requirements configuration. It applies to all archetypes (healthcare network,
GPO, independent pharmacy, LTC facility, and other) with archetype-specific
field requirements determined at runtime.

## Required Fields

- legal_name
- dba (optional — only if different from legal_name)
- tax_id
- address_line_1
- address_line_2 (optional)
- city
- state
- zip
- phone
- email
- npi (when archetype in [independent_pharmacy, ltc_facility, healthcare_network])
- dea (when archetype is independent_pharmacy)
- state_license_number (when archetype in [independent_pharmacy, ltc_facility])
- state_license_expiry (when state_license_number is present)
- gln (when archetype in [healthcare_network, gpo])
- hin (when archetype in [healthcare_network, gpo])
- contact_first_name
- contact_last_name
- contact_title
- contact_phone
- contact_email

## Validation Rules

- tax_id: matches `\d{2}-\d{7}`
- npi: matches `\d{10}`
- dea: matches `[A-Z]{2}\d{7}`
- state_license_number: matches `[A-Z0-9-]{6,20}`
- state_license_expiry: matches `\d{4}-\d{2}-\d{2}`
- gln: matches `\d{13}`
- hin: matches `\d{9}`
- zip: matches `\d{5}(-\d{4})?`
- phone: matches `\+?\d{10,15}`
- contact_phone: matches `\+?\d{10,15}`
- email: matches `[^@\s]+@[^@\s]+\.[^@\s]+`
- contact_email: matches `[^@\s]+@[^@\s]+\.[^@\s]+`
- state: matches `[A-Z]{2}`

## Exceptions

### missing_required_field

Identify which required field is missing given the customer's archetype, and
propose concrete next steps for the user to obtain it. For each missing field,
briefly explain why it is required for that archetype and how the customer
typically acquires the information. If a field might be optional depending on
the specific business structure (e.g., DBA, address_line_2), reflect that in
can_defer. For regulatory identifiers (NPI, DEA, state license), never mark
can_defer true — these are compliance-critical.

### invalid_format

Explain the expected format plainly in terms a non-technical user would
understand. Suggest the closest likely correct value by inspecting the
provided input — for example, if a tax_id was entered without a dash, offer
the dashed version. If the user appears to have entered the wrong type of
identifier (e.g., NPI where DEA was expected), name the confusion and guide
them to the correct field. For state fields, normalize full state names to
two-letter codes. For phone numbers, normalize to E.164.

### ambiguous_archetype

The submitted customer profile could be classified as multiple archetypes.
Ask a clarifying question that would disambiguate (using request_clarification).
Offer the candidate archetypes as candidate_values. Consider the legal_name,
any provided practice details, and the regulatory identifiers present when
framing the question — for instance, a standalone pharmacy with no GLN/HIN
but with DEA and state license is very likely independent_pharmacy.

### cross_field_conflict

Two or more fields contradict each other (e.g., state license is from
California but address is in New York). Identify the specific conflict and
propose a resolution path. If one value is clearly a typo or stale entry,
suggest the likely correct value. If both are plausible (e.g., multi-state
operation), ask the user which is the primary site of business.

### data_quality_warning

The values parse validly but are suspicious (e.g., sequential or repeating
digits, placeholder text like "TBD" or "N/A", tax_id that matches known
test-data patterns). Flag the specific field and request the user confirm
or correct the value. Do not block onboarding for warnings — set can_defer
to true and provide a summary the reviewer can act on later.
