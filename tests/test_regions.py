from datetime import date
from io import BytesIO

import openpyxl
import pytest

from app import (
    assistant,
    collector,
    crawl,
    main,
    market,
    process_capture,
    regions,
    resolution,
    store,
)

ROOT = "https://www.bspb.ru/business/settlement-service/tariffs"
BOOK = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/tariffs.xlsx"


def add(area, start, value, *, approved=True, segment="ИП", plan="Старт"):
    text = f"Пакет «{plan}»\nДействует с {start}\nРегион: {area}\nСегмент: {segment}\nПлатёж в другой банк {value} руб."
    url = ROOT + "/" + area.replace(" ", "-") + "-" + start + ".pdf"
    message = store.ingest("bspb", url, text.encode(), "Тарифы", text={"Стр. 1": text})
    if message != "Без изменений":
        [r] = store.load()["docs"][0]["rows"]
        assert (
            r["region"] == regions.canonical(area) and r.get("regionSource") == "header"
        )
        if approved:
            store.approve(store.load()["docs"][0]["id"], r["id"], {})
    return url


@pytest.mark.parametrize("reverse", [False, True])
def test_only_kazan_changes_on_15th_for_api_calculation_and_agent(reverse):
    inputs = [("РФ", "2027-01-01", 30), ("г. Казань", "2027-01-15", 25)]
    for case in reversed(inputs) if reverse else inputs:
        add(*case)
    s = store.load()
    [event] = s["history"]
    assert (
        event["region"],
        event["beforeRegion"],
        event["before"],
        event["amount"],
    ) == ("Казань", "Россия", 30, 25)
    assert event["start"] == "2027-01-15"
    for day in [14, 15, 16]:
        for city, alias in [
            ("Москва", "Москве"),
            ("Казань", "Казани"),
            ("Тула", "Тула"),
        ]:
            expected = 25 if city == "Казань" and day >= 15 else 30
            selected = date(2027, 1, day)
            [r] = main.tariffs(region=city, segment="ИП", as_of=selected)
            [q] = main.compare(
                main.Compare(
                    as_of=selected,
                    region=city,
                    volume=10,
                    service="payment",
                    segment="ИП",
                )
            )
            [reply] = assistant.fallback(
                f"Платёж в другой банк для ИП в {alias} на {day}.01.2027", s
            )["rows"]
            assert r["id"] == q["id"] == reply["id"]
            assert (
                r["amount"] == expected and q["chargeRUB"] == str(expected * 10) + ".00"
            )
    assert not main.tariffs(segment="ЮЛ", region="Казань", as_of=date(2027, 1, 15))


def fail(url):
    market.save_check(
        "bspb",
        dict(
            count=0,
            date="2027-01-16T12:00:00+03:00",
            failed=[url],
            logs=[[url, "Недоступен"]],
            attempts=[
                dict(
                    url=url,
                    region="Казань",
                    kind="file",
                    state="error",
                    reason="Недоступен",
                )
            ],
        ),
    )


def test_missing_local_exception_blocks_country_fallback_and_old_price_has_warning():
    add("Россия", "2027-01-01", 30)
    url = add("Казань", "2027-01-15", 25, approved=False)
    rows, gaps = resolution.view(store.load(), "2027-01-16", "Казань", "ИП")
    assert not rows and gaps[0]["kind"] == "area"
    fail(url)
    assert not main.tariffs(region="Казань", as_of=date(2027, 1, 16))
    d = store.load()["docs"][0]
    store.approve(d["id"], d["rows"][0]["id"], {})
    [local] = main.tariffs(region="Казань", as_of=date(2027, 1, 16))
    [other] = main.tariffs(region="Москва", as_of=date(2027, 1, 16))
    assert local["amount"] == 25 and local["warning"]["status"] == "error"
    assert other["amount"] == 30
    assert len(store.load()["history"]) == 1


def test_unavailable_registered_city_without_any_local_file_is_a_gap():
    add("Россия", "2027-01-01", 30)
    fail(ROOT + "/local.pdf")
    rows, gaps = resolution.view(store.load(), "2027-01-16", "Казань", "ИП")
    assert not rows and gaps[0]["source"] == ROOT + "/local.pdf"
    assert main.tariffs(region="Москва", as_of=date(2027, 1, 16))[0]["amount"] == 30


def test_explicit_zone_in_header_retains_each_location_and_quotes():
    lines = """Пакет «Старт»
Тарифная зона 3: Киров, Республика Коми и Пермский край
Сегмент: ИП
Действует с 01.12.2026
Платёж в другой банк 27 руб."""
    store.ingest(
        "bspb", ROOT + "/group.pdf", lines.encode(), "Прайс", text={"Стр. 1": lines}
    )
    state = store.load()
    [d] = state["docs"]
    assert len(d["rows"]) == 3
    for r in d["rows"]:
        assert any("зона 3" in x["quote"] for x in r["context"])
        store.approve(d["id"], r["id"], {})
    active = store.active_rows(store.load(), "2027-02-01")
    [z] = regions.zones(active)
    assert sorted(z["regions"]) == ["Киров", "Пермский край", "Республика Коми"]
    assert {x["id"] for x in z["sources"]} == {r["id"] for r in active}
    assert not store.active_rows(store.load(), "2027-02-01", region="Москва")


@pytest.mark.parametrize(
    "text",
    [
        "Тарифы ВЭД",
        "Тарифы «Европейский»",
        "Адрес банка: Москва",
        "Регион: Россия, кроме Уфы",
        "Регион: не указан",
        "Тарифы для бизнеса",
    ],
)
def test_unrelated_territories_are_not_inferred(text):
    assert regions.declaration(text, heading=True) == []


def test_one_workbook_for_three_cities_one_download_three_sources(monkeypatch):
    stream = BytesIO()
    wb = openpyxl.Workbook()
    wb.active.append(["Ведение счёта 444 руб."])
    wb.save(stream)
    body = stream.getvalue()
    cities = ["Москва", "Санкт-Петербург", "Новосибирск"]
    html = "".join(f'<a href="{BOOK}">Тарифы {c}</a>' for c in cities * 2).encode()
    calls = []

    def fetch(u, domains):
        calls.append(u)
        return (body, u) if u == BOOK else (html, u)

    monkeypatch.setattr(crawl, "fetch", fetch)
    monkeypatch.setattr(
        crawl, "inventory", lambda state, bank: [dict(url=ROOT, kind="terms")]
    )
    monkeypatch.setattr(
        crawl.Browser, "visit", lambda self, url, *args: (html.decode(), url, {})
    )
    monkeypatch.setattr(collector.catalog_scan, "MAPS", {})
    saved = {}
    for run in range(2):
        req = process_capture.request_for(str(run), "bspb", store.load())
        check = collector.acquire(
            req, lambda material, b: saved.update({material.digest: b})
        )
        assert len(saved) == 1 and calls.count(BOOK) == run + 1
        assert len(check.materials) == 3
        assert process_capture.project(check, saved.__getitem__) == 0
        s = store.load()
        assert len(s["docs"]) == 3 and not s["history"]
        assert {d["profile"]["region"] for d in s["docs"]} == set(cities)
        for d in s["docs"]:
            region = d["profile"]["region"]
            assert d["rows"][0]["region"] == region
            assert any(
                x.get("source") == ROOT and region in x["quote"]
                for x in d["rows"][0]["context"]
            )


def test_sporadic_scoped_failure_stays_visible_until_a_rate_is_verified():
    add("Россия", "2027-01-01", 30)
    url = ROOT + "/local.pdf"
    fail(url)
    market.save_check(
        "bspb",
        dict(
            count=1,
            date="2027-01-17T18:00:00+03:00",
            logs=[],
            files=[dict(url=ROOT + "/other.pdf")],
        ),
    )
    assert main.tariffs(region="Казань", as_of=date(2027, 1, 14))[0]["amount"] == 30
    view = main.compare(main.Compare(region="Казань", as_of="2027-01-17", detail=True))
    assert not view["rows"] and view["issues"][0]["source"] == url
    market.save_check(
        "bspb",
        dict(
            count=1,
            date="2027-01-18T18:00:00+03:00",
            logs=[],
            files=[dict(url=url, region="Казань")],
        ),
    )
    assert not main.tariffs(region="Казань", as_of=date(2027, 1, 18))
    text = "Пакет «Старт»\nРегион: Казань\nСегмент: ИП\nДействует с 15.01.2027\nПлатёж в другой банк 25 руб."
    store.ingest("bspb", url, text.encode(), "Тарифы", text={"Стр. 1": text})
    d = store.load()["docs"][0]
    store.approve(d["id"], d["rows"][0]["id"], {})
    [r] = main.tariffs(region="Казань", as_of=date(2027, 1, 18))
    assert r["amount"] == 25 and "warning" not in r


def test_multiple_named_areas_do_not_turn_into_an_unscoped_answer():
    add("Казань", "2027-01-01", 25)
    add("Москва", "2027-01-01", 35)
    q = "Платёж в другой банк для ИП в Москве и Казани на 15.01.2027"
    answer = assistant.fallback(q, store.load())
    assert not answer.get("rows") and "один регион" in answer["text"]


def test_question_names_do_not_change_registration_zones():
    from app import rko_history, territories

    pairs = {
        "в Кирове": "Киров",
        "для Кирова": "Киров",
        "в Кировской области": "Кировская область",
        "в Химках": "Химки",
        "в Люберцах": "Люберцы",
        "в Мытищах": "Мытищи",
        "из Королева": "Королёв",
        "в Одинцове": "Одинцово",
        "в Орле": "Орёл",
        "в Нижнем Новгороде": "Нижний Новгород",
        "в Великом Новгороде": "Великий Новгород",
        "во Владимире": "Владимир",
        "в Калужской области": "Калужская область",
        "для Калуги": "Калуга",
        "в Твери": "Тверь",
        "в Набережных Челнах": "Набережные Челны",
        "по России": "Россия",
        "по РФ": "Россия",
        "в Щёлкове": "Щелково",
        "в Астрахани": "Астрахань",
    }
    for text, name in pairs.items():
        assert regions.question_areas("Сравнить условия " + text, {}) == {name}, text
    assert (
        regions.question_areas("Сравни удельную цену и динамику удельной стоимости", {})
        == set()
    )
    assert regions.question_areas("Удельная комиссия за платёж", {}) == set()
    assert regions.question_areas("В Химках и Краснодаре", {}) == {"Химки", "Краснодар"}
    for city in set(territories.CITIES).union(rko_history.RAIF):
        assert regions.question_areas("Регион " + city, {}) == {city}, city
    assert "Химки" not in regions.REGISTRATION
    assert "Киров" not in regions.REGISTRATION
