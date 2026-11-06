---
id: ohio-tddd
name: Ohio TDDD
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, tddd_license_on_file, tddd_address_matches, tddd_supervisor_is_account_physician, tddd_exemption_signed, tddd_exemption_date, evaluation_date]
produces: [tddd_requirement_met]
---

## What It Does

Checks that every Ohio account has a Terminal Distributor of Dangerous Drugs (TDDD) license with a matching address and supervising physician, or a valid exemption.

## Rule

1. If the license state is not Ohio, the TDDD requirement met is yes.
2. If the TDDD license on file is yes and the TDDD address matches account is yes and the TDDD supervisor is account physician is yes, the TDDD requirement met is yes.
3. If the TDDD exemption signed by license holder is yes and the TDDD exemption signature date is within one year before the evaluation date, the TDDD requirement met is yes.
4. Otherwise, the TDDD requirement met is no.

## Examples

| Example                           | License state | TDDD license on file | TDDD address matches account | TDDD supervisor is account physician | TDDD exemption signed by license holder | TDDD exemption signature date | Evaluation date | TDDD requirement met |
| --------------------------------- | ------------- | -------------------- | ---------------------------- | ------------------------------------ | --------------------------------------- | ----------------------------- | --------------- | -------------------- |
| Not Ohio                          | Texas         | No                   | No                           | No                                   | No                                      |                               | 2026-12-15      | Yes                  |
| Ohio with a good license          | Ohio          | Yes                  | Yes                          | Yes                                  | No                                      |                               | 2026-12-15      | Yes                  |
| Ohio license, wrong supervisor    | Ohio          | Yes                  | Yes                          | No                                   | No                                      |                               | 2026-12-15      | No                   |
| Exemption signed 11 months before | Ohio          | No                   | No                           | No                                   | Yes                                     | 2026-01-15                    | 2026-12-15      | Yes                  |
| Exemption signed 13 months before | Ohio          | No                   | No                           | No                                   | Yes                                     | 2025-11-15                    | 2026-12-15      | No                   |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

An exemption form must be signed by the license holder and is valid for one year from the signature date. Whether the supervising physician matches comes from an outside lookup; where it comes from is a question for the build.

Ohio APRN licenses can be used, but the source records no controlled-substance authorization for APRNs.
