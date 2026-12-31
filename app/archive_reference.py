"""Read selected public attachments as bounded text, without unpacking a filesystem.

An attachment is not a tariff edition. A partially readable source is reported
as incomplete even on repeated downloads. No member names enter the journal.
"""

import hashlib
import re
import stat
import unicodedata
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

import openpyxl

from . import documents, word

SOURCES = {
    "raif": re.compile(
        r"https://www\.raiffeisen\.ru/static/common/corporate/deposit/docs/Pril_Condition_[0-9]{6}\.zip"
    ),
    "rshb": re.compile(
        r"https://www\.rshb\.ru/api/v1/storage/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}/attachment"
    ),
}
MAX_PARTS = 150
MAX_FILES = 50
MAX_TOTAL = 16_000_000
MAX_TEXT = 1_500_000
MAX_LOCATIONS = 7500
MAX_OFFICE = 48_000_000


@dataclass(frozen=True)
class Reference:
    digest: str
    text: dict
    summary: dict

    @property
    def partial(self):
        return self.summary["total"] > self.summary["read"]

    @property
    def note(self):
        data = self.summary
        left = ", ".join(f"{key} × {n}" for key, n in data["skipped"].items())
        missed = f" Пропущено · {left}." if left else ""
        return (
            f"ZIP · для справки прочитано {data['read']} из {data['total']}."
            f"{missed} Для сравнения нужен отдельный сборник."
        )


def _safe_name(name):
    pieces = name.removesuffix("/").split("/")
    return (
        len(name) <= 620
        and not any(c in name for c in ("\\", ":"))
        and not any(unicodedata.category(c).startswith("C") for c in name)
        and len(pieces) <= 9
        and not any(x.strip() in ("", ".", "..") for x in pieces)
    )


def safe_list(archive, limit, size, *, unicode_names=False):
    entries = archive.infolist()
    if not 1 <= len(entries) <= limit or sum(i.file_size for i in entries) > size:
        return False
    names, raw_names = set(), set()
    for i in entries:
        # Some publishers supply a Unicode Path field alongside a legacy
        # directory entry. Check both names; read by ZipInfo and label by ordinal.
        name = unicodedata.normalize("NFC", i.filename)
        raw = unicodedata.normalize("NFC", i.orig_filename)
        if (
            i.flag_bits & 1
            or i.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            or stat.S_IFMT(i.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR)
            or not _safe_name(name)
            or not _safe_name(raw)
            or name.casefold() in names
            or raw.casefold() in raw_names
            or raw != name
            and (
                not unicode_names
                or raw.count("/") != name.count("/")
                or raw.endswith("/") != name.endswith("/")
                or not i.is_dir()
                and raw.rpartition(".")[-1].casefold()
                != name.rpartition(".")[-1].casefold()
            )
        ):
            return False
        names.add(name.casefold())
        raw_names.add(raw.casefold())
    return True


def _table(payload, book, budget):
    """Plain forms only. Keep sheet and row positions, never follow links."""
    parts = book.infolist()
    size = sum(i.file_size for i in parts)
    if (
        size > min(2_000_000, budget[0])
        or "xl/workbook.xml" not in book.namelist()
        or len(parts) > 120
        or any(
            not entry.endswith((".xml", ".rels"))
            and not re.fullmatch(
                r"xl/printerSettings/printerSettings[0-9]+\.bin", entry
            )
            or entry.startswith(
                ("xl/externalLinks/", "xl/embeddings/", "xl/macrosheets/", "word/")
            )
            for entry in book.namelist()
        )
    ):
        return {}
    budget[0] -= size
    for part in book.namelist():
        # Printer settings are inert and never opened. Refuse formula cells,
        # hidden areas and external relationships, even if a cache is available.
        if not part.endswith((".xml", ".rels")):
            continue
        for element in word.parse(book, part).iter():
            kind = element.tag.rsplit("}", 1)[-1]
            if (
                kind in ("f", "externalReference", "oleObject", "connection")
                or kind in ("row", "col")
                and element.get("hidden", "0") not in ("0", "false")
                or kind == "sheet"
                and element.get("state", "visible") != "visible"
                or kind == "Relationship"
                and element.get("TargetMode", "Internal") != "Internal"
                or "macroenabled" in element.get("ContentType", "").lower()
            ):
                return {}
    result = {}
    remaining = MAX_TEXT
    workbook = openpyxl.load_workbook(
        BytesIO(payload), read_only=True, data_only=True, keep_links=False
    )
    try:
        if not 1 <= len(workbook.worksheets) <= 8 or workbook.chartsheets:
            return {}
        for index, sheet in enumerate(workbook.worksheets, 1):
            if not (
                1 <= (sheet.max_column or 0) <= 100
                and 1 <= (sheet.max_row or 0) <= 2000
            ):
                return {}
            for number, row in enumerate(sheet.values, 1):
                cells = [
                    documents.clean(cell) if cell is not None else "" for cell in row
                ]
                while cells and not cells[-1]:
                    cells.pop()
                value = " | ".join(cells)
                if len(value) > min(60000, remaining):
                    return {}
                if value:
                    result[f"Лист {index} · строка {number}"] = value
                    remaining -= len(value)
        return result
    finally:
        workbook.close()


def read_attachment(payload, kind, budget):
    if kind == "PDF" and payload.startswith(b"%PDF"):
        return documents.read_file(payload)[1]
    if kind == "XLSX" and payload.startswith(b"PK"):
        with ZipFile(BytesIO(payload)) as book:
            if safe_list(book, 120, 2_000_000):
                return _table(payload, book, budget)
        return {}
    if kind == "DOCX" and payload.startswith(b"PK"):
        with ZipFile(BytesIO(payload)) as doc:
            if (
                not safe_list(doc, 650, 10_000_000)
                or "word/document.xml" not in doc.namelist()
                or any(
                    entry.casefold().endswith((".bin", ".exe", ".zip", "workbook.xml"))
                    or "/embeddings/" in entry.casefold()
                    for entry in doc.namelist()
                )
            ):
                return {}
            # Only bounded text and notes. No relationships, media, or macros.
            cost = sum(
                i.file_size
                for i in doc.infolist()
                if i.filename
                in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml")
            )
            if cost > budget[0]:
                return {}
            budget[0] -= cost
            return word.read(doc)
    return {}


def candidate(bank, url, blob):
    return (
        bank in SOURCES
        and bool(SOURCES[bank].fullmatch(url))
        and blob.startswith(b"PK")
        and len(blob) <= documents.MAX_BYTES
    )


def reference(bank, url, blob):
    if not candidate(bank, url, blob):
        return
    try:
        with ZipFile(BytesIO(blob)) as archive:
            if any(
                i in archive.namelist()
                for i in ("xl/workbook.xml", "word/document.xml")
            ):
                return
            if not safe_list(archive, MAX_PARTS, MAX_TOTAL, unicode_names=True):
                return
            entries = [i for i in archive.infolist() if not i.is_dir()]
            # Leave existing support for flat PDF collections unchanged.
            if not entries or (
                len(entries) <= 12
                and all(
                    "/" not in i.filename and i.filename.lower().endswith(".pdf")
                    for i in entries
                )
            ):
                return
            remaining, budget = MAX_TEXT, [MAX_OFFICE]
            skipped = Counter()
            read = Counter()
            text = {}
            attempted = 0
            for ordinal, item in enumerate(entries, 1):
                base = item.filename.rsplit("/", 1)[-1]
                kind = base.rsplit(".", 1)[-1].upper()
                if any(
                    label.rsplit("/", 1)[-1].startswith(("~$", "._"))
                    for label in (item.filename, item.orig_filename)
                ):
                    skipped["временный файл"] += 1
                    continue
                if kind not in ("DOCX", "PDF", "XLSX"):
                    skipped[kind if kind in ("ZIP", "XLS", "DOC") else "прочие"] += 1
                    continue
                if (
                    attempted >= MAX_FILES
                    or item.file_size > 6_000_000
                    or remaining <= 0
                ):
                    skipped["превышен лимит"] += 1
                    continue
                attempted += 1
                try:
                    content = read_attachment(archive.read(item), kind, budget)
                except (MemoryError, OSError):
                    raise
                except Exception:
                    # One bad attachment cannot make the rest of the book
                    # appear complete. Do not log arbitrary parser messages.
                    content = {}
                if not any(value.strip() for value in content.values()):
                    skipped["текст недоступен"] += 1
                    continue
                length = sum(map(len, content.values()))
                if len(content) + len(text) > MAX_LOCATIONS or length > remaining:
                    skipped["превышен лимит"] += 1
                    continue
                read[kind] += 1
                remaining -= length
                for loc, value in content.items():
                    text[f"Вложение {ordinal} · {kind} · {loc}"] = value
    except (BadZipFile, ValueError, NotImplementedError):
        return
    if text:
        return Reference(
            hashlib.sha256(blob).hexdigest(),
            text,
            dict(
                total=len(entries),
                read=sum(read.values()),
                formats=dict(read),
                skipped=dict(skipped),
            ),
        )
