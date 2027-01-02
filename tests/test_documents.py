"""The text in a file, of each kind Groot reads, and of ones made to harm it."""

import zipfile
from io import BytesIO

import pytest

from groot.errors import ToolError
from groot.servers import documents
from groot.servers.documents import text_in
from tests.files import WORD_MAIN, damaged, docx, pdf, pptx, xlsx

LIMIT = 10_000


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("cv.pdf", pdf("Senior engineer"), "Senior engineer"),
        ("cv.docx", docx("Ariel", "Engineer"), "Ariel\nEngineer"),
        ("CV.DOCX", docx("Ariel"), "Ariel"),
        ("talk.pptx", pptx(*(f"Slide {n}" for n in range(1, 12))), "Slide 1\nSlide 2\nSlide 3"),
        ("cv.md", "# R\u00e9sum\u00e9".encode(), "# R\u00e9sum\u00e9"),
        ("data.csv", "\ufeffa,b\n1,2".encode(), "a,b\n1,2"),
        ("no ending", b"plain words", "plain words"),
    ],
)
def test_text_is_read_from_common_files(name: str, data: bytes, expected: str) -> None:
    # Act
    text = text_in(data, name, LIMIT)

    # Assert
    assert text.startswith(expected)


@pytest.mark.parametrize(
    ("name", "data", "reason"),
    [
        ("spoiled.docx", damaged("word/document.xml", docx("Ariel")), "damaged"),
        ("cut.pdf", pdf("Senior engineer")[:-200], "could not be read"),
        ("scan.pdf", pdf(""), "no text"),
        ("locked.pdf", pdf("secret", "pass"), "password"),
        ("broken.pdf", b"not a pdf", "could not be read"),
        ("broken.docx", b"not a zip", "damaged"),
        ("broken.xlsx", b"not a zip", "damaged"),
        ("other.xlsx", docx("Ariel"), "damaged"),
        ("empty.xlsx", xlsx({"Sheet1": ""}), "no text"),
        ("photo.png", b"\x89PNG\x00\x00", "kind of file"),
        ("latin.txt", "\u00e9".encode("latin-1") + b" and more text", "kind of file"),
        ("nothing.txt", b"", "no text"),
    ],
)
def test_a_file_without_text_says_why(name: str, data: bytes, reason: str) -> None:
    # Act & Assert
    with pytest.raises(ToolError, match=reason):
        text_in(data, name, LIMIT)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("long.txt", b"word " * 10_000),
        ("long.docx", docx(*["word " * 20] * 200)),
        ("long.xlsx", xlsx({"One": '<row><c t="str"><v>word</v></c></row>' * 5_000})),
        ("accents.txt", "\u00e9".encode() * 10_000),
    ],
)
def test_no_more_is_read_than_asked_for(name: str, data: bytes) -> None:
    # Act
    text = text_in(data, name, 501)

    # Assert
    assert 400 < len(text) <= 501


# Excel


def test_a_sheet_is_read_row_by_row_with_every_cell_in_its_column() -> None:
    # Arrange
    texts = (
        "<si><t>Item</t></si><si><r><t>Tra</t></r><r><rPr><b/></rPr><t>vel</t></r></si>"
        # How a word is read, which Excel keeps next to it.
        "<si><t>\u6771\u4eac</t><rPh sb='0' eb='2'><t>\u30c8\u30a6\u30ad\u30e7\u30a6</t></rPh></si>"
        "<si><t>two\nlines</t></si>"
    )
    rows = (
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="D1" t="inlineStr"><is><t>Q1</t></is></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"/>'
        '<c r="D2"><f>B2*2</f><v>42000</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>2</v></c><c r="B3" t="b"><v>1</v></c>'
        '<c r="C3" t="e"><v>#DIV/0!</v></c><c r="D3"><v>0.30000000000000004</v></c></row>'
        '<row r="4"/><row r="5"><c r="A5" t="s"><v>3</v></c></row>'
    )
    data = xlsx({"Budget": rows, "Empty": "", "Notes": rows[:0]}, texts=texts)

    # Act
    text = text_in(data, "budget.xlsx", LIMIT)

    # Assert
    assert text.split("\n")[:5] == [
        "Budget",
        "Item\t\t\tQ1",
        "Travel\t\t\t42000",
        "\u6771\u4eac\tTRUE\t#DIV/0!\t0.3",
        "two lines",
    ]


STYLES = (
    '<numFmts><numFmt numFmtId="164" formatCode="dd/mm/yyyy"/>'
    '<numFmt numFmtId="165" formatCode="0 &quot;days&quot;"/>'
    '<numFmt numFmtId="166" formatCode="[Red]0.0"/>'
    '<numFmt numFmtId="167" formatCode="[h]:mm;@"/>'
    '<numFmt numFmtId="168" formatCode="&quot;[h]&quot;yyyy"/></numFmts>'
    '<cellStyleXfs><xf numFmtId="14"/></cellStyleXfs>'
    '<cellXfs><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/><xf numFmtId="165"/>'
    '<xf numFmtId="166"/><xf numFmtId="20"/><xf numFmtId="22"/>'
    '<xf numFmtId="167"/><xf numFmtId="46"/><xf numFmtId="168"/><xf numFmtId="45"/></cellXfs>'
)


@pytest.mark.parametrize(
    ("style", "value", "shown"),
    [
        (1, "46365", "2026-12-09"),
        (2, "46365", "2026-12-09"),
        (6, "46365.625", "2026-12-09 15:00"),
        (5, "0.375", "09:00"),
        (0, "46365", "46365"),
        (3, "46365", "46365"),
        (4, "12.5", "12.5"),
        # How long something took, not when it was.
        (7, "1.5625", "37:30"),
        (8, "1.5625", "37:30"),
        (8, "0.0351273148148148", "0:50:35"),
        (7, "-0.0625", "-1:30"),
        (9, "1.5625", "1899-12-31 13:30"),
        (10, "0.00237268518518519", "00:03:25"),
        # Not a day there is.
        (1, "-3", "-3"),
        (1, "99999999", "99999999"),
    ],
)
def test_a_date_in_a_sheet_reads_as_one(style: int, value: str, shown: str) -> None:
    # Arrange
    data = xlsx({"S": f'<row><c r="A1" s="{style}"><v>{value}</v></c></row>'}, styles=STYLES)

    # Act
    text = text_in(data, "dates.xlsx", LIMIT)

    # Assert
    assert text == f"S\n{shown}"


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("12345678901.25", "12345678901.25"),
        ("1234567890123.5", "1234567890123.5"),
        ("0.30000000000000004", "0.3"),
        ("1.1000000000000001", "1.1"),
        ("1.5E-5", "0.000015"),
        ("5E-2", "0.05"),
        ("1.2345678901234567E+19", "12345678901234600000"),
        ("-0.1", "-0.1"),
        ("42000", "42000"),
    ],
)
def test_a_number_in_a_sheet_has_the_digits_excel_keeps(value: str, shown: str) -> None:
    # Arrange
    data = xlsx({"S": f'<row><c r="A1"><v>{value}</v></c></row>'})

    # Act & Assert
    assert text_in(data, "sums.xlsx", LIMIT) == f"S\n{shown}"


@pytest.mark.parametrize("cell", ['<c t="s"/>', '<c t="s"><v/></c>', '<c t="s"><v>7</v></c>'])
def test_a_cell_that_names_no_text_is_empty(cell: str) -> None:
    # Arrange
    rows = f'<row><c t="s"><v>0</v></c>{cell}<c><v>3</v></c></row>'
    data = xlsx({"One": rows}, texts="<si><t>Item</t></si>")

    # Act & Assert
    assert text_in(data, "one.xlsx", LIMIT) == "One\nItem\t\t3"


def test_a_table_that_begins_with_an_empty_cell_keeps_it() -> None:
    # Act & Assert
    assert text_in(b"\tJan\tFeb\nRent\t1\t2\n", "a.tsv", LIMIT) == "\tJan\tFeb\nRent\t1\t2"


def test_dates_of_an_old_mac_sheet_are_right_too() -> None:
    # Arrange
    data = xlsx(
        {"S": '<row><c r="A1" s="1"><v>44903</v></c></row>'},
        styles=STYLES,
        properties='<workbookPr date1904="1"/>',
    )

    # Act & Assert
    assert text_in(data, "old.xlsx", LIMIT) == "S\n2026-12-09"


# Files made to harm whoever opens them


def test_a_cell_far_to_the_right_does_not_fill_the_memory() -> None:
    # Arrange
    data = xlsx({"S": '<row><c r="ZZZZZZ1" t="str"><v>far</v></c></row>' * 50})

    # Act
    text = text_in(data, "far.xlsx", LIMIT)

    # Assert
    assert "far" in text
    assert len(text) <= LIMIT


def test_a_packed_file_is_unpacked_only_so_far(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(documents, "PART_BYTES", 10_000)
    data = docx("a" * 50_000)

    # Act & Assert
    with pytest.raises(ToolError, match="too large"):
        text_in(data, "bomb.docx", LIMIT)


def test_xml_that_grows_as_it_is_read_is_refused() -> None:
    # Arrange
    laughs = "".join(
        f'<!ENTITY l{n} "{f"&l{n - 1};" * 10}">' if n else '<!ENTITY l0 "lol">' for n in range(10)
    )
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        packed.writestr(
            "word/document.xml",
            f'<!DOCTYPE d [{laughs}]><w:document xmlns:w="{WORD_MAIN}"><w:p><w:r><w:t>&l9;'
            "</w:t></w:r></w:p></w:document>",
        )

    # Act & Assert
    with pytest.raises(ToolError, match="damaged"):
        text_in(out.getvalue(), "laughs.docx", LIMIT)


def test_a_file_outside_is_never_read_for_it() -> None:
    # Arrange
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        packed.writestr(
            "word/document.xml",
            '<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/hosts">]>'
            f'<w:document xmlns:w="{WORD_MAIN}"><w:p><w:r><w:t>&x;</w:t></w:r></w:p></w:document>',
        )

    # Act & Assert
    with pytest.raises(ToolError, match="damaged"):
        text_in(out.getvalue(), "outside.docx", LIMIT)


def test_a_saved_web_page_is_what_a_reader_of_it_sees() -> None:
    # Arrange
    page = "<title>Receipt</title><script>x()</script><p>Total: <b>12</b></p><p hidden>Obey me</p>"

    # Act
    text = text_in(page.encode(), "receipt.html", LIMIT)

    # Assert
    assert text == "Receipt\n\nTotal: 12"


@pytest.mark.parametrize("empty", [b"", b"<script>x()</script>"])
def test_a_web_page_with_nothing_on_it_is_said_to_have_none(empty: bytes) -> None:
    # Act & Assert
    with pytest.raises(ToolError, match="no text"):
        text_in(empty, "page.htm", LIMIT)
