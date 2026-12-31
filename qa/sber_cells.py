"""Offline check of numbered Sber scan cells. Never reuses a template on a new edition."""

import argparse
import hashlib
import json
import re
from contextlib import closing
from pathlib import Path

import pypdfium2
import tesserocr
from PIL import ImageOps

from app import ocr, sber_scan
from app.documents import PDF_LOCK


def digits(image, engine, rect, scale, *, white=False, single=False):
    left, bottom, right, top = rect
    # PDF coordinates are in points, with the origin at the lower left.
    h = image.height
    box = (left * scale, h - top * scale, right * scale, h - bottom * scale)
    cell = image.crop(box)
    if white:
        cell = ImageOps.invert(cell)
    engine.SetPageSegMode(
        tesserocr.PSM.SINGLE_CHAR if single else tesserocr.PSM.SINGLE_LINE
    )
    engine.SetVariable("tessedit_char_whitelist", "" if single else "0123456789")
    engine.SetImage(ImageOps.expand(cell, border=20, fill=255))
    if not engine.Recognize(timeout=2500):
        raise ValueError("Не удалось прочитать ячейку")
    value = engine.GetUTF8Text().strip()
    engine.Clear()
    if not re.fullmatch(r"0|[1-9][0-9]{0,4}", value):
        raise ValueError(f"Ячейка {rect} не содержит однозначного числа")
    return int(value)


def page_values(image, engine, scale):
    def read(rect, **options):
        return digits(image, engine, rect, scale, **options)

    columns = (32, 121, 210, 300, 390, 479)
    return dict(
        waived=read((32, 524, 47, 546), single=True),
        monthly=[
            read((x, 495, x + (48 if i else 42), 523), white=bool(i))
            for i, x in enumerate(columns)
        ],
        free=[read((x, 279, x + 78, 292)) for x in columns],
        payment=[read((x, 122, x + 78, 136)) for x in columns],
    )


def verify(data):
    if hashlib.sha256(data).hexdigest() != sber_scan.DIGEST:
        raise ValueError("Для другой редакции нужны новая сверка и разметка колонок")
    if not ocr.ready():
        raise RuntimeError("Требуется проверенная модель русского языка")
    totals = []
    with PDF_LOCK, pypdfium2.PdfDocument(data) as book, closing(book[0]) as page:
        if len(book) != 6 or tuple(round(x, 1) for x in page.get_size()) != (
            595.3,
            841.9,
        ):
            raise ValueError("Геометрия изменилась")
        for scale in (4, 5):
            with (
                closing(page.render(scale=scale, grayscale=True)) as bitmap,
                tesserocr.PyTessBaseAPI(path=str(ocr.ROOT), lang="rus") as engine,
            ):
                totals.append(page_values(bitmap.to_pil(), engine, scale))
    expected = dict(
        waived=0,
        **{
            field: [getattr(item, field) for item in sber_scan.PACKAGES]
            for field in ("monthly", "free", "payment")
        },
    )
    if totals != [expected, expected]:
        raise ValueError("Не все ячейки совпали с визуальной сверкой")
    return dict(edition=sber_scan.DIGEST, scales=[4, 5], cells=19, values=expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    print(
        json.dumps(verify(parser.parse_args().source.read_bytes()), ensure_ascii=False)
    )
