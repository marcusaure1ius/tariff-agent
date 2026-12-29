from copy import deepcopy

import pytest

from app import crawl, feed, store

BASE = "https://www.sberbank.ru/ru/s_m_business/news"
URL = BASE + "/article?newsID=qa&regionID=77"


def test_announce_in_business_section_short_heading_and_effective_date():
    html = """<article><a href="/ru/s_m_business/news/article?newsID=qa&regionID=77">
    Изменения в тарифах</a><time datetime="2026-12-15">15 декабря</time></article>"""
    cards = {}
    [(kind, url, title)] = crawl.banking_links(html, BASE, ["sberbank.ru"], True, cards)
    assert kind == "news"
    state = store.defaults({})
    before = deepcopy(state)
    row = dict(
        title=title,
        bank="sber",
        source="Сбер",
        url=url,
        summary="С 1 января 2027 года комиссия составит 1,5%.",
        **cards[url],
    )
    feed.merge(state, [row])
    assert (
        row["topic"] == "tariff"
        and row["official"]
        and row["reason"]
        and row["meaning"]
    )
    assert row["date"].startswith("2026-12-15")
    assert row["observed"] != row["date"]
    feed.merge(
        state, [dict(row, url=BASE + "/article?regionID=77&newsID=qa&utm_medium=site")]
    )
    assert len(state["news"]) == 1
    before["news"] = state["news"]
    assert before == state
    assert not store.active_rows(state)


def test_old_rejection_can_recover_without_changing_id_or_first_seen():
    state = store.defaults({})
    source = dict(
        title="Изменения в тарифах для корпоративных клиентов с 1 января 2027 года",
        bank="sber",
        url=URL,
        date="2026-12-15T00:00:00+03:00",
    )
    state["news"].append(dict(source, id="old", observed="2026-12-16", topic="ignore"))
    feed.merge(state, [source])
    [row] = state["news"]
    assert (row["id"], row["observed"], row["topic"]) == ("old", "2026-12-16", "tariff")


@pytest.mark.parametrize(
    ("title", "event"),
    [
        (
            "Банк запустил подбор ставки по накопительному счёту с помощью ИИ для физлиц",
            "innovation",
        ),
        ("Авито заключил соглашение с Альфа-Банком по кредитованию", "partnership"),
        ("Банк запустил акцию для предпринимателей", "promo"),
        ("Банк открыл расчётные счета для компаний из новых регионов", "product"),
    ],
)
def test_adjacent_signals_are_explained_and_do_not_enter_price_calculations(
    title, event
):
    state = store.defaults({})
    feed.merge(
        state,
        [dict(title=title, url="https://tass.ru/article/123", rss=True, source="ТАСС")],
    )
    [row] = state["news"]
    assert row["event"] == event and row["topic"] == "product"
    assert row["meaning"] and row["reason"] and not row["official"]
    assert not state["history"] and not state["docs"] and not store.active_rows(state)


def test_wrong_domain_guides_and_cross_bank_collisions():
    state = store.defaults({})
    for title, url in [
        ("Изменения в тарифах", "https://example.org/ru/s_m_business/news/1"),
        ("Как изменить тариф", URL),
    ]:
        feed.merge(state, [dict(title=title, url=url, bank="sber")])
    assert not any(n["topic"] == "tariff" for n in state["news"])
    s = store.defaults({})
    for bank, host in [("sber", "www.sberbank.ru"), ("tbank", "www.tbank.ru")]:
        feed.merge(
            s,
            [
                dict(
                    title="Изменения в тарифах",
                    url=f"https://{host}/business/news/1",
                    bank=bank,
                )
            ],
        )
    assert len(s["news"]) == 2 and all(
        n["topic"] == "tariff" and not n.get("duplicate") for n in s["news"]
    )


def test_identical_short_heading_on_a_new_date_is_new_evidence():
    s = store.defaults({})
    for day in [10, 12]:
        feed.merge(
            s,
            [
                dict(
                    title="Изменения в тарифах",
                    date=f"2027-01-{day}T17:00:00+03:00",
                    bank="sber",
                    url=BASE + "/" + str(day),
                )
            ],
        )
    assert len(s["news"]) == 2 and not any(x.get("duplicate") for x in s["news"])


def test_announced_commission_does_not_change_verified_ranking_history_or_monthly_cost():
    from app import profiles, scenarios, terms
    from app.sources import SUPPORT

    text = "Ведение счёта 810 руб."
    store.ingest(
        "sber",
        "https://www.sberbank.ru/fees.pdf",
        text.encode(),
        "Тариф",
        "Базовый",
        text={"Стр. 1": text},
        profile=dict(segment="ИП", region="Москва", start="2026-01-01"),
    )
    [doc] = store.load()["docs"]
    store.approve(doc["id"], doc["rows"][0]["id"], {})
    state = store.load()
    for code in ["sber", "SP384", "SP377", "tbank"]:
        state["docs"].append(
            dict(
                bank="alfa" if code.startswith("SP") else code,
                id=code,
                title=code,
                hash=scenarios.EDITIONS[code],
                date="2026-01-01",
                rows=[],
                url="",
                active=True,
            )
        )
    url, title, digest = SUPPORT["sber"]
    state["docs"].append(
        dict(
            id="sber-annex",
            bank="sber",
            title=title,
            hash=digest,
            date="2026-01-01",
            url=url,
            rows=[],
            active=True,
            referenceOnly=True,
        )
    )
    p = profiles.Profile(
        segment="ИП", income=500000, payments=5, own=0, person=0, cash=0
    )

    def prices():
        ranks = [(r["bank"], r["plan"], r["total"]) for r in profiles.compare(state, p)]
        assert len(ranks) >= 2 and any(bank == "sber" for bank, _, _ in ranks)
        return (
            ranks,
            scenarios.calculate(state, scenarios.Scenario()),
            terms.compare(store.active_rows(state, "2027-01-20")),
            deepcopy(state["history"]),
        )

    before = prices()
    feed.merge(
        state,
        [
            dict(
                title="Изменения в тарифах",
                summary="С 20 января 2027 года плата за ведение счёта для корпоративных клиентов составит 10 руб.",
                bank="sber",
                url=URL,
                source="Сбер",
                date="2027-01-13T12:00:00+03:00",
            )
        ],
    )
    [notice] = state["news"]
    assert notice["official"] and notice["rule"] == "business-terms"
    assert before[2][0]["amount"] == 810 and prices() == before


@pytest.mark.parametrize(
    ("title", "event"),
    [
        (
            "ЦБ продлил льготный период для бизнеса по переводам в цифровых рублях",
            "regulation",
        ),
        ("Агентство повысило кредитный рейтинг ООО «Банк Пример»", "rating"),
    ],
)
def test_market_context_is_not_a_change_to_the_banks_offer(title, event):
    from app import briefing, main

    state = store.defaults({})
    item = dict(
        title=title,
        bank="tbank",
        date=store.now(),
        url="https://www.tbank.ru/business/news/example",
        summary="Обновлены тарифы для бизнеса",
    )
    feed.merge(state, [item])
    assert item["event"] == event and item["topic"] == "market"
    assert not state["history"] and not state["docs"]
    [brief] = briefing.build(state)["highlights"]
    assert brief["kind"] == "news" and not brief["family"] and not brief["effective"]
    old = dict(
        item, topic="tariff", event="tariff", rule="business-terms", rulesRevision="old"
    )
    state["digests"] = [
        dict(day=store.now()[:10], news=[old], history=[], future=[], events=[])
    ]
    [presented] = main.overview(state)["digest"]["news"]
    assert presented["topic"] == "market" and old["topic"] == "tariff"
    assert presented["date"] == item["date"] and presented["id"] == item["id"]


def test_new_catalogue_links_distinct_from_announcements_and_regional_ads():
    from app import catalog, main, market, product_catalog

    state = store.defaults({})

    def entry(i, title, path):
        return dict(
            id=i,
            bank="tbank",
            title=title,
            source="https://www.tbank.ru/business/",
            url="https://www.tbank.ru/business/" + path,
            date=store.now(),
            archived=False,
            seen=store.now(),
            kind="Новое предложение",
            category="services",
        )

    noise = [
        entry("ad", "РЕКЛАМА Бесплатная регистрация ИП", "start/"),
        entry("retail", "Кредит наличными", "chastnym-klientam/kredity/"),
        entry("lease", "Модель в лизинг для ИП", "leasing/catalog/model/"),
        entry("city", "Регистрация ООО в Омске", "registration-ooo/v-omske/"),
        entry("help", "Горячая линия банка для бизнеса", "contacts-hotline/"),
        entry("promo", "Акции и спецпредложения", "promo/"),
    ]
    real = entry("fact", "Овердрафт для бизнеса", "overdraft/")
    assert all(not market.product_ok(p) for p in noise)
    assert market.product_ok(real)
    market.merge_products(
        state, "tbank", dict(date=store.now(), logs=[]), noise, announce=True
    )
    assert not state["products"] and not state["events"]
    state["products"] = noise
    assert not list(catalog.products(state)) and not product_catalog.matrix(
        state, product_catalog.msk(store.now())
    )
    stored = noise + [real, dict(real, id="alias", url=real["url"] + "other/")]
    state["digests"] = [
        dict(day=store.now()[:10], events=stored, history=[], future=[], news=[])
    ]
    highlights = [dict(id=x["id"], kind="found") for x in stored]
    [one] = main.overview(state, dict(highlights=highlights))["digest"]["events"]
    assert [p["id"] for p in catalog.new_pages(stored + [real])] == ["fact", "alias"]
    assert one["id"] == "fact" and "дата запуска не подтверждена" in one["kind"]
    assert main.overview(state, dict(highlights=[]))["digest"]["events"] == []
    assert stored[-2]["kind"] == "Новое предложение" and len(stored) == 8
    # A real press release on a promotion remains eligible in its own channel.
    item = dict(
        url=real["url"] + "news/",
        title="Банк запустил акцию для бизнеса",
        bank="tbank",
    )
    feed.merge(state, [item])
    assert item["event"] == "promo"


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Утверждена новая редакция Порядка признания клиентов банка квалифицированными инвесторами",
            "ignore",
        ),
        (
            "Малый бизнес сможет продлить полномочия директора в приложении банка",
            "product",
        ),
        ("Банк внедрил систему управления залогами", "market"),
        ("Об изменении тарифов", "market"),
        ("Как открыть расчётный счёт для бизнеса", "ignore"),
    ],
)
def test_not_every_revision_is_a_promotion(title, expected):
    s = store.defaults({})
    feed.merge(
        s, [dict(bank="sber", title=title, url="https://www.sberbank.ru/news/qa")]
    )
    assert s["news"][0]["topic"] == expected and s["news"][0]["event"] != "promo"


def test_bank_owned_media_does_not_imply_the_product_belongs_to_the_publisher():
    from app import briefing

    s = store.defaults({})
    for i, title in enumerate(
        [
            "Маркетплейс предложил бизнесу установить кофейные автоматы на складах",
            "Партнёр запустил сервис платежей для бизнеса",
            "Т-Банк запустил интернет-эквайринг для ИП",
        ]
    ):
        feed.merge(
            s,
            [
                dict(
                    bank="tbank",
                    title=title,
                    url="https://secrets.tbank.ru/novosti/" + str(i),
                    date=store.now(),
                )
            ],
        )
    items = {x["url"][-1]: x for x in s["news"]}
    assert items["0"]["topic"] == "ignore"
    assert items["1"]["editorial"] and not items["1"]["official"]
    assert items["2"]["official"]
    launches = [
        p["title"] for p in briefing.build(s)["highlights"] if p["kind"] == "launch"
    ]
    assert launches == [items["2"]["title"]]


@pytest.mark.parametrize(
    ("title", "directions"),
    [
        ("Банк обновил условия РКО и срочных вкладов для ИП", ["deposit", "rko"]),
        (
            "Сервис с ИИ подбирает ставку по накопительному счёту частным лицам",
            ["savings"],
        ),
        ("Депозит «Овернайт» доступен предпринимателям", ["overnight"]),
        ("Депозиты и овернайт для компаний", ["deposit", "overnight"]),
        ("Банк добавил копилку на уплату налогов", ["tax"]),
        (
            "Клиенты могут открыть накопительный счёт и налоговую копилку",
            ["savings", "tax"],
        ),
        ("Вклад в развитие регионов и новые депозитарные услуги", []),
        ("Банк заключил соглашение по кредитованию", []),
        ("Комиссии за снятие наличных", ["rko"]),
    ],
)
def test_news_directions_are_independent_of_the_shared_market_feed(title, directions):
    state = store.defaults({})
    feed.merge(state, [dict(title=title, url=URL, bank="sber", date="2026-12-15")])
    item = state["news"][0]
    assert item["directions"] == directions
    original = {k: v for k, v in item.items() if k != "directions"}
    (recovered,) = feed.current_context([original], {})
    assert recovered["directions"] == directions and "directions" not in original
    assert not store.active_rows(state)
