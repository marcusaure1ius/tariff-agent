"""Integration test on an isolated ephemeral database. Never uses a dotenv file."""

import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app import db, store


def check_news(articles, evidence):
    from app import news_archive, news_storage, snapshots

    def physical():
        with db.connect() as c:
            return c.execute(
                "SELECT position, ctid::text, payload FROM radar_news ORDER BY position"
            ).fetchall()

    before = evidence()
    assert store.load("news")["news"] == articles
    assert snapshots.read("news")["news"] == articles
    old = physical()
    assert len(old) == len(articles)
    first = dict(articles[0], id="prepend", title='Заголовок:\n"Новая ставка" \\ ₽')
    middle = dict(articles[1], id="insert")
    try:
        with store.LOCK:
            batch = store.load("news")
            batch["news"].clear()
            store.commit(batch)
            assert not store.load("news")["news"]
            raise RuntimeError("rollback")
    except RuntimeError as err:
        if str(err) != "rollback":
            raise
    assert evidence() == before and physical() == old
    with store.LOCK:
        batch = store.load("news")
        batch["news"].insert(0, first)
        batch["news"].insert(40, middle)
        store.commit(batch)
        store.commit(batch)
    db.initialize()
    assert evidence() != before
    changed = physical()
    assert changed[1:40] + changed[41:] == old
    assert snapshots.read("news")["news"] == batch["news"]
    with db.connect() as c:
        assert (
            c.execute("SELECT payload FROM radar WHERE collection='news'").fetchone()[0]
            == articles
        )
        recent = news_storage.recent(c, "market", 7)
        assert len(recent) == 7 and recent[0]["url"] == first["url"]
    with db.web_connections():
        preview = snapshots.dashboard(queue_counts=True, news_preview=True)
        assert len(preview["_newsPreview"]) == news_archive.PREVIEW
        assert preview["_newsTotal"] == len(batch["news"]) - 2
        page = news_archive.page(size=40, topic="all")
        assert page["items"][-1]["id"] == articles[38]["id"]
        assert page["more"] and not page["reset"]
        assert (
            news_archive.page(size=40, topic="all", after=page["more"])["items"][0][
                "id"
            ]
            == "insert"
        )
        for _ in range(5):
            # Early return must finish the server cursor and release the pool.
            assert (
                news_archive.page(size=1, story=first["id"])["items"][0]["title"]
                == first["title"]
            )
        assert snapshots.read("news")["news"] == batch["news"]
    with store.LOCK:
        batch = store.load("news")
        batch["news"] = list(reversed(articles))
        store.commit(batch)
        assert store.load("news")["news"] == batch["news"]
        store.commit({"news": articles})
    assert evidence() == before
    # Replacement without a preceding read and a subsequent empty -> full load.
    with store.LOCK:
        store.commit({"news": []})
    assert not store.load("news")["news"] and not snapshots.read("news")["news"]
    with store.LOCK:
        store.commit({"news": articles})
    assert evidence() == before


def check_news_edits(articles, evidence):
    from copy import deepcopy
    from unittest.mock import patch

    from app import feed, publications, rss_updates

    def put(rows):
        with store.LOCK:
            store.commit({"news": rows})

    def read():
        return store.load("news")["news"]

    prior = evidence()
    current = "2026-12-28T10:00:00+03:00"
    later = "2026-12-29T10:00:00+03:00"
    older = "2026-12-25T02:00:00+03:00"
    base = [
        dict(
            articles[0],
            id=str(i),
            url=f"https://example.org/r/{i}",
            date=current,
            title=f"Сводка {i}",
        )
        for i in range(640)
    ]
    first = dict(
        base[-1],
        id="initial",
        url="https://example.org/earlier?utm_source=bank",
        date=older,
        title="Банк запустил новую услугу для ИП",
        summary="В середине месяца",
    )
    copies = [
        dict(
            first,
            id="copy" + str(i),
            url=f"https://example.org/mirror/{i}",
            duplicate=first["url"],
        )
        for i in range(2)
    ]
    last = dict(first, id="no-day", url="https://example.org/unknown", undated=True)
    rows = [*base, first, *copies, last]
    put(rows)
    assert list(store.LOCK.articles(undated=True)) == [last]
    incoming = [
        dict(
            first,
            title="Уточнены комиссии за переводы предпринимателям",
            url="https://example.org/earlier?utm_campaign=changed",
            rssPrior=rss_updates.version(first),
        ),
        dict(
            first, url="https://example.org/middle", title="Новость дня", date=current
        ),
        dict(
            first, url="https://example.org/top", title="Ещё один продукт", date=later
        ),
    ]
    reference = {"news": deepcopy(rows), "sources": []}

    def merge(data):
        with patch.object(store, "uid", side_effect=["entry1", "entry2"]):
            feed.merge(data, deepcopy(incoming), at=later)

    merge(reference)

    def update(batch):
        assert len(batch) == 503 and batch[-1]["id"] == "copy1"
        merge(dict(news=batch, sources=[]))

    with store.LOCK:
        store.LOCK.edit_articles(update, urls=[r["url"] for r in incoming], merge=True)
    actual = read()
    assert actual == reference["news"]
    assert actual[0]["id"] == "entry2" and actual[641]["id"] == "entry1"
    assert (
        not actual[-3].get("duplicate") and actual[-2]["duplicate"] == copies[0]["url"]
    )
    assert actual[-4]["rssEdit"]["number"] == 1
    publications.apply_updates(
        {last["url"]: dict(date=later, undated=False, title="Разный текст")}
    )
    actual = read()
    assert actual[1]["id"] == "no-day" and actual[1]["title"] == last["title"]
    assert not list(store.LOCK.articles(undated=True))
    with patch.object(feed, "classify", return_value=dict(topic="market", model="Jev")):
        assert feed.enrich(limit=3) == 3
    assert len([r for r in read() if r.get("model") == "Jev"]) == 3
    before = evidence()
    for invalid in (
        lambda batch: batch.clear(),
        lambda batch: batch[0].update(date=older),
    ):
        try:
            with store.LOCK:
                store.LOCK.edit_articles(invalid, urls=[last["url"]])
        except ValueError:
            pass
        else:
            raise AssertionError("Unsafe update")
        assert before == evidence()

    # Force an insertion between adjacent positions. The reordered rows
    # include one unchanged article outside the selected links.
    tight = [dict(base[0], date=later), dict(base[1], date=older), last]
    put(tight)
    with db.connect() as c:
        c.execute("""UPDATE radar_news SET position=sub.ord FROM
          (SELECT position AS original,row_number() over (ORDER BY position) AS ord FROM radar_news) sub
          WHERE position=sub.original""")
    compact = evidence()
    try:
        with store.LOCK:
            publications.apply_updates({last["url"]: dict(date=current, undated=False)})
            assert [r["id"] for r in store.LOCK.articles()] == ["0", "no-day", "1"]
            raise RuntimeError("rollback")
    except RuntimeError as exc:
        if str(exc) != "rollback":
            raise
    assert read() == tight and evidence() == compact
    publications.apply_updates({last["url"]: dict(date=current, undated=False)})
    assert [r["id"] for r in read()] == ["0", "no-day", "1"]
    put(articles)
    assert evidence() == prior
    print("Sparse feed updates, ties, date moves, corrections, copies and rollback OK")


def check_journal(url):
    import json

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from app import snapshots
    from qa import snapshot_test

    schema = "journal_" + uuid4().hex
    ident = sql.Identifier(schema)
    stamp = "2026-12-23T09:00:00+03:00"
    checks = [
        {
            "key": "sber",
            "date": stamp,
            "captureId": "a",
            "files": ["one"],
            "logs": ["test"],
        },
        {"key": "tbank", "date": stamp, "captureId": "b", "logs": ["other"]},
        {
            "key": "sber",
            "date": stamp,
            "captureId": "c",
            "attempts": [{"channel": "tariffs"}],
        },
    ]
    digests = [
        {"day": "2026-12-23", "revision": 2, "cutoff": "09:00", "extra": "newest"},
        {"day": "2026-12-23", "revision": 1, "extra": "previous"},
        {"day": "2026-12-22", "revision": 1, "cutoff": "09:00", "extra": "earlier"},
    ]
    articles = [
        dict(
            id=str(i),
            source="market",
            rss=True,
            title=f"Заметка {i}",
            topic="ignore",
            date=stamp,
            url=f"https://example.org/{i}",
            directions=[],
            extra=[None, i, True],
        )
        for i in range(160)
    ]
    # Old records may lack ids and repeat exactly. Never lose them on import.
    articles.extend(
        [dict(title="Сводка", url="https://example.org", undated=True, duplicate=True)]
        * 2
    )
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(
                url, options=f"-c search_path={schema},public"
            )
            with db.connect() as c:
                c.execute(
                    "CREATE TABLE radar(collection text PRIMARY KEY,payload jsonb NOT NULL)"
                )
                c.execute(
                    "INSERT INTO radar VALUES ('check_history',%s::jsonb),('digests',%s::jsonb),('docs','[]')",
                    (json.dumps(checks), json.dumps(digests)),
                )
                c.execute(
                    "INSERT INTO radar VALUES ('news',%s::jsonb)",
                    (json.dumps(articles),),
                )
            db.initialize()
            db.initialize()
            query = snapshot_test.HISTORY.replace("public.", schema + ".")

            def evidence():
                with db.connect() as c:
                    return c.execute(query).fetchone()[0]

            check_news(articles, evidence)
            check_news_edits(articles, evidence)
            before = evidence()
            assert len(before) == 64
            assert db.LOCK.captured("b") == checks[1]
            assert snapshots.source_history("sber") == [checks[2], checks[0]]
            assert store.load("digests")["digests"] == digests
            new = {"key": "sber", "date": stamp, "captureId": "d"}
            try:
                with store.LOCK:
                    store.LOCK.append_check(new)
                    assert store.LOCK.captured("d") == new
                    assert not db.LOCK.captured("absent")
                    raise ValueError("simulate a failed update of the current bank")
            except ValueError as err:
                if "simulate" not in str(err):
                    raise
            assert evidence() == before and not db.LOCK.captured("d")
            with store.LOCK:
                store.LOCK.append_check(new)
            assert evidence() != before
            checks.append(new)
            with store.LOCK:
                batch = store.load("digests")
                update = {
                    "day": "2026-12-24",
                    "revision": 1,
                    "cutoff": "09:00",
                    "extra": "latest",
                }
                batch["digests"].insert(0, update)
                store.commit(batch)
                store.commit(batch)
            digests.insert(0, update)
            db.initialize()
            with db.connect() as c:
                assert (
                    c.execute(
                        "SELECT payload FROM radar WHERE collection='check_history'"
                    ).fetchone()[0]
                    == checks[:-1]
                )
                assert (
                    c.execute(
                        "SELECT payload FROM radar WHERE collection='digests'"
                    ).fetchone()[0]
                    == digests[1:]
                )
                assert c.execute("SELECT count(*) FROM radar_journal").fetchone() == (
                    8,
                )
            with db.web_connections():
                for _ in range(2):
                    combined = snapshots.read("check_history", "docs", "digests")
                    assert (
                        combined["digests"] == digests
                        and combined["check_history"] == checks
                    )
                    projected = snapshots.dashboard(queue_counts=True)
                    assert projected["digests"][0] == update
                    assert (
                        len(projected["digests"]) == 3
                        and "extra" not in projected["digests"][1]
                    )
                    assert "logs" not in projected["check_history"][0]
                    assert projected["check_history"][0]["files"] == ["one"]
                    assert snapshots.source_history("sber") == [
                        new,
                        checks[2],
                        checks[0],
                    ]
            from datetime import datetime
            from unittest.mock import patch

            from app import jobs, journal

            with store.LOCK:
                assert store.LOCK.history_for_publish() == projected["check_history"]
            assert store.load("check_history")["check_history"] == checks
            proof = evidence()
            same_day = {"day": "2026-12-24", "revision": 2, "extra": "newer"}
            next_day = {"day": "2026-12-25", "revision": 1, "extra": "next"}
            assert not store.LOCK.published(next_day["day"])
            try:
                with store.LOCK:
                    store.LOCK.append_digest(next_day)
                    assert store.LOCK.latest_digest(next_day["day"]) == next_day
                    assert store.LOCK.published(
                        next_day["day"]
                    ) and not store.LOCK.published(next_day["day"], cutoff=True)
                    raise ValueError("trial digest")
            except ValueError as exc:
                assert str(exc) == "trial digest"
            assert not store.LOCK.published(next_day["day"]) and evidence() == proof
            with store.LOCK:
                store.LOCK.append_digest(same_day)
                store.LOCK.append_digest(next_day)
                assert store.LOCK.latest_digest(same_day["day"]) == same_day
                assert store.LOCK.published(same_day["day"], cutoff=True)
                assert not store.LOCK.published(next_day["day"], cutoff=True)
            assert store.load("digests")["digests"] == [next_day, same_day, *digests]

            ordinary_read = journal.read

            def bounded(conn, keys):
                assert keys and "digests" not in keys
                return ordinary_read(conn, keys)

            with (
                patch.object(jobs, "enqueue"),
                patch.object(jobs.market, "publish") as publish,
                patch.object(journal, "read", bounded),
            ):
                jobs.tick(datetime(2026, 12, 24, 11, 0, tzinfo=store.TZ))
                publish.assert_not_called()
                jobs.tick(datetime(2026, 12, 25, 11, 0, tzinfo=store.TZ))
                publish.assert_called_once()
                assert publish.call_args.kwargs["cutoff"] == "09:00"
            print(
                "Legacy checks, ordered revisions, rollback, bounded scheduler and cutoff OK"
            )
        finally:
            os.environ["DATABASE_URL"] = url
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


def check_document_projection():
    from app import snapshots

    first = dict(id="prior", hash="e" * 64, kind="pdf", rows=[])
    current = dict(
        id='edition "№1" $[*]',
        hash="f" * 64,
        kind="pdf",
        previous="prior",
        rows=[dict(id="A", amount="123.40")],
    )
    unrelated = dict(id="other", rows=[dict(value="абвгд" * 50000)])
    with store.LOCK:
        data = store.load("docs")
        previous = data.get("docs", [])
        data["docs"] = [first, unrelated, current]
        store.commit(data)
    try:
        original = [first, unrelated, current]
        assert snapshots.read("docs")["docs"] == original
        with db.web_connections():

            def directory():
                return snapshots.read("docs", "check_history", facts=True)["docs"]

            cold = directory()
            assert cold == original
            cold[2]["rows"].clear()
            assert directory() == original
            with store.LOCK:
                store.commit({"docs": list(reversed(original))})
                assert (
                    directory() == original
                )  # a second session sees the committed array
            assert directory() == list(reversed(original))
            with store.LOCK:
                store.commit({"docs": []})
            assert directory() == []
            with store.LOCK:
                store.commit({"docs": original})
            assert directory() == original
            assert snapshots.profiles()["docs"] == []
            assert directory() == original
        assert snapshots.document("unknown") == (None, [])
        assert snapshots.document(current["id"]) == (current, [])
        assert snapshots.document(first["id"], compare=True) == (first, [])
        assert snapshots.document(current["id"], compare=True) == (current, [first])
        assert snapshots.document(current["id"], file_only=True) == (
            dict(hash=current["hash"], kind="pdf"),
            [],
        )
        with store.LOCK:
            data = store.load("docs")
            data["docs"].append(first)
            store.commit(data)
        assert snapshots.document(current["id"], compare=True) == (
            current,
            [first, first],
        )
    finally:
        with store.LOCK:
            data = store.load("docs")
            data["docs"] = previous
            store.commit(data)


def check_portfolio_projection():
    from app import sber_limits, scenarios, snapshots, sources

    # A newer, unrecognised workbook must still block the prior price.
    # The read projection also needs the publication record and approvals.
    proved = dict(status="approved", approved=True, cell="E140")
    rejected = dict(status="rejected", approved=False, cell="E168")
    unseen = dict(status="review", approved=False)
    docs = [
        dict(
            id="cal-vtb",
            bank="vtb",
            active=True,
            hash="1" * 64,
            rows=[proved, rejected, unseen],
        ),
        dict(id="cal-new", bank="vtb", active=True, hash="2" * 64, rows=[]),
        dict(id="cal-inactive", bank="vtb", active=False, hash="3" * 64, rows=[]),
        # An unknown active revision at a Prime URL disables the optional table.
        # Unrelated Sber PDFs stay out of the calculation snapshot.
        *[
            dict(
                id="prime-" + str(i),
                bank="sber",
                url=url,
                active=True,
                hash="a" * 64,
                rows=[rejected, unseen],
            )
            for i, url in enumerate(
                [
                    sber_limits.BOOK,
                    sources.SUPPORT["sber"][0],
                    "https://example.org/other",
                ]
            )
        ],
        dict(
            id="cal-alfa",
            bank="alfa",
            active=True,
            hash=scenarios.EDITIONS["SP397"],
            rows=[proved, rejected],
        ),
    ]
    keys = ("docs", "checks", "official_pages", "sources")
    with store.LOCK:
        s = store.load(*keys)
        previous = {k: s.get(k, {}) if k == "checks" else s.get(k, []) for k in keys}
        s.update(
            docs=docs,
            checks={"vtb": {"captureId": "cal"}},
            official_pages=[{"id": "catalogue", "bank": "vtb"}],
            sources=[
                {"bank": "vtb", "kind": "terms", "url": "https://example.org/rates"}
            ],
        )
        store.commit(s)
    try:
        for result in (
            snapshots.profiles(),
            snapshots.read(*snapshots.CALCULATOR, calculator=True),
        ):
            assert [(d["id"], d["rows"]) for d in result["docs"]] == [
                ("cal-vtb", [proved, rejected]),
                ("cal-new", []),
                ("prime-0", [rejected]),
                ("prime-1", [rejected]),
                ("cal-alfa", [rejected]),
            ]
            assert result["checks"]["vtb"]["captureId"] == "cal"
            assert (
                result["official_pages"] == s["official_pages"]
                and result["sources"] == s["sources"]
            )
        assert store.load("docs")["docs"] == docs
    finally:
        with store.LOCK:
            restored = store.load(*keys)
            restored.update(previous)
            store.commit(restored)


def check_price_history():
    """A deferred URL after a failure must not turn a stale fee into a live quote."""
    from app import observations, scenarios, snapshots

    url = "https://example.org/maintained.pdf"
    doc = dict(
        id="known",
        active=True,
        url=url + "#page=5",
        bank="alfa",
        date="2026-12-21",
        hash=scenarios.EDITIONS["SP377"],
        profile={"region": "Москва", "segment": "ИП"},
        rows=[],
    )
    error = dict(
        url=url, state="parse_error", reason="test", segment="ИП", region="Москва"
    )
    success = dict(error, state="ok", reason="")
    checks = [
        dict(key="alfa", date="2026-12-21", attempts=[success]),
        dict(
            key="alfa", date="2026-12-22", attempts=[success, error], logs=["unrelated"]
        ),
        dict(
            key="alfa",
            date="2026-12-23",
            attempts=[
                dict(success, channel="news"),
                dict(success, region="Казань"),
                dict(success, segment="ЮЛ"),
                dict(success, state="deferred"),
                dict(success, url=url + "-other"),
            ],
        ),
        dict(key="sber", date="2026-12-23", attempts=[success]),
    ]
    keys = ("docs", "checks", "check_history")
    with store.LOCK:
        original = store.load(*keys)
        previous = {k: original.get(k, {} if k == "checks" else []) for k in keys}
        store.commit(dict(docs=[doc], checks={"alfa": checks[2]}, check_history=checks))
    try:
        with db.web_connections():
            for view in (
                snapshots.profiles(),
                snapshots.read(*snapshots.CALCULATOR, calculator=True),
            ):
                assert view["check_history"] == [
                    dict(key="alfa", date="2026-12-22", attempts=[error])
                ]
                assert (
                    observations.document_warning(view, doc)["status"] == "parse_error"
                )
            # A cached document can be unchanged when a new journal row resolves the issue.
            assert store.load("check_history")["check_history"] == checks
            with store.LOCK:
                store.LOCK.append_check(
                    dict(key="alfa", date="2026-12-24", attempts=[success])
                )
            refreshed = snapshots.profiles()
            assert len(refreshed["check_history"]) == 1
            assert not observations.document_warning(refreshed, doc)
    finally:
        with store.LOCK:
            restored = store.load(*keys)
            restored.update(previous)
            store.commit(restored)


def check_page_history():
    """A partial refresh must not erase a prior page manifest in compact SQL views."""
    from app import placement_data, snapshots
    from app.capture_contract import identity
    from app.source_map import PLACEMENTS

    bank = "alfa"
    url = PLACEMENTS[bank]["deposit"]
    first = "2026-12-29T10:00:00+03:00"
    later = "2026-12-29T10:05:00+03:00"
    saved = dict(
        id="example-page",
        bank=bank,
        source=url,
        url=url,
        hash="a" * 64,
        active=True,
        first=first,
        last=first,
        latestCheck="complete",
    )
    visit = dict(url=url, channel="tariffs", kind="page", state="ok", at=first)
    # A bank can replace a document by a landing page at the same link.
    book = dict(
        bank=bank,
        url=url,
        id="stored",
        kind="pdf",
        hash="b" * 64,
        date="2026-12-23T03:00:00+03:00",
        active=True,
    )
    receipt = dict(
        url=url,
        id="complete",
        observed=first,
        revision=identity("revision.v1", bank, url, "", "", book["hash"]),
    )
    original_check = dict(
        key=bank,
        date=first,
        files=[receipt],
        captureId="complete",
        pageIds=[saved["id"]],
        attempts=[visit],
        logs=["skip"],
    )
    partial = dict(
        key=bank,
        date=later,
        captureId="partial",
        pageIds=[],
        attempts=[dict(visit, at=later, region="Москва")],
    )
    keys = ("checks", "check_history", "official_pages")
    with store.LOCK:
        original = store.load(*keys)
        previous = {
            key: original.get(key, {} if key == "checks" else []) for key in keys
        }
        store.commit(
            dict(
                checks={bank: partial},
                check_history=[original_check, partial],
                official_pages=[saved],
            )
        )
    try:
        with db.web_connections():

            def verify(expected):
                for view in (
                    snapshots.read(*keys),
                    snapshots.read(*keys, facts=True),
                    snapshots.dashboard(queue_counts=True),
                ):
                    seen = placement_data.prepare(view, banks=[bank], product="deposit")
                    assert [m.item["id"] for m in seen.files] == expected, (
                        "lost manifest for the last federal visit"
                    )
                    assert view["check_history"][0]["pageIds"] == [saved["id"]]
                    assert view["check_history"][1]["pageIds"] == []
                    assert view["check_history"][0]["files"] == [receipt]
                    docs = dict(view, docs=[book], official_pages=[])
                    (version,) = placement_data.prepare(
                        docs, banks=[bank], product="deposit"
                    ).files
                    assert version.first == book["date"] and version.last == first
                    assert version.receipt_missing == (not expected)

            verify([saved["id"]])
            # A subsequent visit of the federal address really did fail to retain a page.
            with store.LOCK:
                store.LOCK.append_check(
                    dict(
                        partial,
                        captureId="empty",
                        date="2026-12-29T10:10:00+03:00",
                        attempts=[dict(visit, at="2026-12-29T10:10:00+03:00")],
                    )
                )
            verify([])
    finally:
        with store.LOCK:
            restored = store.load(*keys)
            restored.update(previous)
            store.commit(restored)


def check_site_edits():
    """A version and its alert commit together and survive the SQL projection."""
    from app import (
        inbox,
        market,
        official_pages,
        page_archive,
        research_tools,
        snapshots,
    )
    from app.source_map import PLACEMENTS
    from qa.snapshot_test import HISTORY

    keys = (
        "checks",
        "check_history",
        "official_pages",
        "notifications",
        "history",
        "news",
        "digests",
    )
    link = PLACEMENTS["sber"]["deposit"]
    prior_note = dict(
        kind="document.revised",
        id="earlier",
        date="2026-12-01",
        body="Документ",
        url=link,
    )
    with store.LOCK:
        initial = dict.fromkeys(keys)
        initial.update(store.load(*keys))
        for k in keys:
            if initial[k] is None:
                initial[k] = {} if k == "checks" else []
        store.commit(
            {**{k: [] for k in keys}, "checks": {}, "notifications": [prior_note]}
        )
    try:
        for day, rate in [(1, "12"), (2, "13"), (2, "16"), (3, "13")]:
            page = official_pages.sample(
                f"<p>До {rate}% годовых Для новых клиентов по депозиту с плавающей ставкой</p>",
                dict(url=link, kind="page"),
                link,
            )
            market.save_check(
                "sber",
                dict(
                    date=f"2026-12-0{day}T14:00:00+03:00",
                    captureId=f"web-qa-{day}",
                    attempts=[dict(url=link, kind="page", state="ok")],
                    officialPages=[page],
                    count=0,
                    logs=[],
                ),
            )
        final = store.load(*keys)
        new, old = final["official_pages"]
        assert len(final["check_history"]) == 3
        assert not final["history"] and not final["news"]
        note, kept = final["notifications"]
        assert kept == prior_note and note["event"] == new["id"]
        entry, doc = inbox.common()
        assert doc["kind"] == "document"
        assert entry["kind"] == "site" and entry["previous"] == old["id"]
        assert entry["body"] == "до 12% → до 13% годовых"
        response = research_tools.execute(
            research_tools.Read(
                question="Что изменилось на сайте Сбера по депозитам?", tool="sites"
            )
        )
        [signal] = response["items"]
        assert signal["page"] == new["id"] and signal["url"] == link
        assert response["siteProduct"] == "deposit" and signal["text"] == entry["body"]
        assert new["latestCheck"] == "web-qa-3" and new["siteReceipt"] == "web-qa-2"
        # Same bytes, different extent. Keep the original alert tied to its
        # original two editions, even after a preview and a full retry.
        for day, clipped in [(4, True), (5, True), (6, False)]:
            market.save_check(
                "sber",
                dict(
                    date=f"2026-12-0{day}T14:00:00+03:00",
                    captureId=f"web-qa-{day}",
                    attempts=[dict(url=link, kind="page", state="ok")],
                    officialPages=[dict(page, clipped=clipped)],
                    count=0,
                    logs=[],
                ),
            )
        for state in (store.load(*keys), snapshots.read(*keys, facts=True)):
            latest, excerpt, past, first = state["official_pages"]
            assert (past, first) == (dict(new, active=False), old)
            assert latest["active"] and not latest["clipped"]
            assert (
                latest["previous"] == excerpt["id"] and excerpt["previous"] == new["id"]
            )
            assert (
                excerpt["latestCheck"] == "web-qa-5"
                and excerpt["siteReceipt"] == "web-qa-4"
            )
            assert [row["hash"] for row in [latest, excerpt, past]] == [new["hash"]] * 3
            diff = official_pages.details(latest, state["official_pages"])
            assert diff["previousClipped"] and diff["sameText"]
            assert state["notifications"] == [note, kept]
            assert len(state["check_history"]) == 6
            assert page_archive.verify(state) == dict(
                editions=4, texts=2, series=1, alerts=1
            )
        with db.connect() as c:
            stamp = c.execute(HISTORY).fetchone()[0]
            assert len(stamp) == 64
            for collection in ("official_pages", "notifications"):
                c.execute("SAVEPOINT web_backup")
                c.execute(
                    "UPDATE public.radar SET payload='[]'::jsonb WHERE collection=%s",
                    (collection,),
                )
                assert c.execute(HISTORY).fetchone()[0] != stamp
                c.execute("ROLLBACK TO web_backup")
                c.execute("RELEASE SAVEPOINT web_backup")
                assert c.execute(HISTORY).fetchone()[0] == stamp
        print("Restored page chains, alert provenance and history digest OK")
    finally:
        with store.LOCK:
            store.commit(initial)


def check_site_answer():
    """Exercise chat and site watch reads through the database after failed visits."""
    from datetime import datetime, timedelta
    from unittest.mock import patch

    from app import market, official_pages, research_tools, site_packages
    from app.fingerprints import digest

    url = "https://tochka.com/tariffs/"
    panel = site_packages.Panel(
        "Тарифы РКО",
        "Документы",
        (("Развитие", "Платежи ИП и юрлицам", 1, 2),),
        digest(
            [
                "Тарифы РКО",
                ["", " платежей в месяц бесплатно"],
                ["Далее ", " ₽ за каждый"],
                "Документы",
            ]
        ),
    )
    keys = (
        "checks",
        "check_history",
        "official_pages",
        "notifications",
        "history",
        "news",
        "digests",
    )
    query = "Сколько стоит платёж на сайте Точки по пакету «Развитие»?"
    clock = datetime.now(store.TZ).replace(microsecond=0)
    with store.LOCK:
        blank = {**{k: [] for k in keys}, "checks": {}}
        initial = blank | store.load(*keys)
        store.commit(blank)
    try:
        with patch.dict(site_packages.PANELS, {("tochka", url): panel}):
            results = []
            for step, rate in enumerate([10, None, 20, 20]):
                at = (clock - timedelta(hours=4 - step)).isoformat()
                pages = []
                if rate is not None:
                    html = (
                        "<h1>Тарифы РКО</h1><p>12 платежей в месяц бесплатно</p>"
                        + f"<p>Далее {rate} ₽ за каждый</p><p>Документы</p>"
                    )
                    pages = [
                        official_pages.sample(html, dict(url=url, kind="page"), url)
                    ]
                market.save_check(
                    "tochka",
                    dict(
                        date=at,
                        captureId=f"rko-site-{step}",
                        attempts=[
                            dict(
                                url=url,
                                kind="page",
                                state="error" if rate is None else "ok",
                            )
                        ],
                        officialPages=pages,
                        count=0,
                        logs=[],
                    ),
                )
                result = research_tools.package_answer(query)
                if rate is None:
                    assert not result["refs"] and not result.get("watch")
                    assert (
                        "не смог загрузить" in result["text"]
                        and "10 ₽" not in result["text"]
                    )
                else:
                    assert f"Далее {rate} ₽" in result["text"]
                    results.append(result)
            first, new, again = results
            assert (
                first["refs"][0]["page"]
                != new["refs"][0]["page"]
                == again["refs"][0]["page"]
            )
            assert first["watch"] == new["watch"] == again["watch"]
            read = research_tools.Read(
                tool="sites",
                question=first["watch"]["goal"],
                independent=True,
                banks=["tochka"],
                product="rko",
                query=first["watch"]["query"],
            )
            [notice] = research_tools.execute(read)["items"]
            assert (
                notice["page"] == new["refs"][0]["page"]
                and "10 ₽" in notice["text"]
                and "20 ₽" in notice["text"]
            )
            state = store.load(*keys)
            assert (
                len(state["official_pages"]) == 2 and len(state["notifications"]) == 1
            )
            assert not state["news"] and not state["history"]
            print("RKO site chat, missing visit, recovery and watch identity OK")
    finally:
        with store.LOCK:
            store.commit(initial)


def check():
    url = os.environ["TEST_DATABASE_URL"]
    if not url.split("?")[0].endswith("/radar_ci"):
        raise RuntimeError("Only the radar_ci test database is allowed")
    os.environ["DATABASE_URL"] = url
    with tempfile.TemporaryDirectory() as temp:
        store.ROOT = Path(temp)
        db.initialize()
        check_document_projection()
        check_portfolio_projection()
        check_price_history()
        check_page_history()
        check_site_edits()
        check_site_answer()
        doc = str(uuid4())
        with store.LOCK:
            s = store.load()
            s["docs"].append({"id": doc})
            store.commit(s)
        try:
            with store.LOCK:
                s = store.load()
                db.index(doc, {"rolled-back": "Вклад"})
                s["docs"].clear()
                store.commit(s)
                raise ValueError("simulate a worker error")
        except ValueError as err:
            if str(err) != "simulate a worker error":
                raise
        assert any(d["id"] == doc for d in store.load()["docs"])
        assert not db.search("вклад", [doc])
        db.index(doc, {"1": "Ставка вклада"})
        db.index(doc, {"1": "Ставка вклада"})
        assert db.search("вклад", [doc]) == [(doc, "1", "Ставка вклада")]
        with db.connect() as c:
            assert (
                c.execute("SELECT '[1,2]'::vector <-> '[1,2]'::vector").fetchone()[0]
                == 0
            )
    check_journal(url)
    print("PostgreSQL, pgvector, transactions, repeated indexing OK")


if __name__ == "__main__":
    check()
