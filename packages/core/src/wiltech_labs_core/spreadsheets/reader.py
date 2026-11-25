"""The rows of an Excel workbook's first sheet, as text, with the standard library only (zipfile and
XML), so it runs in a Cloudflare Worker as anywhere else.

    rows = read_xlsx(data, max_rows=1)  # a template's header row

For what a person sends: an import template, a list to read in. Cells come back as the text Excel
shows for text and the stored value for anything else (a number as "12.5", a date as its serial
number); formulas as their last computed value. An empty cell between filled ones is "", and each
row is as long as its last filled cell. Anything that isn't a workbook is a ValueError.
"""

import re
import zipfile
from io import BytesIO
from typing import Optional
from xml.etree import ElementTree

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PACKAGE_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_CELL = re.compile(r"^([A-Z]+)(\d+)$")
MAX_SHEET_BYTES = 50_000_000  # unpacked: a sheet bigger than this isn't a template or a list


def _column(letters: str) -> int:
    index = 0
    for letter in letters:
        index = index * 26 + ord(letter) - ord("A") + 1
    return index - 1


def _text(element: Optional[ElementTree.Element]) -> str:
    """A string item's text: plain, or the runs of rich text joined."""
    if element is None:
        return ""
    return "".join(node.text or "" for node in element.iter(f"{_MAIN}t"))


def _first_sheet(workbook: zipfile.ZipFile) -> str:
    """The path of the workbook's first sheet, as its relationships name it."""
    book = ElementTree.fromstring(workbook.read("xl/workbook.xml"))
    sheet = book.find(f"{_MAIN}sheets/{_MAIN}sheet")
    if sheet is None:
        raise ValueError("the workbook has no sheet")
    relation = sheet.get(f"{_REL}id")
    relations = ElementTree.fromstring(workbook.read("xl/_rels/workbook.xml.rels"))
    for item in relations.iter(f"{_PACKAGE_REL}Relationship"):
        if item.get("Id") == relation:
            target = item.get("Target", "")
            return target.lstrip("/") if target.startswith("/") else f"xl/{target}"
    raise ValueError("the workbook's first sheet is missing")


def read_xlsx(data: bytes, max_rows: Optional[int] = None) -> list[list[str]]:
    """The first sheet's rows, at most `max_rows` of them, each cell as text."""
    try:
        workbook = zipfile.ZipFile(BytesIO(data))
    except zipfile.BadZipFile as error:
        raise ValueError("not an Excel workbook (.xlsx)") from error
    with workbook:
        try:
            path = _first_sheet(workbook)
            if workbook.getinfo(path).file_size > MAX_SHEET_BYTES:
                raise ValueError("the sheet is too big")
            shared: list[str] = []
            if "xl/sharedStrings.xml" in workbook.namelist():
                strings = ElementTree.fromstring(workbook.read("xl/sharedStrings.xml"))
                shared = [_text(item) for item in strings.iter(f"{_MAIN}si")]
            sheet = ElementTree.fromstring(workbook.read(path))
        except (KeyError, ElementTree.ParseError) as error:
            raise ValueError("not an Excel workbook (.xlsx)") from error

    rows: list[list[str]] = []
    for row in sheet.iter(f"{_MAIN}row"):
        if max_rows is not None and len(rows) >= max_rows:
            break
        cells: dict[int, str] = {}
        for position, cell in enumerate(row.iter(f"{_MAIN}c")):
            match = _CELL.match(cell.get("r", ""))
            index = _column(match.group(1)) if match else position
            kind = cell.get("t")
            if kind == "inlineStr":
                value = _text(cell.find(f"{_MAIN}is"))
            else:
                raw = cell.findtext(f"{_MAIN}v") or ""
                value = shared[int(raw)] if kind == "s" and raw.isdigit() and int(raw) < len(shared) else raw
            if value != "":
                cells[index] = value
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
    return rows
