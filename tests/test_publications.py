from app import crawl, feed, publications, store


def test_bank_cards_keep_own_publication_date_and_deck():
    page = """
    <article><a href="/novosti/test/"><div data-testid="preview-title">Т-Банк запустил эквайринг для компаний</div>
    <p>Для подключения нужен счёт</p></a>
    <time datetime="2026-12-07T13:32:03.420Z">7 декабря</time></article>
    <article><a href="/novosti/next/">Тарифы для бизнеса изменятся с 1 января 2027 года</a></article>
    """
    base = "https://secrets.tbank.ru/novosti/"
    cards = {}
    links = list(crawl.banking_links(page, base, ["tbank.ru"], True, cards))
    assert len(links) == 2
    first = cards[base + "test/"]
    assert first["date"] == "2026-12-07T16:32:03.420000+03:00"
    assert first["summary"] == "Для подключения нужен счёт"
    assert first["title"].endswith("для компаний")
    assert not cards[base + "next/"]
    assert not publications.headline(links[-1][-1])


def test_date_evidence_excludes_revisions_and_effective_dates():
    assert not publications.article(
        '<h1>Тарифы</h1><p>Начнут действовать 15 декабря 2026</p><meta property="article:modified_time" content="2026-12-01">',
        "",
    )
    assert not publications.headline("Новые условия действуют с 15 декабря 2026")
    assert not publications.headline("Введение сбора перенесли на 27 декабря 2026 года")
    assert not publications.stamp("31 февраля 2026")
    data = publications.headline(
        "02 декабря 2026 Тарифы вступят в силу 15 декабря 2026 года"
    )
    assert data["date"][:10] == "2026-12-02" and data["dayOnly"]
    assert data["title"] == "Тарифы вступят в силу 15 декабря 2026 года"
    for html in [
        '<meta property="article:published_time" content="2026-12-06T22:00:00Z">',
        '<script type="application/ld+json">{"@graph":[{"@type":"NewsArticle","datePublished":"2026-12-07"}]}</script>',
        "<h1>Заголовок</h1><span>7&nbsp;декабря 2026</span>",
    ]:
        assert publications.article(html, "")["date"].startswith("2026-12-07")


def test_date_repair_preserves_classification_identity_and_sorting():
    state = {"news": []}
    entry = dict(
        url="https://secrets.tbank.ru/novosti/a/",
        bank="tbank",
        title="Эквайринг для бизнеса",
    )
    feed.merge(
        state,
        [
            dict(entry, model="Jev"),
            dict(
                url="https://tass.ru/a",
                title="Новость",
                rss=True,
                date="2026-12-06T22:30:00+00:00",
            ),
        ],
    )
    old = state["news"][-1]
    assert old["undated"]
    observed = old["observed"]
    feed.merge(
        state,
        [
            dict(
                entry,
                **publications.stamp("2026-12-07T01:00:00+03:00"),
                dateSource="card",
            )
        ],
    )
    assert len(state["news"]) == 2 and state["news"][-1] is old
    assert old["observed"] == observed and not old["undated"] and old["model"] == "Jev"


def test_repair_only_official_articles(monkeypatch):
    with store.LOCK:
        s = store.load()
        feed.merge(
            s,
            [
                dict(url="https://" + host + "/novosti/post", title=host, bank="tbank")
                for host in ("secrets.tbank.ru", "other.ru")
            ],
        )
        store.commit(s)
    urls = []

    def fetch(url, domains):
        urls.append(url)
        return b'<meta property="article:published_time" content="2026-12-07">', url

    monkeypatch.setattr(publications, "fetch", fetch)
    assert publications.fill_missing() == 1
    assert urls == ["https://secrets.tbank.ru/novosti/post"]
    assert store.load()["news"][0]["date"].startswith("2026-12-07")
