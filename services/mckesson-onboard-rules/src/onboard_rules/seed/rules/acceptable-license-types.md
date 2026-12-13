---
id: acceptable-license-types
name: Acceptable license types
kind: data validation
owner: Regulatory
version: 1
effective: 2026-01-01
source: MDM Provider Account State Licensing Rules
source-version: 10/27/2026
uses: [license_state, license_type, autonomous_practice_aprn, collaborative_agreement]
produces: [license_acceptable]
---

## What It Does

Decides whether a license type is acceptable in the license state.

## Rule

1. If the license type is MD or DO and the license state is any of the 50 states or the District of Columbia, the license is acceptable.
2. If the license state is Florida and the license type is Nurse practitioner and Autonomous Practice APRN is yes, the license is acceptable.
3. If the license state is Florida and the license type is Nurse practitioner and the collaborative-practice agreement at same location is yes, the license is acceptable.
4. If the license state is Florida and the license type is Nurse practitioner, the license is not acceptable.
5. If the license state is Montana or Ohio and the license type is APRN, the license is acceptable.
6. If the license state is Montana or Ohio and the license type is RN or LPN, the license is not acceptable.

## Examples

| Example                             | License state | License type       | Autonomous Practice APRN | Collaborative-practice agreement at same location | License acceptable |
| ----------------------------------- | ------------- | ------------------ | ------------------------ | ------------------------------------------------- | ------------------ |
| MD in Texas                         | Texas         | MD                 | No                       | No                                                | Yes                |
| Florida NP, autonomous practice     | Florida       | Nurse practitioner | Yes                      | No                                                | Yes                |
| Florida NP, collaborative agreement | Florida       | Nurse practitioner | No                       | Yes                                               | Yes                |
| Florida NP, neither                 | Florida       | Nurse practitioner | No                       | No                                                | No                 |
| RN in Montana                       | Montana       | RN                 | No                       | No                                                | No                 |
| APRN in Montana                     | Montana       | APRN               | No                       | No                                                | Yes                |
| LPN in Ohio                         | Ohio          | LPN                | No                       | No                                                | No                 |

## Notes

Copied from the MDM Provider Account State Licensing Rules document, shared 10/27/2026. Read-only here.

Gaps in the source: Puerto Rico is in an address group, but the document only authorizes MD and DO licenses in the 50 states and the District of Columbia. This rule does not cover Puerto Rico.

The document uses nurse practitioner and APRN loosely: a Florida nurse practitioner with an APRN certification, Utah nurse practitioners, and Ohio and Montana APRNs. The catalog keeps both license types and this rule uses the term the source uses for each state. The two may overlap.
