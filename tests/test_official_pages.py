import copy
import json

import pytest
from fastapi import HTTPException

from app import crawl, main, market, store
from app import official_pages as pages

LINK = "https://www.tbank.ru/business/tariffs/"
SOURCE = {"kind": "terms", "url": LINK}
NOW = "2026-12-29T16:20:00+03:00"


def example(rate, source=SOURCE):
    return pages.sample(
        f"""<html><body><main>
    <h1>Условия для бизнеса</h1><nav>Вклад 23%</nav>
    <p>Только новые клиенты</p><p>Ставка <b>{rate} %</b> годовых</p>
    <div>Для остатка от 50 000 ₽</div>
    <form><input value='secret'/>Подписка 1234</form><script>track()</script>
    <aside hidden>Кредит 9%</aside><footer>Акция 5%</footer></main></body></html>""",
        source,
        LINK,
    )


def test_official_product_text_survives_collection_without_a_table(monkeypatch):
    url = "https://example.org/tariffs"
    html = "<main><h1>Тарифы на сегодня</h1><p>Переводы без комиссии до 100 000 ₽</p></main>"
    monkeypatch.setattr(crawl, "fetch", lambda u, d: (html.encode(), u))
    monkeypatch.setattr(
        crawl.Browser,
        "visit",
        lambda self, u, *args: (html.replace("100 000", "150 000"), u, {}),
    )
    result = crawl.collect(
        "demo",
        dict(sources=[dict(url=url, kind="page", bank="demo", name="Demo")]),
        lambda *args: None,
    )
    [item] = result["officialPages"]
    assert "150 000" in item["text"] and item["source"] == url
    assert result["tables"] == []


def test_scoped_product_only_no_login_news_scripts_or_unrelated_rates():
    item = example(12)
    assert item["text"].splitlines() == [
        "Условия для бизнеса",
        "Только новые клиенты",
        "Ставка 12 % годовых",
        "Для остатка от 50 000 ₽",
    ]
    assert not example(13, dict(SOURCE, kind="press"))
    assert not pages.sample(item["text"], SOURCE, LINK + "news/deposit")
    assert not pages.sample("<p>Добро пожаловать на сайт</p>", SOURCE, LINK)
    assert not pages.sample(
        "<p>Тарифы для малого бизнеса доступные каждому</p>", SOURCE, "http://localhost"
    )
    for change in (
        dict(url="https://tbank.ru.example.org/products"),
        dict(url=LINK + "blog/"),
        dict(source=LINK + "unknown"),
        dict(text="подмена"),
        dict(region="Москва"),
    ):
        assert pages.merge({}, "tbank", [dict(item, **change)], NOW, "id") == []
    clipped = pages.sample(
        "<p>Ставка 12% годовых" + " а" * 60000 + "</p>", SOURCE, LINK
    )
    assert clipped["clipped"] and len(clipped["text"]) == pages.LIMIT


def test_no_new_versions_on_retry_old_capture_or_other_scope():
    s = {}
    item = example(12)
    [first] = pages.merge(s, "tbank", [item, item], NOW, "a")
    [again] = pages.merge(s, "tbank", [item], NOW, "b")
    assert first == again and len(s["official_pages"]) == 1
    assert (
        pages.merge(s, "tbank", [example(13)], "2026-12-29T15:40:00+04:00", "c") == []
    )
    assert s["official_pages"][0]["latestCheck"] == "b"
    s["sources"] = [dict(SOURCE, region="Москва", bank="tbank", name="Т-Банк")]
    [regional] = pages.merge(s, "tbank", [dict(item, region="Москва")], NOW, "d")
    assert first != regional and all(x["active"] for x in s["official_pages"])


def test_review_version_return_to_initial_rate_no_approval_and_tamper_detection():
    store.initialize()
    for day, rate in enumerate([12, 13, 13, 12], start=1):
        item = example(rate)
        market.save_check(
            "tbank",
            dict(
                date=f"2026-12-0{day}T00:00:00+03:00",
                captureId=str(day),
                count=0,
                logs=[],
                officialPages=[copy.copy(item)],
            ),
        )
    state = store.load()
    latest, middle, original = state["official_pages"]
    assert (
        not state["docs"]
        and not state["history"]
        and not state["checks"]["tbank"].get("lastSuccess")
    )
    assert all("officialPages" not in entry for entry in state["check_history"])
    assert original["hash"] == latest["hash"] and original["id"] != latest["id"]
    assert not middle["active"] and middle["first"] != middle["last"]
    assert [
        x["id"]
        for x in json.loads(main.read_state(view="sources").body)["officialPages"]
    ] == [latest["id"]]
    got = main.official_page(latest["id"])
    assert got["previousDate"] == middle["last"] and got["previous"] == middle["id"]
    assert got["added"] == ["Ставка 12 % годовых"] and got["removed"] == [
        "Ставка 13 % годовых"
    ]
    assert not main.official_page(original["id"])["added"]
    with pytest.raises(HTTPException) as exc:
        main.official_page("missing")
    assert exc.value.status_code == 404
    (store.ROOT / "page-text" / (latest["hash"] + ".txt")).write_bytes(b"broken")
    with pytest.raises(HTTPException) as exc:
        main.official_page(latest["id"])
    assert exc.value.status_code == 409
