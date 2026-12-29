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
