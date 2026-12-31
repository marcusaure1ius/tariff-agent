"""An observed rate belongs to a specific term and product on the page."""

import hashlib

import pytest
from test_assignments import at, drain
from test_assignments import users as users
from test_tochka_grid import PROFILE, source_text

from app import (
    assignments,
    identity,
    inbox,
    market,
    official_pages,
    page_alerts,
    research,
    research_tools,
    site_history,
    site_query,
    store,
    task_runner,
    task_spec,
)
from app import tochka_grid as grid

START = at("2027-01-06 09:00")


def capture(day, text, *, success=True, clipped=False):
    saved = dict(
        source=grid.URL,
        url=grid.URL,
        title="Депозиты",
        text=text,
        clipped=clipped,
        region="",
        segment="",
        hash=hashlib.sha256(text.encode()).hexdigest(),
    )
    market.save_check(
        "tochka",
        dict(
            date=f"2026-12-{day:02d}T10:00:00+03:00",
            logs=[],
            count=0,
            captureId=store.uid(),
            officialPages=[saved],
            attempts=[dict(PROFILE, state="ok" if success else "error")],
        ),
    )


def swap(text):
    return (
        text.replace("12,03%", "X%").replace("11,02%", "12,03%").replace("X%", "11,02%")
    )


def test_two_distinct_changes_despite_identical_bag_of_lines(monkeypatch):
    store.initialize()
    baseline = source_text(monkeypatch)
    for day, text in enumerate((baseline, swap(baseline), swap(baseline)), 1):
        capture(day, text)
    s = store.load()
    [notice] = inbox.common()
    assert notice["kind"] == "site" and notice["url"] == grid.URL
    assert notice["title"] == "Депозит «Универсальный» · 14–44 дня"
    assert notice["body"] == "12,03% → 11,02% годовых. Ещё 1 изменение."
    assert not s["history"] and not s["news"] and not s["events"] and not s["docs"]
    later, earlier = s["official_pages"]
    detail = official_pages.details(later, s["official_pages"])
    assert notice["page"] == later["id"] and notice["previous"] == earlier["id"]
    assert (
        not detail["added"] and not detail["removed"] and not detail["packageChanges"]
    )
    assert (
        detail["termChanges"]
        == notice["termChanges"]
        == [
            dict(
                plan="Универсальный", start=14, end=44, before="12,03%", after="11,02%"
            ),
            dict(
                plan="Универсальный+", start=14, end=44, before="11,02%", after="12,03%"
            ),
        ]
    )
    assert not official_pages.details(earlier, s["official_pages"])["termChanges"]
    assert page_alerts.product("tochka", grid.URL) == "deposit"
    assert not site_history.site_changes(s, product="overnight")["siteTotal"]
    assert site_history.site_changes(s, product="deposit")["siteTotal"] == 1
    capture(4, baseline)
    recent, first = inbox.common()
    assert first == notice and recent["id"] != first["id"]
    assert recent["termChanges"][0]["after"] == "12,03%"


@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize(
    "diff",
    [
        {"clipped": True},
        {"success": False},
        {"missing": True},
        {"promo": True},
        {"foreign": True},
        {"truncated": True},
    ],
)
def test_unsafe_comparisons_abstain_on_either_side(monkeypatch, side, diff):
    store.initialize()
    baseline = source_text(monkeypatch)
    for i, text in enumerate((baseline, swap(baseline))):
        if i == side:
            args = diff.copy()
            if args.pop("missing", False):
                text = text.replace(grid.MARK, "")
            if args.pop("promo", False):
                text += "\nПример расчёта"
            if args.pop("foreign", False):
                text += "\nДля частных лиц"
            if args.pop("truncated", False):
                text = text.replace("7,25%", "")
            capture(i + 1, text, **args)
        else:
            capture(i + 1, text)
    assert not inbox.common()
    s = store.load()
    assert not official_pages.details(s["official_pages"][0], s["official_pages"])[
        "termChanges"
    ]


def test_calculator_auto_overnight_and_plain_format_are_not_deposit_changes(
    monkeypatch,
):
    text = source_text(monkeypatch)
    for change in (
        text.replace("7,25%", "7,35%"),
        text + "\nКалькулятор депозитов 20%",
    ):
        assert not page_alerts.describe("tochka", grid.URL, text, change, complete=True)
    a = text.replace("12,01%", "12,10%")
    assert not grid.edits(a, a.replace("12,10%", "12,1%"), complete=True)
    assert not page_alerts.describe("sber", grid.URL, text, swap(text), complete=True)
    assert not page_alerts.describe(
        "tochka", grid.URL, text, swap(text), complete=False
    )


@pytest.mark.parametrize(
    "phrase,plan",
    [
        ("Универсальный", "Универсальный"),
        ("Универсальный+", "Универсальный+"),
        ("УНИВЕРСАЛЬНЫЙ+ на 14 дней", "Универсальный+"),
        ("Универсальный на 44 дня", "Универсальный"),
        ("14-44", "Универсальный"),
        ("14–44 дня", "Универсальный"),
        ("Универсальный+ на 13 дней", None),
        ("на 45 дней", None),
        ("Авторазмещение", None),
    ],
)
def test_query_limits_the_result_before_it_is_summarized(monkeypatch, phrase, plan):
    store.initialize()
    baseline = source_text(monkeypatch)
    capture(1, baseline)
    capture(2, swap(baseline))
    rows = site_history.site_changes(store.load(), query=phrase)["siteChanges"]
    if plan is None:
        assert not rows
    else:
        [row] = rows
        assert row["title"] == f"Депозит «{plan}» · 14–44 дня"
        assert row["termChanges"][0]["plan"] == plan
        if "универсальный" in phrase.casefold():
            assert len(row["termChanges"]) == 1 and "Ещё" not in row["body"]


def test_an_invalid_row_cannot_supply_arbitrary_alert_or_search_text(monkeypatch):
    store.initialize()
    baseline = source_text(monkeypatch)
    capture(1, baseline)
    capture(2, swap(baseline))
    s = store.load()
    [note] = s["notifications"]
    note.update(title="Буфер", body="Буфер")
    old = note["termChanges"][0]
    note["termChanges"] = [dict(old, private_note="Буфер")]
    assert "Буфер" not in str(site_history.site_changes(s))
    for change in (
        dict(plan=[]),
        dict(start=True),
        dict(plan="Авторазмещение"),
        dict(end=41),
        dict(before="строка"),
        dict(before=old["after"]),
        dict(after=2),
        dict(after="0%"),
    ):
        assert not grid.validated([old | change])
    for invalid in (
        [],
        None,
        [{}],
        [old, old],
        [old] * 12,
        [None],
        {"plan": "Универсальный"},
    ):
        assert not grid.validated(invalid)


def test_question_links_the_observed_term_to_a_personal_draft(monkeypatch):
    store.initialize()
    baseline = source_text(monkeypatch)
    capture(1, baseline)
    capture(2, swap(baseline))
    ask = "Что изменилось 02.12.2026 на сайте Точки по депозиту «Универсальный+» на 30 дней?"
    req = research_tools.Read(tool="sites", question=ask)
    report = research_tools.site_report(req, store.load(), offer=True)
    [item] = report["items"]
    assert (
        item["text"] == "11,02% → 12,03% годовых" and "Универсальный+" in item["title"]
    )
    assert report["watch"]["query"] == "Универсальный+ на 30 дн."
    assert not set(item) & {"income", "approved", "rate", "rank", "effective"}
    req.question = ask.replace("на 30", "на 45")
    assert not research_tools.site_report(req, store.load())["items"]
    # The visual editor wins after the employee changes a field.
    req.independent = True
    req.query = "Универсальный на 15 дней"
    assert (
        research_tools.site_report(req, store.load())["items"][0]["text"]
        == "12,03% → 11,02% годовых"
    )


@pytest.mark.parametrize("team", [None, "rko"])
def test_assignment_only_triggers_for_requested_tab_and_term(users, monkeypatch, team):
    store.initialize()
    clock = START
    monkeypatch.setattr(identity, "now", lambda: clock)
    prompt = (
        "Следи за изменениями на сайте Точки по депозиту «Универсальный+» на 30 дней"
    )
    rule = task_spec.interpret(prompt, clock)
    assert rule.query == "Универсальный+ на 30 дн." and rule.sources == ["sites"]
    key = assignments.update(assignments.Save(action="confirm", task=rule, team=team))[
        "id"
    ]
    base = source_text(monkeypatch)
    regular = base.replace("12,03%", "11,98%")
    short = regular.replace("11,01%", "10,87%")
    target = short.replace("11,02%", "10,70%")
    for day, text in enumerate([base, regular, short, target, target, base], 1):
        capture(day, text)
        assert task_runner.dispatch()
        drain()
        clock += 3600
    runs = assignments.get(key)["history"][::-1]
    assert [r["alert"] for r in runs] == [False, False, False, True, False, True]
    step = research.details(runs[3]["studies"][0]["study"])["outputs"][0]
    assert step["count"] == 1 and "Универсальный+" in step["items"][0]["title"]
    assert step["items"][0]["text"] == "11,02% → 10,70% годовых"
    assert len([x for x in inbox.view()["items"] if x["kind"] == "task"]) == 2


def test_horizon_is_not_a_deposit_duration():
    assert site_query.term_filter("за 14 дней", "Универсальный+") == "Универсальный+"
    assert site_query.term_filter("Ставки за 7 дней на срок 90 дней", "") == "на 90 дн."
    for prompt in (
        "на 0 дней",
        "на 370 дней",
        "на 10 дней и на 12 дней",
        "Универсальный или Универсальный+",
    ):
        with pytest.raises(site_query.Clarify):
            site_query.term_filter(prompt, "")
