"""Extract evidence, not a financial recommendation. Every new mapping needs review."""

import re
import stat
import unicodedata
from collections import Counter
from contextlib import closing
from io import BytesIO
from threading import Lock
from zipfile import ZipFile

import openpyxl
import pypdfium2
import xlrd

from . import word

SERVICES = {
    "monthly": ("Ведение счёта", "₽/мес."),
    "payment": ("Платёж в другой банк сверх лимита", "₽/платёж"),
    "opening": ("Открытие счёта", "₽"),
    "cash": ("Внесение наличных", "%"),
    "withdraw": ("Снятие наличных", "%"),
}
PDF_LOCK = Lock()  # PDFium is not thread-safe
MAX_BYTES = 25_000_000


def clean(value):
    return " ".join(str(value).replace("\x02", "-").split())


def read_file(blob):
    # Parsing is entirely in memory. Distinguish parser IO errors from a
    # failed persistent write in store.ingest, which must invalidate the job.
    try:
        return _read_file(blob)
    except OSError as exc:
        raise ValueError("Не удалось открыть документ в указанном формате") from exc


def _bundle_summary(archive):
    """Show format counts only. Never log client filenames or inspect temporary files."""
    groups = ("PDF", "DOCX", "XLSX", "XLS", "DOC", "ZIP", "прочие")
    counts = Counter()
    for item in archive.infolist():
        if item.is_dir():
            continue
        name = item.filename.replace("\\\\", "/").rsplit("/", 1)[-1]
        _, dot, ext = name.rpartition(".")
        fmt = ext.upper()
        if name.startswith("~$") or not dot or fmt not in groups:
            fmt = "прочие"
        counts[fmt] += 1
    if not counts:
        return "ZIP без документов. Нужен отдельный тарифный сборник."
    summary = ", ".join(f"{key} × {counts[key]}" for key in groups if counts[key])
    return f"Состав ZIP по расширениям · {summary}. Нужен отдельный тарифный сборник."


def _pdf_bundle(archive):
    """Index small, flat public PDF packs as reference material, never as one rate table."""
    entries = archive.infolist()
    if not 1 <= len(entries) <= 12 or sum(i.file_size for i in entries) > MAX_BYTES:
        raise word.DocumentBundle("Нужен отдельный документ из архива")
    seen = set()
    validated = []
    for item in entries:
        name = unicodedata.normalize("NFC", item.filename).strip()
        if (
            item.flag_bits & 1
            or stat.S_ISLNK(item.external_attr >> 16)
            or name.startswith("~$")
            or any(unicodedata.category(ch).startswith("C") for ch in name)
            or not re.fullmatch(r"[^/\\:]{1,236}\.pdf", name, re.I)
            or name.casefold() in seen
        ):
            raise word.DocumentBundle("Нужен отдельный PDF из архива")
        seen.add(name.casefold())
        validated.append((item, name))
    pages = {}
    for item, name in validated:
        payload = archive.read(item)
        if not payload.startswith(b"%PDF"):
            raise word.DocumentBundle("Вложение архива не является PDF")
        _, part = _read_file(payload)
        if (
            not any(text.strip() for text in part.values())
            or len(part) + len(pages) > 400
        ):
            raise word.DocumentBundle("Требуется отдельный разбор PDF из архива")
        for key, text in part.items():
            pages[f"{name} · {key}"] = text
    return "zip", pages


def _read_file(blob):
    if not blob or len(blob) > MAX_BYTES:
        raise ValueError("Нужен непустой файл до 25 МБ")
    if blob.startswith(b"%PDF"):
        with PDF_LOCK, pypdfium2.PdfDocument(blob) as doc:
            if len(doc) > 400:
                raise ValueError("Больше 400 страниц")
            pages = {}
            for i, page in enumerate(doc):
                with closing(page):
                    lines = page.get_textpage().get_text_bounded().splitlines()
                    pages[f"Стр. {i + 1}"] = "\n".join(
                        clean(x) for x in lines if clean(x)
                    )

        return "pdf", pages
    book = BytesIO(blob)
    if blob.startswith(b"PK"):
        with ZipFile(book) as z:
            if (
                len(z.infolist()) > 5000
                or sum(i.file_size for i in z.infolist()) > 60_000_000
            ):
                raise ValueError("Слишком большой документ после распаковки")
            if "word/document.xml" in z.namelist():
                if "xl/workbook.xml" in z.namelist():
                    raise ValueError("Неоднозначный тип документа")
                return "docx", word.read(z)
            if "xl/workbook.xml" not in z.namelist():
                try:
                    return _pdf_bundle(z)
                except word.DocumentBundle as exc:
                    exc.summary = _bundle_summary(z)
                    raise
        wb = openpyxl.load_workbook(book, read_only=True, data_only=True)
        tables = (
            (
                s.title,
                s.iter_rows(values_only=True, max_col=min(s.max_column or 512, 512)),
            )
            for s in wb
        )
        kind = "xlsx"
    elif blob.startswith(b"\xd0\xcf\x11\xe0"):
        if "WordDocument".encode("utf-16le") in blob:
            raise word.LegacyWord("Нужна версия DOCX или PDF вместо DOC")
        wb = xlrd.open_workbook(file_contents=blob)
        tables = (
            (s.name, (s.row_values(i, 0, 512) for i in range(s.nrows)))
            for s in wb.sheets()
        )
        kind = "xls"
    else:
        raise ValueError("Поддерживаются PDF, DOCX, XLS и XLSX")
    pages = {}
    for sheet, rows in tables:
        for i, row in enumerate(rows, 1):
            if i > 20000 or len(pages) > 30000:
                raise ValueError("Слишком много строк")
            cells = [clean(x) if x is not None else "" for x in row]
            while cells and not cells[-1]:
                cells.pop()
            line = " | ".join(cells)
            if line:
                pages[f"{sheet} · строка {i}"] = line
    if not pages:
        raise ValueError("Пустая таблица")
    return kind, pages


def service(text):
    s = text.lower().replace("ё", "е")
    if re.search(r"сняти\w* налич|выдач\w* налич", s):
        return "withdraw"
    if re.search(r"внесени\w* налич|прием\w* налич", s):
        return "cash"
    if re.search(r"открыти\w+ (?:расчетного )?счета", s):
        return "opening"
    if re.search(
        r"(?:ведени[ея]|обслуживани[ея]) (?:расчетного )?счета|абонентская плата за рко|обслуживание по пакету",
        s,
    ):
        return "monthly"
    if re.search(
        r"(?:платеж|перевод).{0,55}(?:друг\w+ банк|межбанк)", s
    ) and not re.search("физ|карт|себе", s):
        return "payment"


def parse_amount(line, key):
    # Avoid flattening tiers, minima, limits, conditional waivers or several columns.
    if re.search(
        r"\b(от|до|при|если|или|минимум|год|за год|не менее|свыше)\b|\+", line, re.I
    ):
        return None
    vals = re.findall(
        r"(?<!\d)(\d+(?: \d{3})*(?:[.,]\d+)?)\s*(₽|р\.|руб\w*|%)(?![а-я])", line, re.I
    )
    if not vals and line.count("|") == 1 and SERVICES[key][1].startswith("₽"):
        cell = line.split("|")[-1].strip()
        if re.fullmatch(r"\d+(?:[.,]\d+)?", cell):
            return float(cell.replace(",", "."))
    if not vals and re.search("бесплатно|не взимается", line, re.I):
        return 0
    if len(vals) != 1 or (vals[0][1] == "%") != (SERVICES[key][1] == "%"):
        return None
    return float(vals[0][0].replace(" ", "").replace(",", "."))


def extract(bank, pages, default_plan=""):
    from . import alfa

    rows = list(alfa.rows(pages)) if bank == "alfa" else []

    def add(key, plan, amount, loc, quote):
        rows.append(
            dict(
                service=key,
                plan=plan,
                amount=amount,
                loc=loc,
                quote=quote[:1300],
                approved=False,
            )
        )

    for loc, content in pages.items():
        lines = content.splitlines()
        # Guarded templates. A changed layout falls back to manual review.
        if bank == "tbank" and "Простой Продвинутый Профессиональный" in content:
            plans = ["Простой", "Продвинутый", "Профессиональный"]
            if "Обслуживание Месяц" in content and "\nГод " in content:
                block = content[
                    content.index("Обслуживание Месяц") : content.index("\nГод ")
                ]
                fees = re.findall(r"(?m)^(\d[\d ]*) ₽", block)
                if len(fees) == 3:
                    for p, v in zip(plans, fees):
                        add("monthly", p, int(v.replace(" ", "")), loc, block)
            if "ИП и юр. лицам в другие банки" in content:
                block = content.split("ИП и юр. лицам в другие банки", 1)[1][:170]
                fees = re.findall(r"(\d+) ₽", block.split("Себе")[0])
                if len(fees) == 3:
                    for p, v in zip(plans, fees):
                        add(
                            "payment",
                            p,
                            int(v),
                            loc,
                            "ИП и юр. лицам в другие банки" + block.split("Себе")[0],
                        )
        if bank == "ozon" and "Начальный Основной Продвинутый PRO" in content:
            for line in lines:
                if "юридического лица бесплатно" in line:
                    fees = re.findall(r"(\d[\d ]*) ₽ в месяц", line)
                    if len(fees) == 3:
                        for p, v in zip(
                            ["Начальный", "Основной", "Продвинутый", "PRO"],
                            ["0", *fees],
                        ):
                            add(
                                "monthly",
                                p,
                                int(v.replace(" ", "")),
                                loc,
                                "Плата за обслуживание Счёта · " + line,
                            )
        if (
            bank == "raif"
            and "«МАКСИМУМ» «ОПТИМУМ» «СУПЕРНОЛЬ»" in content
            and loc == "Стр. 5"
            and "Москва" in content
        ):
            for line in lines:
                if "Ежемесячная плата за обслуживание по Пакету" in line:
                    fees = re.findall(r"(\d[\d ]*) руб", line)
                    if len(fees) == 3:
                        for p, v in zip(["Максимум", "Оптимум", "Суперноль"], fees):
                            add(
                                "monthly",
                                p + " · Москва",
                                int(v.replace(" ", "")),
                                loc,
                                line + "\nРегион и условия подключения см. раздел I.1",
                            )
        if (
            bank == "tochka"
            and "Корпоративный4 Развитие Начало Ноль5 Селлер11 Селлер Про11" in content
            and "1.2.2. на счета в другие банки" in content
        ):
            block = content.split("1.2.2.", 1)[1].split("1.3.")[0]
            tiers = re.findall(r"(\d+) шт. бесплатно,\s+свыше - (\d+) рублей", block)
            if len(tiers) == 4:
                for p, (limit, v) in zip(
                    ["Развитие", "Начало", "Ноль", "Селлер"], tiers
                ):
                    add(
                        "payment",
                        p,
                        int(v),
                        loc,
                        f"Пункт 1.2.2 · {limit} шт. бесплатно\n" + block,
                    )
    known = {(r["loc"], r["service"]) for r in rows}
    for loc, content in pages.items():
        for line in content.splitlines():
            key = service(line)
            if not key or (loc, key) in known or len(line) > 500:
                continue
            val = parse_amount(line, key)
            if (
                val is not None
                or " | " in line
                or re.search(r"₽|руб|%|бесплатно", line, re.I)
            ):
                add(key, default_plan, val, loc, line)

    return rows
