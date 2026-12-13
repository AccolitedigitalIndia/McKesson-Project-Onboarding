---
id: license-address-check
name: License address check
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, address_group, license_type, address_matches_license, address_matches_physician_license, address_matches_dea, address_on_state_site, approved_attestation]
produces: [address_check_result]
lists: [state-address-groups]
---

## What It Does

Checks the account address against the license. The address group of the license state, from the State address groups list, decides how strict the check is.

## Rule

1. If the license type is Facility and the account address matches license address is yes, the address check result is Match.
2. If the license type is Facility, the address check result is Blocked.
3. If the address group is E, the address check result is Not required.
4. If the address group is A and the account address matches license address is yes, the address check result is Match.
5. If the address group is A and approved attestation on file is yes, the address check result is Attestation accepted.
6. If the address group is A, the address check result is Blocked.
7. If the address group is B and the account address matches physician license address is yes, or the account address matches DEA address is yes, the address check result is Match.
8. If the address group is B and approved attestation on file is yes, the address check result is Attestation accepted.
9. If the address group is B, the address check result is Blocked.
10. If the address group is C and the license state is Florida and the account address on state site is yes, the address check result is Match.
11. If the address group is C and the license state is Florida, the address check result is Blocked.
12. If the address group is C and the account address matches license address is yes, the address check result is Match.
13. If the address group is C, the address check result is Blocked.

## Examples

| Example                                       | License state | License type       | Address group | Account address matches license address | Account address matches physician license address | Account address matches DEA address | Account address on state site | Approved attestation on file | Address check result |
| --------------------------------------------- | ------------- | ------------------ | ------------- | --------------------------------------- | ------------------------------------------------- | ----------------------------------- | ----------------------------- | ---------------------------- | -------------------- |
| Group A exact match                           | Texas         | MD                 | A             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group A attestation                           | Arizona       | MD                 | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Wisconsin practitioner attestation            | Wisconsin     | MD                 | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Wisconsin facility attestation does not count | Wisconsin     | Facility           | A             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Group B physician address                     | Maryland      | MD                 | B             | No                                      | Yes                                               | No                                  | No                            | No                           | Match                |
| Group B attestation                           | Virginia      | DO                 | B             | No                                      | No                                                | No                                  | No                            | Yes                          | Attestation accepted |
| Group C Florida on state site                 | Florida       | Nurse practitioner | C             | No                                      | No                                                | No                                  | Yes                           | No                           | Match                |
| Group C Florida not on state site             | Florida       | Nurse practitioner | C             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Group C exact match                           | North Dakota  | MD                 | C             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group C mismatch blocks                       | South Dakota  | DO                 | C             | No                                      | No                                                | No                                  | No                            | Yes                          | Blocked              |
| Ohio facility mismatch                        | Ohio          | Facility           | D             | No                                      | No                                                | No                                  | No                            | No                           | Blocked              |
| Group E practitioner                          | Georgia       | MD                 | E             | No                                      | No                                                | No                                  | No                            | No                           | Not required         |
| Group E facility match                        | Georgia       | Facility           | E             | Yes                                     | No                                                | No                                  | No                            | No                           | Match                |
| Group E facility mismatch                     | Georgia       | Facility           | E             | No                                      | No                                                | No                                  | No                            | No                           | Blocked              |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Gaps in the source, not filled by this rule: the document does not say which address rule applies to an Ohio practitioner license (address group D), so this rule gives no result for Ohio practitioners. It also does not say how an attestation is approved, so Approved attestation on file is taken as given. For Oklahoma, the document says the account address must be listed as the practitioner's Practice Address or Location; this copy treats Oklahoma as an exact match, which needs confirming.

Facility licenses always need an exact match, with no attestation option. Wisconsin's attestation applies to practitioner licenses only.
