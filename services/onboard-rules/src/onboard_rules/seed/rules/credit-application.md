---
id: credit-application
name: Credit application by number of owners
kind: decision rule
owner: Credit
version: 1
effective: 2026-01-01
uses: [existing_customer, number_of_owners]
produces: [credit_application]
---

## What It Does

Decides which credit application a customer is asked to complete, based on whether they already have an account and how many owners they have.

## Rule

1. If existing_customer is yes and number_of_owners is above 1, then set credit_application to Full application.
2. If existing_customer is yes, then set credit_application to None.
3. If number_of_owners is 1, then set credit_application to Short form.
4. Otherwise, set credit_application to Full application.

## Examples

| Example | Existing customer | Number of owners | Credit application |
| --- | --- | --- | --- |
| Existing, one owner | Yes | 1 | None |
| Existing, two owners | Yes | 2 | Full application |
| New, one owner | No | 1 | Short form |
| New, three owners | No | 3 | Full application |

## Notes

Sample data: the owner bands and application names are placeholders.
