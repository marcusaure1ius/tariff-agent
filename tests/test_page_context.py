"""A page's applicable context can change even when the stored text does not."""

import hashlib
import os

import pytest
from fastapi import HTTPException
from test_deposit_history import capture, source_text, swap

from app import inbox, main, store
from app import official_pages as pages

URL = "https://www.tbank.ru/business/tariffs/"
PROFILE = dict(kind="page", url=URL)
NOW = "2026-12-08T18:00:00+03:00"


def page(extra="", title="РКО"):
    html = (
        f"<h1>{title}</h1><p>Ведение счёта 110 ₽ в месяц</p>"
        "<p>Данные</p><p>Часы</p><p>Офисы</p><p>Справка</p>" + extra
    )
    return pages.sample(html, PROFILE, URL)


def update(state, item, day=1):
    [ref] = pages.merge(
        state, "tbank", [item], f"2026-12-{day:02d}T12:00:00+03:00", str(day)
    )
    return ref


def test_shorter_excerpt_does_not_inherit_completeness_or_overwrite_the_prior_copy():
    full, partial = page(), page("<p>Только для новых клиентов</p>")
    assert (
        full["hash"] == partial["hash"] and not full["clipped"] and partial["clipped"]
    )
    state = {}
    first = update(state, full)
    second = update(state, partial, 2)
    assert first != second and update(state, partial, 3) == second
    last = update(state, full, 4)
    assert last not in (first, second)
    all_rows = state["official_pages"]
    current, middle, old = all_rows
    assert current["previous"] == second and middle["previous"] == first
    assert [x["active"] for x in all_rows] == [True, False, False]
    assert old["last"] == old["first"] and old["latestCheck"] == "1"
    assert middle["last"] != middle["first"] and middle["latestCheck"] == "3"
    for p in (middle, current):
        result = pages.details(p, all_rows)
        assert result["previousClipped"] != result["clipped"]
        assert result["sameText"] and not result["addressChanged"]
        assert not result["added"] and not result["removed"]
        assert not result["termChanges"] and not result["packageChanges"]


@pytest.mark.parametrize("partial_first", [True, False])
def test_deposit_receipt_follows_the_new_extent_only(monkeypatch, partial_first):
    store.initialize()
    before = source_text(monkeypatch)
    capture(1, before, clipped=partial_first)
    capture(2, before, clipped=not partial_first)
    assert not inbox.common()
    capture(3, swap(before))
    s = store.load()
    newest, previous, first = s["official_pages"]
    assert first["siteReceipt"] != previous["siteReceipt"]
    assert previous["clipped"] != first["clipped"]
    detail = pages.details(newest, s["official_pages"])
    assert bool(detail["termChanges"]) == bool(inbox.common()) == partial_first
    if partial_first:
        [event] = inbox.common()
        assert event["previous"] == previous["id"]


def test_unseen_title_and_source_change_each_open_a_new_context():
    state = {}

    def sample(title):
        html = (
            f"<h1>{title}</h1>"
            + "<p>Описание</p>" * 6
            + "<p>Комиссия за обслуживание 500 ₽</p>"
        )
        return pages.sample(html, PROFILE, URL)

    one, two = sample("Для бизнеса"), sample("Для частных лиц")
    assert one["hash"] == two["hash"] and one["title"] != two["title"]
    a = update(state, one)
    b = update(state, two, 2)
    c = update(state, dict(two, source=URL.rstrip("/")), 3)
    assert len({a, b, c}) == 3
    rows = state["official_pages"]
    assert pages.details(rows[1], rows)["previousTitle"] == one["title"]
    assert pages.details(rows[0], rows)["addressChanged"]
    assert rows[1]["source"] == URL and rows[0]["source"] != URL


@pytest.mark.parametrize("bad", [0, 1, None, "false", {}])
def test_malformed_flag_cannot_refresh_a_receipt(bad):
    state = {}
    update(state, page())
    assert pages.merge(state, "tbank", [dict(page(), clipped=bad)], NOW, "later") == []
    [initial] = state["official_pages"]
    assert initial["latestCheck"] == "1"


def test_legacy_capture_missing_extent_does_not_refresh_complete_observation():
    state = {}
    first = update(state, page())
    legacy = page()
    legacy.pop("clipped")
    second = update(state, legacy, 2)
    assert second != first and state["official_pages"][0]["clipped"]


@pytest.mark.parametrize("corrupt", ["bad", "missing", "empty", "large"])
def test_next_verified_refresh_repairs_only_its_own_content(corrupt):
    state = {}
    sample = page()
    initial = update(state, sample)
    path = pages.text_path(sample["hash"])
    if corrupt == "missing":
        path.unlink()
    else:
        path.write_bytes(
            {"bad": b"damage", "empty": b"", "large": b"X" * (pages.LIMIT * 4 + 5)}[
                corrupt
            ]
        )
    with pytest.raises((ValueError, OSError)):
        pages.read_text(sample)
    assert (
        pages.merge(state, "tbank", [dict(sample, text="changed")], NOW, "fake") == []
    )
    assert (
        pages.merge(state, "tbank", [sample], "2026-11-30T23:30:00+03:00", "older")
        == []
    )
    with pytest.raises((ValueError, OSError)):
        pages.read_text(sample)
    assert update(state, sample, 2) == initial
    assert pages.read_text(sample) == sample["text"]
    assert len(state["official_pages"]) == 1
    assert state["official_pages"][0]["latestCheck"] == "2"


def test_corrupt_baseline_does_not_hide_current_text_or_create_a_false_diff():
    store.initialize()
    with store.LOCK:
        state = store.load()
        older = update(state, page())
        newer = update(state, page(title="ИП"), 2)
        store.commit(state)
    pages.text_path(page()["hash"]).write_bytes(b"")
    got = main.official_page(newer)
    assert got["text"] == page(title="ИП")["text"]
    assert got["previous"] == older and got["previousUnavailable"]
    assert not any(
        got[k]
        for k in ["added", "removed", "termChanges", "packageChanges", "sameText"]
    )
    with pytest.raises(HTTPException) as e:
        main.official_page(older)
    assert e.value.status_code == 409
    state["official_pages"].pop()
    assert pages.details(state["official_pages"][0], state["official_pages"])[
        "previousUnavailable"
    ]


def test_text_does_not_follow_links_in_either_direction(tmp_path):
    sample = page()
    path = pages.text_path(sample["hash"])
    path.parent.mkdir(exist_ok=True, parents=True)
    target = tmp_path / "elsewhere.txt"
    target.write_text(sample["text"])
    path.symlink_to(target)
    with pytest.raises((OSError, ValueError)):
        pages.read_text(sample)
    target.write_text("leave alone")
    with pytest.raises((OSError, ValueError)):
        pages.store_text(sample["hash"], sample["text"])
    assert path.is_symlink() and target.read_text() == "leave alone"
    path.unlink()
    path.parent.rmdir()
    dest = tmp_path / "outside"
    dest.mkdir()
    path.parent.symlink_to(dest, target_is_directory=True)
    with pytest.raises(ValueError):
        pages.store_text(sample["hash"], sample["text"])
    assert not list(dest.iterdir())


def test_bounded_non_regular_reads_and_content_address_check():
    sample = page()
    path = pages.text_path(sample["hash"])
    path.parent.mkdir(exist_ok=True, parents=True)
    os.mkfifo(path)
    with pytest.raises(ValueError):
        pages.read_text(sample)
    for key in (None, "X" * 64, "a" * 63, "../file", sample["hash"]):
        with pytest.raises(ValueError):
            pages.store_text(key, "wrong")
    text = "я" * (pages.LIMIT + 1)
    with pytest.raises(ValueError):
        pages.store_text(hashlib.sha256(text.encode()).hexdigest(), text)
