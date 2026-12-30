import json

import pytest

from qa import news_pool as pool
from qa import press_replay
from qa.labels import news_label as lab
from qa.labels import news_review as audit

ROOT = "https://example.org/press/"
NO = [1, 0, 0, 0, 0, 0]
YES = [0, 1, 0, 0, 0, 0]


def make(tmp_path, monkeypatch, count=20):
    specs = [
        dict(bank="Пример", url=ROOT, kind="press"),
        dict(bank="Другой", url="https://example.net/news/", kind="press"),
    ]
    monkeypatch.setattr(pool, "entries", lambda: iter(specs))
    raw = (
        "<main><a href='/news/"
        + pool.SBER_CONTROL
        + "'>Изменения в тарифах для предпринимателей</a>"
        "<a href='/news/duplicate'>Заголовок новой истории номер 0.</a>"
        + "".join(
            f"<a href='/news/{i}'>Заголовок новой истории номер {i}</a>"
            for i in range(count)
        )
        + "</main>"
    ).encode()
    monkeypatch.setattr(
        pool.collect,
        "fetch",
        lambda url, _: (
            (raw, url) if url == ROOT else (_ for _ in ()).throw(TimeoutError())
        ),
    )
    folder = tmp_path / "sample"
    pool.capture(folder)
    state = pool.frame(folder)
    key = pool.digest((folder / "frame.json").read_bytes())
    return folder, key, state


def answers(folder, key, rows):
    for model in lab.MODELS:
        with (folder / (model + ".jsonl")).open("x") as out:
            for row in rows.values():
                print(json.dumps(lab.annotation(row, model, key, NO)), file=out)


def test_offline_link_replay_tracks_missing_cards_and_inaccessible_sources(
    tmp_path, monkeypatch
):
    folder, key, state = make(tmp_path, monkeypatch, 30)

    def forbidden(*args):
        pytest.fail("Offline replay cannot request data or call a model")

    monkeypatch.setattr(pool.collect, "fetch", forbidden)
    monkeypatch.setattr(pool.collect, "classify", forbidden)
    result = press_replay.replay(folder, key)
    stats = result["totals"]
    assert not result["eligible"] and stats["pages"] == 2 and stats["failed"] == 1
    assert stats["matched"] == stats["sampled"] == 22 and not result["missed"]
    assert stats["dated"] == 0
    monkeypatch.setattr(press_replay.crawl, "banking_links", lambda *args: iter(()))
    unseen = press_replay.replay(folder, key)
    assert unseen["totals"]["empty"] == 1
    assert unseen["missed"] == [i["digest"] for i in state["items"]]
    with pytest.raises(ValueError):
        press_replay.replay(folder, "0" * 64)


def test_offline_rss_counts_dates_and_never_calls_a_model(monkeypatch):
    monkeypatch.setattr(
        pool.collect, "classify", lambda *args: pytest.fail("No classifier")
    )
    source = {"kind": "rss", "url": "https://example.org/feed", "bank": "Новости"}
    raw = """<rss version="2.0"><channel>
    <item><title>Первая</title><link>https://example.org/1</link><pubDate>Sun, 06 Dec 2026 03:30:00 GMT</pubDate></item>
    <item><title>Вторая</title><link>https://example.org/2</link></item>
    <item><title>Третья</title><link>https://another.example/3</link></item>
    </channel></rss>"""
    assert press_replay.observed(source, raw.encode()) == {
        press_replay.key("https://example.org/1"): True,
        press_replay.key("https://example.org/2"): False,
    }


def test_sampling_stops_at_window_and_includes_failures(tmp_path, monkeypatch):
    folder, key, state = make(tmp_path, monkeypatch, 30)
    assert not state["eligible"] and state["split"] == "intake"
    assert len(lab.frame(folder, key)) == 22
    report = {r["bank"]: r for r in state["report"]}
    assert report["Другой"]["status"] == "error"
    assert report["Пример"]["excluded"] == dict(tuning=1, duplicate=1)
    assert report["Пример"]["window"] == 24
    assert state["items"][-1]["position"] == 24
    assert all(pool.SBER_CONTROL not in row["url"] for row in state["items"])
    assert pool.frame(folder) == state
    with pytest.raises(FileExistsError):
        pool.capture(folder)


@pytest.mark.parametrize(
    "target", ["design.json", "frame.json", "listings.json", "listings", "originals"]
)
def test_intake_checks_chain_of_sources(tmp_path, monkeypatch, target):
    folder, key, _ = make(tmp_path, monkeypatch)
    path = folder / target
    if path.is_dir():
        path = next(path.iterdir())
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        lab.frame(folder, key)


@pytest.mark.parametrize(
    "field,value",
    [
        ("position", 25),
        ("source", "e" * 64),
        ("observed", "2019-01-01"),
        ("kind", "rss"),
        ("url", "http://example.org/news/unsafe"),
    ],
)
def test_item_bound_to_listing(tmp_path, monkeypatch, field, value):
    folder, _, state = make(tmp_path, monkeypatch)
    state["items"][0][field] = value
    content = json.dumps(state).encode()
    (folder / "frame.json").write_bytes(content)
    with pytest.raises(ValueError):
        lab.frame(folder, pool.digest(content))


def test_parser_uses_publisher_not_terms():
    content = """<nav><a href='/press/nav'>Навигация с очень длинной подписью</a></nav>
        <main><a href='/news/local#read'><h2>Фестиваль для жителей города</h2>Приходите</a>
        <a href='https://other.org/news/global'>Для бизнеса появились новые депозиты</a>
        <a href='/news/page/2'>Перейти к другим публикациям</a></main>"""
    assert list(pool.cards(content.encode(), ROOT)) == [
        ("https://example.org/news/local", "Фестиваль для жителей города", "Приходите")
    ]
    with pytest.raises(ValueError):
        list(pool.cards("Проверка браузера".encode(), ROOT))
    feed = """<rss version="2.0"><channel><item><title>Любая тема</title>
        <link>https://example.org/news/1</link><description><![CDATA[<b>Текст</b>]]></description>
        </item></channel></rss>"""
    assert list(pool.rss(feed.encode(), ROOT)) == [
        ("https://example.org/news/1", "Любая тема", "Текст")
    ]
    with pytest.raises(ValueError):
        list(pool.rss(b"not a feed", ROOT))


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org/news/1",
        "https://user@example.org/news/2",
        "https://otherexample.org/news/3",
        "https://example.org:81/news/4",
        "javascript:alert(1)",
        "/news/1.pdf?x",
        "/news/1\\2",
        "#same",
    ],
)
def test_untrusted_links(url):
    assert not pool.safe_link(ROOT, url)


def test_abstention_and_answer_bound_to_model(tmp_path, monkeypatch):
    assert lab.parse(NO) == "00000"
    assert lab.parse(YES) == "10000"
    assert lab.parse([0, 0, 0, 0.59, 0.41, 0]) == "?????"
    for invalid in (
        None,
        True,
        "01234",
        [1],
        [0] * 6,
        [True, 0, 0, 0, 0, 0],
        [float("nan")] * 6,
    ):
        assert lab.parse(invalid) is None
    folder, key, _ = make(tmp_path, monkeypatch)
    rows = lab.frame(folder, key)
    model = next(iter(lab.MODELS))
    entry = lab.annotation(next(iter(rows.values())), model, key, YES)
    file = folder / (model + ".jsonl")
    for bad in [
        dict(entry, model="wrong"),
        dict(entry, answer="00000"),
        dict(entry, input="x"),
        dict(entry, protocol="old"),
    ]:
        file.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            lab.validated(folder, key, rows, model, complete=False)
    file.write_text(json.dumps(entry))
    with pytest.raises(ValueError, match="закончена"):
        lab.validated(folder, key, rows, model)
    file.write_text((json.dumps(entry) + "\n") * 2)
    with pytest.raises(ValueError, match="состав"):
        lab.validated(folder, key, rows, model, complete=False)


def test_all_positives_uncertain_and_explicit_negatives_are_reviewed():
    rows = {str(i): {"text": "События дня"} for i in range(26)}
    rows["4"]["text"] = "Новый вклад для предпринимателя"
    left = dict.fromkeys(rows, "00000")
    left.update({"0": "10000", "1": "?????", "2": None})
    right = {**left, "3": "00010"}
    selected, masks, report = audit.selection(rows, dict(a=left, b=right), "seed")
    assert report == dict(total=26, disputes=3, topics=2, audit=5, required=10)
    assert set("01234") <= set(selected)
    assert all(mask == "00000" for mask in masks.values())
    assert len(masks) == 21
    assert (
        audit.selection(
            dict(reversed(list(rows.items()))), dict(a=right, b=left), "seed"
        )[0]
        == selected
    )
    with pytest.raises(ValueError):
        audit.selection(rows, dict(a=left), "seed")


def test_blind_review_escalates_failed_sample_without_unlocking_release(
    tmp_path, monkeypatch
):
    folder, key, _ = make(tmp_path, monkeypatch)
    rows = lab.frame(folder, key)
    answers(folder, key, rows)
    _, _, packet, report = audit.assemble(folder, key)
    page = audit.publish(folder, key).read_text()
    assert not any(m in page for m in lab.MODELS)
    assert report["required"] == 4
    assert all(set(r) == {"id", "bank", "url", "text"} for r in packet["articles"])
    path = tmp_path / "first.json"
    result = dict(
        version=1,
        key=packet["key"],
        answers={r["id"]: "00000" for r in packet["articles"]},
    )
    path.write_text(json.dumps(result))
    summary = audit.assess(folder, key, path)
    assert summary["eligible"] is False and not summary["secondReview"]
    for bad in [
        dict(result, key=key),
        dict(result, version=True),
        dict(result, answers={}),
        dict(result, answers=dict.fromkeys(result["answers"], "?")),
    ]:
        with pytest.raises(ValueError):
            audit.checked(packet, bad)
    with pytest.raises(ValueError, match="Повтор"):
        json.loads('{"answers":{},"answers":{}}', object_pairs_hook=audit.unique)
    result["answers"][packet["articles"][0]["id"]] = "00110"
    path.write_text(json.dumps(result))
    pending, repeat, labels = audit.review(folder, key, path)
    assert pending["secondReview"] == 16 and labels is None
    assert not set(result["answers"]) & {r["id"] for r in repeat["articles"]}
    with pytest.raises(ValueError):
        audit.assess(folder, key, path, path)
    extra = tmp_path / "second.json"
    extra.write_text(
        json.dumps(
            dict(
                version=1,
                key=repeat["key"],
                answers={r["id"]: "00000" for r in repeat["articles"]},
            )
        )
    )
    done = audit.assess(folder, key, path, extra)
    assert not done["eligible"] and done["reviewedAgain"] == 16
    assert done["storiesByProduct"] == dict(
        rko=0, savings=0, deposit=1, overnight=1, tax=0
    )
