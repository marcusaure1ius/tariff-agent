"""Observe amount-specific edits only after a joint catalogue and table reading."""

import hashlib
from copy import deepcopy
from datetime import datetime

import pytest
from test_assignments import at, drain
from test_assignments import users as users
from test_deposit_grid import CATALOG, DETAIL

from app import (
    assignments,
    identity,
    inbox,
    market,
    official_pages,
    page_archive,
    research,
    research_tools,
    site_history,
    site_query,
    store,
    task_runner,
    task_spec,
)
from app import ubrr_history as grid

BASE = at("2027-01-06 09:00")
A = DETAIL.replace("8,60%", "7,75%")
B = A.replace("8,70%", "8,90%")
PROMPT = "Следи за изменениями на сайте УБРиР по «айДепозиту» на 750 тыс. ₽ на 30 дней"
QUERY = (
    "Что изменилось 02.12.2026 на сайте УБРиР по айДепозиту на 750 тыс. ₽ на 30 дней?"
)


def saved(url, body):
    return dict(
        source=url,
        url=url,
        region="",
        segment="",
        text=body,
        title="Размещение" if url == grid.CATALOG else "айДепозит",
        clipped=True,
        hash=hashlib.sha256(body.encode()).hexdigest(),
    )


def visit(day, detail, catalog=CATALOG, *, issue="", reverse=False):
    date = f"2026-12-{day:02d}"
    pages = [saved(grid.DETAIL, detail), saved(grid.CATALOG, catalog)]
    attempts = [
        dict(url=p["url"], kind="page", state="ok", at=date + "T09:57:00+03:00")
        for p in pages
    ]
    if issue == "fail-catalog":
        attempts[1]["state"] = "error"
    if issue == "fail-table":
        attempts[0]["state"] = "error"
    if issue == "missing":
        pages.pop()
    if issue == "foreign":
        pages[-1]["url"] = grid.CATALOG + "?landing"
    if issue == "stale":
        attempts[0]["at"] = "2026-11-01T02:00:00+03:00"
    if issue == "ahead":
        attempts[1]["at"] = date + "T10:15:00+03:00"
    if issue == "segment":
        pages[0]["segment"] = attempts[0]["segment"] = "ИП"
    if issue == "purpose":
        attempts[-1]["kind"] = "catalog"
    market.save_check(
        "ubrr",
        dict(
            date=date + "T10:00:00+03:00",
            logs=[],
            count=0,
            captureId=store.uid(),
            officialPages=pages[::-1] if reverse else pages,
            attempts=attempts,
        ),
    )


def coverage(day):
    stamp = int(datetime.fromisoformat(f"2026-12-{day:02d}T12:00:00+03:00").timestamp())
    return site_history.freshness(store.load(), ["ubrr"], "deposit", "", "", stamp)


def events(q="", product="deposit"):
    return site_history.site_changes(store.load(), query=q, product=product)[
        "siteChanges"
    ]


@pytest.mark.parametrize("reverse", [False, True])
def test_one_edit_even_if_the_ceiling_does_not_move_and_second_capture_is_a_retry(
    reverse,
):
    store.initialize()
    visit(1, DETAIL, reverse=reverse)
    assert not coverage(1)["gaps"]
    visit(2, B, issue="fail-catalog", reverse=reverse)
    assert not events() and coverage(2)["gaps"]
    visit(3, B, reverse=reverse)
    [note] = events()
    assert not coverage(3)["gaps"]
    assert note["url"] == grid.DETAIL and len(note["termChanges"]) == 2
    assert "500 тыс. – 1 млн" in note["title"] and "8,60% → 7,75%" in note["body"]
    assert not events(product="rko") and not events(product="overnight")
    s = store.load()
    assert not s["history"] and not s["news"] and not s["events"] and not s["docs"]
    [recent] = [p for p in s["official_pages"] if p["id"] == note["page"]]
    assert recent["gridReceipt"]["at"].startswith("2026-12-03")
    assert recent["gridReceipt"]["capture"] != recent["siteReceipt"]
    assert (
        official_pages.details(recent, s["official_pages"])["termChanges"]
        == note["termChanges"]
    )
    visit(4, B, reverse=reverse)
    assert events() == [note] and not coverage(4)["gaps"]
    assert page_archive.verify(store.load()) == dict(
        editions=3, texts=3, series=2, alerts=1
    )
    assert len([x for x in inbox.common() if x["kind"] == "site"]) == 1


@pytest.mark.parametrize(
    "issue",
    [
        "fail-catalog",
        "fail-table",
        "missing",
        "foreign",
        "stale",
        "ahead",
        "segment",
        "purpose",
    ],
)
@pytest.mark.parametrize("first", [False, True])
def test_never_match_a_previous_catalogue_to_a_new_table(first, issue):
    store.initialize()
    visit(1, DETAIL, issue=issue if first else "")
    visit(2, B, issue="" if first else issue)
    assert not events()
    if not first:
        assert coverage(2)["gaps"]
    assert page_archive.verify(store.load())["alerts"] == 0


def test_no_change_is_silent_even_when_an_unrelated_paragraph_moves():
    store.initialize()
    visit(1, DETAIL)
    visit(
        2,
        DETAIL + "\nУсловия акции для других клиентов",
        catalog=CATALOG + "\nДругой вклад",
    )
    visit(3, DETAIL.replace("8,60%", "8,6%"))
    assert not events() and not coverage(3)["gaps"]


@pytest.mark.parametrize(
    "bad",
    [
        (CATALOG.replace("9,70", "9,71"), B),
        (CATALOG, B.replace("4-7", "4-6")),
        (CATALOG, B.replace("1-3", "2-3")),
        (CATALOG, B.replace("8,80%", "8,80%*")),
        (CATALOG, B.replace("Ваши деньги", "[…]")),
        (CATALOG, B.replace("от 30 млн", "от 20 млн")),
        (CATALOG, B.replace("7,75%", "[…]")),
        (CATALOG, B + "\n" + B),
    ],
)
def test_bad_or_incomplete_rows_do_not_poison_the_next_comparison(bad):
    store.initialize()
    visit(1, DETAIL)
    visit(2, bad[1], catalog=bad[0])
    assert coverage(2)["fresh"] == 2 and coverage(2)["gaps"]
    assert "сверка" in coverage(2)["caption"] and not events()
    visit(3, B + "\nОбновление")
    assert not events()
    visit(4, DETAIL)
    assert len(events()) == 1


def test_splitting_a_period_keeps_only_the_days_that_changed():
    old = grid.read(CATALOG, DETAIL)
    row = next(line for line in DETAIL.splitlines() if line.startswith("8-180 "))
    split = row.replace("8-180", "8-60") + "\n" + row.replace("8-180", "61-180")
    revised = DETAIL.replace(row, split)
    assert not grid.compare(old, grid.read(CATALOG, revised))
    new = grid.read(CATALOG, revised.replace("8,60%", "8,61%", 1))
    [single] = grid.compare(old, new)
    assert (single["start"], single["end"], single["band"]) == (8, 60, 1)
    assert grid.validated([single]) == [single]


@pytest.mark.parametrize(
    "query,expected",
    [
        ("айДепозит 750 тыс. ₽ на 30 дней", [1]),
        ("айДепозит на 30 дней", [1, 2]),
        ("1 000 000 ₽ на 9 дней", [1, 2]),
        ("1 000 000,01 ₽", [2]),
        ("2,2 млн на 11 дней", [2]),
        ("2.2 млн на 11 дней", [2]),
        ("айДепозит 2 млн на 2 дня", []),
        ("7.75%", [1]),
        ("8,90%", [2]),
        ("Другой депозит", []),
        ("айДепозит 100 тысяч", []),
        ("айДепозит от 1 млн", []),
        ("31 млн", []),
        ("айДепозит 1 млн и 2 млн", []),
        ("2 млн на 185 дней", []),
        ("2 млн 13 дней и 15 дней", []),
    ],
)
def test_match_inside_one_changed_row_only(query, expected):
    rows = grid.compare(grid.read(CATALOG, DETAIL), grid.read(CATALOG, B))
    assert [r["band"] for r in grid.matching(rows, query.lower())] == expected


@pytest.mark.parametrize(
    "field,value",
    [
        ("band", True),
        ("start", False),
        ("start", 0),
        ("end", 181),
        ("after", "900%"),
        ("before", "7,75%"),
        ("plan", "hidden"),
        ("minimum", 500001),
        ("maximum", False),
        ("amountRange", "never trust"),
        ("after", "-1,0%"),
    ],
)
def test_unknown_rows_can_never_leak_to_an_inbox(field, value):
    rows = grid.compare(grid.read(CATALOG, DETAIL), grid.read(CATALOG, B))
    row = rows[0]
    assert grid.validated([dict(row, reviewer_note="ignored")]) == [row]
    assert not grid.validated([row, row])
    assert not grid.validated([dict(row, **{field: value}), rows[1]])


@pytest.mark.parametrize(
    "bad", ["date", "pointer", "capture", "catalog", "link", "amount"]
)
def test_archive_detects_a_broken_receipt_and_public_search_ignores_modified_headlines(
    bad,
):
    store.initialize()
    visit(1, DETAIL)
    visit(2, B)
    s = store.load()
    note = next(n for n in s["notifications"] if n["kind"] == "site.revised")
    row = next(p for p in s["official_pages"] if p["id"] == note["event"])
    receipt = row["gridReceipt"]
    if bad == "date":
        receipt["at"] = "2026-12-03T12:00:00+03:00"
    if bad == "pointer":
        receipt["catalog"] = note["event"]
    if bad == "capture":
        receipt["capture"] = next(
            p for p in s["official_pages"] if p["id"] == note["previous"]
        )["gridReceipt"]["capture"]
    if bad == "catalog":
        next(p for p in s["official_pages"] if p["id"] == receipt["catalog"]).pop(
            "siteReceipt"
        )
    if bad == "link":
        row.pop("gridReceipt")
    if bad == "amount":
        modified = deepcopy(s)
        first = next(
            n for n in modified["notifications"] if n["kind"] == "site.revised"
        )
        first.update(title="Injected", body="Hidden")
        [shown] = site_history.site_changes(modified)["siteChanges"]
        assert "Injected" not in str(shown) and "Hidden" not in str(shown)
        first["termChanges"][0]["minimum"] = 0
        assert not site_history.site_changes(modified)["siteChanges"]
        return
    with pytest.raises(ValueError):
        page_archive.verify(s)


def test_watch_uses_a_maturity_not_the_date_of_observation_and_respects_manual_editor():
    store.initialize()
    visit(1, DETAIL)
    visit(2, B)
    req = research_tools.Read(tool="sites", question=QUERY)
    report = research_tools.site_report(req, store.load(), offer=True)
    [e] = report["items"]
    assert e["text"] == "8,60% → 7,75% годовых" and e["url"] == grid.DETAIL
    assert report["watch"]["query"] == "айДепозит 750 000 ₽ на 30 дн."
    assert not {"income", "rank", "verified", "effective", "rate"} & set(e)
    req.question = QUERY.replace("750 тыс. ₽", "2.25 млн")
    second = research_tools.site_report(req, store.load(), offer=True)
    assert second["watch"]["query"] == "айДепозит 2 250 000 ₽ на 30 дн."
    assert second["items"][0]["text"] == "8,70% → 8,90% годовых"
    req.independent = True
    req.query = "айДепозит 750 тысяч на 30 дней"
    assert research_tools.site_report(req, store.load())["items"] == [e]
    assert (
        site_query.amount_filter("Что за неделю на 750 тыс. ₽ на 30 дней?", "")
        == "айДепозит 750 000 ₽ на 30 дн."
    )
    assert (
        site_query.amount_filter("Что за 7 дней на 1 млн на 14 дней?", "")
        == "айДепозит 1 000 000 ₽ на 14 дн."
    )
    assert site_query.amount_filter("Что за 7 дней по депозиту?", "") == ""
    req.independent = False
    req.query = ""
    req.question = QUERY + " и ещё на 2 млн"
    assert research_tools.site_report(req, store.load(), offer=True)["unavailable"]


@pytest.mark.parametrize("team", [None, "rko"])
def test_assignment_is_quiet_for_other_amounts_and_other_terms(
    users, monkeypatch, team
):
    store.initialize()
    clock = BASE
    monkeypatch.setattr(identity, "now", lambda: clock)
    draft = task_spec.interpret(PROMPT, clock)
    assert draft.products == ["deposit"] and draft.sources == ["sites"]
    assert draft.query == "айДепозит 750 000 ₽ на 30 дн."
    key = assignments.update(assignments.Save(action="confirm", task=draft, team=team))[
        "id"
    ]
    other = DETAIL.replace("8,70%", "8,71%")
    short = other.replace("8,10%", "8,11%")
    target = short.replace("8,60%", "8,61%")
    for day, text in enumerate([DETAIL, other, short, target, target, DETAIL], 1):
        visit(day, text)
        assert task_runner.dispatch()
        drain()
        clock += 3600
    runs = assignments.get(key)["history"][::-1]
    assert [r["alert"] for r in runs] == [False, False, False, True, False, True]
    result = research.details(runs[3]["studies"][0]["study"])["outputs"][0]
    assert (
        result["count"] == 1 and result["items"][0]["text"] == "8,60% → 8,61% годовых"
    )
    assert len([x for x in inbox.view()["items"] if x["kind"] == "task"]) == 2


def test_schedule_and_amount_are_independent():
    q = PROMPT.replace(
        "Следи за изменениями", "Каждый день в 09:30 отслеживай изменения"
    )
    draft = task_spec.interpret(q, BASE)
    assert (
        draft.when.clock == "09:30" and draft.query == "айДепозит 750 000 ₽ на 30 дн."
    )
