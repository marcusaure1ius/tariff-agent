"""Independent, local visual evidence for public business deposit schedules.

Use the PDF ruling lines to locate columns and the printed page to check
the text layer. An agreement here is never an approved reference value.
Unknown layouts stay in the review population, without invented cells.
"""

import io
import math
import re
from contextlib import closing
from pathlib import Path

import pdfplumber
import pypdfium2 as pdfium
import tesserocr
from PIL import ImageOps

from qa.news_pool import compact, digest

RUS = "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225"
DEFAULT_TESSDATA = Path(".local/tessdata")
MAX_PDF = 4_000_000
MAX_COLUMNS = 24
RATE = re.compile(r"(?:0|[1-9][0-9]{0,2})(?:[,.][0-9]{1,6})? ?%")
SCALE = 5
MIN_CONFIDENCE = 80
INSET = 1.8
LIMIT_PIXELS = 22_000_000


class UnknownLayout(ValueError):
    """Unrecognised input stays in the population without alignment claims."""


def expect(value):
    if not value:
        raise UnknownLayout("Проверьте таблицу по оригиналу")


def engine(path=DEFAULT_TESSDATA):
    source = Path(path) / "rus.traineddata"
    if (
        source.is_symlink()
        or not source.is_file()
        or not 0 < source.stat().st_size <= 6_000_000
        or digest(source.read_bytes()) != RUS
    ):
        raise ValueError("Проверьте локальную модель распознавания")
    return tesserocr.PyTessBaseAPI(
        path=str(source.parent.resolve()),
        lang="rus",
        psm=tesserocr.PSM.SINGLE_LINE,
        variables={
            "tessedit_char_whitelist": "0123456789,.% ",
            "classify_enable_learning": "0",
        },
    )


def number(value):
    """Do not silently patch a missing percent sign, digit or decimal mark."""
    if RATE.fullmatch(value):
        return value[:-1].strip().replace(",", ".")
    return None


def status(native, visual, confidence):
    a, b = number(native), number(visual)
    if a is None or b is None:
        return "unreadable"
    if a != b:
        return "disagree"
    return "match" if confidence >= MIN_CONFIDENCE else "low"


def visual(tile, ocr):
    try:
        ocr.SetImage(ImageOps.expand(tile, border=10, fill=255))
        if not ocr.Recognize(timeout=4000):
            return "", 0
        text = compact(ocr.GetUTF8Text())
        score = ocr.MeanTextConf()
        return text, score
    finally:
        ocr.Clear()


def validate_size(width, height, scale):
    expect(all(math.isfinite(n) and 72 < n <= 1600 for n in (width, height)))
    expect(math.ceil(width * scale) * math.ceil(height * scale) <= LIMIT_PIXELS)


def locations(rect, size):
    expect(rect and len(rect) == 4)
    lft, top, right, bot = rect
    width, height = size
    expect(0 <= lft < right <= width and 0 <= top < bot <= height)
    expect(right - lft > 6 and bot - top > 6)
    return [round(10000 * n / z) for n, z in zip(rect, size * 2, strict=True)]


def alignment(table, size):
    """Only accept complete, nonoverlapping rows under the same spanning header."""
    rows = table.rows
    expect(len(rows) == 3)
    title, labels, amounts = (r.cells for r in rows)
    width = len(amounts)
    expect(4 <= width <= 3 + MAX_COLUMNS and len(title) == len(labels) == width)
    expect(all(amounts) and all(labels[2:-1]))
    expect(not any((labels[0], labels[1], labels[-1])))
    expect(title[0] and title[1] and title[-1] and title[2] and not any(title[3:-1]))
    for rect in (*amounts, *labels[2:-1], *title[:3], title[-1]):
        locations(rect, size)
    expect(title[2][0] == amounts[2][0] and title[2][2] == amounts[-2][2])
    for i, cell in enumerate(amounts):
        expect((cell[1], cell[3]) == (amounts[0][1], amounts[0][3]))
        if i:
            expect(amounts[i - 1][2] == cell[0])
        if i in (0, 1, width - 1):
            label = title[i]
        else:
            label = labels[i]
            expect(label[1] == title[2][3])
        expect((label[0], label[2], label[3]) == (cell[0], cell[2], cell[1]))
    return labels, amounts


def inspect_table(page, image, ocr):
    size = (page.width, page.height)
    tables = page.find_tables()
    expect(len(tables) == 1)
    table = tables[0]
    labels, amounts = alignment(table, size)
    text = table.extract()
    expect(len(text) == 3 and all(len(r) == len(amounts) for r in text))
    top, bottom = table.bbox[1], table.bbox[3]
    expect(0 < top < bottom < page.height)
    period = page.crop((0, 0, page.width, top)).extract_text()
    note = page.crop((0, bottom, page.width, page.height)).extract_text()
    cols = []
    for i in range(2, len(amounts) - 1):
        lft, up, right, down = amounts[i]
        tile = image.crop(
            tuple(
                round(n * SCALE)
                for n in (lft + INSET, up + INSET, right - INSET, down - INSET)
            )
        )
        pixels, confidence = visual(tile, ocr)
        native = compact(text[2][i] or "")
        cols.append(
            dict(
                header=compact(text[1][i] or ""),
                labelBox=locations(labels[i], size),
                rateBox=locations(amounts[i], size),
                native=native,
                printed=pixels,
                confidence=confidence,
                status=status(native, pixels, confidence),
            )
        )
    return dict(
        layout="grid",
        page=1,
        grid=locations(table.bbox, size),
        period=compact(period or ""),
        method=compact(note or ""),
        columns=cols,
        context=[compact(text[2][i] or "") for i in (0, 1, -1)],
    )


def read(data, ocr):
    """Reject unexpected page types without guessing the bank's layout."""
    try:
        expect(0 < len(data) <= MAX_PDF and data.startswith(b"%PDF-"))
        with (
            pdfplumber.open(io.BytesIO(data)) as f,
            closing(pdfium.PdfDocument(data)) as doc,
        ):
            expect(len(doc) == len(f.pages) == 1)
            page = f.pages[0]
            expect(page.rotation == 0 and page.bbox[:2] == (0, 0))
            expect(len(page.chars) < 10_000 and len(page.edges) < 1500)
            with closing(doc[0]) as pdf:
                w, h = pdf.get_size()
                validate_size(w, h, SCALE)
                expect(abs(page.width - w) < 0.1 and abs(page.height - h) < 0.1)
                with closing(pdf.render(scale=SCALE, grayscale=True)) as bitmap:
                    return inspect_table(page, bitmap.to_pil(), ocr)
    except UnknownLayout:
        return dict(layout="manual", columns=[])
