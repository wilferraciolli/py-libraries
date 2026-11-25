import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from xml.etree import ElementTree

import pytest

from wiltech_labs_core import XLSX_MEDIA_TYPE, Sheet, xlsx_bytes

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _sheet(data: bytes, number: int = 1) -> ElementTree.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return ElementTree.fromstring(archive.read(f"xl/worksheets/sheet{number}.xml"))


def _cells(sheet: ElementTree.Element) -> dict[str, tuple[str | None, str]]:
    """reference → (type, value) as Excel reads them."""
    found = {}
    for cell in sheet.iter(f"{{{NS['m']}}}c"):
        text = cell.find("m:is/m:t", NS)
        value = cell.find("m:v", NS)
        found[cell.get("r")] = (cell.get("t"), (text if text is not None else value).text)
    return found


def test_a_workbook_has_typed_cells_a_bold_frozen_header_and_filters():
    data = xlsx_bytes([Sheet("Approved hours", ["Employee", "Date", "Hours", "Approved", "Note"], [
        ["Eleni Georgiou", date(2026, 11, 2), Decimal("7.50"), True, None],
        ["Νίκος Ιωάννου", datetime(2026, 11, 2, 7, 30), 8, False, "=SUM(A1:A9) & <b>"],
    ])])
    assert XLSX_MEDIA_TYPE.endswith("spreadsheetml.sheet")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = set(archive.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
                "xl/styles.xml", "xl/worksheets/sheet1.xml"} <= names
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    assert [s.get("name") for s in workbook.iter(f"{{{NS['m']}}}sheet")] == ["Approved hours"]

    sheet = _sheet(data)
    cells = _cells(sheet)
    assert cells["A1"] == ("inlineStr", "Employee")
    assert cells["A2"] == ("inlineStr", "Eleni Georgiou") and cells["A3"] == ("inlineStr", "Νίκος Ιωάννου")
    assert cells["B2"] == (None, "46328")  # 2 Nov 2026 as Excel's day number
    assert cells["B3"][1].startswith("46328.3125")  # 07:30
    assert cells["C2"] == (None, "7.50") and cells["C3"] == (None, "8")
    assert cells["D2"] == ("b", "1") and cells["D3"] == ("b", "0")
    assert "E2" not in cells  # empty
    assert cells["E3"] == ("inlineStr", "=SUM(A1:A9) & <b>")  # text, never a formula
    assert sheet.find("m:sheetViews/m:sheetView/m:pane", NS).get("state") == "frozen"
    assert sheet.find("m:autoFilter", NS).get("ref") == "A1:E3"
    header_style = next(c for c in sheet.iter(f"{{{NS['m']}}}c") if c.get("r") == "A1").get("s")
    assert header_style == "1"


def test_sheet_names_are_made_valid_and_unique():
    data = xlsx_bytes([Sheet("Hours: week 45/46", ["A"], []), Sheet("Hours: week 45/46", ["A"], []),
                       Sheet("x" * 40, ["A"], [])])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    names = [s.get("name") for s in workbook.iter(f"{{{NS['m']}}}sheet")]
    assert names == ["Hours  week 45 46", "Hours  week 45 46 (2)", "x" * 31]


def test_a_workbook_needs_a_sheet_and_drops_characters_xml_forbids():
    with pytest.raises(ValueError):
        xlsx_bytes([])
    cells = _cells(_sheet(xlsx_bytes([Sheet("S", ["A"], [["bell\x07 and tab\tkept"]])])))
    assert cells["A2"] == ("inlineStr", "bell and tab\tkept")


# Reading: what a person sends (an import template).

EXCEL_SHEET = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="D1" t="inlineStr"><is><t>Ώρες</t></is></c></row>
<row r="2"><c r="A2"><v>1042</v></c><c r="B2" t="s"><v>2</v></c><c r="D2"><v>37.5</v></c></row>
</sheetData></worksheet>"""
SHARED = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="3" uniqueCount="3">
<si><t>Employee No</t></si><si><r><t>Sur</t></r><r><t>name</t></r></si><si><t>Georgiou</t></si></sst>"""
WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Import" sheetId="1" r:id="rId7"/></sheets></workbook>"""
RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId7" Type="worksheet" Target="worksheets/data.xml"/></Relationships>"""


def excel_made() -> bytes:
    """A workbook the way Excel writes one: shared strings, rich text, a gap, a sheet not called sheet1."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr("xl/workbook.xml", WORKBOOK)
        book.writestr("xl/_rels/workbook.xml.rels", RELS)
        book.writestr("xl/sharedStrings.xml", SHARED)
        book.writestr("xl/worksheets/data.xml", EXCEL_SHEET)
    return buffer.getvalue()


def test_a_workbook_reads_back_as_text_rows():
    from wiltech_labs_core import read_xlsx

    assert read_xlsx(excel_made()) == [["Employee No", "Surname", "", "Ώρες"], ["1042", "Georgiou", "", "37.5"]]
    assert read_xlsx(excel_made(), max_rows=1) == [["Employee No", "Surname", "", "Ώρες"]]
    ours = xlsx_bytes([Sheet("Hours", ["Employee", "Hours"], [["Eleni", Decimal("7.5")]])])
    assert read_xlsx(ours) == [["Employee", "Hours"], ["Eleni", "7.5"]]


def test_what_is_not_a_workbook_is_refused():
    from wiltech_labs_core import read_xlsx

    for data in (b"Employee;Hours\n", b"PK\x03\x04 broken", b""):
        with pytest.raises(ValueError):
            read_xlsx(data)
