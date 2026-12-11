"""Build the synthetic sample documents for the evals.

Usage:
    python make_samples.py [--out DIR]        (default: ./samples beside this file)

Every document is invented: the banks, the wholesaler, the broker, the people and every number
are made up, layouts are only sketched, and each page carries a footer saying it is a synthetic
sample. No real customer document may be added here.

The samples go with the application context in cases.json (applicant Patel Ophthalmology LLC,
application date 2026-12-01) and the validation date 2026-12-15: run the evals with both.
Output is deterministic: the same bytes, and so the same fingerprints, on every run.
Standard library only.
"""

from __future__ import annotations

import argparse
import io
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

FOOTER = "Synthetic sample generated for software testing. Not a real document."
PAGE_W, PAGE_H = 612, 792

# The application the samples are written for (cases.json holds the same values).
APPLICANT = "Patel Ophthalmology LLC"
OWNER = "Amit Patel"
OTHER_ENTITY = "Lakeshore Dental Group LLC"
OTHER_PERSON = "Rohan Mehta"
ADDRESS_1 = "4200 Lakeview Medical Plaza, Suite 310"
ADDRESS_2 = "Columbus, OH 43215"
ROUTING = "000123456"
ACCOUNT = "7700104821"
OTHER_ACCOUNT = "7700107730"
BANK = "FIRST MERIDIAN BANK"
SELLER = "Lakeview Eye Clinic Inc."
LOCATION = "Lakeview Eye Clinic, 780 Harbor Road, Columbus, OH 43215"


class Page:
    """One PDF page built from text, lines and boxes. Origin is the top-left corner."""

    def __init__(self, label: str = "") -> None:
        self.ops: list[str] = []
        self.y = 60.0
        if label:
            self.text(480, 40, label, 9)

    @staticmethod
    def _escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def text(self, x: float, y: float, text: str, size: int = 11, bold: bool = False) -> Page:
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x} {PAGE_H - y} Td ({self._escape(text)}) Tj ET")
        return self

    def line(self, x1: float, y: float, x2: float) -> Page:
        self.ops.append(f"{x1} {PAGE_H - y} m {x2} {PAGE_H - y} l S")
        return self

    def box(self, x: float, y: float, w: float, h: float, fill: float | None = None) -> Page:
        if fill is None:
            self.ops.append(f"{x} {PAGE_H - y - h} {w} {h} re S")
        else:
            self.ops.append(f"{fill} g {x} {PAGE_H - y - h} {w} {h} re f 0 g")
        return self

    def blot(self, x: float, y: float, w: float, h: float = 16) -> Page:
        """A black band over a field. The caller also leaves the covered value off the page."""
        return self.box(x, y - h + 4, w, h, fill=0)

    # Flowing content: each call writes at self.y and moves down.

    def head(self, text: str, size: int = 16) -> Page:
        self.text(50, self.y, text, size, bold=True)
        self.y += size + 8
        return self

    def para(self, *lines: str, size: int = 10, gap: int = 15) -> Page:
        for text in lines:
            self.text(50, self.y, text, size)
            self.y += gap
        return self

    def rows(self, *rows: tuple[str, str], gap: int = 19, value_x: int = 230) -> Page:
        for label, value in rows:
            self.text(50, self.y, label, 9)
            self.text(value_x, self.y, value, 10, bold=True)
            self.y += gap
        return self

    def rule(self) -> Page:
        self.line(50, self.y - 6, PAGE_W - 50)
        self.y += 8
        return self

    def space(self, points: int = 12) -> Page:
        self.y += points
        return self

    def stream(self) -> bytes:
        footer = Page()
        footer.line(40, PAGE_H - 46, PAGE_W - 40).text(40, PAGE_H - 32, FOOTER, 8)
        return "\n".join(self.ops + footer.ops).encode("latin-1")


def render_pdf(pages: list[Page]) -> bytes:
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # the page tree, filled in below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    kids = []
    for page in pages:
        stream = page.stream()
        page_number = len(objects) + 1
        kids.append(f"{page_number} 0 R")
        objects.append(
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {page_number + 1} 0 R >>"
            ).encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def dollars(amount: int) -> str:
    return f"{amount:,}"


def signature(page: Page, *signers: tuple[str, str], signed: bool = True) -> Page:
    page.space(14)
    for name, role in signers:
        page.text(50, page.y, "/s/ " + name if signed else "", 12, bold=True)
        page.line(50, page.y + 5, 290)
        page.text(50, page.y + 18, f"{name}, {role}", 9)
        page.text(330, page.y, "Date: 2026-11-18" if signed else "Date:", 10)
        page.y += 44
    return page


# --- 1. bank letter ---------------------------------------------------------------------------


def bank_letter(
    holder: str = APPLICANT,
    kind: str = "Business Checking",
    account: str | None = ACCOUNT,
    date_line: str | None = "November 20, 2026",
) -> list[Page]:
    page = Page().head(BANK, 20).para("100 Meridian Square, Columbus, OH 43215", size=9).rule()
    if date_line:
        page.para(date_line)
    page.space().para("To whom it may concern:").space(6)
    page.para(
        "This letter confirms that the customer named below holds the following account",
        "with First Meridian Bank, and that the account is open and in good standing.",
    ).space(6)
    rows = [("Account holder", holder), ("Account type", kind), ("Routing number", ROUTING)]
    if account:
        rows.append(("Account number", account))
    page.rows(*rows).space(6)
    page.para("This letter is issued at the customer's request for payment setup.")
    page.space(14)
    page.text(50, page.y, "/s/ Dana Whitfield", 12, bold=True).line(50, page.y + 5, 290)
    page.text(50, page.y + 18, "Dana Whitfield, Vice President, Business Banking", 9)
    page.box(400, page.y - 26, 140, 44).text(412, page.y, "FIRST MERIDIAN BANK", 8, True)
    return [page]


# --- 2. voided check --------------------------------------------------------------------------


def check(
    holder: str = APPLICANT, account: str = ACCOUNT, void: bool = True, blot: bool = False
) -> list[Page]:
    page = Page()
    page.box(60, 120, 492, 220)
    page.text(80, 150, holder, 11, bold=True).text(80, 165, ADDRESS_1, 8)
    page.text(80, 176, ADDRESS_2, 8).text(480, 150, "1042", 11, bold=True)
    page.text(400, 185, "Date ____________", 9)
    page.text(80, 215, "Pay to the order of ____________________________________   $ _________", 9)
    page.text(80, 245, "__________________________________________________________  Dollars", 9)
    page.text(80, 280, BANK, 10, bold=True).text(80, 293, "Columbus, Ohio", 8)
    page.text(360, 293, "______________________________", 9)
    if blot:
        # A dark, smeared phone photo: the number line cannot be read.
        page.blot(76, 324, 330, 20).box(60, 300, 492, 40, fill=0.3)
    else:
        page.text(80, 322, f"|: {ROUTING} |:   {account} ||   1042", 12, bold=True)
    if void:
        page.text(210, 262, "V O I D", 44, bold=True)
    return [page]


def deposit_slip() -> list[Page]:
    page = Page().box(60, 120, 492, 200)
    page.text(80, 150, "DEPOSIT TICKET", 14, bold=True).text(80, 172, APPLICANT, 11, bold=True)
    page.text(80, 187, ADDRESS_1, 8).text(400, 150, "Date ____________", 9)
    page.text(360, 190, "CASH        ____________", 9).text(360, 208, "CHECKS    ____________", 9)
    page.text(360, 244, "TOTAL       ____________", 9, True)
    page.text(80, 262, BANK, 10, bold=True)
    page.text(80, 300, f"|: {ROUTING} |:   {ACCOUNT} ||", 12, bold=True)
    return [page]


# --- 3, 6. bank statements --------------------------------------------------------------------


def bank_statement(
    start: str,
    end: str,
    holder: str = APPLICANT,
    kind: str = "Business Checking",
    label: str = "Page 1 of 1",
    blot: bool = False,
) -> list[Page]:
    opening = 6_973_500
    transactions = [
        (3, "Deposit", 1_845_000),
        (7, "ACH debit - payroll", -962_500),
        (12, "Deposit", 2_310_400),
        (15, "Check 1042 - rent", -480_000),
        (21, "ACH debit - payroll", -962_500),
        (27, "Card purchase - supplies", -318_275),
    ]
    page = Page(label).head(BANK, 18).para(f"{kind} Account Statement", size=11).rule()
    page.text(50, page.y, holder, 11, bold=True).text(50, page.y + 15, ADDRESS_1, 9)
    page.text(50, page.y + 28, ADDRESS_2, 9)
    page.text(330, page.y, "Account number", 9).text(420, page.y, "XXXXXX4821", 10, bold=True)
    page.text(330, page.y + 18, "Statement period", 9)
    page.text(420, page.y + 18, "" if blot else f"{start} to {end}", 10, bold=True)
    if blot:
        page.blot(416, page.y + 20, 150, 18)
    page.y += 56
    credits = sum(amount for _, _, amount in transactions if amount > 0)
    debits = -sum(amount for _, _, amount in transactions if amount < 0)
    page.box(50, page.y - 12, 512, 52, fill=0.93)
    page.text(60, page.y + 4, "Opening balance", 9).text(170, page.y + 4, money(opening), 10, True)
    page.text(60, page.y + 22, "Total credits", 9).text(170, page.y + 22, money(credits), 10, True)
    page.text(320, page.y + 4, "Total debits", 9).text(430, page.y + 4, money(debits), 10, True)
    page.text(320, page.y + 22, "Closing balance", 9)
    page.text(430, page.y + 22, money(opening + credits - debits), 10, True)
    page.y += 66
    page.text(50, page.y, "Date", 9, True).text(140, page.y, "Description", 9, True)
    page.text(400, page.y, "Amount", 9, True).text(490, page.y, "Balance", 9, True)
    page.line(50, page.y + 6, 562)
    balance = opening
    for day, description, amount in transactions:
        page.y += 19
        balance += amount
        # Counted from the period start, so every transaction falls inside the period.
        posted = date.fromisoformat(start) + timedelta(days=day - 1)
        stamp = "" if blot else posted.isoformat()
        page.text(50, page.y, stamp, 9).text(140, page.y, description, 9)
        page.text(400, page.y, money(amount), 9).text(490, page.y, money(balance), 9)
    if label != "Page 1 of 1":
        page.text(50, page.y + 30, "Transactions continue on the next page.", 9)
    return [page]


# --- 4. line of credit letter -----------------------------------------------------------------


def loc_letter(
    borrower: str = APPLICANT,
    available: bool = True,
    status: str = "Active - available to draw",
    date_line: str | None = "November 24, 2026",
) -> list[Page]:
    page = Page().head(BANK, 20)
    page.para("Commercial Lending, 100 Meridian Square, Columbus, OH 43215", size=9).rule()
    if date_line:
        page.para(date_line)
    page.space().para("Re: Confirmation of business line of credit").space(6)
    page.para("We confirm the following revolving line of credit with First Meridian Bank.")
    page.space(6)
    rows = [("Borrower", borrower), ("Facility", "Revolving business line of credit")]
    rows.append(("Credit limit", "$250,000.00"))
    if available:
        rows.append(("Available balance", "$212,500.00"))
    rows += [("Status", status), ("Maturity date", "June 30, 2028")]
    page.rows(*rows).space(14)
    page.text(50, page.y, "/s/ Marcus Oyelaran", 12, bold=True).line(50, page.y + 5, 290)
    page.text(50, page.y + 18, "Marcus Oyelaran, Senior Commercial Lender", 9)
    return [page]


# --- 5. credit agreement ----------------------------------------------------------------------


def credit_agreement(
    borrower: str = APPLICANT, signed: bool = True, available: bool = True, pages: int = 2
) -> list[Page]:
    first = Page("Page 1 of 2").head("REVOLVING CREDIT AGREEMENT").rule()
    first.para(
        "This Revolving Credit Agreement is entered into as of March 3, 2026 between",
        f"First Meridian Bank (the Lender) and {borrower} (the Borrower).",
    ).space(6)
    rows = [("Lender", "First Meridian Bank"), ("Borrower", borrower)]
    rows += [("Commitment (credit limit)", "$250,000.00"), ("Maturity date", "June 30, 2028")]
    if available:
        rows.append(("Available balance, 2026-11-30", "$212,500.00"))
    first.rows(*rows).space(6)
    first.para(
        "1. Advances. The Lender will make advances to the Borrower up to the Commitment.",
        "2. Interest. Advances bear interest at the Prime Rate plus 1.25% per year.",
        "3. Repayment. Interest is payable monthly; principal is due at maturity.",
        "4. Covenants. The Borrower will deliver annual financial statements.",
        "The signatures of the parties are on page 2.",
    )
    second = Page("Page 2 of 2").head("REVOLVING CREDIT AGREEMENT", 12).rule()
    second.para("5. Governing law. This Agreement is governed by the laws of Ohio.").space()
    second.para("IN WITNESS WHEREOF the parties have executed this Agreement.")
    signature(
        second, ("Marcus Oyelaran", "for the Lender"), (OWNER, "for the Borrower"), signed=signed
    )
    return [first, second][:pages]


# --- 7. brokerage statement -------------------------------------------------------------------


def brokerage(
    holder: str = OWNER,
    account_type: str = "Individual Brokerage Account",
    balance: bool = True,
    period: tuple[str, str] = ("2026-11-01", "2026-11-30"),
) -> list[Page]:
    page = Page("Page 1 of 1").head("HARBORVIEW SECURITIES", 18)
    page.para("Investment Account Statement", size=11).rule()
    page.rows(
        ("Account holder", holder),
        ("Account type", account_type),
        ("Account number", "XXXX-2291"),
        ("Statement period", f"{period[0]} to {period[1]}"),
        ("Statement date", period[1]),
    ).space(6)
    page.text(50, page.y, "Holdings", 10, True).text(330, page.y, "Market value", 10, True)
    page.line(50, page.y + 6, 562)
    for name, value in (
        ("Meridian Total Market Index Fund", "184,220.14"),
        ("Harborview Municipal Bond Fund", "96,870.55"),
        ("Cash and money market", "22,404.31"),
    ):
        page.y += 19
        page.text(50, page.y, name, 9).text(330, page.y, value if balance else "", 9)
    page.y += 28
    if balance:
        page.rows(("Total account value", "$303,495.00"))
    return [page]


# --- 8. financial projections -----------------------------------------------------------------

PROJECTION_LINES = ("Revenue", "Cost of goods", "Operating expenses", "Net income")


def projection_values(months: list[str]) -> dict[str, list[int]]:
    revenue = [180_000 + 3_600 * index for index in range(len(months))]
    cogs = [round(value * 0.34) for value in revenue]
    opex = [85_000 for _ in months]
    net = [r - c - o for r, c, o in zip(revenue, cogs, opex, strict=True)]
    return dict(zip(PROJECTION_LINES, (revenue, cogs, opex, net), strict=True))


def month_list(first_year: int, first_month: int, count: int) -> list[str]:
    out = []
    for index in range(count):
        total = first_year * 12 + first_month - 1 + index
        out.append(f"{total // 12}-{total % 12 + 1:02d}")
    return out


def projections(
    months: list[str],
    lines: tuple[str, ...] = PROJECTION_LINES,
    entity: bool = True,
    annual_only: bool = False,
    title: str = "12-MONTH FINANCIAL PROJECTION",
) -> list[Page]:
    values = projection_values(months)
    page = Page("Page 1 of 1").head(title, 14)
    if entity:
        page.para(f"{APPLICANT}  -  {ADDRESS_1}, {ADDRESS_2}", size=9)
    page.para("Prepared by management. Unaudited. Amounts in US dollars.", size=8).rule()
    if annual_only:
        page.text(50, page.y, "Line", 9, True).text(300, page.y, "Year 2027 total", 9, True)
        for name in lines:
            page.y += 19
            page.text(50, page.y, name, 9).text(300, page.y, dollars(sum(values[name])), 9)
        return [page]
    for start in range(0, len(months), 6):
        chunk = months[start : start + 6]
        page.text(50, page.y, "Line", 8, True)
        for column, month in enumerate(chunk):
            page.text(170 + column * 66, page.y, month, 8, True)
        page.line(50, page.y + 5, 562)
        for name in lines:
            page.y += 17
            page.text(50, page.y, name, 8)
            for column in range(len(chunk)):
                page.text(170 + column * 66, page.y, dollars(values[name][start + column]), 8)
        page.y += 34
    return [page]


def projections_xlsx(months: list[str]) -> bytes:
    """A minimal workbook: one sheet, inline strings and numbers."""
    values = projection_values(months)

    def text_cell(ref: str, text: str) -> str:
        return f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>'

    def column(index: int) -> str:
        return chr(ord("A") + index)

    rows = [
        f'<row r="1">{text_cell("A1", APPLICANT + " - 12-month financial projection")}</row>',
        '<row r="2">'
        + text_cell("A2", "Line")
        + "".join(text_cell(f"{column(i + 1)}2", month) for i, month in enumerate(months))
        + "</row>",
    ]
    for number, name in enumerate(PROJECTION_LINES, start=3):
        cells = text_cell(f"A{number}", name) + "".join(
            f'<c r="{column(i + 1)}{number}"><v>{value}</v></c>'
            for i, value in enumerate(values[name])
        )
        rows.append(f'<row r="{number}">{cells}</row>')
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    declaration = '<?xml version="1.0" encoding="UTF-8"?>'
    files = {
        "[Content_Types].xml": (
            f'{declaration}<Types xmlns="{pkg}/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{kind}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{kind}.worksheet+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'{declaration}<Relationships xmlns="{pkg}/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            f'{declaration}<workbook xmlns="{main}" xmlns:r="{rel}">'
            '<sheets><sheet name="Projection" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'{declaration}<Relationships xmlns="{pkg}/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": (
            f'{declaration}<worksheet xmlns="{main}"><sheetData>'
            + "".join(rows)
            + "</sheetData></worksheet>"
        ),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            # A fixed time and no compression, so the bytes do not depend on the machine.
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            archive.writestr(info, content)
    return buffer.getvalue()


# --- 9, 10. buy-sell agreement and letter of intent -------------------------------------------


def buy_sell(
    buyer: str = APPLICANT, signed: bool = True, pages: int = 2, draft: bool = False
) -> list[Page]:
    first = Page("Page 1 of 2").head("ASSET PURCHASE AGREEMENT")
    if draft:
        first.para("DRAFT - FOR DISCUSSION ONLY", size=11)
    first.rule().para(
        f"This Agreement is made on November 18, 2026 between {SELLER} (the Seller)",
        f"and {buyer} (the Buyer).",
    ).space(6)
    first.rows(
        ("Seller", SELLER),
        ("Buyer", buyer),
        ("Business and location", LOCATION),
        ("Purchase price", "$1,450,000.00"),
        ("Closing date", "January 15, 2027"),
    ).space(6)
    first.para(
        "1. Assets included. Equipment, furnishings, inventory, patient records, goodwill",
        "   and the trade name, as listed in Schedule A.",
        "2. Liabilities. The Buyer assumes the equipment lease listed in Schedule B and no",
        "   other liability of the Seller.",
        "3. Payment. $145,000.00 at signing; the balance at closing.",
        "The signatures of the parties are on page 2.",
    )
    second = Page("Page 2 of 2").head("ASSET PURCHASE AGREEMENT", 12).rule()
    second.para("4. Governing law. This Agreement is governed by the laws of Ohio.").space()
    second.para("Signed by the parties:")
    signature(second, ("Helen Brandt", "for the Seller"), (OWNER, "for the Buyer"), signed=signed)
    return [first, second][:pages]


def letter_of_intent(parties: bool = True, signed: bool = True) -> list[Page]:
    buyer = APPLICANT if parties else "the Buyer"
    seller = SELLER if parties else "the Seller"
    place = LOCATION if parties else "the practice discussed between the parties"
    page = Page("Page 1 of 1").head("LETTER OF INTENT").rule().para("November 10, 2026").space(6)
    page.para(
        f"This letter sets out the intent of {buyer} to acquire from",
        f"{seller} the business operated at:",
        place,
    ).space(6)
    page.rows(
        ("Proposed purchase price", "$1,450,000.00"),
        ("Structure", "Purchase of assets"),
        ("Due diligence period", "45 days"),
        ("Target closing date", "January 15, 2027"),
    ).space(6)
    page.para(
        "This letter is not binding except for confidentiality and exclusivity. The parties",
        "intend to sign a definitive purchase agreement before closing.",
    )
    seller_name = "Helen Brandt" if parties else "Seller"
    buyer_name = OWNER if parties else "Buyer"
    signature(page, (seller_name, "for the Seller"), (buyer_name, "for the Buyer"), signed=signed)
    return [page]


# --- 11. wholesaler statement -----------------------------------------------------------------


def wholesaler(month: str, last_day: int, holder: str = APPLICANT) -> list[Page]:
    page = Page("Page 1 of 1").head("NORTHGATE PHARMA DISTRIBUTION", 16)
    page.para("Wholesale Customer Account Statement", size=11).rule()
    page.rows(
        ("Customer", holder),
        ("Customer account", "NPD-448213"),
        ("Statement period", f"{month}-01 to {month}-{last_day:02d}"),
    ).space(6)
    page.text(50, page.y, "Date", 9, True).text(130, page.y, "Activity", 9, True)
    page.text(360, page.y, "Purchases", 9, True).text(450, page.y, "Payments", 9, True)
    page.line(50, page.y + 6, 562)
    for day, text, purchase, payment in (
        (4, "Invoice 88120 - pharmaceuticals", "18,420.10", ""),
        (9, "Payment received - ACH", "", "16,905.44"),
        (14, "Invoice 88377 - pharmaceuticals", "21,007.85", ""),
        (19, "Payment received - ACH", "", "18,420.10"),
        (25, "Invoice 88641 - pharmaceuticals", "17,662.30", ""),
        (28, "Payment received - ACH", "", "21,007.85"),
    ):
        page.y += 19
        page.text(50, page.y, f"{month}-{day:02d}", 9).text(130, page.y, text, 9)
        page.text(360, page.y, purchase, 9).text(450, page.y, payment, 9)
    page.y += 30
    page.rows(
        ("Total purchases", "$57,090.25"),
        ("Total payments", "$56,333.39"),
        ("Balance due", "$17,662.30"),
    )
    return [page]


def wholesaler_invoice() -> list[Page]:
    page = Page("Page 1 of 1").head("NORTHGATE PHARMA DISTRIBUTION", 16).para("INVOICE", size=13)
    page.rule().rows(
        ("Invoice number", "88641"),
        ("Invoice date", "2026-11-25"),
        ("Bill to", APPLICANT),
        ("Terms", "Net 15"),
    ).space(6)
    page.text(50, page.y, "Item", 9, True).text(360, page.y, "Qty", 9, True)
    page.text(450, page.y, "Amount", 9, True).line(50, page.y + 6, 562)
    for item, qty, amount in (
        ("Ophthalmic solution 5 mL, case of 24", "12", "9,840.00"),
        ("Injectable 2 mg vial, pack of 10", "6", "7,822.30"),
    ):
        page.y += 19
        page.text(50, page.y, item, 9).text(360, page.y, qty, 9).text(450, page.y, amount, 9)
    page.y += 30
    page.rows(("Invoice total", "$17,662.30"))
    return [page]


# --- 12, 13. financial statements -------------------------------------------------------------


def pnl(period: str, entity: str = APPLICANT, net_income: int = 425_880) -> list[Page]:
    page = Page("Page 1 of 1").head("PROFIT AND LOSS STATEMENT").para(entity, size=12)
    page.para(period, "Unaudited. Amounts in US dollars.", size=9).rule()
    page.rows(
        ("Revenue", "2,184,000"),
        ("Cost of goods sold", "742,560"),
        ("Gross profit", "1,441,440"),
    ).space(4).rows(
        ("Salaries and wages", "612,400"),
        ("Rent and utilities", "148,800"),
        ("Supplies and other expenses", "254,360"),
        ("Total operating expenses", "1,015,560"),
    ).space(4).rows(("Net income", dollars(net_income)))
    return [page]


def balance_sheet(as_of: str | None, entity: str = APPLICANT) -> list[Page]:
    page = Page("Page 1 of 1").head("BALANCE SHEET").para(entity, size=12)
    if as_of:
        page.para(f"As of {as_of}", size=9)
    page.para("Unaudited. Amounts in US dollars.", size=9).rule()
    page.text(50, page.y, "ASSETS", 10, True)
    page.y += 18
    page.rows(
        ("Cash", "318,400"),
        ("Accounts receivable", "204,750"),
        ("Equipment, net", "612,300"),
        ("Total assets", "1,135,450"),
    ).space(6)
    page.text(50, page.y, "LIABILITIES AND EQUITY", 10, True)
    page.y += 18
    page.rows(
        ("Accounts payable", "96,200"),
        ("Term loan", "402,000"),
        ("Total liabilities", "498,200"),
        ("Owner's equity", "637,250"),
        ("Total liabilities and equity", "1,135,450"),
    )
    return [page]


# --- 14. corporate tax return -----------------------------------------------------------------


def tax_return(year: int, entity: str = APPLICANT, pages: int = 2) -> list[Page]:
    first = Page("Page 1 of 2").head("Form 1120-S", 18)
    first.para("U.S. Income Tax Return for an S Corporation", size=12)
    first.para(f"For calendar year {year}. Department of the Treasury, IRS.", size=9)
    first.rule().rows(
        ("Name", entity),
        ("Address", f"{ADDRESS_1}, {ADDRESS_2}"),
        ("Employer identification number", "00-0000000"),
        ("Date incorporated", "04/01/2019"),
        ("Tax year", f"01/01/{year} to 12/31/{year}"),
    ).space(6).rows(
        ("1a Gross receipts or sales", "2,184,000"),
        ("2  Cost of goods sold", "742,560"),
        ("3  Gross profit", "1,441,440"),
        ("20 Total deductions", "1,015,560"),
        ("21 Ordinary business income", "425,880"),
    ).space(6)
    first.para("Schedules B, K and L are attached on page 2.", size=9)
    signature(first, (OWNER, "President"))
    second = Page("Page 2 of 2").head(f"Form 1120-S ({year})", 12).rule()
    second.text(50, second.y, "Schedule B - Other information", 10, True)
    second.y += 18
    second.rows(("Accounting method", "Accrual"), ("Business activity", "Medical practice"))
    second.space(6).text(50, second.y, "Schedule K - Shareholders' pro rata share items", 10, True)
    second.y += 18
    second.rows(("1 Ordinary business income", "425,880")).space(6)
    second.text(50, second.y, "Schedule L - Balance sheets per books", 10, True)
    second.y += 18
    second.rows(("15 Total assets", "1,135,450"), ("27 Total liabilities and equity", "1,135,450"))
    return [first, second][:pages]


def personal_return(year: int) -> list[Page]:
    page = Page("Page 1 of 1").head("Form 1040", 18)
    page.para("U.S. Individual Income Tax Return", size=12)
    page.para(f"For the year Jan. 1 - Dec. 31, {year}. Internal Revenue Service.", size=9).rule()
    page.rows(
        ("Your first name and last name", OWNER),
        ("Your social security number", "000-00-0000"),
        ("Filing status", "Married filing jointly"),
        ("1a Wages, salaries, tips", "312,000"),
        ("11 Adjusted gross income", "341,750"),
    )
    signature(page, (OWNER, "Taxpayer"))
    return [page]


def utility_bill() -> list[Page]:
    page = Page("Page 1 of 1").head("BUCKEYE POWER & LIGHT", 18).para("Electric Service Bill")
    page.rule().rows(
        ("Customer", APPLICANT),
        ("Service address", f"{ADDRESS_1}, {ADDRESS_2}"),
        ("Bill date", "2026-11-28"),
        ("Billing period", "2026-10-27 to 2026-11-26"),
        ("Amount due", "$512.40 by 2026-12-19"),
    )
    return [page]


# --- the sample set ---------------------------------------------------------------------------


def samples() -> dict[str, list[Page]]:
    nov = ("2026-11-01", "2026-11-30")
    aug = ("2026-08-01", "2026-08-31")
    fy = "For the year ended December 31, {}"
    personal = {"holder": OWNER, "kind": "Personal Checking"}
    return {
        # 1 bank letter
        "bank-letter-clean.pdf": bank_letter(),
        "bank-letter-personal-account.pdf": bank_letter(holder=OWNER, kind="Personal Checking"),
        "bank-letter-name-mismatch.pdf": bank_letter(holder=OTHER_ENTITY),
        "bank-letter-no-account-number.pdf": bank_letter(account=None),
        "bank-letter-undated.pdf": bank_letter(date_line=None),
        "bank-letter-old.pdf": bank_letter(date_line="May 4, 2026"),
        "bank-letter-other-account.pdf": bank_letter(account=OTHER_ACCOUNT),
        # 2 voided check
        "voided-check-clean.pdf": check(),
        "voided-check-deposit-slip.pdf": deposit_slip(),
        "voided-check-not-voided.pdf": check(void=False),
        "voided-check-personal.pdf": check(holder=OWNER),
        "voided-check-illegible.pdf": check(blot=True),
        "voided-check-other-account.pdf": check(account=OTHER_ACCOUNT),
        # 3 business bank statement
        "business-statement-2026-11.pdf": bank_statement(*nov),
        "business-statement-stale-2026-08.pdf": bank_statement(*aug),
        "business-statement-missing-pages.pdf": bank_statement(*nov, label="Page 1 of 4"),
        "business-statement-other-entity.pdf": bank_statement(*nov, holder=OTHER_ENTITY),
        "business-statement-off-cycle.pdf": bank_statement("2026-10-15", "2026-11-14"),
        "business-statement-unreadable.pdf": bank_statement(*nov, blot=True),
        # 4 line of credit letter
        "loc-letter-clean.pdf": loc_letter(),
        "loc-letter-no-available-balance.pdf": loc_letter(available=False),
        "loc-letter-frozen.pdf": loc_letter(status="FROZEN - no draws permitted"),
        "loc-letter-wrong-borrower.pdf": loc_letter(borrower=OTHER_ENTITY),
        "loc-letter-undated.pdf": loc_letter(date_line=None),
        # 5 credit agreement
        "credit-agreement-clean.pdf": credit_agreement(),
        "credit-agreement-limit-only.pdf": credit_agreement(available=False),
        "credit-agreement-unsigned.pdf": credit_agreement(signed=False),
        "credit-agreement-missing-pages.pdf": credit_agreement(pages=1),
        "credit-agreement-wrong-borrower.pdf": credit_agreement(borrower=OTHER_ENTITY),
        # 6 owner's personal bank statement
        "personal-statement-2026-11.pdf": bank_statement(*nov, **personal),
        "personal-statement-not-owner.pdf": bank_statement(
            *nov, holder=OTHER_PERSON, kind="Personal Checking"
        ),
        "personal-statement-stale-2026-08.pdf": bank_statement(*aug, **personal),
        "personal-statement-missing-pages.pdf": bank_statement(
            *nov, **personal, label="Page 1 of 3"
        ),
        # 7 brokerage statement
        "brokerage-clean.pdf": brokerage(),
        "brokerage-401k.pdf": brokerage(account_type="401(k) Retirement Savings Plan"),
        "brokerage-no-balance.pdf": brokerage(balance=False),
        "brokerage-not-owner.pdf": brokerage(holder=OTHER_PERSON),
        "brokerage-stale.pdf": brokerage(period=("2026-04-01", "2026-06-30")),
        "brokerage-ira.pdf": brokerage(account_type="Traditional IRA"),
        # 8 financial projections (a clean .xlsx is written beside these)
        "projections-clean.pdf": projections(month_list(2027, 1, 12)),
        "projections-annual-total-only.pdf": projections(month_list(2027, 1, 12), annual_only=True),
        "projections-missing-lines.pdf": projections(
            month_list(2027, 1, 12), lines=("Revenue", "Net income")
        ),
        "projections-historical.pdf": projections(month_list(2025, 1, 12)),
        "projections-nine-months.pdf": projections(month_list(2027, 1, 9)),
        "projections-no-entity.pdf": projections(month_list(2027, 1, 12), entity=False),
        # 9 buy-sell agreement
        "buy-sell-clean.pdf": buy_sell(),
        "buy-sell-unsigned-draft.pdf": buy_sell(signed=False, draft=True),
        "buy-sell-missing-signature-page.pdf": buy_sell(pages=1),
        "buy-sell-other-buyer.pdf": buy_sell(buyer=OTHER_ENTITY),
        # 10 letter of intent
        "loi-clean.pdf": letter_of_intent(),
        "loi-unsigned.pdf": letter_of_intent(signed=False),
        "loi-no-named-parties.pdf": letter_of_intent(parties=False),
        # 11 wholesaler statement
        "wholesaler-2026-07.pdf": wholesaler("2026-07", 31),
        "wholesaler-2026-08.pdf": wholesaler("2026-08", 31),
        "wholesaler-2026-09.pdf": wholesaler("2026-09", 30),
        "wholesaler-2026-10.pdf": wholesaler("2026-10", 31),
        "wholesaler-2026-11.pdf": wholesaler("2026-11", 30),
        "wholesaler-other-holder-2026-11.pdf": wholesaler("2026-11", 30, holder=OTHER_ENTITY),
        "wholesaler-invoice.pdf": wholesaler_invoice(),
        # 12 P&L
        "pnl-2024.pdf": pnl(fy.format(2024)),
        "pnl-2025.pdf": pnl(fy.format(2025)),
        "pnl-wrong-entity-2025.pdf": pnl(fy.format(2025), entity=OTHER_ENTITY),
        "pnl-interim-2026.pdf": pnl("For the six months ended June 30, 2026"),
        "pnl-totals-do-not-add-up-2025.pdf": pnl(fy.format(2025), net_income=512_000),
        # 13 balance sheet
        "balance-sheet-2024.pdf": balance_sheet("December 31, 2024"),
        "balance-sheet-2025.pdf": balance_sheet("December 31, 2025"),
        "balance-sheet-wrong-entity-2025.pdf": balance_sheet("December 31, 2025", OTHER_ENTITY),
        "balance-sheet-no-date.pdf": balance_sheet(None),
        "balance-sheet-interim-2026.pdf": balance_sheet("June 30, 2026"),
        # 14 corporate tax return
        "tax-return-2024.pdf": tax_return(2024),
        "tax-return-2025.pdf": tax_return(2025),
        "tax-return-personal-2025.pdf": personal_return(2025),
        "tax-return-missing-schedules-2025.pdf": tax_return(2025, pages=1),
        # not in the catalog
        "unknown-utility-bill.pdf": utility_bill(),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build the synthetic eval samples")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "samples")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for old in args.out.iterdir():
        if old.suffix in {".pdf", ".xlsx"}:
            old.unlink()
    built = samples()
    for name, pages in built.items():
        (args.out / name).write_bytes(render_pdf(pages))
    (args.out / "projections-clean.xlsx").write_bytes(projections_xlsx(month_list(2027, 1, 12)))
    print(f"{len(built) + 1} synthetic samples written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
