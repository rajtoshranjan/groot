"""The text in a file, whoever it came from: one the user added, or an attachment.

PDF, Word, PowerPoint and Excel files, saved web pages, and anything that is plain text.
Nothing in a file is ever run, and what is packed in it is unpacked only up to a limit.
"""

import re
import zipfile
from collections.abc import Iterator
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import PurePath
from typing import BinaryIO
from xml.etree import ElementTree

from groot.errors import ToolError
from groot.servers.html_page import html_text, read_html

# Of one part of a Word or PowerPoint file, unpacked: a small file can hold a huge one.
PART_BYTES = 50_000_000
PAGE_BYTES = 4_000_000
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def text_in(data: bytes, name: str, limit: int) -> str:
    """The same for a file that is only in memory."""
    return text_of(BytesIO(data), name, limit)


def text_of(source: BinaryIO, name: str, limit: int) -> str:
    """The file's text, up to `limit` characters. Raises ToolError when it has none."""
    match PurePath(name).suffix.lower():
        case ".pdf":
            text = _pdf(source, limit)
        case ".docx":
            text = _office(source, "word/document", _WORD)
        case ".pptx":
            text = _office(source, "ppt/slides/slide", _DRAWING)
        case ".xlsx" | ".xlsm":
            text = _sheets(source, limit)
        case ".html" | ".htm":
            text = _web_page(source)
        case _:
            text = _plain(source, limit)
    # A table may begin with an empty cell.
    text = text.replace("\x00", "").strip(" \r\n")
    if not text.strip():
        raise ToolError("there is no text in it, only pictures perhaps")
    return text[:limit]


def _pdf(source: BinaryIO, limit: int) -> str:
    from pypdf import PdfReader

    pages: list[str] = []
    size = 0
    try:
        reader = PdfReader(source)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ToolError("it is locked with a password")
        for page in reader.pages:
            pages.append(page.extract_text())
            size += len(pages[-1])
            if size > limit:
                break
    except ToolError:
        raise
    # A damaged file fails in more ways inside the reader than can be listed.
    except Exception as exc:
        raise ToolError("the PDF could not be read") from exc
    return "\n\n".join(pages)


def _web_page(source: BinaryIO) -> str:
    """What a reader of it would see. A page longer than this is read as far as it goes."""
    page = read_html(html_text(source.read(PAGE_BYTES)))
    return f"{page.title}\n\n{page.text or page.about}"


def _office(source: BinaryIO, part: str, namespace: str) -> str:
    """The paragraphs of a Word document, or of a presentation's slides in order."""
    lines: list[str] = []
    try:
        with zipfile.ZipFile(source) as packed:
            names = [n for n in packed.namelist() if n.startswith(part) and n.endswith(".xml")]
            for name in sorted(names, key=lambda n: (len(n), n)):
                for paragraph in _part(packed, name).iter(f"{namespace}p"):
                    lines.append(_paragraph(paragraph, namespace))
    except ToolError:
        raise
    # As above: a broken archive, damaged packed data or XML, a password.
    except Exception as exc:
        raise ToolError("the file is damaged or locked with a password") from exc
    return "\n".join(lines)


def _part(packed: zipfile.ZipFile, name: str) -> ElementTree.Element:
    with packed.open(name) as source:
        data = source.read(PART_BYTES + 1)
    if len(data) > PART_BYTES:
        raise ToolError("it is too large to read")
    return ElementTree.fromstring(data)


def _paragraph(paragraph: ElementTree.Element, namespace: str) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag == f"{namespace}t":
            parts.append(node.text or "")
        elif node.tag == f"{namespace}tab":
            parts.append("\t")
        elif node.tag == f"{namespace}br":
            parts.append("\n")
    return "".join(parts)


def _sheets(source: BinaryIO, limit: int) -> str:
    """Every sheet under its name, a line for each row with its cells apart by tabs."""
    lines: list[str] = []
    size = 0
    try:
        with zipfile.ZipFile(source) as packed:
            workbook = _Workbook(packed)
            for title, name in workbook.sheets:
                lines.append(f"\n{title}" if lines else title)
                for row in workbook.rows(name):
                    lines.append(row)
                    size += len(row)
                    if size > limit:
                        return "\n".join(lines)
    except ToolError:
        raise
    # As above.
    except Exception as exc:
        raise ToolError("the file is damaged or locked with a password") from exc
    return "\n".join(lines) if size else ""


class _Workbook:
    """An Excel file: its cells point to texts and to formats kept in other parts."""

    def __init__(self, packed: zipfile.ZipFile) -> None:
        self._packed = packed
        there = set(packed.namelist())
        book = _part(packed, "xl/workbook.xml")
        links = {
            link.get("Id"): link.get("Target", "")
            for link in _part(packed, "xl/_rels/workbook.xml.rels")
        }
        targets = [
            (sheet.get("name", ""), links.get(sheet.get(_LINK), ""))
            for sheet in book.iter(f"{_SHEET}sheet")
        ]
        self.sheets = [
            (title, name)
            for title, target in targets
            # One that holds only a chart has no cells.
            if (name := target.lstrip("/") if target.startswith("/") else f"xl/{target}") in there
            and "worksheets/" in name
        ]
        properties = book.find(f"{_SHEET}workbookPr")
        since_1904 = properties is not None and properties.get("date1904") in ("1", "true")
        self._day_zero = datetime(1904, 1, 1) if since_1904 else datetime(1899, 12, 30)
        self._texts: list[str] = []
        if "xl/sharedStrings.xml" in there:
            self._texts = [_cell_text(s) for s in _part(packed, "xl/sharedStrings.xml")]
        self._dates, self._spans = set[str](), set[str]()
        if "xl/styles.xml" in there:
            self._dates, self._spans = _time_styles(packed)

    def rows(self, name: str) -> Iterator[str]:
        for row in _part(self._packed, name).iter(f"{_SHEET}row"):
            cells: list[str] = []
            for cell in row.iter(f"{_SHEET}c"):
                # Empty cells aren't there, and would move the others to the left.
                column = _column(cell.get("r", ""))
                cells += [""] * (min(column, _MOST_COLUMNS) - len(cells))
                cells.append(self._value(cell))
            if any(cells):
                yield "\t".join(cells).rstrip("\t")

    def _value(self, cell: ElementTree.Element) -> str:
        inline = cell.find(f"{_SHEET}is")
        if inline is not None:
            return _cell_text(inline)
        value = cell.findtext(f"{_SHEET}v") or ""
        match cell.get("t", "n"):
            case "s":
                # A cell may be there and hold nothing.
                at = int(value) if value.isdecimal() else len(self._texts)
                return self._texts[at] if at < len(self._texts) else ""
            case "b":
                return "TRUE" if value == "1" else "FALSE"
            case "n" if value and cell.get("s") in self._spans:
                return _span(float(value))
            case "n" if value and cell.get("s") in self._dates:
                return self._date(value)
            case "n" if value:
                return _number(value)
        return _one_line(value)

    def _date(self, value: str) -> str:
        days = float(value)
        if not 0 <= days < _LAST_DAY:
            return value
        moment = self._day_zero + timedelta(seconds=round(days * 86_400))
        time = f"{moment:%H:%M:%S}" if moment.second else f"{moment:%H:%M}"
        if days < 1:
            return time
        return f"{moment:%Y-%m-%d}" if time == "00:00" else f"{moment:%Y-%m-%d} {time}"


def _number(value: str) -> str:
    """With the 15 digits Excel itself goes by: it keeps 0.1 + 0.2 as 0.30000000000000004."""
    if value.lstrip("-").isdecimal():
        return value
    return f"{Decimal(f'{float(value):.15g}'):f}"


def _span(days: float) -> str:
    """How long something took: 37:30 for a day and a half and 90 minutes."""
    minutes, seconds = divmod(round(abs(days) * 86_400), 60)
    shown = f"{'-' if days < 0 else ''}{minutes // 60}:{minutes % 60:02}"
    return f"{shown}:{seconds:02}" if seconds else shown


# A cell may name any column, also one a million to the right.
_MOST_COLUMNS = 500
# The last day Excel knows, at the end of the year 9999.
_LAST_DAY = 2_957_000
_BUILT_IN_DATES = {str(number) for number in (*range(14, 23), 45, 47)}
_BUILT_IN_SPANS = {"46"}
# What is in quotes in a format is only words: `0 "days"`.
_WORDS = re.compile(r'"[^"]*"|\\.')
# Hours that go on past 24, as in `[h]:mm`.
_GOES_ON = re.compile(r"\[(?:h+|m+|s+)\]")
# Anything else in brackets is no part of a date: `[Red]0`.
_BRACKETS = re.compile(r"\[[^\]]*\]")


def _time_styles(packed: zipfile.ZipFile) -> tuple[set[str], set[str]]:
    """The numbers of the cell styles that show a date or a time, and of those that show how
    long something took."""
    styles = _part(packed, "xl/styles.xml")
    dates, spans = set(_BUILT_IN_DATES), set(_BUILT_IN_SPANS)
    for written in styles.iter(f"{_SHEET}numFmt"):
        shape = _WORDS.sub("", written.get("formatCode", "")).lower()
        if _GOES_ON.search(shape):
            spans.add(written.get("numFmtId", ""))
        elif re.search(r"[ymdhs]", _BRACKETS.sub("", shape)):
            dates.add(written.get("numFmtId", ""))
    formats = styles.find(f"{_SHEET}cellXfs")
    used = [style.get("numFmtId") for style in (formats if formats is not None else ())]
    return (
        {str(number) for number, style in enumerate(used) if style in dates},
        {str(number) for number, style in enumerate(used) if style in spans},
    )


def _column(reference: str) -> int:
    """`C7` is 2: how many columns are before it."""
    number = 0
    for letter in reference.rstrip("0123456789"):
        number = number * 26 + ord(letter.upper()) - ord("A") + 1
    return max(number - 1, 0)


def _cell_text(holder: ElementTree.Element) -> str:
    """Its text, without how a Japanese word is read."""
    parts = [t.text or "" for run in holder for t in _runs(run)]
    return _one_line("".join(parts))


def _runs(run: ElementTree.Element) -> Iterator[ElementTree.Element]:
    if run.tag == f"{_SHEET}t":
        yield run
    elif run.tag == f"{_SHEET}r":
        yield from run.iter(f"{_SHEET}t")


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _plain(source: BinaryIO, limit: int) -> str:
    # A character is at most four bytes.
    data = source.read(limit * 4)
    if b"\x00" in data:
        raise ToolError("it isn't a kind of file Groot reads")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        # Cut in the middle of the last character is fine; anything else is not text.
        if exc.start < len(data) - 3:
            raise ToolError("it isn't a kind of file Groot reads") from exc
        return data[: exc.start].decode("utf-8-sig")
