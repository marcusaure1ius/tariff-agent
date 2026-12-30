"""Bounded local OCR for scan-only PDF pages. Downloads only during explicit setup."""

import argparse
import hashlib
import os
import tempfile
from contextlib import closing
from functools import lru_cache
from pathlib import Path

ROOT = Path(os.environ.get("RADAR_OCR_DATA", ".local/tessdata"))
MODEL = ROOT / "rus.traineddata"
VERSION = "87416418657359cb625c412a48b6e1d6d41c29bd"
SHA = "e16e5e036cce1d9ec2b00063cf8b54472625b9e14d893a169e2b0dedeb4df225"


# These stable reasons are safe to put in the source log. Do not pass
# through arbitrary parser messages, which can include paths or input text.
PDF_ISSUES = {
    "PdfTextMissing": (
        "В PDF нет читаемого текста",
        "Откройте оригинал. Если страницы пусты, проверьте другую публикацию банка.",
    ),
    "PdfOcrUnavailable": (
        "Распознавание PDF недоступно",
        "Проверьте установку русской языковой модели на сервисе обработки.",
    ),
    "PdfOcrLimit": (
        "Не все страницы PDF проверены",
        "Сработал лимит распознавания. Нужна проверка оставшихся страниц.",
    ),
    "PdfOcrError": (
        "Ошибка распознавания PDF",
        "Проверьте файл и повторите распознавание на сервисе обработки.",
    ),
}


class UnreadablePDF(ValueError):
    def __init__(self, report):
        states = {row["status"] for row in report.values()}
        self.code = next(
            (
                code
                for state, code in (
                    ("unavailable", "PdfOcrUnavailable"),
                    ("error", "PdfOcrError"),
                    ("deferred", "PdfOcrLimit"),
                )
                if state in states
            ),
            "PdfTextMissing",
        )
        super().__init__(
            "В PDF не удалось прочитать ни одной страницы. "
            + ". ".join(PDF_ISSUES[self.code])
        )


@lru_cache(maxsize=1)
def valid(path, mtime):
    return hashlib.sha256(path.read_bytes()).hexdigest() == SHA


def ready():
    return MODEL.is_file() and valid(MODEL, MODEL.stat().st_mtime_ns)


def install():
    if ready():
        return
    from urllib.request import urlopen

    ROOT.mkdir(parents=True, exist_ok=True)
    url = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{VERSION}/rus.traineddata"
    with urlopen(url, timeout=40) as response:
        data = response.read(6_000_000)
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Языковая модель не прошла проверку")
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as target:
        target.write(data)
    path = Path(target.name)
    path.chmod(0o644)
    path.replace(MODEL)


def scan(page, engine):
    scale = min(3.2, 2900 / max(page.get_size()))
    with closing(page.render(scale=scale, grayscale=True)) as bitmap:
        img = bitmap.to_pil()
        engine.SetImage(img)
        try:
            if not engine.Recognize(timeout=15000):
                raise RuntimeError("Распознавание страницы не завершено")
            text = engine.GetUTF8Text()
            quality = engine.MeanTextConf()
        finally:
            engine.Clear()
    return text, quality


def broken_layer(text):
    """Missing font maps sometimes expose only punctuation and clause numbers."""
    visible = "".join(text.split())
    return len(visible) >= 12 and sum(c.isalpha() for c in visible) < max(
        3, len(visible) * 0.12
    )


def missing_indices(pages, skip=()):
    # Short native headings alone do not justify rasterization. Some banks convert text to outlines in form objects.
    return [
        i
        for i, (loc, text) in enumerate(pages.items())
        if loc not in skip and (len(text.strip()) < 45 or broken_layer(text))
    ]


def recognize(blob, pages, *, skip=()):
    """Preserve original PDF and page numbers. OCR cannot sign off a monetary value."""
    from .documents import PDF_LOCK, clean, pypdfium2

    missing = missing_indices(pages, skip)
    if not missing:
        return {}
    report = {}
    if not ready():
        return {f"Стр. {i + 1}": dict(status="unavailable") for i in missing}
    import tesserocr

    max_pages = max(0, min(400, int(os.environ.get("RADAR_OCR_PAGES", "24"))))
    with (
        PDF_LOCK,
        pypdfium2.PdfDocument(blob) as doc,
        tesserocr.PyTessBaseAPI(
            path=str(ROOT), lang="rus", psm=tesserocr.PSM.AUTO
        ) as engine,
    ):
        for count, i in enumerate(missing):
            key = f"Стр. {i + 1}"
            if count >= max_pages:
                report[key] = dict(status="deferred")
                continue
            try:
                with closing(doc[i]) as page:
                    if not broken_layer(pages[key]) and not any(
                        obj.type
                        in (
                            pypdfium2.raw.FPDF_PAGEOBJ_IMAGE,
                            pypdfium2.raw.FPDF_PAGEOBJ_FORM,
                        )
                        or (
                            not pages[key].strip()
                            and obj.type == pypdfium2.raw.FPDF_PAGEOBJ_PATH
                        )
                        for obj in page.get_objects()
                    ):
                        continue
                    text, score = scan(page, engine)
                plain = "\n".join(
                    clean(line) for line in text.splitlines() if clean(line)
                )
                if len(plain) > len(pages[key].strip()) and not broken_layer(plain):
                    pages[key] = plain
                    report[key] = dict(status="read", confidence=score, model=SHA[:12])
                else:
                    report[key] = dict(status="empty")
            except (RuntimeError, ValueError, OSError, ZeroDivisionError):
                report[key] = dict(status="error")
    return report


if __name__ == "__main__":
    options = argparse.ArgumentParser()
    options.add_argument("--install", action="store_true")
    if options.parse_args().install:
        install()
    if not ready():
        raise SystemExit(
            "Русская модель не установлена. Запустите python -m app.ocr --install"
        )
    print("Русская модель OCR проверена", SHA[:12])
