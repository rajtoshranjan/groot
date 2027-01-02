"""Files of the kinds people send, made as the programs that write them do."""

import zipfile
from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

WORD_MAIN = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


def pdf(text: str, password: str = "") -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    if text:
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = content
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def docx(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in paragraphs)
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        packed.writestr(
            "word/document.xml", f'<w:document xmlns:w="{WORD_MAIN}">{body}</w:document>'
        )
    return out.getvalue()


def damaged(name: str, data: bytes) -> bytes:
    """The same file with the inside of its packed part spoiled."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as whole, zipfile.ZipFile(out, "w", 8) as packed:
        packed.writestr(name, whole.read(name) * 50)
        start = packed.getinfo(name).header_offset + 30 + len(name)
    spoiled = bytearray(out.getvalue())
    spoiled[start : start + 20] = b"\xff" * 20
    return bytes(spoiled)


def pptx(*slides: str) -> bytes:
    """A slide for each text. Its parts are kept in no order, as some programs do."""
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        for number in reversed(range(len(slides))):
            packed.writestr(
                f"ppt/slides/slide{number + 1}.xml",
                f'<p:sld xmlns:p="p" xmlns:a="{DRAWING}"><a:p><a:r><a:t>{slides[number]}</a:t>'
                "</a:r></a:p></p:sld>",
            )
    return out.getvalue()


def xlsx(
    sheets: dict[str, str],
    *,
    texts: str = "",
    styles: str = "",
    properties: str = "",
    extra: dict[str, str] | None = None,
) -> bytes:
    """Sheets by name, each with its rows as XML, and the parts their cells point to."""
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    names = "".join(
        f'<sheet name="{name}" sheetId="{at}" r:id="rId{at}"/>' for at, name in enumerate(sheets, 1)
    )
    links = "".join(
        f'<Relationship Id="rId{at}" Target="worksheets/sheet{at}.xml"/>'
        for at in range(1, len(sheets) + 1)
    )
    parts = {
        "xl/workbook.xml": f'<workbook xmlns="{SHEET}" xmlns:r="{relations}">{properties}'
        f"<sheets>{names}</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f"<Relationships>{links}</Relationships>",
    }
    for at, rows in enumerate(sheets.values(), 1):
        parts[f"xl/worksheets/sheet{at}.xml"] = (
            f'<worksheet xmlns="{SHEET}"><sheetData>{rows}</sheetData></worksheet>'
        )
    if texts:
        parts["xl/sharedStrings.xml"] = f'<sst xmlns="{SHEET}">{texts}</sst>'
    if styles:
        parts["xl/styles.xml"] = f'<styleSheet xmlns="{SHEET}">{styles}</styleSheet>'
    out = BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as packed:
        for name, xml in (parts | (extra or {})).items():
            packed.writestr(name, xml)
    return out.getvalue()
