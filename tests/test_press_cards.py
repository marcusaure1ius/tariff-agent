"""Source-level regressions from the bank listing audit. No network requests."""

from datetime import datetime, timedelta
from urllib.parse import urlsplit

import pytest

from app import crawl, feed, inbox, market, press_cards, publications, sources, store


def rows(page, bank="tochka", url=None):
    base = url or sources.PRESS[bank]
    cards, listed = {}, set()
    links = list(
        crawl.banking_links(
            page,
            base,
            [urlsplit(base).hostname.removeprefix("www.")],
            True,
            cards,
            listed=listed,
        )
    )
    assert all(t == "news" for t, _, _ in links)
    return cards, listed


def sample(
    num=1,
    stamp="23.12.2026",
    headline="Изменения тарифов для бизнеса с 1 января 2027 года",
):
    return f"""<div class="BuildABC_container"><div class="BuildABC_date mb-1">{stamp}</div>
    <div class="fs-xl">{headline}</div><div><p>Сроки и лимиты.
    <a href="/news/other/">Другие условия</a></p></div>
    <a data-at="link-next" href="/news/info-{num}/">Подробнее</a></div>"""


def test_tochka_reads_dated_siblings_without_taking_an_unrelated_story():
    cards, listed = rows(
        sample() + sample() + sample(2, "14.12.2026", "Новости для компаний")
    )
    first, second = cards.values()
    assert len(listed) == len(cards) == 2
    assert first["title"] == "Изменения тарифов для бизнеса с 1 января 2027 года"
    assert first["summary"] == "Сроки и лимиты. Другие условия"
    assert first["date"] == "2026-12-23T00:00:00+03:00"
    assert first["dateSource"] == "card" and first["dayOnly"]
    assert second["date"][:10] == "2026-12-14"


@pytest.mark.parametrize(
    "page",
    [
        sample().replace("/news/info-1/", "https://unexpected.example/news/item/"),
        sample().replace("/news/info-1/", "/news/file.pdf"),
        sample().replace("/news/info-1/", "/news/%2fredirect/"),
        sample().replace('class="fs-xl"', 'class="unrelated"'),
        "<nav>" + sample() + "</nav>",
        "<template>" + sample() + "</template>",
        "<div hidden>" + sample() + "</div>",
        "<div aria-hidden=true>" + sample() + "</div>",
        "<base href='https://example.org/'>" + sample(),
        sample().replace(
            "<a data-at",
            "<a data-at='link-next' href='/news/a/'>Читайте также</a><a data-at",
        ),
    ],
)
def test_no_cross_domain_hidden_or_ambiguous_cards(page):
    assert rows(page) == ({}, set())


def test_unknown_page_uses_normal_links_but_not_the_sibling_heuristic():
    base = sources.PRESS["tochka"] + "archive/"
    assert rows(sample(), url=base) == ({}, set())
    page = "<a href='/news/new/'>Точка запускает бесплатные переводы для ИП</a>"
    cards, listed = rows(page)
    assert list(cards) == [sources.PRESS["tochka"] + "new/"]
    assert not listed


def test_each_press_capture_counts_the_window_without_filling_the_feed_with_an_archive(
    monkeypatch,
):
    page = "".join(sample(i) for i in range(press_cards.WINDOW + 5))
    monkeypatch.setattr(crawl, "fetch", lambda u, *args: (page.encode(), u))
    monkeypatch.setattr(crawl.Browser, "visit", lambda self, u, *args: (page, u, {}))
    monkeypatch.setattr(
        crawl,
        "inventory",
        lambda *args: [dict(url=sources.PRESS["tochka"], kind="press")],
    )
    out = crawl.collect(
        "tochka", {}, lambda *args: pytest.fail("no files on a press page")
    )
    assert not out["failed"]
    (visit,) = out["attempts"]
    assert len(out["press"]) == visit["storyLinks"] == 60
    assert "60 из 65" in visit["reason"]
    assert out["press"][0]["url"].endswith("/news/info-0/")
    assert out["press"][-1]["url"].endswith("/news/info-59/")
    assert all(n["discoveredAt"] == sources.PRESS["tochka"] for n in out["press"])


def test_only_news_from_the_editorial_section_without_changing_the_bank():
    article = """<div class="search-item__content">
        <a class="search-item__category">Новости</a>
        <a class="search-item__title" href="/HORECa/new-2026">Закон для ресторанов</a></div>"""
    skip = article.replace("Новости", "Инструкции").replace("new-2026", "how-to")
    outside = article.replace("/HORECa/new-2026", "https://other.ru/news/abc")
    cards, listed = rows(skip + outside + article, "modul")
    assert listed == {"https://delo.modulbank.ru/HORECa/new-2026"}
    assert "date" not in next(iter(cards.values()))


@pytest.mark.parametrize(
    ("bank", "page", "stamp"),
    [
        (
            "raif",
            """<a class="news_item" data-analytics="NewsListItem" href="/about/press/news/201944/">
       <div>22 декабря 2026 года</div><div><h2>Изменения тарифов с 5 января</h2></div></a>""",
            "2026-12-22",
        ),
        (
            "ubrr",
            """<a class="grid__link" href="/o-banke/press-centr/novosti-banka/tariff">
        <span class="simple-link-3__link">Изменения тарифов с 5 января</span>
        <div class="grid__text">11.12.2026</div></a>""",
            "2026-12-11",
        ),
        (
            "ubrr",
            """<div class="news-list__preview">
        <a class="news-list__title" href="/o-banke/press-centr/novosti-banka/tariff">Изменения тарифов с 5 января</a>
        <div class="news-list__date">01.12.2026</div></div>""",
            "2026-12-01",
        ),
        (
            "delo",
            """<a class="articles-block-item" href="/news/news/updates">
        <div class="articles-block-item-text-line-date">29 декабря</div>
        <div class="articles-block-item-text-title">Изменения тарифов с 5 января</div></a>""",
            None,
        ),
    ],
)
def test_metadata_comes_from_each_visible_card(bank, page, stamp):
    cards, listed = rows(page, bank)
    assert len(listed) == 1
    (entry,) = cards.values()
    assert entry["title"] == "Изменения тарифов с 5 января"
    assert (entry.get("date", "")[:10] or None) == stamp


@pytest.mark.parametrize("date", ["29 декабря", "31.11.2026", "нет данных"])
def test_missing_date_never_replaced_by_effective_date(date):
    cards, _ = rows(sample(1, date, "Банк изменит тарифы 1 января 2027 года"))
    s = {"news": []}
    feed.merge(s, [dict(item, bank="tochka", url=link) for link, item in cards.items()])
    assert s["news"][0]["undated"] and "1 января" in s["news"][0]["title"]


def test_midnight_label_arriving_after_the_morning_brief_appears_once():
    state = store.load()
    morning = datetime(2026, 12, 23, 9, tzinfo=store.TZ)
    cards, _ = rows(sample())
    observed = morning + timedelta(hours=3)
    item = dict(
        next(iter(cards.values())),
        bank="tochka",
        url=next(iter(cards)),
        observed=observed.isoformat(),
    )
    feed.merge(state, [item])
    assert market.digest(state, morning)["news"] == []
    following = market.digest(state, morning + timedelta(days=1))["news"]
    assert len(following) == 1 and following[0]["date"] == "2026-12-23T00:00:00+03:00"
    assert not state["history"] and not store.active_rows(state)
    feed.merge(state, [dict(item, observed=(observed + timedelta(days=1)).isoformat())])
    assert market.digest(state, morning + timedelta(days=2))["news"] == []


def test_archive_is_searchable_but_not_a_fresh_notification():
    state = store.load()
    cards, _ = rows(sample(1, "15.12.2023"))
    entry = dict(
        next(iter(cards.values())),
        bank="tochka",
        url=next(iter(cards)),
        observed="2026-12-30T12:00:00+03:00",
    )
    feed.merge(state, [entry])
    assert len(state["news"]) == 1 and state["news"][0]["topic"] == "tariff"
    assert not publications.release_time(state["news"][0])
    assert not list(inbox.public_changes(state))
    state["news"][0]["observed"] = "2023-12-15T10:00:00+03:00"
    assert [a["kind"] for a in inbox.public_changes(state)] == ["market"]


@pytest.mark.parametrize("old_source", ["headline", None])
def test_new_card_can_repair_an_old_generic_link_without_a_new_alert(old_source):
    state = store.load()
    cards, _ = rows(sample(1, "15.12.2023"))
    url, fields = next(iter(cards.items()))
    observed = "2026-12-30T12:00:00+03:00"
    state["news"] = [
        dict(
            url=url,
            bank="tochka",
            title="Подробнее",
            dateSource=old_source,
            date="2027-01-01T00:00:00+03:00",
            observed=observed,
            topic="ignore",
            undated=not old_source,
            model="Правила",
        )
    ]
    for _ in range(2):
        feed.merge(
            state,
            [
                dict(
                    fields, bank="tochka", url=url, discoveredAt=sources.PRESS["tochka"]
                )
            ],
        )
    (item,) = state["news"]
    assert item["pressCard"] and item["title"] == fields["title"]
    assert item["observed"] == observed and item["date"] == fields["date"]
    assert item["dateSource"] == "card" and item["topic"] == "tariff"
    assert item["discoveredAt"] == sources.PRESS["tochka"]
    assert not list(inbox.public_changes(state))


def test_press_summary_does_not_replace_an_article_timestamp_or_model_title():
    state = store.load()
    cards, _ = rows(sample(1, "15.12.2026"))
    url, fields = next(iter(cards.items()))
    original = "2026-12-15T18:00:00+03:00"
    state["news"] = [
        dict(
            url=url,
            bank="tochka",
            title="Подтверждённый текст статьи",
            dateSource="article",
            date=original,
            observed=original,
            topic="market",
            undated=False,
            rule="Первичная разметка",
            model="Jev",
        )
    ]
    feed.merge(state, [dict(fields, bank="tochka", url=url)])
    (item,) = state["news"]
    assert item["date"] == original and item["dateSource"] == "article"
    assert (
        item["title"] == "Подтверждённый текст статьи"
        and item["rule"] == "Первичная разметка"
    )


def test_repaired_headline_participates_in_duplicate_detection_in_this_batch():
    state = store.load()
    cards, _ = rows(sample(1))
    url, fields = next(iter(cards.items()))
    feed.merge(state, [dict(url=url, title="Подробнее", bank="tochka")])
    incoming = dict(fields, url=url, bank="tochka")
    feed.merge(state, [incoming, dict(incoming, url=url + "reprint/")])
    assert len(state["news"]) == 2
    assert [i.get("duplicate") for i in state["news"] if i.get("duplicate")] == [url]


@pytest.mark.parametrize("identity", [dict(bank="tochka", rss=True), dict(bank="vtb")])
def test_structured_card_does_not_replace_an_unrelated_origin(identity):
    state = store.load()
    cards, _ = rows(sample(1))
    url, fields = next(iter(cards.items()))
    feed.merge(state, [dict(url=url, title="Заголовок источника", **identity)])
    original = dict(state["news"][0])
    feed.merge(state, [dict(fields, url=url, bank="tochka")])
    assert state["news"] == [original]
