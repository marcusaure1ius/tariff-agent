from datetime import date

from app import briefing, config, polza, store
from app.product_catalog import INDEX, family, matrix, segments

TODAY = date(2026, 12, 14)


def page(key, title, first="2026-12-01", **fields):
    return dict(
        id=key,
        bank="tbank",
        title=title,
        url="https://www.tbank.ru/business/" + key,
        first=first,
        seen="2026-12-14",
        **fields,
    )


def story(key, title, bank="tbank", domain="secrets.tbank.ru", **fields):
    return (
        dict(
            id=key,
            bank=bank,
            title=title,
            url=f"https://{domain}/news/{key}",
            date="2026-12-07",
            topic="product",
        )
        | fields
    )


def test_products_group_regions_skip_navigation_and_stale():
    s = store.defaults(
        {
            "products": [
                page("a", "Регистрация ИП в Москве"),
                page("b", "Регистрация ИП в Омске"),
                page("c", "Регистрация ООО"),
                page("d", "Карта сайта"),
                page("e", "Бизнесу"),
                page("f", "Овердрафт", archived=True),
                page("g", "Кредитная линия", misses=2),
                page("h", "Тарифы на торговый эквайринг"),
            ]
        }
    )
    rows = matrix(s, TODAY)
    assert [r["key"] for r in rows] == ["ip", "ooo"]
    assert len(rows[0]["cells"]["tbank"]) == 2
    assert rows[1]["cells"]["tbank"][0]["segments"] == ["ЮЛ"]
    assert segments("Бизнес-счёт для ИП и юридических лиц") == ["ИП", "ЮЛ"]
    assert family("Интернет-эквайринг") != family("Торговый эквайринг")
    assert family("Исламский эквайринг") != "pos"
    assert all(family(title) for pages in INDEX.values() for title in pages.values())


def test_index_is_separate_from_catalog_coverage_and_never_a_launch():
    state = store.defaults(
        {"checks": {"alfa": {"failed": ["https://alfabank.ru/sme/"]}}}
    )
    output = briefing.build(state, TODAY)
    assert output["rows"] and not output["highlights"]
    assert not state["products"]
    assert all(i["kind"] == "index" for r in output["rows"] for i in r["cells"]["alfa"])
    assert not matrix(state, date(2026, 12, 13))


def test_announcements_scoped_to_official_source_and_moscow_days():
    title = "Т-Банк запустил исламский эквайринг"
    state = store.defaults(
        {
            "news": [
                story("1", title, date="2026-11-14T21:00:00Z"),
                story("2", title, duplicate="1"),
                story(
                    "3",
                    "ВТБ запустил овердрафт",
                    bank="vtb",
                    domain="vtb.ru.example.org",
                ),
                story("4", "Банк планирует запустить овердрафт"),
                story("5", "Банк запустил факторинг", undated=True),
                story(
                    "6",
                    "Банк запустил лизинг",
                    domain="www.tbank.ru",
                    date="2026-11-14T20:59:59Z",
                ),
                story("7", "Банк запустил интернет-эквайринг", date="2026-12-15"),
                story("8", "Новость о кредитах", topic="ignore"),
            ]
        }
    )
    output = briefing.build(state, TODAY)
    assert {x["id"]: x["kind"] for x in output["highlights"]} == {
        "1": "launch",
        "3": "report",
        "4": "news",
    }
    assert {r["key"] for r in output["rows"]} == {"islamic", "lease"}
    assert all(not r["cells"].get("alfa") for r in output["rows"])
    assert not state["history"]


def test_discovery_only_after_baseline_and_only_for_new_family():
    pages = [
        page("a", "Регистрация ИП"),
        page("b", "Регистрация ИП в Омске", "2026-12-02"),
        page("c", "Овердрафт", "2026-12-03"),
    ]
    s = store.defaults(
        {
            "products": pages,
            "events": [dict(id=p["id"], kind="Новое предложение") for p in pages],
        }
    )
    assert [(x["id"], x["kind"]) for x in briefing.build(s, TODAY)["highlights"]] == [
        ("c", "found")
    ]
    s["news"] = [story("d", "Т-Банк запустил овердрафт")]
    assert [x["kind"] for x in briefing.build(s, TODAY)["highlights"]] == ["launch"]


def test_trend_counts_banks_not_pages_and_prioritizes_upcoming_terms():
    s = store.defaults(
        {
            "news": [
                story("x", "Т-Банк запустил торговый эквайринг"),
                story(
                    "y", "ВТБ представил торговый эквайринг для ИП", "vtb", "www.vtb.ru"
                ),
                story("z", "Т-Банк запустил торговый эквайринг для ООО"),
                story(
                    "t",
                    "Условия, вступающие в действие 15 декабря 2026 года",
                    domain="www.tbank.ru",
                    topic="tariff",
                ),
            ]
        }
    )
    result = briefing.build(s, TODAY)
    assert result["rows"][0]["launches"] == ["tbank", "vtb"]
    assert result["highlights"][0]["effective"] == "2026-12-15"
    assert s["history"] == []


def test_briefing_respects_model_cache_and_rejects_bad_choices(monkeypatch):
    s = store.defaults({"news": [story("n", "Т-Банк запустил торговый эквайринг")]})
    with store.LOCK:
        store.commit(s)
    monkeypatch.setattr(store, "now", lambda: "2026-12-14T19:00:00+03:00")
    monkeypatch.setattr(config, "key", lambda: True)
    calls = []

    def rank(messages, schema, purpose, tokens):
        calls.append(purpose)
        return schema(
            choices=[
                dict(
                    number=15,
                    priority="high",
                    question="Какие условия стоит проверить?",
                ),
                dict(
                    number=0,
                    priority="high",
                    question="Сколько стоит подключение эквайринга в Альфе?",
                ),
                dict(
                    number=0,
                    priority="high",
                    question="Подключить https://example.net?",
                ),
            ]
        )

    monkeypatch.setattr(polza, "structured", rank)
    briefing.prioritize()
    briefing.prioritize()
    state = store.load()
    assert len(state["briefing"]["notes"]) == 1
    assert "эквайринга" in briefing.build(state)["highlights"][0]["question"]
    assert calls == ["briefing"]
    state["news"][0]["title"] = "Т-Банк запустил интернет-эквайринг"
    assert "question" not in briefing.build(state)["highlights"][0]


def test_product_questions_are_grounded_without_paid_chat(monkeypatch):
    from app import assistant

    monkeypatch.setattr(store, "now", lambda: "2026-12-14T19:00:00+03:00")
    announcement = story(
        "n", "Т-Банк запустил исламский эквайринг", summary="Требуется отдельный счёт."
    )
    s = store.defaults(
        {
            "products": [page("p", "Торговый эквайринг"), page("q", "Регистрация ООО")],
            "news": [announcement],
        }
    )
    answer = assistant.ask(
        "Сравни продукт «Торговый эквайринг» в Т-Банке и Альфа-Банке.", s
    )
    assert [r["title"] for r in answer["refs"]] == ["Торговый эквайринг"]
    assert "нет подтверждения" in answer["text"]
    answer = assistant.ask(
        "По материалу Т-Банк «Т-Банк запустил исламский эквайринг». Есть ли аналог у Альфа-Банка?",
        s,
    )
    assert "Требуется отдельный счёт" in answer["text"]
    assert answer["refs"][0]["url"] == announcement["url"]


def test_general_claims_by_a_magazine_do_not_define_the_publishers_terms():
    s = store.defaults(
        {
            "news": [
                story("6", "Банк запустил лизинг"),
                story(
                    "t",
                    "Условия, вступающие в действие 15 декабря 2026 года",
                    topic="tariff",
                ),
            ]
        }
    )
    result = briefing.build(s, TODAY)
    assert not result["rows"]
    assert len(result["highlights"]) == 2
    assert all(
        h["kind"] == "report" and h["effective"] is None for h in result["highlights"]
    )


def test_effective_date_requires_a_single_definite_change():
    for verb in ("меняются", "изменятся", "вступают в силу", "действуют"):
        assert briefing.effective(
            "С 31.12.2026 " + verb + " новые комиссии для ИП"
        ) == date(2026, 12, 31)
    assert briefing.effective("Изменения вступают в силу с 1 января 2027 года") == date(
        2027, 1, 1
    )
    for headline in (
        "С 31.12.2026 меняется режим работы офиса",
        "С 31.12.2026 могут измениться комиссии",
        "С 31.12.2026 не меняются комиссии",
        "С 31.12.2026 меняются тарифы с 01.01.2027",
        "С 31.02.2026 вводятся тарифы",
        "31.12.2026 Изменения в тарифах",
    ):
        assert briefing.effective(headline) is None
