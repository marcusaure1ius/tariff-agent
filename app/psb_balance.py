"""Published PSB business savings grids. An indication never accrues or ranks."""

import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from . import fingerprints, source_map, store, terms
from .capture_contract import identity
from .documents import MAX_BYTES
from .reference_fees import current_receipt

ROOT = source_map.PLACEMENTS["psb"]["savings"]
TABLE = "Таблица 4 · строка "
BOUNDS = (10000, 1500000, 10000000)
START = re.compile(r"Тарифы вводятся в действие с (\d{1,2} [а-я]+ 20\d{2}) г\.")
APR = re.compile(r"((?:[1-9]\d?|0)(?:,\d{1,4})?)% годовых")


class Edition(NamedTuple):
    effective: date
    layout: str


# Fingerprints cover every extracted paragraph, note, header and row except
# the numeric / no-interest cells in 2.1. Never borrow rates from 2.2 or 2.3.
EDITIONS = {
    source_map.PSB_DECEMBER: Edition(
        date(2026, 12, 28),
        "ae61d625e1b44dfd41d2637754b9e0d151946c8c13c179f6a3ccfe169cea4964",
    ),
    source_map.PSB_JANUARY: Edition(
        date(2027, 1, 11),
        "385aa5f08c895a74d72b48add59a06ceddb0b438f3d43ffa466ddcd5ae0740c0",
    ),
}


def rate(cell):
    if cell == "проценты не начисляются":
        return None
    if match := APR.fullmatch(cell):
        return match[1].replace(",", ".")
    raise ValueError("Неизвестный формат ставки ПСБ")


def parse(blocks, edition):
    masked = blocks.copy()
    stamp = START.fullmatch(blocks["Абзац 27"])
    if not stamp or date.fromisoformat(terms.parse_day(stamp[1])) != edition.effective:
        raise ValueError("Дата в тексте не соответствует редакции")
    columns = [s.strip() for s in blocks[TABLE + "6"].split("|")[1:-1]]
    rows = []
    for number in range(7, 11):
        key = TABLE + str(number)
        label, *cells = blocks[key].split(" | ")
        if len(cells) != len(columns) + 1:
            raise ValueError("Изменилась структура таблицы")
        masked[key] = " | ".join([label] + ["#"] * len(cells))
        rows.append(
            dict(band=label, first=[rate(c) for c in cells[:-1]], later=rate(cells[-1]))
        )
    text = json.dumps(masked, sort_keys=True, ensure_ascii=False).encode()
    if hashlib.sha256(text).hexdigest() != edition.layout:
        raise ValueError("Изменились условия продукта")
    return dict(effective=edition.effective.isoformat(), cohorts=columns, rows=rows)


def original(book, *, root=None):
    root = root if root is not None else store.ROOT
    doc = book.item
    digest = doc.get("hash") or ""
    if (
        not re.fullmatch("[0-9a-f]{64}", digest)
        or not re.fullmatch(
            digest + r"(?:\.[0-9a-f]{64})?", doc.get("textKey", digest) or ""
        )
        or (doc.get("capture") or {}).get("revision")
        != identity("revision.v1", "psb", book.url, "", "", digest)
        or any(r.get("status") == "rejected" for r in doc.get("rows", ()))
    ):
        return False
    path = root / "files" / (digest + ".docx")
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= MAX_BYTES
    ):
        return False
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            return False
    return fingerprints.matches_manifest(root, doc, book.blocks)


# The two reviewed documents carry superscript references to the six
# footnotes. A future DOCX with identical extracted text could move a
# reference. Restrict the explanation to those exact originals.
SUPPLEMENTS = {
    source_map.PSB_DECEMBER: "cb03c597bf73996813c791101506408dfb8a5281224b7e5645ada77be2633fdd",
    source_map.PSB_JANUARY: "5e254a2b26e9c9f5b42fe2c2692d3b6d6ed006d9f47b2837a751850bae10cbb0",
}
ANNEX = (
    "Таблица 1 · строка 2",
    *(TABLE + str(i) for i in (12, 13, 14, 15, 17)),
    "Таблица 5 · строка 2",
    *(f"Таблица 6 · строка {i}" for i in range(2, 8)),
)


def supplements(book, link):
    if link not in SUPPLEMENTS or book.item.get("hash") != SUPPLEMENTS[link]:
        return None
    try:
        proof = [book.evidence(loc, book.blocks[loc]) for loc in ANNEX]
    except (ValueError, KeyError):
        return None
    january = link == source_map.PSB_JANUARY
    return dict(
        proof=proof,
        newClient=[
            dict(opening="До 28.12.2026", points="3"),
            dict(
                opening="С 28.12.2026 до 11.01.2027" if january else "С 28.12.2026",
                points="1.5",
            ),
            *([dict(opening="С 11.01.2027", points="3")] if january else []),
        ],
        trade="3",
    )


def read(book, link, check, *, root=None):
    if (
        not book
        or book.url != link
        or book.bank != "psb"
        or book.kind != "book"
        or book.item.get("kind") != "docx"
        or book.item.get("ocr")
        or book.item.get("clipped")
        or not check.get("captureId")
        or not any(
            current_receipt(book.item, check, link, parent=parent)
            for parent in ("", ROOT, ROOT + "?tab=dokumenty")
        )
    ):
        return None
    try:
        if not original(book, root=root):
            return None
        sheet = parse(book.blocks, EDITIONS[link])
        if extra := supplements(book, link):
            sheet["supplements"] = extra
        proof = [
            book.evidence(loc, book.blocks[loc])
            for loc in (
                "Абзац 11",
                "Абзац 27",
                TABLE + "3",
                TABLE + "4",
                TABLE + "5",
                TABLE + "6",
                TABLE + "7",
                TABLE + "8",
                TABLE + "9",
                TABLE + "10",
                TABLE + "11",
                "Таблица 5 · строка 1",
            )
        ]
    except (KeyError, ValueError, IndexError, OSError, TypeError):
        return None
    return sheet, proof


def notice(books, check, today):
    # Apply the calendar first: a failed January download must never
    # resurrect December's first-60-day grid after the new date.
    known = sorted(EDITIONS, key=lambda url: EDITIONS[url].effective)
    eligible = [u for u in known if EDITIONS[u].effective <= today]
    if not eligible:
        return None
    url = eligible[-1]
    current = read(books.get(url), url, check)
    if not current:
        return None
    sheet, proof = current
    editions = [sheet]
    for other in known:
        if EDITIONS[other].effective > today and (
            future := read(books.get(other), other, check)
        ):
            editions.append(future[0])
            proof.extend(future[1])
    return dict(
        title="«Деньги в деле» для малого бизнеса",
        summary="Базовая ставка зависит от фактического остатка и даты открытия счёта. В первые 60 дней и с 61-го дня действуют разные шкалы.",
        action="Надбавки за ВЭД и для новых клиентов указаны отдельно. Для расчёта дохода нужно сверить порядок начисления и выплаты процентов.",
        proof=proof,
        observed=books[url].last,
        balanceSheets=editions,
    )


def select(sheet, scenario):
    """Opening-day base rate only. Not a promise for the entire scenario."""
    if scenario.promo:
        return dict(
            note="В сценарии выбрана акция. Здесь приведены только базовые ставки."
        )
    if scenario.amount in BOUNDS:
        return dict(
            note="Сумма на границе диапазонов. Уточните у банка, какой диапазон применяется."
        )
    row = sum(scenario.amount > Decimal(edge) for edge in BOUNDS)
    band = sheet["rows"][row]
    return dict(row=row, opening=band["first"][-1], later=band["later"])
