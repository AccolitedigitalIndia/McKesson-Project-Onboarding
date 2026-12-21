"""Print the cells of a spreadsheet (.xlsx or .csv) as text, so it can be read like a document.

Usage:
    python read_sheet.py FILE [--max-rows 200] [--max-cols 40]

Prints one JSON object:
    {"file": "...", "sheets": [{"name": "...", "rows": [["cell", ...], ...], "truncated": false}]}

Cells are text. An .xlsx date cell is printed as YYYY-MM-DD; other numbers as written. Formulas
are not evaluated: the value stored by the program that saved the file is used, and a cell with
no stored value is empty. An .xlsx file is a zip of XML, so nothing needs to be installed.
Old .xls files are not supported: ask for .xlsx, .csv or PDF. Exit code 2 when the file cannot
be read. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
MAX_MEMBER_BYTES = 30 * 1024 * 1024
MAX_CSV_BYTES = 10 * 1024 * 1024
BUILTIN_DATE_FORMATS = set(range(14, 23)) | {27, 30, 36, 45, 46, 47, 50, 57}
_EPOCH = date(1899, 12, 30)


class SheetError(ValueError):
    """The file is not a spreadsheet this script can read."""


def _read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    try:
        info = archive.getinfo(name)
    except KeyError as exc:
        raise SheetError(f"the workbook has no {name}") from exc
    if info.file_size > MAX_MEMBER_BYTES:
        raise SheetError(f"{name} is too large to read")
    # The declared size can lie: read at most one byte more than the cap.
    with archive.open(info) as handle:
        data = handle.read(MAX_MEMBER_BYTES + 1)
    if len(data) > MAX_MEMBER_BYTES:
        raise SheetError(f"{name} is too large to read")
    # A spreadsheet has no use for a DTD. Refusing it stops entity expansion (billion laughs).
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        raise SheetError(f"{name} holds a DTD or entity declaration, which is not accepted")
    return data


def _xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(_read_member(archive, name))
    except ElementTree.ParseError as exc:
        raise SheetError(f"{name} is not valid XML") from exc


def _is_date_format(code: str) -> bool:
    cleaned = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
    return bool(re.search(r"[dmy]", cleaned)) and "general" not in cleaned


def _date_styles(archive: zipfile.ZipFile) -> set[int]:
    """Indexes of the cell styles that show a number as a date."""
    if "xl/styles.xml" not in archive.namelist():
        return set()
    root = _xml(archive, "xl/styles.xml")
    custom = {
        int(fmt.get("numFmtId", "0")): fmt.get("formatCode", "")
        for fmt in root.findall("m:numFmts/m:numFmt", NS)
    }
    styles = set()
    for index, xf in enumerate(root.findall("m:cellXfs/m:xf", NS)):
        fmt_id = int(xf.get("numFmtId", "0"))
        if fmt_id in BUILTIN_DATE_FORMATS or _is_date_format(custom.get(fmt_id, "")):
            styles.add(index)
    return styles


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = _xml(archive, "xl/sharedStrings.xml")
    return ["".join(node.itertext()) for node in root.findall("m:si", NS)]


def _column_index(reference: str) -> int:
    index = 0
    for char in reference:
        if not char.isalpha():
            break
        index = index * 26 + (ord(char.upper()) - 64)
    return index - 1


def _cell_text(cell: ElementTree.Element, strings: list[str], date_styles: set[int]) -> str:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        return (
            "".join(cell.find("m:is", NS).itertext()) if cell.find("m:is", NS) is not None else ""
        )
    value = cell.findtext("m:v", default="", namespaces=NS)
    if kind == "s":
        try:
            return strings[int(value)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if kind == "n" and value and int(cell.get("s", "0")) in date_styles:
        try:
            return (_EPOCH + timedelta(days=int(float(value)))).isoformat()
        except (ValueError, OverflowError):
            return value
    return value


def read_xlsx(path: Path, max_rows: int, max_cols: int) -> list[dict[str, Any]]:
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise SheetError("not an .xlsx workbook") from exc
    with archive:
        workbook = _xml(archive, "xl/workbook.xml")
        rels = _xml(archive, "xl/_rels/workbook.xml.rels")
        targets = {rel.get("Id"): rel.get("Target", "") for rel in rels.iter(PKG_REL)}
        strings, date_styles = _shared_strings(archive), _date_styles(archive)
        sheets = []
        for sheet in workbook.findall("m:sheets/m:sheet", NS):
            target = targets.get(sheet.get(f"{REL_NS}id"), "")
            member = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            rows: list[list[str]] = []
            truncated = False
            for row in _xml(archive, member).findall("m:sheetData/m:row", NS):
                if len(rows) >= max_rows:
                    truncated = True
                    break
                cells: list[str] = []
                for position, cell in enumerate(row.findall("m:c", NS)):
                    reference = cell.get("r")
                    column = _column_index(reference) if reference else position
                    if column >= max_cols:
                        truncated = True
                        continue
                    cells.extend([""] * (column - len(cells)))
                    cells.append(_cell_text(cell, strings, date_styles).strip())
                if any(cells):
                    rows.append(cells)
            sheets.append({"name": sheet.get("name", ""), "rows": rows, "truncated": truncated})
    if not sheets:
        raise SheetError("the workbook has no sheet")
    return sheets


def read_csv(path: Path, max_rows: int, max_cols: int) -> list[dict[str, Any]]:
    if path.stat().st_size > MAX_CSV_BYTES:
        raise SheetError("the file is too large to read")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows: list[list[str]] = []
    truncated = False
    for row in csv.reader(io.StringIO(text, newline=""), dialect):
        if len(rows) >= max_rows:
            truncated = True
            break
        if len(row) > max_cols:
            truncated = True
        cells = [cell.strip() for cell in row[:max_cols]]
        if any(cells):
            rows.append(cells)
    return [{"name": path.stem, "rows": rows, "truncated": truncated}]


def read_sheet(path: str | Path, max_rows: int = 200, max_cols: int = 40) -> dict[str, Any]:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        sheets = read_xlsx(path, max_rows, max_cols)
    elif suffix == ".csv":
        try:
            sheets = read_csv(path, max_rows, max_cols)
        except OSError as exc:
            raise SheetError("cannot read the file") from exc
    else:
        raise SheetError("only .xlsx and .csv files are read; ask for one of those or a PDF")
    return {"file": path.name, "sheets": sheets}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Print the cells of an .xlsx or .csv file")
    parser.add_argument("file")
    parser.add_argument("--max-rows", type=int, default=200)
    parser.add_argument("--max-cols", type=int, default=40)
    args = parser.parse_args(argv)
    try:
        out = read_sheet(args.file, args.max_rows, args.max_cols)
    except SheetError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
