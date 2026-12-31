"""Check Business Prime monthly limits against one exact original, offline."""

import argparse
import hashlib
import json
import re
from collections import Counter
from contextlib import closing
from pathlib import Path

import pypdfium2
import tesserocr
from PIL import ImageOps

from app import ocr, sber_limits
from app.documents import PDF_LOCK

SCALES = (4, 4.5, 5)


def cell(image, engine, column, line, scale):
    # Layout of section 2 in the pinned landscape appendix, in PDF points.
    x = (70 + column * 80.86) * 841.92 / 1200
    y = 595.32 - (202.8 + line * 20.195) * 841.92 / 1200
    crop = image.crop(
        (
            (x - 22) * scale,
            image.height - (y + 6.25) * scale,
            (x + 22) * scale,
            image.height - (y - 6.25) * scale,
        )
    )
    bounds = ImageOps.invert(crop.point(lambda v: 0 if v < 180 else 255)).getbbox()
    if not bounds:
        return None
    short = bounds[2] - bounds[0] < scale * 13
    if short:
        crop = crop.crop(bounds)
    engine.SetPageSegMode(
        tesserocr.PSM.SINGLE_WORD if short else tesserocr.PSM.SINGLE_LINE
    )
    engine.SetVariable("tessedit_char_whitelist", "0123456789")
    engine.SetImage(ImageOps.expand(crop, border=3 if short else 20, fill=255))
    try:
        if not engine.Recognize(timeout=2000):
            return None
        text = engine.GetUTF8Text().strip().replace(" ", "")
        return int(text) if re.fullmatch(r"0|[1-9][0-9]{0,3}", text) else None
    finally:
        engine.Clear()


def scan(page, scale):
    with (
        closing(page.render(scale=scale, grayscale=True)) as bitmap,
        tesserocr.PyTessBaseAPI(path=str(ocr.ROOT), lang="rus") as engine,
    ):
        image = bitmap.to_pil()
        return [
            tuple(
                cell(image, engine, (i // 29) * 2 + side, i % 29, scale)
                for side in (0, 1)
            )
            for i in range(196)
        ]


def reconcile(scans):
    expected = list(enumerate(sber_limits.FEES, 5))
    if len(scans) != 3 or len(expected) != 196 or any(len(s) != 196 for s in scans):
        raise ValueError("Для проверки нужны три полных чтения страницы")
    differences = []
    for pair, results in zip(expected, zip(*scans, strict=True), strict=True):
        # Require both numbers from the same cell pair at each agreeing scale.
        winner, votes = Counter(results).most_common(1)[0]
        if votes < 2 or winner != pair:
            raise ValueError(f"Нужна повторная сверка строки с лимитом {pair[0]}")
        if votes < 3:
            differences.append(dict(limit=pair[0], readings=results))
    return dict(
        edition=sber_limits.APPENDIX,
        page=3,
        scales=SCALES,
        pairs=len(expected),
        differences=differences,
    )


def verify(data):
    if hashlib.sha256(data).hexdigest() != sber_limits.APPENDIX:
        raise ValueError("Другая редакция таблицы лимитов")
    if not ocr.ready():
        raise RuntimeError("Требуется проверенная модель русского языка")
    with PDF_LOCK, pypdfium2.PdfDocument(data) as doc, closing(doc[2]) as page:
        if len(doc) != 5 or tuple(round(x, 1) for x in page.get_size()) != (
            841.9,
            595.3,
        ):
            raise ValueError("Геометрия страницы изменилась")
        return reconcile([scan(page, scale) for scale in SCALES])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    print(
        json.dumps(verify(parser.parse_args().source.read_bytes()), ensure_ascii=False)
    )
