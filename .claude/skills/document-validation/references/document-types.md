# Document type catalog

Catalog version: `2026-12-11.1`

**Status: proposed, pending confirmation by Credit.** Source: the OnBoard Credit Document
Criteria checklist of 2026-12-10 (14 documents). The limits marked *proposed* below are not in
the checklist and wait for Credit.

Change the version on **any** change to a rule in this file (date of the change, then a counter).
`ledger.py` reads it: an entry written under another version is validated again in full.
`scripts/catalog.py` reads the two tables below, so keep their columns and the backticks.

A document that matches no type here is `needs_review`, never a guess at the nearest type.

## Requirements

A document is uploaded for a requirement. "or" separates alternatives; "+" means both together.

| Requirement | Met by | Rule |
|-------------|--------|------|
| `bank_account_verification` | `bank_letter` or `voided_check` | One valid document per bank account paying McKesson. The bank letter is preferred. Own-bank-account paths only. |
| `evidence_of_available_capital` | `business_bank_statement` or `line_of_credit_letter` or `credit_agreement` or `personal_bank_statement` or `brokerage_statement` | At least one valid option. The business bank statement is preferred. More than one file is allowed. |
| `financial_projections` | `financial_projections` | One valid document covering 12 months. |
| `buy_sell_agreement` | `buy_sell_agreement` or `letter_of_intent` | One valid document. A letter of intent is an exception, accepted only while the transaction has not closed: say so in `detail`. |
| `wholesaler_statements` | `wholesaler_statement` | Valid statements covering the 3 most recent months. |
| `financial_statements` | `financial_statement_pnl` + `financial_statement_balance_sheet` or `corporate_tax_return` | Two most recent fiscal years (or since opening) of both the P&L and the balance sheet, or of the tax return in their place. A P&L alone, or a balance sheet alone, does not meet it. |

## Types

| Type | Time model | Period | Requirement |
|------|------------|--------|-------------|
| `bank_letter` | `dated` | document date within 90 days | `bank_account_verification` |
| `voided_check` | `lifetime` | none | `bank_account_verification` |
| `business_bank_statement` | `periodic` | 1 most recent full month | `evidence_of_available_capital` |
| `line_of_credit_letter` | `dated` | document date within 90 days | `evidence_of_available_capital` |
| `credit_agreement` | `lifetime` | none | `evidence_of_available_capital` |
| `personal_bank_statement` | `periodic` | 1 most recent full month | `evidence_of_available_capital` |
| `brokerage_statement` | `periodic` | statement date within 100 days | `evidence_of_available_capital` |
| `financial_projections` | `forward` | 12 projected months | `financial_projections` |
| `buy_sell_agreement` | `lifetime` | none | `buy_sell_agreement` |
| `letter_of_intent` | `lifetime` | none | `buy_sell_agreement` |
| `wholesaler_statement` | `periodic` | 3 most recent full months | `wholesaler_statements` |
| `financial_statement_pnl` | `annual` | 2 most recent fiscal years | `financial_statements` |
| `financial_statement_balance_sheet` | `annual` | 2 most recent fiscal years | `financial_statements` |
| `corporate_tax_return` | `annual` | 2 most recent fiscal years | `financial_statements` |

## Time models

The time model alone decides which time checks a document gets. Run them through
`check_dates.py`, never in your head. Add `--today D` when a validation date was given.

| Time model | Check | Command |
|------------|-------|---------|
| `lifetime` | none | none |
| `dated` | `recent_enough` | `check_dates.py document-date --date D --max-age-days 90` |
| `periodic` | `period_covered`, across all documents of the type | `check_dates.py months --months N --period START:END [--period ...]` |
| `periodic` (brokerage only) | `recent_enough` | `check_dates.py recency --period-end D --max-age-days 100` |
| `annual` | `years_covered`, across all documents of the type | `check_dates.py fiscal-years --year-end D [--year-end ...] [--fiscal-year-end MM-DD] [--open-date D]` |
| `forward` | `projection_covered` | `check_dates.py projection --range YYYY-MM:YYYY-MM --application-date D` (or `--month YYYY-MM` per month shown) |

How to read the script's answer:

- `passed: true` or `false`: record it. A failed check is `invalid`; use the reason code the
  type's section gives (`too_old`, `period_not_covered`).
- `passed: null`: the script could not decide (a statement cycle that does not follow calendar
  months, a business with no full fiscal year yet). The check is undecided: `needs_review`, and
  put the script's `detail` in the comment.

*Proposed limits:* a letter is old after 90 days; "most recent full month" is the last full
calendar month, and in the first 10 days of a month the month before is also accepted; a
brokerage statement is stale after 100 days; projections start within 3 months of the application
date; in the first 90 days after a fiscal year end the two years before it are also accepted.

## Checks every type gets

| Check | Passes when | Fails (`invalid`, reason) | Cannot be decided (`needs_review`) |
|-------|-------------|---------------------------|-------------------------------------|
| `type_match` (requirement or type stated) | The detected type is accepted for it | It is not: `type_mismatch` | n/a |
| `legible` | Every required field can be read with confidence | n/a | Blurred, dark, cropped or covered so that a required field cannot be read |
| `required_content` | Every required field of the type is present | A required field is plainly absent from a readable document: `missing_field` | A field is partly hidden or cut off |
| `complete_pages` (multi-page types) | The page numbering shows every page is there | Pages are plainly missing ("Page 1 of 4" and one page): `missing_pages` | No page numbering, and the document seems to stop early |
| `consistent` | Details agree with each other (dates in order, totals add up) | A plain contradiction between clearly read values: `inconsistent` | Signs of editing: mixed fonts in one field, misaligned or pasted-looking text, an overwritten value |

When `type_match` fails, stop: report it with the detected type and run no other check.

**Look-alikes.** Each section names documents that are often uploaded in its place. When a
requirement or type was stated and the upload is one of those, it is `invalid` with
`type_mismatch`, `detected_type` is `null` and the `type_match` detail says what the document is
("a deposit slip"). With nothing stated, a look-alike is simply a type not in the catalog:
`needs_review`.

## Checks against the application

These compare the document with the application context. Each section lists the facts it needs.

| Check | Compares | Fails with |
|-------|----------|-----------|
| `holder_match` | The account holder, borrower, party or entity on the document, with the applicant (legal name or DBA), a listed related entity, or a listed owner, as the section says | `name_mismatch`, or `not_listed_owner` where the section asks for an owner |
| `account_match` | The routing number and the account number (or its last 4) on the document, with the typed bank details | `account_mismatch` |

Rules:

- **A fact that was not given cannot be assumed.** If a check needs a fact the context does not
  hold, the check is undecided (`"passed": null`), the document is `needs_review`, and the
  comment names the missing fact ("applicant legal name not provided"). Never `valid`.
- Compare names after normalising case, punctuation, spacing and company suffixes (LLC, L.L.C.,
  Inc., Corp., Co., Ltd., PC, PLLC). "Patel Ophthalmology, L.L.C." matches "PATEL OPHTHALMOLOGY
  LLC".
- A clearly different name fails. A near match is undecided: an abbreviation, a missing middle
  initial, a trading name that was not given as the DBA, a person's name where the document says
  "Dr." or "MD".
- For `account_match`, compare every typed bank account. One match passes. Where the document
  shows only the last 4, compare the last 4.
- Never write the names or numbers themselves into the result: say "the account holder does not
  match the applicant", not who they are.

---

## `bank_letter`: Bank letter confirming the business account

- **How to recognise it:** a letter on a bank's letterhead, addressed to the customer or "to whom
  it may concern", confirming that a named holder has an account, with the routing and account
  numbers. Signed by a bank officer or stamped.
- **Required content:** bank letterhead; account holder name; routing number; account number (or
  its last 4); a date; a signature or stamp of the bank.
- **Checks:** `required_content`, `document_dated`, `signed`, `account_kind` (a business account),
  `holder_match` (applicant legal name or DBA), `account_match`, `recent_enough`.
- **Time model:** `dated`. `document-date --max-age-days 90` on the letter date.
- **Context needed:** applicant legal name, DBA, typed bank details.
- **Invalid when:** personal account (`personal_account`); holder is not the applicant
  (`name_mismatch`); no account number (`missing_field`); no date (`undated`: `document_dated`
  fails and `recent_enough` is left out); older than 90 days (`too_old`); routing or last 4 differ
  from the typed details (`account_mismatch`); not signed or stamped (`not_signed`).
- **Needs review when:** no letterhead, so it cannot be told the bank issued it; the account kind
  is not stated; signs of editing.
- **Ledger:** `--document-date`. `--document-number` is the account number only when printed in
  full.

## `voided_check`: Voided check

- **How to recognise it:** an image of a bank check: holder name and address top left, check
  number, bank name, the MICR line of routing and account numbers at the bottom, and the word
  VOID written or stamped across it.
- **Required content:** account holder name; routing number; account number; the VOID marking;
  the whole check in view.
- **Checks:** `required_content`, `voided`, `account_kind` (a business account), `holder_match`
  (applicant legal name or DBA), `account_match`.
- **Time model:** `lifetime`.
- **Context needed:** applicant legal name, DBA, typed bank details.
- **Look-alikes:** a deposit slip; a counter or starter check with no printed holder name.
- **Invalid when:** not marked VOID (`not_voided`); a personal check (`personal_account`); holder
  is not the applicant (`name_mismatch`); numbers differ from the typed details
  (`account_mismatch`).
- **Needs review when:** a phone photo too blurred or dark to read the numbers; the check is cut
  off; signs of editing.
- **Ledger:** `--document-number` is the account number when the full MICR line is readable.

## `business_bank_statement`: Business bank statement

- **How to recognise it:** a statement from a bank or credit union for a business checking or
  savings account: bank name, the business as holder, account number (often masked), a statement
  period, opening and closing balances, transactions.
- **Required content:** bank name; account holder; account number (full or masked); statement
  period start and end; closing balance.
- **Checks:** `required_content`, `account_kind` (a business account), `holder_match` (applicant
  legal name, DBA, or a listed related entity), `complete_pages`, `consistent`, `period_covered`.
- **Time model:** `periodic`. `months --months 1` with the periods of every business bank
  statement in the upload.
- **Context needed:** applicant legal name, DBA, related entities.
- **Invalid when:** a personal account (`personal_account`); a different entity
  (`name_mismatch`); pages missing (`missing_pages`); the period is stale (`too_old`) or does not
  cover the most recent full month (`period_not_covered`).
- **Needs review when:** the period dates cannot be read; a transaction list or screenshot with
  no statement period; the script answers `passed: null`; signs of editing.
- **Not judged:** whether the balance covers the first month of expected purchases. That is a
  credit decision. Do not report balances.
- **Ledger:** `--period-start`, `--period-end`.

## `line_of_credit_letter`: Available line of credit, bank letter

- **How to recognise it:** a letter from a bank or lender confirming a line of credit or business
  loan of a named borrower, with the credit limit and the available balance.
- **Required content:** issuing bank or lender; borrower (account holder) name; credit limit;
  available balance; a date; the status of the line.
- **Checks:** `required_content`, `document_dated`, `holder_match` (applicant legal name or DBA),
  `line_active`, `recent_enough`.
- **Time model:** `dated`. `document-date --max-age-days 90`.
- **Context needed:** applicant legal name, DBA.
- **Invalid when:** no available balance shown (`missing_field`); the line is expired, closed,
  frozen or suspended, or its maturity date has passed (`inactive_line`); the borrower is not the
  applicant (`name_mismatch`); no date (`undated`); older than 90 days (`too_old`).
- **Needs review when:** the issuer is not clearly a bank or lender; the status of the line is
  not stated; signs of editing.
- **Ledger:** `--document-date`.

## `credit_agreement`: Available line of credit, credit agreement

- **How to recognise it:** a loan or credit agreement between a lender and a borrower: parties,
  commitment or credit limit, terms, numbered pages, a signature page.
- **Required content:** lender; borrower; credit limit; every page; signatures of all parties.
- **Checks:** `required_content`, `holder_match` (the borrower is the applicant), `signed`,
  `complete_pages`, `available_balance_shown`.
- **Time model:** `lifetime`.
- **Context needed:** applicant legal name, DBA.
- **Invalid when:** unsigned or not signed by every party (`not_signed`); pages missing
  (`missing_pages`); the borrower is not the applicant (`name_mismatch`).
- **Needs review when:** **open question with Credit:** the agreement shows the limit but not the
  available balance. Record `available_balance_shown` as undecided and put the question in the
  comment: "Credit has not decided whether a credit agreement that shows the limit but no
  available balance is enough."
- **Ledger:** `--document-date` is the agreement date, when printed.

## `personal_bank_statement`: Owner's personal bank statement

- **How to recognise it:** a bank statement for a personal checking or savings account, held by a
  person, not a business.
- **Required content:** bank name; account holder; account number (full or masked); statement
  period; closing balance.
- **Checks:** `required_content`, `account_kind` (a personal account), `holder_match` (an owner
  listed on the application), `complete_pages`, `consistent`, `period_covered`.
- **Time model:** `periodic`. `months --months 1` with the periods of every personal bank
  statement of that owner in the upload.
- **Context needed:** owners.
- **Invalid when:** the holder is not a listed owner (`not_listed_owner`); stale (`too_old`) or
  not the most recent full month (`period_not_covered`); pages missing (`missing_pages`). A
  business account uploaded where a personal statement was stated is a `type_mismatch` (detected
  `business_bank_statement`).
- **Needs review when:** a joint account where one holder is a listed owner; the period cannot be
  read; the script answers `passed: null`; signs of editing.
- **Ledger:** `--period-start`, `--period-end`.

## `brokerage_statement`: Brokerage or investment account statement

- **How to recognise it:** a statement from a broker or fund company for a stock, bond, mutual
  fund or other investment account: holdings, market value, a statement date or period.
- **Required content:** institution; account holder name; current balance (total account value);
  statement date; the account type.
- **Checks:** `required_content`, `holder_match` (a listed owner or the applicant),
  `account_kind` (not a retirement plan), `complete_pages`, `recent_enough`.
- **Time model:** `periodic`, most recent statement. `recency --period-end D --max-age-days 100`
  on the statement date (or the end of its period). No `period_covered` check.
- **Context needed:** applicant legal name, owners.
- **Invalid when:** a 401K or other employer plan statement (`excluded_account`); no balance
  shown (`missing_field`); the holder is neither a listed owner nor the applicant
  (`not_listed_owner`); stale (`too_old`).
- **Needs review when:** **open question with Credit:** an IRA (traditional, Roth, SEP).
  Record `account_kind` as undecided and put the question in the comment: "Credit has not decided
  whether IRA statements are accepted." Also: the account type is not stated; signs of editing.
- **Ledger:** `--period-end` is the statement date.

## `financial_projections`: Financial projections, one year

- **How to recognise it:** a forward-looking forecast by month: columns of months, rows for
  revenue, cost of goods, operating expenses and net income. PDF, Excel or CSV (read a
  spreadsheet with `read_sheet.py`). It need not be audited.
- **Required content:** the entity or location it is for; 12 months, each shown on its own (not
  an annual total); all four lines: revenue, cost of goods, operating expenses, net income.
- **Checks:** `required_content`, `holder_match` (the entity or location is the applicant's),
  `forward_looking`, `projection_covered`.
- **Time model:** `forward`. `projection` with the months shown and `--application-date`.
- **Context needed:** applicant legal name, DBA, application date.
- **Invalid when:** an annual total only, or a line missing, or no entity named
  (`missing_field`); fewer than 12 months (`period_not_covered`); the months are in the past, so
  it is historical and not a projection (`period_not_covered` from the script, reason
  `not_near_application_date`). Actual past results uploaded as projections are a `type_mismatch`
  (detected `financial_statement_pnl`).
- **Needs review when:** no application date given; the months are not labelled with a year; the
  entity is a location that cannot be tied to the applicant.
- **Ledger:** `--period-start`, `--period-end` of the projected months.

## `buy_sell_agreement`: Buy-sell agreement

- **How to recognise it:** a purchase or sale agreement for a business or its assets: buyer and
  seller, the business or location transferred, purchase price, assets included, liabilities,
  signature page.
- **Required content:** the parties; the location or business acquired; price; assets;
  liabilities; every page; signatures of all parties.
- **Checks:** `required_content`, `holder_match` (the applicant is the buyer, and the location is
  the one being acquired), `signed`, `complete_pages`.
- **Time model:** `lifetime`.
- **Context needed:** applicant legal name, DBA, acquisition location.
- **Invalid when:** an unsigned draft, or a signature missing (`not_signed`); pages or the
  signature page missing (`missing_pages`); the parties do not include the applicant as buyer, or
  the location differs (`name_mismatch`); price, assets or liabilities absent (`missing_field`).
- **Needs review when:** marked "draft" yet signed; signs of editing.

## `letter_of_intent`: Signed letter of intent

An exception, accepted in place of the buy-sell agreement only while the transaction has not
closed.

- **How to recognise it:** a letter of intent or term sheet for an acquisition: the parties, the
  target, the proposed price and key terms, usually stated as non-binding, signed.
- **Required content:** the applicant and the location being acquired, by name; price; key terms;
  a date; signatures of the parties.
- **Checks:** `required_content`, `document_dated`, `holder_match` (the applicant and the
  location), `signed`, `transaction_open`.
- **Time model:** `lifetime`.
- **Context needed:** applicant legal name, DBA, acquisition location, whether the transaction
  has closed.
- **Invalid when:** unsigned (`not_signed`); the parties are not named (`missing_field`); the
  parties are not the applicant and the location (`name_mismatch`); the transaction has already
  closed, so the buy-sell agreement is required (`transaction_closed`).
- **Needs review when:** whether the transaction has closed was not given; signed by one party
  only.
- **Ledger:** `--document-date`.

## `wholesaler_statement`: Wholesaler account statement

- **How to recognise it:** an account statement from a pharmaceutical wholesaler or distributor:
  the customer account, a statement period, purchases or invoices billed, payments received, and
  a balance.
- **Required content:** the wholesaler; account holder; statement period; purchases; payments.
- **Checks:** `required_content`, `holder_match` (applicant legal name or DBA), `period_covered`.
- **Time model:** `periodic`. `months --months 3` with the periods of every wholesaler statement
  in the upload.
- **Context needed:** applicant legal name, DBA.
- **Look-alikes:** single invoices or packing slips with no statement period.
- **Invalid when:** a different account holder (`name_mismatch`); fewer than 3 months, or months
  that are not consecutive (`period_not_covered`); stale months (`too_old`); payments not shown
  (`missing_field`).
- **Needs review when:** the issuer is not clearly a wholesaler; the period cannot be read; the
  script answers `passed: null`.
- **Ledger:** `--period-start`, `--period-end`.

## `financial_statement_pnl`: Financial statement, profit and loss

One half of the financial statements requirement. The balance sheet is the other half.

- **How to recognise it:** an income statement (profit and loss) of a business for a fiscal year:
  revenue, cost of goods sold, expenses, net income, and the period it covers.
- **Required content:** the entity; the period (a full fiscal year); revenue, expenses, net
  income.
- **Checks:** `required_content`, `holder_match` (the applicant legal entity), `full_year`,
  `complete_pages`, `consistent` (the totals add up), `years_covered`.
- **Time model:** `annual`. `fiscal-years` with the year-end date of every P&L in the upload. A
  statement covering two years gives two year-end dates.
- **Context needed:** applicant legal name, business open date, fiscal year end.
- **Invalid when:** wrong entity (`name_mismatch`); an interim period only, less than a full
  fiscal year (`period_not_covered`; leave it out of `fiscal-years`); one year for a business of
  two or more years (`period_not_covered`); totals that do not add up (`inconsistent`).
- **Needs review when:** the period is not labelled; the business opened less than a full fiscal
  year ago (the script answers `passed: null`); the open date was not given and only one year is
  shown.
- **Ledger:** `--fiscal-year-end` is the year-end date of the statement.

## `financial_statement_balance_sheet`: Financial statement, balance sheet

One half of the financial statements requirement. The P&L is the other half.

- **How to recognise it:** a balance sheet of a business as of a date: assets, liabilities,
  equity.
- **Required content:** the entity; the "as of" date; assets, liabilities and equity.
- **Checks:** `required_content`, `holder_match` (the applicant legal entity), `full_year` (as of
  a fiscal year end), `complete_pages`, `consistent` (assets equal liabilities plus equity),
  `years_covered`.
- **Time model:** `annual`. `fiscal-years` with the "as of" date of every balance sheet in the
  upload.
- **Context needed:** applicant legal name, business open date, fiscal year end.
- **Invalid when:** wrong entity (`name_mismatch`); no period or date labelled (`missing_field`);
  as of an interim date only (`period_not_covered`; leave it out of `fiscal-years`); one year for
  a business of two or more years (`period_not_covered`); assets do not equal liabilities plus
  equity (`inconsistent`).
- **Needs review when:** the business opened less than a full fiscal year ago; the open date was
  not given and only one year is shown.
- **Ledger:** `--fiscal-year-end` is the "as of" date.

## `corporate_tax_return`: Corporate tax return

Accepted in place of the P&L and the balance sheet.

- **How to recognise it:** a business income tax return: IRS Form 1120, 1120-S or 1065 (or the
  state equivalent), with the tax year, the entity name and EIN, and its schedules.
- **Required content:** the form and tax year; the entity; every page and schedule the form
  lists.
- **Checks:** `required_content`, `holder_match` (the applicant business entity),
  `complete_pages` (pages and schedules), `years_covered`.
- **Time model:** `annual`. `fiscal-years` with the tax year end of every return in the upload.
- **Context needed:** applicant legal name, business open date.
- **Look-alikes:** a personal return (Form 1040).
- **Invalid when:** not the applicant's entity (`name_mismatch`); schedules or pages missing
  (`missing_pages`); one year only for a business of two or more years (`period_not_covered`).
- **Needs review when:** an extension or a draft marked "not filed"; the tax year cannot be read.
- **Privacy:** a return holds SSNs and EINs. Never copy one into the result, the ledger or a
  temporary file. Leave `--document-number` out.
- **Ledger:** `--fiscal-year-end` is the tax year end.

---

## Adding a type

Add its row to the Types table (and to the "Met by" column of its requirement), add one section
with the same headings, and change the catalog version. The time model is required: it alone
decides which time checks run.
