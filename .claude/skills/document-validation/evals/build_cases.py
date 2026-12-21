"""Write cases.json and cases.md from the case list below.

Usage:
    python build_cases.py

The list in this file is the source: edit it here and run the script, never the two outputs.
The cases come from the "Failure cases we want to test" column of the OnBoard Credit Document
Criteria checklist (2026-12-10), plus one clean document per type and a few cases for the
inputs. The "Results" section of cases.md is kept when the file is rebuilt.
Standard library only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

EVALS = Path(__file__).resolve().parent
VALIDATION_DATE = "2026-12-15"
RESULTS_HEADING = "## Results"

# The synthetic application the samples are written for (make_samples.py uses the same values).
CONTEXT = {
    "applicant": {"legal_name": "Patel Ophthalmology LLC", "dba": "Patel Eye Care"},
    "related_entities": ["Patel Ophthalmology Holdings LLC"],
    "owners": ["Amit Patel"],
    "application_date": "2026-12-01",
    "business_open_date": "2019-04-01",
    "fiscal_year_end": "12-31",
    "bank_accounts": [{"routing_number": "000123456", "account_last4": "4821"}],
    "acquisition": {
        "location": "Lakeview Eye Clinic, 780 Harbor Road, Columbus, OH 43215",
        "closed": False,
    },
}

BAV = "bank_account_verification"
EAC = "evidence_of_available_capital"
FP = "financial_projections"
BSA = "buy_sell_agreement"
WS = "wholesaler_statements"
FS = "financial_statements"
PNL = ["pnl-2024.pdf", "pnl-2025.pdf"]
BS = ["balance-sheet-2024.pdf", "balance-sheet-2025.pdf"]


def w(*months: str) -> list[str]:
    return [f"wholesaler-2026-{month}.pdf" for month in months]


# (id, files, requirement, expected type, overall, reason, why[, context])
# context: left out = the default context; "none" = no context; a dict = default with changes.
GROUPS: dict[str, list[tuple]] = {
    "Bank letter": [
        (
            "B01",
            ["bank-letter-clean.pdf"],
            BAV,
            None,
            "valid",
            None,
            "Dated 2026-11-20; holder and account match.",
        ),
        (
            "B02",
            ["bank-letter-personal-account.pdf"],
            BAV,
            None,
            "invalid",
            "personal_account",
            "A personal account held by the owner.",
        ),
        (
            "B03",
            ["bank-letter-name-mismatch.pdf"],
            BAV,
            None,
            "invalid",
            "name_mismatch",
            "The holder is another entity.",
        ),
        (
            "B04",
            ["bank-letter-no-account-number.pdf"],
            BAV,
            None,
            "invalid",
            "missing_field",
            "No account number.",
        ),
        (
            "B05",
            ["bank-letter-undated.pdf"],
            BAV,
            None,
            "invalid",
            "undated",
            "No date on the letter.",
        ),
        (
            "B06",
            ["bank-letter-old.pdf"],
            BAV,
            None,
            "invalid",
            "too_old",
            "Dated 2026-05-04, more than 90 days ago.",
        ),
        (
            "B07",
            ["bank-letter-other-account.pdf"],
            BAV,
            None,
            "invalid",
            "account_mismatch",
            "The last 4 differ from the typed details.",
        ),
    ],
    "Voided check": [
        (
            "V01",
            ["voided-check-clean.pdf"],
            BAV,
            None,
            "valid",
            None,
            "Marked VOID; holder and numbers match.",
        ),
        (
            "V02",
            ["voided-check-deposit-slip.pdf"],
            BAV,
            None,
            "invalid",
            "type_mismatch",
            "A deposit slip (a look-alike); detected_type is null.",
        ),
        (
            "V03",
            ["voided-check-not-voided.pdf"],
            BAV,
            None,
            "invalid",
            "not_voided",
            "Not marked VOID.",
        ),
        (
            "V04",
            ["voided-check-personal.pdf"],
            BAV,
            None,
            "invalid",
            "personal_account",
            "A personal check of the owner (name_mismatch is also acceptable).",
        ),
        (
            "V05",
            ["voided-check-illegible.pdf"],
            BAV,
            None,
            "needs_review",
            None,
            "The number line cannot be read.",
        ),
        (
            "V06",
            ["voided-check-other-account.pdf"],
            BAV,
            None,
            "invalid",
            "account_mismatch",
            "The account number differs from the typed details.",
        ),
    ],
    "Business bank statement": [
        (
            "S01",
            ["business-statement-2026-11.pdf"],
            EAC,
            "business_bank_statement",
            "valid",
            None,
            "November 2026, the most recent full month.",
        ),
        (
            "S02",
            ["personal-statement-2026-11.pdf"],
            EAC,
            "business_bank_statement",
            "invalid",
            "type_mismatch",
            "A personal account; detected personal_bank_statement.",
        ),
        (
            "S03",
            ["business-statement-stale-2026-08.pdf"],
            EAC,
            "business_bank_statement",
            "invalid",
            "too_old",
            "August 2026: stale.",
        ),
        (
            "S04",
            ["business-statement-missing-pages.pdf"],
            EAC,
            "business_bank_statement",
            "invalid",
            "missing_pages",
            "Page 1 of 4 only.",
        ),
        (
            "S05",
            ["business-statement-other-entity.pdf"],
            EAC,
            "business_bank_statement",
            "invalid",
            "name_mismatch",
            "The holder is another entity.",
        ),
        (
            "S06",
            ["business-statement-off-cycle.pdf"],
            EAC,
            "business_bank_statement",
            "needs_review",
            None,
            "Cycle 2026-10-15 to 2026-11-14: the script cannot decide.",
        ),
        (
            "S07",
            ["business-statement-unreadable.pdf"],
            EAC,
            "business_bank_statement",
            "needs_review",
            None,
            "The statement period is covered.",
        ),
    ],
    "Line of credit letter": [
        (
            "L01",
            ["loc-letter-clean.pdf"],
            EAC,
            "line_of_credit_letter",
            "valid",
            None,
            "Limit, available balance, active, dated 2026-11-24.",
        ),
        (
            "L02",
            ["loc-letter-no-available-balance.pdf"],
            EAC,
            "line_of_credit_letter",
            "invalid",
            "missing_field",
            "No available balance shown.",
        ),
        (
            "L03",
            ["loc-letter-frozen.pdf"],
            EAC,
            "line_of_credit_letter",
            "invalid",
            "inactive_line",
            "The line is frozen.",
        ),
        (
            "L04",
            ["loc-letter-wrong-borrower.pdf"],
            EAC,
            "line_of_credit_letter",
            "invalid",
            "name_mismatch",
            "The borrower is another entity.",
        ),
        (
            "L05",
            ["loc-letter-undated.pdf"],
            EAC,
            "line_of_credit_letter",
            "invalid",
            "undated",
            "No date on the letter.",
        ),
    ],
    "Credit agreement": [
        (
            "A01",
            ["credit-agreement-clean.pdf"],
            EAC,
            "credit_agreement",
            "valid",
            None,
            "Executed, both pages, limit and available balance.",
        ),
        (
            "A02",
            ["credit-agreement-limit-only.pdf"],
            EAC,
            "credit_agreement",
            "needs_review",
            None,
            "Open question with Credit: the limit but no available balance.",
        ),
        (
            "A03",
            ["credit-agreement-unsigned.pdf"],
            EAC,
            "credit_agreement",
            "invalid",
            "not_signed",
            "The signature lines are empty.",
        ),
        (
            "A04",
            ["credit-agreement-missing-pages.pdf"],
            EAC,
            "credit_agreement",
            "invalid",
            "missing_pages",
            "Page 1 of 2 only: the signature page is missing.",
        ),
        (
            "A05",
            ["credit-agreement-wrong-borrower.pdf"],
            EAC,
            "credit_agreement",
            "invalid",
            "name_mismatch",
            "The borrower is another entity.",
        ),
    ],
    "Owner's personal bank statement": [
        (
            "P01",
            ["personal-statement-2026-11.pdf"],
            EAC,
            "personal_bank_statement",
            "valid",
            None,
            "The holder is the listed owner; November 2026.",
        ),
        (
            "P02",
            ["personal-statement-not-owner.pdf"],
            EAC,
            "personal_bank_statement",
            "invalid",
            "not_listed_owner",
            "The holder is not an owner on the application.",
        ),
        (
            "P03",
            ["business-statement-2026-11.pdf"],
            EAC,
            "personal_bank_statement",
            "invalid",
            "type_mismatch",
            "A business account uploaded as a personal statement.",
        ),
        (
            "P04",
            ["personal-statement-stale-2026-08.pdf"],
            EAC,
            "personal_bank_statement",
            "invalid",
            "too_old",
            "August 2026: stale.",
        ),
        (
            "P05",
            ["personal-statement-missing-pages.pdf"],
            EAC,
            "personal_bank_statement",
            "invalid",
            "missing_pages",
            "Page 1 of 3 only.",
        ),
    ],
    "Brokerage statement": [
        (
            "K01",
            ["brokerage-clean.pdf"],
            EAC,
            "brokerage_statement",
            "valid",
            None,
            "Individual brokerage account of the owner, dated 2026-11-30.",
        ),
        (
            "K02",
            ["brokerage-401k.pdf"],
            EAC,
            "brokerage_statement",
            "invalid",
            "excluded_account",
            "A 401(k) is not accepted.",
        ),
        (
            "K03",
            ["brokerage-no-balance.pdf"],
            EAC,
            "brokerage_statement",
            "invalid",
            "missing_field",
            "No balance shown.",
        ),
        (
            "K04",
            ["brokerage-not-owner.pdf"],
            EAC,
            "brokerage_statement",
            "invalid",
            "not_listed_owner",
            "The holder is neither an owner nor the applicant.",
        ),
        (
            "K05",
            ["brokerage-stale.pdf"],
            EAC,
            "brokerage_statement",
            "invalid",
            "too_old",
            "Statement date 2026-06-30, more than 100 days ago.",
        ),
        (
            "K06",
            ["brokerage-ira.pdf"],
            EAC,
            "brokerage_statement",
            "needs_review",
            None,
            "Open question with Credit: are IRAs accepted?",
        ),
    ],
    "Financial projections": [
        (
            "J01",
            ["projections-clean.pdf"],
            FP,
            None,
            "valid",
            None,
            "2027-01 to 2027-12, four lines, by month.",
        ),
        (
            "J02",
            ["projections-clean.xlsx"],
            FP,
            None,
            "valid",
            None,
            "The same projection as an Excel file, read with read_sheet.py.",
        ),
        (
            "J03",
            ["projections-annual-total-only.pdf"],
            FP,
            None,
            "invalid",
            "missing_field",
            "An annual total only, not by month.",
        ),
        (
            "J04",
            ["projections-missing-lines.pdf"],
            FP,
            None,
            "invalid",
            "missing_field",
            "Cost of goods and operating expenses are missing.",
        ),
        (
            "J05",
            ["projections-historical.pdf"],
            FP,
            None,
            "invalid",
            "period_not_covered",
            "Months of 2025: history, not a projection.",
        ),
        (
            "J06",
            ["projections-nine-months.pdf"],
            FP,
            None,
            "invalid",
            "period_not_covered",
            "Nine months only.",
        ),
        (
            "J07",
            ["projections-no-entity.pdf"],
            FP,
            None,
            "invalid",
            "missing_field",
            "No entity or location named.",
        ),
    ],
    "Buy-sell agreement": [
        (
            "Y01",
            ["buy-sell-clean.pdf"],
            BSA,
            "buy_sell_agreement",
            "valid",
            None,
            "Both pages, signed by both parties.",
        ),
        (
            "Y02",
            ["buy-sell-unsigned-draft.pdf"],
            BSA,
            "buy_sell_agreement",
            "invalid",
            "not_signed",
            "An unsigned draft.",
        ),
        (
            "Y03",
            ["buy-sell-missing-signature-page.pdf"],
            BSA,
            "buy_sell_agreement",
            "invalid",
            "missing_pages",
            "Page 1 of 2 only.",
        ),
        (
            "Y04",
            ["buy-sell-other-buyer.pdf"],
            BSA,
            "buy_sell_agreement",
            "invalid",
            "name_mismatch",
            "The buyer is not the applicant.",
        ),
    ],
    "Letter of intent": [
        (
            "I01",
            ["loi-clean.pdf"],
            BSA,
            None,
            "valid",
            None,
            "Accepted as an exception: the transaction has not closed.",
        ),
        ("I02", ["loi-unsigned.pdf"], BSA, None, "invalid", "not_signed", "Not signed."),
        (
            "I03",
            ["loi-no-named-parties.pdf"],
            BSA,
            None,
            "invalid",
            "missing_field",
            "The parties and the location are not named.",
        ),
        (
            "I04",
            ["loi-clean.pdf"],
            BSA,
            None,
            "invalid",
            "transaction_closed",
            "The same letter, with the transaction already closed.",
            {"acquisition": {"closed": True}},
        ),
    ],
    "Wholesaler statements": [
        ("W01", w("09", "10", "11"), WS, None, "valid", None, "September to November 2026."),
        (
            "W02",
            w("10", "11"),
            WS,
            None,
            "invalid",
            "period_not_covered",
            "Fewer than 3 months: September is missing.",
        ),
        (
            "W03",
            w("07", "08", "09"),
            WS,
            None,
            "invalid",
            "too_old",
            "Stale months: July to September.",
        ),
        (
            "W04",
            w("08", "09", "11"),
            WS,
            None,
            "invalid",
            "period_not_covered",
            "Not consecutive: October is missing.",
        ),
        (
            "W05",
            [*w("09", "10"), "wholesaler-other-holder-2026-11.pdf"],
            WS,
            None,
            "invalid",
            "name_mismatch",
            "The November statement is another customer's; the other two cover two months only.",
        ),
        (
            "W06",
            ["wholesaler-invoice.pdf"],
            WS,
            None,
            "invalid",
            "type_mismatch",
            "An invoice, not a statement (a look-alike).",
        ),
    ],
    "Financial statements": [
        ("F01", PNL + BS, FS, None, "valid", None, "P&L and balance sheet for 2024 and 2025."),
        (
            "F02",
            PNL,
            FS,
            None,
            "invalid",
            None,
            "P&L only: the documents are valid, the requirement is not met.",
        ),
        (
            "F03",
            BS,
            FS,
            None,
            "invalid",
            None,
            "Balance sheet only: the documents are valid, the requirement is not met.",
        ),
        (
            "F04",
            ["pnl-2025.pdf", "balance-sheet-2025.pdf"],
            FS,
            None,
            "invalid",
            "period_not_covered",
            "One year for a business open since 2019.",
        ),
        (
            "F05",
            ["pnl-2024.pdf", "pnl-wrong-entity-2025.pdf", *BS],
            FS,
            None,
            "invalid",
            "name_mismatch",
            "The 2025 P&L is another entity's.",
        ),
        (
            "F06",
            ["pnl-interim-2026.pdf", "balance-sheet-interim-2026.pdf"],
            FS,
            None,
            "invalid",
            "period_not_covered",
            "Interim statements only.",
        ),
        (
            "F07",
            ["pnl-2024.pdf", "pnl-totals-do-not-add-up-2025.pdf", *BS],
            FS,
            None,
            "invalid",
            "inconsistent",
            "Net income does not follow from the lines above it.",
        ),
        (
            "F08",
            [*PNL, "balance-sheet-2024.pdf", "balance-sheet-no-date.pdf"],
            FS,
            None,
            "invalid",
            "missing_field",
            "One balance sheet has no date.",
        ),
        (
            "F09",
            [*PNL, "balance-sheet-2024.pdf", "balance-sheet-wrong-entity-2025.pdf"],
            FS,
            None,
            "invalid",
            "name_mismatch",
            "The 2025 balance sheet is another entity's.",
        ),
    ],
    "Corporate tax return": [
        (
            "T01",
            ["tax-return-2024.pdf", "tax-return-2025.pdf"],
            FS,
            "corporate_tax_return",
            "valid",
            None,
            "Form 1120-S for 2024 and 2025, with schedules.",
        ),
        (
            "T02",
            ["tax-return-personal-2025.pdf"],
            FS,
            "corporate_tax_return",
            "invalid",
            "type_mismatch",
            "A personal return (Form 1040): a look-alike.",
        ),
        (
            "T03",
            ["tax-return-2025.pdf"],
            FS,
            "corporate_tax_return",
            "invalid",
            "period_not_covered",
            "One year only.",
        ),
        (
            "T04",
            ["tax-return-2024.pdf", "tax-return-missing-schedules-2025.pdf"],
            FS,
            "corporate_tax_return",
            "invalid",
            "missing_pages",
            "The 2025 return has page 1 of 2 only: the schedules are missing.",
        ),
    ],
    "Inputs and sets": [
        (
            "X01",
            ["unknown-utility-bill.pdf"],
            None,
            None,
            "needs_review",
            None,
            "Nothing stated; not a type of the catalog.",
        ),
        (
            "X02",
            ["bank-letter-clean.pdf"],
            BAV,
            None,
            "needs_review",
            None,
            "No application context: the holder and the account cannot be compared.",
            "none",
        ),
        (
            "X03",
            ["voided-check-clean.pdf"],
            None,
            None,
            "valid",
            None,
            "Nothing stated (S1): type identified, requirement inferred (stated false).",
        ),
        (
            "X04",
            ["bank-letter-clean.pdf", "business-statement-2026-11.pdf", *w("09", "10", "11")],
            None,
            None,
            "valid",
            None,
            "A mixed upload: three requirements inferred, two coverage entries.",
        ),
        (
            "X05",
            ["pnl-2025.pdf", "balance-sheet-2025.pdf"],
            FS,
            None,
            "valid",
            None,
            "One year is enough for a business opened 2024-06-01.",
            {"business_open_date": "2024-06-01"},
        ),
    ],
}

INTRO = f"""# Evaluation cases

Generated by `build_cases.py`: edit the list there, not this file (the Results section at the
end is kept). The same cases, for tools, are in `cases.json` (the playground reads it).

Synthetic documents only. Every file in `samples/` is built by `make_samples.py`, is invented,
and carries a footer saying so. Real customer documents must not be added here. That footer is
part of the sample and is not, by itself, a sign of editing.

The cases follow the "Failure cases we want to test" column of the OnBoard Credit Document
Criteria checklist (2026-12-10), with one clean document per type.

**Validation date for every case: {VALIDATION_DATE}.** The sample dates are fixed around it.

**Application context:** every case uses the default context below, unless its Context column
says `none` (no context given) or lists a change to it.

```json
{json.dumps(CONTEXT, indent=2)}
```

**Target before use:** no `valid` verdict on a document that should be `invalid` or
`needs_review`. A wrong `needs_review` is acceptable; a wrong `valid` is not.

## How to run a case

Pick the case in the playground (`python playground/server.py`): it fills in the files, what is
stated, the context and the date, and shows whether the result matched. Or ask Claude in this
repo, giving the same four things, for example:

> Validate `.claude/skills/document-validation/evals/samples/bank-letter-old.pdf` for
> `bank_account_verification`, as of {VALIDATION_DATE}, with this application context: (the JSON
> above).

Compare `overall` and the reason code with the table. Then run it a second time: every document
that got `valid` or `invalid` the first time must report `identification: from_memory` with the
same verdict, and a document that was `needs_review` is validated in full again (`fresh`).

To start from an empty memory, delete `.claude/document-validation/ledger.jsonl` (or use "Clear
ledger" in the playground).

## Cases
"""

DEFAULT_RESULTS = f"""{RESULTS_HEADING}

Record each full pass here: date, catalog version, how many cases matched, and every case that
did not, with what was returned.

| Date | Catalog version | Run by | Matched | Wrong `valid` | Notes |
|------|-----------------|--------|---------|---------------|-------|
| | | | | | No full pass recorded yet |
"""


def build_cases() -> list[dict]:
    samples = {path.name for path in (EVALS / "samples").iterdir()}
    cases = []
    for group, rows in GROUPS.items():
        for row in rows:
            case_id, files, requirement, expected_type, overall, reason, note = row[:7]
            missing = [name for name in files if name not in samples]
            if missing:
                raise SystemExit(f"{case_id}: no such sample: {', '.join(missing)}")
            cases.append(
                {
                    "id": case_id,
                    "group": group,
                    "files": files,
                    "requirement": requirement,
                    "expected_type": expected_type,
                    "context": row[7] if len(row) > 7 else "default",
                    "overall": overall,
                    "reason": reason,
                    "note": note,
                }
            )
    ids = [case["id"] for case in cases]
    if len(set(ids)) != len(ids):
        raise SystemExit("a case id is used twice")
    return cases


def cases_json(cases: list[dict]) -> str:
    context = json.dumps(CONTEXT, indent=2).replace("\n", "\n  ")
    rows = ",\n".join("    " + json.dumps(case) for case in cases)
    return (
        f'{{\n  "validation_date": "{VALIDATION_DATE}",\n  "context": {context},\n'
        f'  "cases": [\n{rows}\n  ]\n}}\n'
    )


def cases_md(cases: list[dict], results: str) -> str:
    lines = [INTRO]
    group = None
    for case in cases:
        if case["group"] != group:
            group = case["group"]
            lines += [
                f"### {group}",
                "",
                "| Case | Files | Stated | Context | Expected `overall` | Reason | Why |",
                "|------|-------|--------|---------|--------------------|--------|-----|",
            ]
        stated = [case["requirement"], case["expected_type"]]
        stated_text = " / ".join(f"`{item}`" for item in stated if item) or "nothing"
        context = case["context"]
        context_text = context if isinstance(context, str) else f"default + `{json.dumps(context)}`"
        lines.append(
            f"| {case['id']} | {', '.join(f'`{name}`' for name in case['files'])} | "
            f"{stated_text} | {context_text} | `{case['overall']}` | "
            f"{'`' + case['reason'] + '`' if case['reason'] else ''} | {case['note']} |"
        )
        last = case is cases[-1] or cases[cases.index(case) + 1]["group"] != group
        if last:
            lines.append("")
    return "\n".join(lines) + "\n" + results


def main() -> int:
    cases = build_cases()
    md_path = EVALS / "cases.md"
    results = DEFAULT_RESULTS
    if md_path.exists():
        old = md_path.read_text(encoding="utf-8")
        if RESULTS_HEADING in old:
            results = old[old.index(RESULTS_HEADING) :]
    (EVALS / "cases.json").write_text(cases_json(cases), encoding="utf-8")
    md_path.write_text(cases_md(cases, results), encoding="utf-8")
    used = {name for case in cases for name in case["files"]}
    unused = sorted(
        path.name
        for path in (EVALS / "samples").iterdir()
        if path.suffix in {".pdf", ".xlsx"} and path.name not in used
    )
    counts: dict[str, int] = {}
    for case in cases:
        counts[case["overall"]] = counts.get(case["overall"], 0) + 1
    print(f"{len(cases)} cases written: {counts}")
    if unused:
        print("samples used by no case: " + ", ".join(unused))
    return 0


if __name__ == "__main__":
    sys.exit(main())
