"""One set of reviewed Alfa editions for RKO and business savings evidence."""

import hashlib
import re
from datetime import date

from . import scenarios, sources, store
from .documents import MAX_BYTES
from .reference_fees import received


def issue(code):
    return date(2026, 12, 11) if code == "SP377" else date(2026, 11, 13)


def book_urls():
    return {
        url: code
        for url in sources.COLLECTIONS["alfa"]
        if (code := url.rsplit("/", 1)[1].removesuffix(".pdf")) in scenarios.ALFA
    }


def intact(doc, url, check, code):
    digest = scenarios.EDITIONS[code]
    if (
        doc.get("bank") != "alfa"
        or book_urls().get(url) != code
        or not doc.get("active")
        or doc.get("duplicateOf")
        or doc.get("url") != url
        or doc.get("hash") != digest
        or doc.get("clipped")
        or doc.get("referenceOnly")
        or not re.fullmatch(
            digest + r"(?:\.[a-f0-9]{64})?", doc.get("textKey", digest) or ""
        )
        or not received(doc, check, url)
    ):
        return False
    path = store.ROOT / "files" / (digest + ".pdf")
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= MAX_BYTES
    ):
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def passage(pages, page, start, end):
    key = f"Стр. {page}"
    lines = pages[key].splitlines()
    if not 0 <= start < end <= len(lines):
        raise ValueError("Не найдено условие тарифа")
    return dict(loc=key, quote="\n".join(lines[start:end]))
