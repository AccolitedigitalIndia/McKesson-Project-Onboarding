"""Build the synthetic sample documents for the evals.

Usage:
    python make_samples.py [--out DIR]        (default: ./samples beside this file)

Every document is invented: fictional issuers' layouts are only sketched, the numbers are made
up, and each page carries a footer saying it is a synthetic sample. No real customer document
may be added here. The dates are fixed around the reference validation date 2026-12-10, so run
the evals with that validation date (see cases.md). Output is deterministic: the same bytes, and
so the same fingerprints, on every run. Standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

FOOTER = "Synthetic sample generated for software testing. Not a real document."
PAGE_W, PAGE_H = 612, 792


class Page:
    """A one-page PDF built from text, lines and boxes. Origin is the top-left corner."""

    def __init__(self) -> None:
        self.ops: list[str] = []

    @staticmethod
    def _escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    def text(self, x: float, y: float, text: str, size: int = 11, bold: bool = False) -> Page:
        font = "F2" if bold else "F1"
        self.ops.append(f"BT /{font} {size} Tf {x} {PAGE_H - y} Td ({self._escape(text)}) Tj ET")
        return self

    def rows(self, x: float, y: float, rows: list[tuple[str, str]], gap: int = 22) -> Page:
        for index, (label, value) in enumerate(rows):
            self.text(x, y + index * gap, label, 9)
            self.text(x + 170, y + index * gap, value, 11, bold=True)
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
        """A black band over a field, as on a damaged or redacted scan.

        The caller also leaves the covered value out of the page, so it is not in the PDF's
        text either: the field is unreadable, not just hidden.
        """
        return self.box(x, y - h + 4, w, h, fill=0)

    def render(self) -> bytes:
        self.line(40, PAGE_H - 46, PAGE_W - 40)
        self.text(40, PAGE_H - 32, FOOTER, 8)
        stream = "\n".join(self.ops).encode("latin-1")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                "/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>"
            ).encode(),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        ]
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


# --- the documents ----------------------------------------------------------------------------

HOLDER = "AMIT PATEL"
BUSINESS = "PATEL OPHTHALMOLOGY"
ADDRESS_1 = "4200 Lakeview Medical Plaza, Suite 310"
ADDRESS_2 = "Columbus, OH 43215"


def pan_card(number: str = "BNZPP4821K", blot: bool = False) -> Page:
    page = Page().box(120, 120, 372, 236)
    page.text(140, 150, "INCOME TAX DEPARTMENT", 13, bold=True)
    page.text(380, 150, "GOVT. OF INDIA", 13, bold=True)
    page.text(140, 172, "Permanent Account Number Card", 10)
    page.box(390, 190, 80, 96, fill=0.85).text(410, 242, "PHOTO", 9)
    page.text(140, 204, "Permanent Account Number", 8)
    page.text(140, 224, "" if blot else number, 16, bold=True)
    page.text(140, 250, "Name", 8).text(140, 264, HOLDER, 11, bold=True)
    page.text(140, 284, "Father's Name", 8).text(140, 298, "RAJESH PATEL", 11, bold=True)
    page.text(140, 318, "Date of Birth", 8).text(140, 332, "14/03/1978", 11, bold=True)
    page.text(300, 332, "Signature:  A. Patel", 10)
    if blot:
        page.blot(136, 226, 150, 22)
    return page


def aadhaar_card(number: str = "4821 7390 5516", blot: bool = False) -> Page:
    page = Page().box(120, 120, 372, 220)
    page.text(140, 148, "GOVERNMENT OF INDIA", 13, bold=True)
    page.text(140, 166, "Unique Identification Authority of India", 10)
    page.box(140, 184, 80, 96, fill=0.85).text(160, 236, "PHOTO", 9)
    page.text(240, 200, "Amit Patel", 12, bold=True)
    page.text(240, 220, "Date of Birth / DOB: 14/03/1978", 10)
    page.text(240, 238, "Gender: MALE", 10)
    page.box(410, 190, 64, 64).text(424, 226, "QR", 10)
    page.text(200, 310, "" if blot else number, 18, bold=True)
    page.text(140, 330, "Aadhaar", 11, bold=True)
    if blot:
        page.blot(196, 312, 190, 24)
    return page


def w9_form(signed: bool = True, blot: bool = False) -> Page:
    page = Page()
    page.text(40, 60, "Form W-9", 20, bold=True).text(40, 78, "(Rev. March 2024)", 8)
    page.text(150, 56, "Request for Taxpayer", 14, bold=True)
    page.text(150, 74, "Identification Number and Certification", 14, bold=True)
    page.text(40, 94, "Department of the Treasury, Internal Revenue Service", 8)
    page.line(40, 104, 572)
    page.rows(
        40,
        130,
        [
            ("1  Name of entity/individual", BUSINESS + " LLC"),
            ("2  Business name", BUSINESS),
            ("3a Federal tax classification", "[X] LLC  (tax classification: P)"),
            ("5  Address", ADDRESS_1),
            ("6  City, state, and ZIP code", ADDRESS_2),
        ],
    )
    page.line(40, 250, 572).text(40, 270, "Part I   Taxpayer Identification Number (TIN)", 11, True)
    page.rows(
        40,
        296,
        [
            ("Social security number", ""),
            ("Employer identification number", "" if blot else "12-3456789"),
        ],
    )
    page.line(40, 336, 572).text(40, 356, "Part II   Certification", 11, bold=True)
    page.text(40, 376, "Under penalties of perjury, I certify that the number shown is correct.", 9)
    page.text(40, 412, "Sign Here", 10, bold=True)
    page.text(120, 412, "Signature of U.S. person:", 9)
    page.text(330, 412, "Date:", 9)
    if signed:
        page.text(240, 412, "Amit Patel", 12, bold=True).text(360, 412, "02/11/2026", 11, bold=True)
    page.line(120, 418, 572)
    if blot:
        page.blot(206, 320, 160, 22)
    return page


def dea_registration(expires: str, issued: str, blot: bool = False) -> Page:
    page = Page().box(40, 40, 532, 400)
    page.text(60, 72, "CONTROLLED SUBSTANCE REGISTRATION CERTIFICATE", 14, bold=True)
    page.text(60, 92, "UNITED STATES DEPARTMENT OF JUSTICE", 10)
    page.text(60, 106, "DRUG ENFORCEMENT ADMINISTRATION, WASHINGTON D.C. 20537", 10)
    page.line(60, 118, 552)
    page.rows(
        60,
        146,
        [
            ("DEA REGISTRATION NUMBER", "BP4821737"),
            ("THIS REGISTRATION EXPIRES", "" if blot else expires),
            ("ISSUE DATE", issued),
            ("BUSINESS ACTIVITY", "PRACTITIONER"),
            ("SCHEDULES", "2, 2N, 3, 3N, 4, 5"),
            ("FEE PAID", "PAID"),
        ],
    )
    page.text(60, 300, BUSINESS, 11, bold=True).text(60, 316, "AMIT PATEL MD", 11, bold=True)
    page.text(60, 332, ADDRESS_1, 10).text(60, 346, ADDRESS_2, 10)
    page.text(60, 392, "Form DEA-223. This certificate is not transferable.", 8)
    if blot:
        page.blot(226, 170, 150, 20)
    return page


def pharmacy_license(expires: str, effective: str, blot: bool = False) -> Page:
    page = Page().box(40, 40, 532, 380)
    page.text(60, 76, "STATE OF OHIO", 16, bold=True)
    page.text(60, 98, "STATE BOARD OF PHARMACY", 14, bold=True)
    page.text(60, 120, "Terminal Distributor of Dangerous Drugs License", 12)
    page.line(60, 132, 552)
    page.rows(
        60,
        160,
        [
            ("LICENSE NUMBER", "02-2748215"),
            ("LICENSE TYPE", "Terminal Distributor - Category III"),
            ("STATUS", "ACTIVE"),
            ("EFFECTIVE DATE", effective),
            ("EXPIRATION DATE", "" if blot else expires),
            ("LICENSEE", BUSINESS + " LLC"),
            ("PREMISES", ADDRESS_1 + ", " + ADDRESS_2),
        ],
    )
    page.box(450, 330, 70, 70).text(466, 370, "SEAL", 10)
    page.text(60, 380, "This license must be displayed at the licensed premises.", 8)
    if blot:
        page.blot(226, 250, 150, 20)
    return page


def _money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def bank_statement(
    start: str,
    end: str,
    opening: int,
    transactions: list[tuple[str, str, int]],
    blot: bool = False,
) -> Page:
    """`transactions` are (date, description, amount in cents; negative for a debit)."""
    page = Page()
    page.text(40, 60, "FIRST MERIDIAN BANK", 18, bold=True)
    page.text(40, 78, "Business Checking Account Statement", 11)
    page.text(400, 60, "Page 1 of 1", 9)
    page.line(40, 90, 572)
    page.text(40, 112, BUSINESS + " LLC", 11, bold=True)
    page.text(40, 128, ADDRESS_1, 10).text(40, 142, ADDRESS_2, 10)
    page.text(330, 112, "Account number", 9).text(420, 112, "XXXX XXXX 4821", 10, bold=True)
    page.text(330, 130, "Statement period", 9)
    page.text(420, 130, "" if blot else f"{start} to {end}", 10, bold=True)
    credits = sum(amount for _, _, amount in transactions if amount > 0)
    debits = -sum(amount for _, _, amount in transactions if amount < 0)
    closing = opening + credits - debits
    page.box(40, 164, 532, 64, fill=0.93)
    page.rows(
        52,
        184,
        [("Opening balance", _money(opening)), ("Total credits", _money(credits))],
        gap=18,
    )
    page.rows(
        320,
        184,
        [("Total debits", _money(debits)), ("Closing balance", _money(closing))],
        gap=18,
    )
    y = 256
    page.text(40, y, "Date", 9, True).text(130, y, "Description", 9, True)
    page.text(400, y, "Amount", 9, True).text(490, y, "Balance", 9, True)
    page.line(40, y + 6, 572)
    balance = opening
    for day, description, amount in transactions:
        y += 20
        balance += amount
        page.text(40, y, day, 9).text(130, y, description, 9)
        page.text(400, y, _money(amount), 9).text(490, y, _money(balance), 9)
    if blot:
        page.blot(416, 132, 150, 18)
    return page


def utility_bill() -> Page:
    page = Page()
    page.text(40, 60, "BUCKEYE POWER & LIGHT", 18, bold=True)
    page.text(40, 80, "Electric Service Bill", 12)
    page.line(40, 92, 572)
    page.rows(
        40,
        120,
        [
            ("Customer", BUSINESS + " LLC"),
            ("Service address", ADDRESS_1 + ", " + ADDRESS_2),
            ("Bill date", "2026-11-28"),
            ("Billing period", "2026-10-27 to 2026-11-26"),
            ("Usage", "3,412 kWh"),
            ("Amount due", "$512.40 by 2026-12-19"),
        ],
    )
    return page


def _statement(month: str, last_day: int, opening: int) -> Page:
    return bank_statement(
        f"{month}-01",
        f"{month}-{last_day:02d}",
        opening,
        [
            (f"{month}-03", "Deposit - patient payments", 1_845_000),
            (f"{month}-07", "ACH debit - payroll", -962_500),
            (f"{month}-12", "Deposit - insurance remittance", 2_310_400),
            (f"{month}-15", "Check 1042 - rent", -480_000),
            (f"{month}-21", "ACH debit - payroll", -962_500),
            (f"{month}-27", "Card - medical supplies", -318_275),
        ],
    )


def samples() -> dict[str, Page]:
    six_months = [
        (f"2026-{month:02d}-{day}", text, amount)
        for month in range(6, 12)
        for day, text, amount in (
            ("05", "Deposit - patient payments", 4_155_400),
            ("20", "ACH debit - payroll and rent", -2_723_275),
        )
    ]
    return {
        # lifetime
        "pan-clean.pdf": pan_card(),
        "pan-bad-number.pdf": pan_card(number="BNZP4821KK"),
        "pan-unreadable.pdf": pan_card(blot=True),
        "aadhaar-clean.pdf": aadhaar_card(),
        "aadhaar-bad-number.pdf": aadhaar_card(number="1821 7390 551"),
        "aadhaar-unreadable.pdf": aadhaar_card(blot=True),
        "w9-clean.pdf": w9_form(),
        "w9-unsigned.pdf": w9_form(signed=False),
        "w9-unreadable.pdf": w9_form(blot=True),
        # expiring
        "dea-clean.pdf": dea_registration(expires="03-31-2028", issued="03-12-2025"),
        "dea-expired.pdf": dea_registration(expires="10-31-2026", issued="10-04-2023"),
        "dea-unreadable.pdf": dea_registration(
            expires="03-31-2028", issued="03-12-2025", blot=True
        ),
        "license-clean.pdf": pharmacy_license(expires="09/15/2027", effective="09/16/2025"),
        "license-expired.pdf": pharmacy_license(expires="09/15/2026", effective="09/16/2024"),
        "license-unreadable.pdf": pharmacy_license(
            expires="09/15/2027", effective="09/16/2025", blot=True
        ),
        # periodic
        "statement-2026-07.pdf": _statement("2026-07", 31, 1_245_000),
        "statement-2026-09.pdf": _statement("2026-09", 30, 4_109_250),
        "statement-2026-10.pdf": _statement("2026-10", 31, 5_541_375),
        "statement-2026-11.pdf": _statement("2026-11", 30, 6_973_500),
        "statement-2026-06-to-11.pdf": bank_statement(
            "2026-06-01", "2026-11-30", 1_245_000, six_months
        ),
        "statement-unreadable.pdf": bank_statement(
            "2026-11-01",
            "2026-11-30",
            6_973_500,
            [("2026-11-03", "Deposit - patient payments", 1_845_000)],
            blot=True,
        ),
        # not in the catalog
        "unknown-utility-bill.pdf": utility_bill(),
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Build the synthetic eval samples")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "samples")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    built = samples()
    for name, page in built.items():
        (args.out / name).write_bytes(page.render())
    print(f"{len(built)} synthetic samples written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
