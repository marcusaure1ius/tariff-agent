"""Read one VTB archive grid for offline quality research, independently of pricing.

No formula evaluation, office application, network, stylesheet inference or workbook
macros. Hidden, differently structured and incomplete tables are explicit review items.
"""

import re
from io import BytesIO
from zipfile import ZipFile

from app import word
from qa import vtb_frame
from qa.news_pool import digest, encoded

SHEET = "1_17"
FIELDS = ("B", "C", "D", "E", "F", "G")
LABEL = re.compile(
    r"\b(?:стоимость|плата за(?: использование| обслуживание)?|вознаграждение за)\s+"
    r"пакет(?:а)?\s+услуг\b",
    re.I,
)
MAX_ROWS = 12_000
MAX_CHARS = 2_000_000
MAX_CARDS = 250
CAP = 900
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


class Unsupported(ValueError):
    """The workbook remains in the frame even when there is no automatic reading."""


def fail(code):
    raise Unsupported(code)


def parse(book, name):
    try:
        return word.parse(book, name)
    except (KeyError, ValueError, SyntaxError):
        fail("invalidXml")


def sheet_path(z):
    tabs = parse(z, "xl/workbook.xml").findall(f"{NS}sheets/{NS}sheet")
    sheets = [t for t in tabs if t.get("name", "").casefold() == SHEET.casefold()]
    if len(sheets) != 1 or not sheets[0].get(RID):
        fail("layout")
    if sheets[0].get("state", "visible") != "visible":
        fail("hiddenSheet")
    relations = parse(z, "xl/_rels/workbook.xml.rels")
    targets = [x for x in relations if x.get("Id") == sheets[0].get(RID)]
    if len(targets) != 1:
        fail("relation")
    target = targets[0]
    if (
        target.get("TargetMode", "Internal") != "Internal"
        or target.get("Type")
        != "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"
        or not re.fullmatch(
            r"(?:/xl/)?worksheets/sheet[1-9]\d{0,4}\.xml", target.get("Target", "")
        )
    ):
        fail("relation")
    return "xl/" + target.get("Target").removeprefix("/xl/")


def text(element):
    # Exclude phonetic hints. Preserve rich text as a single displayed value.
    if element is None:
        return ""
    return "".join(
        part.text or ""
        for node in element
        for part in (
            [node]
            if node.tag == NS + "t"
            else node.findall(NS + "t")
            if node.tag == NS + "r"
            else []
        )
    )


def value(cell, shared):
    if cell.find(NS + "f") is not None:
        # Even a cached, ostensibly numeric result is not an original literal.
        fail("formula")
    kind = cell.get("t", "n")
    raw = cell.findtext(NS + "v") or ""
    if kind == "s":
        if not re.fullmatch(r"[0-9]{1,6}", raw) or int(raw) >= len(shared):
            fail("sharedString")
        raw = shared[int(raw)]
    elif kind == "inlineStr":
        raw = text(cell.find(NS + "is"))
    elif kind not in ("n", "str"):
        fail("unsupportedType")
    # A literal cell, including a non-breaking space, remains bound to the
    # original workbook. Collapse whitespace only for the blinded prompt.
    return " ".join(raw.split())


def number(raw, maximum):
    if not re.fullmatch(r"[1-9]\d{0,5}", raw or "") or int(raw) > maximum:
        fail("layout")
    return int(raw)


def grid(raw):
    if not vtb_frame.spreadsheet(raw):
        fail("container")
    with ZipFile(BytesIO(raw)) as z:
        xml = sheet_path(z)
        sheet = parse(z, xml)
        shared = (
            [text(si) for si in parse(z, "xl/sharedStrings.xml")]
            if "xl/sharedStrings.xml" in z.namelist()
            else []
        )
    if sheet.tag != NS + "worksheet" or sheet.find(NS + "sheetData") is None:
        fail("layout")
    for column in sheet.findall(f"{NS}cols/{NS}col"):
        if column.get("hidden", "0") in ("0", "false"):
            continue
        if (
            number(column.get("min"), 16384) <= 7
            and number(column.get("max"), 16384) >= 2
        ):
            fail("hiddenColumn")
    result = {}
    size = 0
    last = 0
    for row in sheet.findall(f"{NS}sheetData/{NS}row"):
        pos = number(row.get("r"), MAX_ROWS)
        if pos <= last:
            fail("order")
        last = pos
        if row.get("hidden", "0") not in ("0", "false"):
            fail("hiddenRow")
        cells = {}
        for cell in row.findall(NS + "c"):
            address = re.fullmatch(r"([A-Z]{1,3})([1-9]\d{0,5})", cell.get("r", ""))
            if not address or int(address[2]) != pos or address[1] in cells:
                fail("coordinate")
            if address[1] not in FIELDS:
                continue
            v = value(cell, shared)
            size += len(v)
            if size > MAX_CHARS:
                fail("size")
            cells[address[1]] = v
        if any(cells.values()):
            result[pos] = [cells.get(col, "") for col in FIELDS]
    if not result:
        fail("empty")
    return result


def clips(raw):
    lines = grid(raw)
    cards = []
    for pos, cells in lines.items():
        # Locate a label in column D, then present the literal adjacent cells.
        # The line above gives context only, with no inferred package linkage.
        if not LABEL.search(cells[2]):
            continue
        if len(cards) >= MAX_CARDS:
            fail("tooMany")
        before = lines.get(pos - 1, [""] * len(FIELDS))
        context = before[2]
        if any(len(x) > CAP for x in (context, *cells)):
            fail("longText")
        question = dict(context=context, label=cells[2], values=cells[3:])
        cards.append(
            (
                question,
                dict(
                    sheet=SHEET,
                    row=pos,
                    address=f"D{pos}:G{pos}",
                    text=digest(encoded([before, cells])),
                ),
            )
        )
    return cards
