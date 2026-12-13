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

1. If the customer is an existing customer with more than 1 owner, ask for a Full application.
2. If the customer is an existing customer, ask for None.
3. If the number of owners is 1, ask for a Short form.
4. Otherwise, ask for a Full application.

## Examples

| Example              | Existing customer | Number of owners | Credit application |
| -------------------- | ----------------- | ---------------- | ------------------ |
| Existing, one owner  | Yes               | 1                | None               |
| Existing, two owners | Yes               | 2                | Full application   |
| New, one owner       | No                | 1                | Short form         |
| New, three owners    | No                | 3                | Full application   |

## Notes

Sample data: the owner bands and application names are placeholders.
