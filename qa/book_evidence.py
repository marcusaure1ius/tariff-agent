"""Read-only page previews. Reviewers see the original layout without fetching a URL."""

import base64
import math
from collections import defaultdict
from io import BytesIO

import pypdfium2 as pdf

from qa import book_passages, editions

MAX_PREVIEWS = 96
MAX_BYTES = 25_000_000


def image(page):
    width, height = page.get_size()
    if not all(math.isfinite(v) and 1 <= v <= 6500 for v in (width, height)):
        raise ValueError("Некорректный размер страницы")
    bitmap = page.render(
        scale=min(2.35, 1430 / width, 2100 / height),
        grayscale=True,
        may_draw_forms=False,
        draw_annots=False,
    )
    try:
        with bitmap.to_pil() as raster:
            buf = BytesIO()
            raster.save(buf, format="PNG")
            return base64.b64encode(buf.getvalue()).decode("ascii")
    finally:
        bitmap.close()


def location(page, layer, text, row):
    # Never guess a position when dates repeat or the PDF's reading order differs.
    needle = row["mark"]
    start = row["offset"]
    if (
        page.get_rotation() != 0
        or text.count(needle) != 1
        or text[start : start + len(needle)] != needle
    ):
        return None
    search = layer.search(needle, match_case=True)
    try:
        hit = search.get_next()
        if not hit or search.get_next():
            return None
    finally:
        search.close()
    first, size = hit
    if (
        not 0 < size <= 160
        or book_passages.normalized(layer.get_text_range(first, size)) != needle
    ):
        return None
    x0, y0, x1, y1 = page.get_bbox()
    if x0 >= x1 or y0 >= y1:
        return None
    boxes = [layer.get_charbox(index) for index in range(first, first + size)]
    coords = [
        (min(b[0] for b in boxes) - x0) / (x1 - x0),
        (y1 - max(b[3] for b in boxes)) / (y1 - y0),
        (max(b[2] for b in boxes) - x0) / (x1 - x0),
        (y1 - min(b[1] for b in boxes)) / (y1 - y0),
    ]
    if (
        not all(0 <= v <= 1 for v in coords)
        or coords[0] >= coords[2]
        or not 0 < coords[3] - coords[1] < 0.045
    ):
        return None
    return [round(v * 100, 4) for v in coords]


def illustrated(folder, packet):
    # Model inputs and stored blind answers are never rewritten.
    groups = defaultdict(lambda: defaultdict(list))
    for r in packet["passages"]:
        groups[r["document"]][r["page"]].append(dict(r))
    if sum(map(len, groups.values())) > MAX_PREVIEWS:
        raise ValueError("Слишком много страниц для одного локального файла")
    mapped = {}
    images = {}
    stored = 0
    for sha, sheets in groups.items():
        raw = editions.original(folder / "originals", sha)
        with pdf.PdfDocument(raw) as doc:
            for n, rows in sheets.items():
                if not 1 <= n <= len(doc):
                    raise ValueError("Страница вне документа")
                page = doc[n - 1]
                try:
                    payload = image(page)
                    stored += len(payload)
                    if stored > MAX_BYTES:
                        raise ValueError("Превышен лимит размера локального просмотра")
                    token = f"{sha}.{n}"
                    images[token] = payload
                    layer = page.get_textpage()
                    try:
                        text = book_passages.normalized(layer.get_text_bounded())
                        for row in rows:
                            at = row["offset"]
                            left = at - len(row["left"])
                            fragment = row["left"] + row["mark"] + row["right"]
                            if left < 0 or not text.startswith(fragment, left):
                                raise ValueError("Не совпал фрагмент первоисточника")
                            mapped[row["id"]] = dict(
                                row, picture=token, box=location(page, layer, text, row)
                            )
                    finally:
                        layer.close()
                finally:
                    page.close()
    return dict(
        packet, pictures=images, passages=[mapped[r["id"]] for r in packet["passages"]]
    )
