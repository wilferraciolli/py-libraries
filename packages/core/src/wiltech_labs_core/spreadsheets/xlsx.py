"""A workbook Excel opens, written with the standard library only (zipfile and XML), so it runs in
a Cloudflare Worker as anywhere else.

    data = xlsx_bytes([Sheet("Approved hours", ["Employee", "Date", "Hours"], rows)])
    Response(data, media_type=XLSX_MEDIA_TYPE, headers={"Content-Disposition": 'attachment; filename="hours.xlsx"'})

Each sheet is a header row (bold, frozen, with filters) and its rows. A cell is typed by its Python
value: `int`, `float` and `Decimal` are numbers, `date` and `datetime` are dates Excel can sort and
sum by, `bool` is TRUE or FALSE, `None` is empty, anything else is text. Text is written as text,
never as a formula, so a value starting with `=` is safe here (CSV needs a prefix for that).
"""

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Iterable, Sequence
from xml.sax.saxutils import escape

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_EPOCH = datetime(1899, 12, 30)
_BAD_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")  # not allowed in XML 1.0
_SHEET_NAME_BAD = re.compile(r"[\[\]:*?/\\]")
_MAX_WIDTH = 60
# Styles, by their index in styles.xml's cellXfs.
_PLAIN, _HEADER, _DATE, _DATETIME = 0, 1, 2, 3


@dataclass(frozen=True)
class Sheet:
    """One worksheet: `name` (Excel allows 31 characters, without `[]:*?/\\`), the `header` row and
    the `rows` under it, each a sequence of cell values."""

    name: str
    header: Sequence[str]
    rows: Iterable[Sequence[Any]]


def _column(index: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _text(value: str) -> str:
    return escape(_BAD_XML.sub("", value))


def _serial(value: date) -> str:
    """Excel's day number: days since 30 December 1899, the time of day as a fraction."""
    if isinstance(value, datetime):
        moment = value.replace(tzinfo=None)
        delta = moment - _EPOCH
        return repr(delta.days + delta.seconds / 86400 + delta.microseconds / 86_400_000_000)
    return str((value - _EPOCH.date()).days)


def _cell(reference: str, value: Any, header: bool = False) -> tuple[str, int]:
    """A cell's XML and how wide its text reads, in characters."""
    if value is None or value == "":
        return "", 0
    if isinstance(value, bool):
        return f'<c r="{reference}" t="b"><v>{int(value)}</v></c>', 5
    if isinstance(value, (int, float, Decimal)) and not header:
        number = str(value) if isinstance(value, (int, Decimal)) else repr(value)
        return f'<c r="{reference}"><v>{number}</v></c>', len(number)
    if isinstance(value, datetime) and not header:
        return f'<c r="{reference}" s="{_DATETIME}"><v>{_serial(value)}</v></c>', 16
    if isinstance(value, date) and not header:
        return f'<c r="{reference}" s="{_DATE}"><v>{_serial(value)}</v></c>', 10
    text = str(value)
    style = f' s="{_HEADER}"' if header else ""
    longest = max((len(line) for line in text.splitlines()), default=0)
    return (f'<c r="{reference}"{style} t="inlineStr"><is><t xml:space="preserve">{_text(text)}</t></is></c>',
            longest)


def _sheet_xml(sheet: Sheet) -> str:
    widths = [len(str(name)) for name in sheet.header]
    rows_xml = []
    count = 0
    for index, values in enumerate([list(sheet.header), *map(list, sheet.rows)]):
        count = index + 1
        cells = []
        for column, value in enumerate(values):
            xml, width = _cell(f"{_column(column)}{count}", value, header=index == 0)
            cells.append(xml)
            if column >= len(widths):
                widths.append(width)
            else:
                widths[column] = max(widths[column], width)
        rows_xml.append(f'<row r="{count}">{"".join(cells)}</row>')
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        # The header stays in view while scrolling.
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
        'state="frozen"/></sheetView></sheetViews>',
    ]
    if widths:
        parts.append("<cols>" + "".join(
            f'<col min="{i + 1}" max="{i + 1}" width="{min(max(width, 6) + 2, _MAX_WIDTH)}" customWidth="1"/>'
            for i, width in enumerate(widths)
        ) + "</cols>")
    parts.append(f'<sheetData>{"".join(rows_xml)}</sheetData>')
    if widths:
        parts.append(f'<autoFilter ref="A1:{_column(len(widths) - 1)}{count}"/>')
    parts.append("</worksheet>")
    return "".join(parts)


def _sheet_name(name: str, taken: set[str]) -> str:
    clean = _SHEET_NAME_BAD.sub(" ", name).strip().strip("'")[:31] or "Sheet"
    candidate, number = clean, 2
    while candidate.lower() in taken:
        suffix = f" ({number})"
        candidate, number = clean[:31 - len(suffix)] + suffix, number + 1
    taken.add(candidate.lower())
    return candidate


_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<numFmts count="2"><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/>'
    '<numFmt numFmtId="165" formatCode="dd/mm/yyyy hh:mm"/></numFmts>'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="4">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    '</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    '</styleSheet>'
)


def xlsx_bytes(sheets: Sequence[Sheet]) -> bytes:
    """The workbook as an .xlsx file's bytes. At least one sheet."""
    if not sheets:
        raise ValueError("A workbook needs at least one sheet")
    taken: set[str] = set()
    names = [_sheet_name(sheet.name, taken) for sheet in sheets]
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        + '</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        + "".join(f'<sheet name="{_text(name)}" sheetId="{i}" r:id="rId{i}"/>'
                  for i, name in enumerate(names, start=1))
        + '</sheets></workbook>'
    )
    workbook_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1)
        )
        + f'<Relationship Id="rId{len(sheets) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '</Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/styles.xml", _STYLES)
        for i, sheet in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(sheet))
    return buffer.getvalue()
