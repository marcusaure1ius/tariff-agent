"""Publication, verification and failure are different events with different evidence."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from test_balance_closure import doc as doc
from test_balance_closure import handbooks as handbooks
from test_psb_balance import state as state

from app import account_editions as ed
from app import inbox, market, store
from app.capture_contract import identity

START = datetime(2027, 1, 11, tzinfo=store.TZ)
PRE = START - timedelta(seconds=2)
FIRST = datetime(2027, 1, 1, tzinfo=store.TZ)


def visit(data, when=PRE, bank="psb", *, run=None):
    key = run or store.uid()
    stamp = when.isoformat()
    files = []
    attempts = []
    for url in ed.PAIRS[bank]:
        doc = next(r for r in data["docs"] if r["url"] == url)
        files.append(
            dict(
                url=url,
                observed=stamp,
                id=key,
                revision=identity("revision.v1", bank, url, "", "", doc["hash"]),
            )
        )
        attempts.append(
            dict(url=url, kind="file", at=stamp, channel="tariffs", state="ok")
        )
    return dict(
        key=bank,
        date=stamp,
        started=stamp,
        captureId=key,
        files=files,
        attempts=attempts,
        failed=[],
        logs=[],
        count=2,
    )


def collect(s, c, bank="psb"):
    ed.collect(s, bank, c)
    return list(inbox.public_changes(store.defaults(s)))


def test_two_editions_and_one_activation_preserve_existing_cohorts(state):
    initial = visit(state)
    [announcement] = collect(state, initial)
    assert announcement["kind"] == "document"
    assert not announcement["partial"] and "опубликована" in announcement["title"]
    assert announcement["edition"]["phase"] == "published"
    assert announcement["edition"]["effective"] == "2027-01-11"
    assert announcement["edition"]["afterUrl"] == ed.PAIRS["psb"][1]
    groups = announcement["edition"]["groups"]
    assert [g["changed"] for g in groups] == [4, 0, 0, 0]
    assert (
        groups[0]["rows"][1]["before"] == "3,2%"
        and groups[0]["rows"][1]["after"] == "5%"
    )
    assert groups[1]["rows"][1]["after"] == "3,2%"
    assert groups[2]["rows"][1]["after"] == "1%"
    assert groups[3]["rows"][0]["before"] == "Без начисления"
    assert groups[3]["rows"][1]["before"] == "2%"
    assert not state["history"] and not state["news"]
    assert collect(state, initial) == [announcement]
    assert collect(state, visit(state, PRE + timedelta(seconds=1))) == [announcement]
    c = visit(state, START.astimezone(UTC))
    active, prior = collect(state, c)
    assert prior == announcement and active["id"] != prior["id"]
    assert active["edition"]["phase"] == "effective" and "сверена" in active["title"]
    assert active["edition"]["groups"] == groups
    for check in (c, initial, visit(state, START + timedelta(days=1))):
        assert collect(state, check) == [active, announcement]


def test_one_warning_and_one_recovery_no_price_from_earlier_check(state):
    [published] = collect(state, visit(state))
    failed = visit(state, START)
    failed["attempts"][1]["state"] = "error"
    failed["files"].pop()
    warning, prior = collect(state, failed)
    assert prior == published
    assert warning["partial"] and warning["edition"]["phase"] == "waiting"
    assert "%" not in warning["body"] and "groups" not in warning["edition"]
    assert not state["notifications"][0]["basis"]
    for minutes in (1, 8, 24):
        another = visit(state, START + timedelta(minutes=minutes))
        another["files"][1]["parseFailure"] = "unknown"
        assert collect(state, another) == [warning, published]
    recovery = visit(state, START + timedelta(days=2))
    items = collect(state, recovery)
    assert len(items) == len({n["id"] for n in items}) == 3
    assert items[0]["edition"]["phase"] == "effective" and not items[0]["partial"]
    assert collect(state, recovery) == items
    assert collect(state, failed) == items


def test_just_before_midnight_is_not_confirmation_after_midnight(state):
    [published] = collect(state, visit(state))
    c = visit(state, START)
    earlier = PRE + timedelta(seconds=1)
    c["started"] = c["attempts"][0]["at"] = c["files"][0]["observed"] = (
        earlier.isoformat()
    )
    warning, previous = collect(state, c)
    assert previous == published and warning["partial"]
    assert "groups" not in warning["edition"]
    recovered = collect(state, visit(state, START + timedelta(seconds=1)))
    assert [r["edition"]["phase"] for r in recovered] == [
        "effective",
        "waiting",
        "published",
    ]


@pytest.mark.parametrize(
    "fault",
    [
        "missing_visit",
        "missing_date",
        "no_links",
        "missing_current",
        "missing_future",
        "wrong_capture",
        "no_observation",
        "fake_observation",
        "at_future",
        "after_end",
        "outside_run",
        "missing_attempt",
        "background",
        "duplicate_response",
        "duplicate_attempt",
        "region",
        "segment",
        "region_hint",
        "wrong_channel",
        "wrong_kind",
        "parse",
        "error",
        "inactive",
        "unreadable",
        "ocr",
        "clipped",
        "sensitive",
        "overlap",
        "removed",
        "same_hash",
        "alternate_url",
        "hash",
        "wrong_bank",
        "damaged_original",
        "lost_original",
        "cold_future",
        "invalid_parent",
        "older",
        "targeted_only",
        "broken_timestamp",
        "unknown_id",
    ],
)
def test_no_publication_if_first_visit_cannot_establish_the_edition_pair(state, fault):
    c = visit(state)
    doc = state["docs"][1]
    f = c["files"][1]
    a = c["attempts"][1]
    if fault == "missing_visit":
        c.pop("captureId")
    if fault == "missing_date":
        c.pop("date")
    if fault == "no_links":
        c.pop("attempts")
    if fault == "missing_current":
        c["files"].pop(0)
    if fault == "missing_future":
        c["files"].pop()
    if fault == "wrong_capture":
        f["id"] = store.uid()
    if fault == "no_observation":
        f.pop("observed")
    if fault == "fake_observation":
        f["observed"] = START.isoformat()
    if fault == "at_future":
        doc["date"] = START.isoformat()
    if fault == "after_end":
        a["at"] = f["observed"] = START.isoformat()
    if fault == "outside_run":
        c["started"] = START.isoformat()
    if fault == "missing_attempt":
        c["attempts"].pop()
    if fault == "background":
        a["state"] = "deferred"
    if fault == "duplicate_response":
        c["files"].append(f.copy())
    if fault == "duplicate_attempt":
        c["attempts"].append(a.copy())
    if fault == "region":
        a["region"] = "Пермь"
    if fault == "segment":
        doc["profile"]["segment"] = "ИП"
    if fault == "region_hint":
        f["areaEvidence"] = {"name": "Ижевск"}
    if fault == "wrong_channel":
        a["channel"] = "news"
    if fault == "wrong_kind":
        a["kind"] = "page"
    if fault == "parse":
        f["parseFailure"] = "unreadable"
    if fault == "error":
        a["state"] = "error"
    if fault == "inactive":
        doc["active"] = False
    if fault == "unreadable":
        doc["rows"] = [dict(status="rejected")]
    if fault == "ocr":
        doc["ocr"] = {"pg": dict(status="read")}
    if fault == "clipped":
        doc["clipped"] = True
    if fault == "sensitive":
        doc["sensitive"] = True
    if fault == "overlap":
        state["docs"].append(deepcopy(doc))
    if fault == "removed":
        doc["removed"] = ["Приложение"]
    if fault == "same_hash":
        doc["hash"] = state["docs"][0]["hash"]
    if fault == "alternate_url":
        doc["url"] += "?ref=anything"
    if fault == "hash":
        doc["hash"] = "f" * 64
    if fault == "wrong_bank":
        doc["bank"] = "sber"
    if fault == "damaged_original":
        (store.ROOT / "files" / (doc["hash"] + ".docx")).write_bytes(b"other")
    if fault == "lost_original":
        (store.ROOT / "files" / (doc["hash"] + ".docx")).unlink()
    if fault == "cold_future":
        c = visit(state, START + timedelta(days=7))
    if fault == "invalid_parent":
        f["parent"] = "https://example.invalid"
    if fault == "older":
        state["checks"]["psb"]["date"] = START.isoformat()
    if fault == "targeted_only":
        c["attempts"] = [dict(a, url="https://example.invalid")]
    if fault == "broken_timestamp":
        c["date"] = "bad"
    if fault == "unknown_id":
        f["revision"] = "f" * 64
    assert not collect(state, c)
    assert not state.get("notifications")


@pytest.mark.parametrize(
    "bad",
    [
        "scope",
        "body",
        "visit",
        "values",
        "id",
        "bank",
        "effective",
        "future",
        "pending",
        "time",
        "kind",
        "hashes",
    ],
)
def test_corrupt_stored_event_cannot_inject_a_link_or_quote(state, bad):
    [good] = collect(state, visit(state))
    saved = state["notifications"][0]
    if bad == "scope":
        saved["scope"] = "team"
    if bad == "visit":
        saved["visit"] = "replayed"
    if bad == "body":
        saved.update(body="ложная ставка", title="fake", url="https://example.invalid")
        assert list(inbox.public_changes(state)) == [good]
        return
    if bad == "values":
        saved["basis"]["values"][0][0][0] = "19"
    if bad == "hashes":
        saved["basis"]["hashes"].pop()
    if bad == "id":
        saved["id"] = "missing"
    if bad == "bank":
        saved["bank"] = "unlisted"
    if bad == "effective":
        saved["start"] = "2025-04-01"
    if bad == "future":
        saved["phase"] = "effective"
    if bad == "pending":
        saved["phase"] = "waiting"
    if bad == "time":
        saved["date"] = "bad"
    if bad == "kind":
        saved["kind"] = "other"
    assert not list(inbox.public_changes(state))


def delo_state(monkeypatch, handbooks):
    lookup = {}
    clock = FIRST - timedelta(days=2)
    for m in handbooks:
        m.item.update(date=clock.isoformat(), bank="delo")
        lookup[m.item["id"]] = m.blocks
    monkeypatch.setattr(store, "pages", lambda item: lookup[item["id"]])
    return store.defaults(dict(docs=[m.item for m in handbooks]))


def test_delo_three_packages_and_different_dates(monkeypatch, handbooks):
    s = delo_state(monkeypatch, handbooks)
    [before] = collect(s, visit(s, FIRST - timedelta(seconds=1), "delo"), "delo")
    assert before["edition"]["effective"] == "2027-01-01"
    assert "совпали" not in before["body"]
    assert before["edition"]["changed"] == 2 and before["edition"]["total"] == 12
    groups = before["edition"]["groups"]
    assert [(g["name"], g["changed"]) for g in groups] == [
        ("ДелоЛайт", 1),
        ("ДелоПро", 1),
        ("ДелоУльтра", 0),
    ]
    assert (
        groups[1]["rows"][1]["before"] == "4%"
        and groups[1]["rows"][1]["after"] == "4,2%"
    )
    assert groups[0]["rows"][0]["before"] == "0%"
    fresh, prior = collect(s, visit(s, FIRST, "delo"), "delo")
    assert prior == before and fresh["edition"]["phase"] == "effective"
    assert not s["history"] and not s["news"]


def test_delo_announcement_must_be_present(monkeypatch, handbooks):
    s = delo_state(monkeypatch, handbooks)
    handbooks[0].blocks["Стр. 1"] = "Перестали ссылаться на будущую редакцию"
    assert not collect(s, visit(s, FIRST - timedelta(days=1), "delo"), "delo")


def test_delo_unchanged_is_an_explicit_separate_outcome(monkeypatch, handbooks):
    s = delo_state(monkeypatch, handbooks)
    c = visit(s, FIRST, "delo")
    note = ed.event("delo", c, [], lambda: s["docs"])
    for values in note["basis"]["values"]:
        for row in values:
            row[1] = row[0]
    note["id"] = ed.edition_id(note)
    view = ed.project(note)
    assert "12" in view["body"] and "совпали" in view["body"]
    assert view["edition"]["changed"] == 0 and not view["partial"]


def test_different_documents_at_a_single_address_are_not_independent(state):
    state["docs"][0]["url"] = state["docs"][1]["url"]
    assert not collect(state, dict(state["checks"]["psb"]))


def test_first_visit_after_transition_has_no_false_backfill(state):
    assert not collect(state, visit(state, START + timedelta(days=2)))
    [entry] = collect(state, visit(state, START))
    assert entry["edition"]["phase"] == "effective"


def test_once_per_phase_avoids_loading_books_on_retries(state):
    initial = visit(state)
    [prior] = collect(state, initial)

    def reject():
        pytest.fail("An already emitted comparison must not read the file collection")

    assert not ed.event(
        "psb", visit(state, PRE + timedelta(seconds=1)), state["notifications"], reject
    )
    assert not ed.event("psb", initial, state["notifications"], reject)
    assert len(state["notifications"]) == 1
    assert list(inbox.public_changes(state)) == [prior]


def test_save_check_replay_does_not_reissue_or_mutate_price_history(state):
    with store.LOCK:
        store.commit(store.defaults(state))
    proposed, live = visit(state), visit(state, START)
    for c in [proposed, proposed, live, live]:
        market.save_check("psb", deepcopy(c))
    saved = store.load()
    assert len(saved["check_history"]) == 2
    assert saved.get("history") == [] and not saved.get("document_events")
    rows = list(inbox.public_changes(saved))
    assert [e["edition"]["phase"] for e in rows] == ["effective", "published"]
    assert all(r["kind"] == "document" for r in rows)
    assert not any("rate" in r or "amount" in r or "doc" in r for r in rows)
    assert [n["visit"] for n in saved["notifications"]] == [
        live["captureId"],
        proposed["captureId"],
    ]


@pytest.mark.parametrize(
    "value", ["", "NaN", "1e4", "101", "-1", "1.2.3", {}, 12, "Infinity"]
)
def test_render_will_not_publish_malformed_rates(state, value):
    [published] = collect(state, visit(state))
    assert published
    note = state["notifications"][0]
    note["basis"]["values"][0][0][0] = value
    note["id"] = ed.edition_id(note)
    assert ed.project(note) is None
