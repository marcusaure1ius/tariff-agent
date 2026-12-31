"""Synthetic sheet. The real PDF/XLSX and each original clause stay out of git."""

import hashlib
from copy import deepcopy

import pytest

from app import change_notes, exchange, reading, store, terms, verification
from app import package_fees as fees

BASE = "https://www.bspb.ru/business/settlement-service/tariffs"
S = fees.SHEET
CITIES = "Москва"
TITLE = (
    "С 01 января 2027 года вступают в силу изменения в тарифы в части "
    "комиссионного вознаграждения ПАО «Банк «Санкт-Петербург» за обслуживание клиентов "
    "– юридических лиц и индивидуальных предпринимателей (для удобства изменения выделены цветом):"
)


@pytest.fixture()
def book(monkeypatch):
    texts = {
        i: f"Учебная оговорка номер {i}, только для проверки привязки."
        for i in fees.WORDS
    }
    for i, note in texts.items():
        monkeypatch.setitem(fees.WORDS, i, hashlib.sha256(note.encode()).hexdigest())
    return {
        "Лист изменений · строка 2": "Редакция тарифов",
        fees.TITLE: TITLE,
        fees.HEADER: " |  |  |  |  | Деловой.Мобильный | Деловой.Лайт(4) | Деловой.Стандарт(8) | Деловой. Комплекс (9) | Деловой.Максимум(17) | Деловой.НКО",
        S
        + "7": "1.1.1.01.08 | Стоимость Пакета услуг при внесении платы за 1 календарный месяц |  |  | _ | 620 рублей(26) | 660 рублей(14), (33) | 1700 рублей (14) | 2200 рублей (14) | 7 000 рублей | Бесплатно",
        S + "11": "1.1.1.01.01 | Открытие расчетного счета в валюте РФ |  |  | _ | "
        + " | ".join(["Бесплатно (2)"] * 6),
        S
        + "41": "1.1.9.09.61 | SMS – информирование о счетах и совершенных операциях по системе дистанционного банковского обслуживания |  |  | 300 рублей в месяц | 301 рублей в месяц | 302 рублей в месяц | 303 рублей в месяц",
        **{S + str(50 + i): f" | ({i}) {body}" for i, body in texts.items()},
    }


def read(book):
    rows = reading.enrich("bspb", book, [])
    state = store.defaults({})
    doc = dict(
        id="book",
        bank="bspb",
        plan="",
        kind="xlsx",
        hash="f" * 64,
        rows=rows,
        profile={"region": CITIES},
        title="Учебный пример",
        date="2026-12-01",
        start="2027-01-01",
        url="https://s3.ru-msk.k2.cloud/bucket-cms-prod/example.xlsx",
        capture=dict(
            parent=BASE, areaEvidence=dict(source=BASE, caption="Тарифы " + CITIES)
        ),
    )
    store.prepare_rows(state, doc, rows)
    count = verification.approve_verified(state, doc, book)
    return doc, {r["cell"]: r for r in rows if r.get("cell") and r["approved"]}, count


def test_packages_join_cell_header_and_notes_without_assigning_a_customer_price(book):
    _, rows, n = read(book)
    assert set(rows) == {col + number for col in "FGHIJ" for number in ["7", "11"]} | {
        "F41",
        "G41",
    }
    assert n == 12
    assert (
        rows["J7"]["amount"] == 7000
        and "preferential" not in rows["J7"]["packagePrice"]
    )
    assert rows["F11"]["amount"] == 0 and rows["F11"]["unit"] == "₽"
    assert rows["G41"]["amount"] == 302 and rows["G41"]["period"] == "месяц"
    assert rows["I7"]["packagePrice"]["priorMonth"]["accounts"] == 12
    assert rows["H7"]["packagePrice"]["priorMonth"]["payroll"] == 300000
    assert rows["F7"]["packagePrice"]["priorMonth"]["match"] == "any"
    assert [n["marker"] for n in rows["G7"]["footnotes"]] == ["(4)", "(14)", "(33)"]
    assert "33" in rows["G7"]["packagePrice"]["promotion"]
    r = rows["F7"]
    assert r["amount"] == 620 and r["proof"]["checked"][-1] == "price_basis"
    assert exchange.conditions(r)["packagePrice"]["preferential"] == "1"
    assert not terms.comparable(r, r)
    event = dict(r, before=600)
    effect, action = change_notes.implication(event)
    assert "Базовая плата" in effect and "20 ₽/мес." in effect and "1 ₽" in effect
    assert "за прошлый месяц" in action


@pytest.mark.parametrize(
    "problem",
    [
        "header",
        "column",
        "name",
        "missing",
        "wording",
        "repeated",
        "shift",
        "multi",
        "title",
        "reference",
    ],
)
def test_unfamiliar_layout_or_note_stays_under_review(book, problem):
    if problem == "header":
        book[fees.HEADER] = book[fees.HEADER].replace(
            "Деловой.Мобильный", "Деловой.Другой"
        )
    elif problem == "column":
        book[fees.HEADER] = " | " + book[fees.HEADER]
    elif problem == "name":
        book[S + "7"] = book[S + "7"].replace("Стоимость", "Особая стоимость")
    elif problem == "missing":
        del book[S + "76"]
    elif problem == "wording":
        book[S + "76"] += " Изменён порог."
    elif problem == "repeated":
        book[S + "99"] = book[S + "76"]
    elif problem == "shift":
        book[S + "8"] = book.pop(S + "7")
    elif problem == "multi":
        book[S + "7"] = book[S + "7"].replace("620", "от 620 до 680")
    elif problem == "reference":
        book[S + "7"] = book[S + "7"].replace("(26)", "(14)")
    elif problem == "title":
        book[fees.TITLE] = TITLE.replace("юридических лиц и ", "")
    _, rows, _ = read(book)
    assert not {"F7", "F8"}.intersection(rows)


def test_approval_rechecks_against_raw_sheet_and_registered_scope(book):
    doc, rows, _ = read(book)
    row = rows["F7"]
    for updates in (
        dict(amount=1),
        dict(method="model"),
        dict(start="2025-01-01"),
        dict(note="Платят все"),
        dict(packagePrice={**row["packagePrice"], "preferential": "0"}),
        dict(region="Омск"),
        dict(segment="ИП"),
        dict(plan="Деловой.Максимум"),
        dict(footnotes=[]),
        dict(cell="G7"),
        dict(variant="Особый"),
    ):
        assert verification.reason(dict(row, **updates), doc, book)
    for doc2 in (
        dict(doc, bank="other"),
        dict(doc, kind="txt"),
        dict(doc, ocr={fees.HEADER: dict(status="read")}),
    ):
        assert verification.reason(row, doc2, book)
    altered = deepcopy(book)
    altered[S + "76"] += " Изменение."
    assert verification.reason(row, doc, altered)
    assert verification.reason(row, dict(doc, capture={}), book)
