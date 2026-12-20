import json
import zipfile

import catalog
import pytest
import read_sheet
from catalog import CatalogError
from read_sheet import SheetError

# --- catalog ----------------------------------------------------------------------------------

CHECKLIST_TYPES = {
    "bank_letter",
    "voided_check",
    "business_bank_statement",
    "line_of_credit_letter",
    "credit_agreement",
    "personal_bank_statement",
    "brokerage_statement",
    "financial_projections",
    "buy_sell_agreement",
    "letter_of_intent",
    "wholesaler_statement",
    "financial_statement_pnl",
    "financial_statement_balance_sheet",
    "corporate_tax_return",
}


def test_the_catalog_holds_the_14_checklist_documents_and_nothing_else():
    cat = catalog.load()
    assert set(cat.types) == CHECKLIST_TYPES
    assert len(cat.requirements) == 6


def test_every_type_declares_a_time_model_and_belongs_to_its_requirement():
    cat = catalog.load()
    for name, entry in cat.types.items():
        assert entry["time_model"] in catalog.TIME_MODELS
        assert name in cat.accepted_types(entry["requirement"])


def test_every_type_has_a_section_in_the_catalog():
    text = catalog.CATALOG_FILE.read_text(encoding="utf-8")
    for name in catalog.load().types:
        assert f"\n## `{name}`:" in text, name


def test_alternatives_and_sets():
    cat = catalog.load()
    assert cat.requirements["bank_account_verification"] == [["bank_letter"], ["voided_check"]]
    assert cat.requirements["financial_statements"] == [
        ["financial_statement_pnl", "financial_statement_balance_sheet"],
        ["corporate_tax_return"],
    ]
    assert cat.accepted_types("buy_sell_agreement") == {"buy_sell_agreement", "letter_of_intent"}
    assert len(cat.requirements["evidence_of_available_capital"]) == 5


def test_time_models_of_the_checklist():
    types = catalog.load().types
    assert types["bank_letter"]["time_model"] == "dated"
    assert types["voided_check"]["time_model"] == "lifetime"
    assert types["wholesaler_statement"]["time_model"] == "periodic"
    assert types["corporate_tax_return"]["time_model"] == "annual"
    assert types["financial_projections"]["time_model"] == "forward"
    assert not any(entry["time_model"] == "expiring" for entry in types.values())


def test_a_broken_catalog_is_refused(tmp_path):
    with pytest.raises(CatalogError):
        catalog.load(tmp_path / "missing.md")
    no_version = tmp_path / "a.md"
    no_version.write_text("# Catalog\n", encoding="utf-8")
    with pytest.raises(CatalogError):
        catalog.load(no_version)
    orphan = tmp_path / "b.md"
    orphan.write_text(
        "Catalog version: `1`\n\n## Requirements\n\n| `req` | `one` | rule |\n\n"
        "## Types\n\n| `one` | `lifetime` | none | `req` |\n"
        "| `two` | `lifetime` | none | `req` |\n",
        encoding="utf-8",
    )
    with pytest.raises(CatalogError, match="two"):
        catalog.load(orphan)


def test_cli_prints_the_catalog(capsys):
    assert catalog.main([]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["version"] == catalog.load().version
    assert set(out["types"]) == CHECKLIST_TYPES


# --- read_sheet -------------------------------------------------------------------------------

CONTENT_TYPES = (
    '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
    'content-types"><Default Extension="xml" ContentType="application/xml"/></Types>'
)
WORKBOOK = (
    '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/'
    'main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<sheets><sheet name="Projections" sheetId="1" r:id="rId1"/></sheets></workbook>'
)
RELS = (
    '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
    'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
    'officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
)
STYLES = (
    '<?xml version="1.0"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/'
    'main"><numFmts count="1"><numFmt numFmtId="164" formatCode="mmm\\ yyyy"/></numFmts>'
    '<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="14"/></cellXfs>'
    "</styleSheet>"
)
SHARED = (
    '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    "<si><t>Revenue</t></si><si><r><t>Net </t></r><r><t>income</t></r></si></sst>"
)
SHEET = (
    '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/'
    'main"><sheetData>'
    '<row r="1"><c r="A1" t="inlineStr"><is><t>Patel Ophthalmology LLC</t></is></c></row>'
    '<row r="2"><c r="B2" s="1"><v>46388</v></c><c r="C2" s="2"><v>46419</v></c></row>'
    '<row r="3"><c r="A3" t="s"><v>0</v></c><c r="B3"><v>184500</v></c>'
    '<c r="C3"><v>190250.5</v></c></row>'
    '<row r="4"><c r="A4" t="s"><v>1</v></c><c r="C4"><f>C3-1</f><v>21000</v></c></row>'
    '<row r="5"></row>'
    "</sheetData></worksheet>"
)


def make_xlsx(path, sheet=SHEET, with_styles=True):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("xl/workbook.xml", WORKBOOK)
        archive.writestr("xl/_rels/workbook.xml.rels", RELS)
        archive.writestr("xl/sharedStrings.xml", SHARED)
        if with_styles:
            archive.writestr("xl/styles.xml", STYLES)
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return path


def test_xlsx_cells_strings_dates_numbers_and_gaps(tmp_path):
    out = read_sheet.read_sheet(make_xlsx(tmp_path / "projections.xlsx"))
    assert out["file"] == "projections.xlsx"
    sheet = out["sheets"][0]
    assert sheet["name"] == "Projections"
    assert sheet["rows"] == [
        ["Patel Ophthalmology LLC"],
        ["", "2027-01-01", "2027-02-01"],  # date cells, custom and built-in format
        ["Revenue", "184500", "190250.5"],
        ["Net income", "", "21000"],  # rich text; an empty cell kept in place; a formula's value
    ]
    assert sheet["truncated"] is False


def test_xlsx_without_styles_keeps_numbers(tmp_path):
    out = read_sheet.read_sheet(make_xlsx(tmp_path / "plain.xlsx", with_styles=False))
    assert out["sheets"][0]["rows"][1] == ["", "46388", "46419"]


def test_row_and_column_limits(tmp_path):
    out = read_sheet.read_sheet(make_xlsx(tmp_path / "p.xlsx"), max_rows=2, max_cols=2)
    sheet = out["sheets"][0]
    assert len(sheet["rows"]) == 2
    assert sheet["rows"][1] == ["", "2027-01-01"]
    assert sheet["truncated"] is True


def test_csv(tmp_path):
    path = tmp_path / "projections.csv"
    path.write_text(
        "﻿Line;2027-01;2027-02\nRevenue;184500;190250\n\nNet income;21000;22400\n",
        encoding="utf-8",
    )
    sheet = read_sheet.read_sheet(path)["sheets"][0]
    assert sheet["rows"] == [
        ["Line", "2027-01", "2027-02"],
        ["Revenue", "184500", "190250"],
        ["Net income", "21000", "22400"],
    ]


def test_unreadable_files_are_refused(tmp_path):
    not_zip = tmp_path / "fake.xlsx"
    not_zip.write_bytes(b"this is not a workbook")
    with pytest.raises(SheetError):
        read_sheet.read_sheet(not_zip)
    with pytest.raises(SheetError):
        read_sheet.read_sheet(tmp_path / "old.xls")
    empty_zip = tmp_path / "empty.xlsx"
    with zipfile.ZipFile(empty_zip, "w") as archive:
        archive.writestr("readme.txt", "nothing")
    with pytest.raises(SheetError):
        read_sheet.read_sheet(empty_zip)


def test_cli(tmp_path, capsys):
    assert read_sheet.main([str(make_xlsx(tmp_path / "p.xlsx"))]) == 0
    assert json.loads(capsys.readouterr().out)["sheets"][0]["name"] == "Projections"
    assert read_sheet.main([str(tmp_path / "missing.xlsx")]) == 2
    assert "error" in json.loads(capsys.readouterr().out)


def test_xlsx_with_an_entity_declaration_is_refused(tmp_path):
    import zipfile

    path = make_xlsx(tmp_path / "bomb.xlsx")
    with zipfile.ZipFile(path) as source:
        members = {name: source.read(name) for name in source.namelist()}
    members["xl/sharedStrings.xml"] = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]>'
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>&a;</t></si></sst>'
    )
    with zipfile.ZipFile(path, "w") as target:
        for name, data in members.items():
            target.writestr(name, data)
    with pytest.raises(read_sheet.SheetError, match="DTD"):
        read_sheet.read_sheet(path)
