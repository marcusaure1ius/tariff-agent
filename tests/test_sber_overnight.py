"""One business URL may change two products independently."""

import hashlib
from copy import deepcopy
from datetime import timedelta

import pytest
from test_assignments import drain
from test_assignments import users as users
from test_placement_data import NOW
from test_site_watch import START

from app import assignments as tasks
from app import (
    balance_answers,
    identity,
    inbox,
    market,
    official_pages,
    page_archive,
    research,
    site_history,
    store,
    task_runner,
    task_signals,
)
from app import research_tools as tools
from app import sber_overnight as limits
from app.task_spec import interpret

QUERY = "Что изменилось по овернайту на сайте Сбера?"
WATCH = "Следи за изменениями овернайта на сайте Сбера"


def body(prime="500 000", other="10 млн", rate="9,5"):
    return (
        f"До {rate}% годовых Для новых клиентов по депозиту с плавающей ставкой\n"
        "1. Без пополнения и досрочного отзыва\n"
        "На срок от 7 до 1096 дней — без ограничения по сумме.\n"
        f"На срок от 1 до 6 дней — на сумму от {prime} ₽ до {other} ₽ — с платной подпиской Бизнес Прайм; более {other} ₽ — с любым тарифом на обслуживание счёта.\n"
        "Как открыть овернайт?\n"
        "Открыть овернайт можно на срок от 1 до 6 дней. Минимальная сумма:\n"
        f"{prime} ₽ — для клиентов СберБизнеса с любой платной подпиской СберБизнес Прайм,\n"
        f"{other} ₽ — для всех остальных.\n"
        "Овернайт — размещение денежных средств на срок от 1 до 6 дней или до следующего рабочего дня."
    )


def save(
    i,
    text,
    *,
    state="ok",
    title="Для бизнеса",
    kind="page",
    render=True,
):
    at = (NOW + timedelta(hours=i)).isoformat()
    capture = store.uid()
    page = dict(
        source=limits.URL,
        url=limits.URL,
        region="",
        segment="",
        clipped=True,
        title=title,
        text=text,
        hash=hashlib.sha256(text.encode()).hexdigest(),
    )
    attempt = dict(url=limits.URL, at=at, state=state, kind=kind)
    market.save_check(
        "sber",
        dict(
            date=at,
            captureId=capture,
            logs=[],
            count=0,
            officialPages=[page] if render else [],
            attempts=[attempt],
        ),
    )
    return store.load()


def recent(data, product="overnight", **options):
    return site_history.site_changes(data, product=product, **options)["siteChanges"]


def status(data, i=0):
    return site_history.freshness(
        data, ["sber"], "overnight", "", "", int(NOW.timestamp()) + 3600 * i
    )


@pytest.mark.parametrize(
    "first,second,expected",
    [
        ("100 000", "15 млн", [100000, 15000000]),
        ("800 тыс.", "10000000", [800000, 10000000]),
        ("900000", "5 000 000", [900000, 5000000]),
        ("1 млн", "2 млн", [1000000, 2000000]),
    ],
)
def test_aligned_rubles_only(first, second, expected):
    assert limits.pair(body(first, second)) == expected


@pytest.mark.parametrize(
    "wrong",
    [
        body() + "\n" + body(),
        body("0"),
        body("1 млн", "1 млн"),
        body("985 тыс.", "50 тыс."),
        body("0,1 млн"),
        body("1 20 000"),
        body("90000000000", "100000000000"),
        body().replace("10 млн", "20 млн", 1),
        body().replace("500 000", "300 000", 1),
        body().replace("от 1 до 6", "от 1 до 7", 1),
        body().replace("с любой платной", "с бесплатной"),
        body().replace("для всех остальных", "только для ИП"),
        body().replace(" ₽", " ₽*"),
        body().replace("более", "не менее"),
        body().replace("Для новых клиентов", "Для физических лиц"),
        body() + "\nУсловия акции",
        body().replace("Как открыть", "Можно ли открыть"),
        body().replace("1. Без пополнения", "[…]"),
        body().replace("Прайм;", "Прайм*;"),
        body().replace("СберБизнеса", "СберБизнеса\n[…]"),
        body().replace("Овернайт — размещение", "Срок"),
    ],
)
def test_changed_conditions_cannot_be_reduced_to_a_minimum(wrong):
    assert not limits.pair(wrong)
    assert not limits.parse(wrong)


def test_one_revision_two_independent_products():
    store.initialize()
    initial = save(0, body())
    assert not recent(initial) and not status(initial)["gaps"]
    data = save(1, body("1 млн", "15 млн", "11"))
    initial_id = initial["official_pages"][0]["id"]
    [overnight] = recent(data)
    [deposit] = recent(data, "deposit")
    assert (
        overnight["page"] == deposit["page"]
        and overnight["previous"] == deposit["previous"] == initial_id
    )
    assert overnight["id"] != deposit["id"]
    assert (
        "500 тыс. ₽ → 1 млн ₽" in overnight["body"]
        and "10 млн ₽ → 15 млн ₽" in overnight["body"]
    )
    assert (
        "%" not in overnight["body"]
        and "11%" in deposit["body"]
        and "млн" not in deposit["body"]
    )
    assert len(recent(data, "")) == 2 and len(list(inbox.public_changes(data))) == 2
    assert not data["news"] and not data["history"] and not data["events"]
    assert page_archive.verify(data)["alerts"] == 2
    [prime] = recent(data, query="Прайм")
    assert "15 млн" not in prime["body"]
    assert not recent(data, query="плавающ")
    assert not recent(data, area="Иркутск") and not recent(data, "rko")
    report = tools.site_report(
        tools.Read(tool="sites", question=QUERY), data, offer=True
    )
    assert report["siteProduct"] == "overnight" and report["watch"]["products"] == [
        "overnight"
    ]
    assert report["count"] == 1 and report["items"][0]["siteSection"] == "overnight"
    assert not {"rate", "income", "rank"} & report["items"][0].keys()
    everything = tools.site_report(
        tools.Read(tool="sites", question="Изменения на сайте Сбера"), data
    )
    summary = task_signals.site_delta(everything, None, set(), None)
    assert summary[:2] == (2, 2) and len(summary[2]) == 2
    assert (
        task_signals.site_delta(
            everything, {"siteCounts": {"": 2}}, set(summary[2]), None
        )[1]
        == 0
    )


def test_explicit_amount_rechecks_the_actual_limits():
    store.initialize()
    data = save(0, body("700 000", "12 млн"))
    for n, expected in (
        ("600 тыс.", "меньше обоих"),
        ("10 млн", "только для платной"),
        ("12 млн", "точно на границе"),
    ):
        text, refs = balance_answers.answer(
            data, "sber", "overnight", f"Условия овернайта Сбера на {n} ₽?", NOW
        )
        assert (
            "700 тыс." in text
            and "12 млн" in text
            and expected in text
            and "10 млн" not in text
        )
        assert len(refs) == 1 and len(refs[0]["fragments"]) == 2


def test_partial_update_does_not_swallow_later_change():
    store.initialize()
    first = save(0, body())["official_pages"][0]
    split = body().replace("500 000", "800 000", 1)
    data = save(1, split)
    assert not recent(data)
    assert status(data, 1)["gaps"] and status(data, 1)["fresh"] == 1
    display = official_pages.details(data["official_pages"][0], data["official_pages"])
    assert display["overnightSummary"] == dict(pending=True, summary=limits.PENDING)
    txt, refs = balance_answers.answer(
        data,
        "sber",
        "overnight",
        "Минимум по овернайту Сбера",
        NOW + timedelta(hours=1),
    )
    assert limits.PENDING in txt and not refs
    save(2, body("800 000"))
    data = save(3, body("800 000"))
    assert not status(data, 3)["gaps"] and status(data, 27)["gaps"]
    [note] = recent(data)
    assert note["previous"] == first["id"] and note["at"] == int(NOW.timestamp()) + 7200
    versions = data["official_pages"]
    result = official_pages.details(versions[0], versions)
    summary = result["overnightSummary"]
    assert result["previous"] != summary["previous"] == first["id"]
    assert (
        summary["skipped"]
        and summary["previousAt"] == first["last"]
        and len(summary["quotes"]) == 2
    )
    assert summary["rows"][0]["previous"] == "500 тыс. ₽"
    assert summary["rows"][1]["previous"] is None
    assert page_archive.verify(data)["alerts"] == 1
    back = save(4, body())
    assert len(recent(back)) == 2 and page_archive.verify(back)["alerts"] == 2


@pytest.mark.parametrize(
    "extra",
    [
        dict(state="deferred"),
        dict(state="error"),
        dict(kind="press"),
        dict(title="Для физических лиц"),
        dict(title="Другой заголовок"),
    ],
)
def test_faulty_capture_cannot_supply_a_limit(extra):
    store.initialize()
    save(0, body())
    assert not recent(save(1, body("900 000"), **extra))


@pytest.mark.parametrize(
    "mutation",
    ["number", "earlier", "scope", "item", "kind", "date", "other", "ref", "duplicate"],
)
def test_restore_rejects_relabelled_or_damaged_history(mutation):
    store.initialize()
    save(0, body())
    save(1, body("650 000"))
    data = save(2, body("850 000"))
    note = next(n for n in data["notifications"] if "overnightLimits" in n)
    if mutation == "number":
        note["overnightLimits"]["after"][0] = 710000
        note["title"], note["body"] = limits.describe(note["overnightLimits"])
    if mutation == "earlier":
        note["previous"] = data["official_pages"][-1]["id"]
    if mutation == "scope":
        note["scope"] = "team"
    if mutation == "item":
        note["overnightLimits"]["after"][1] = True
    if mutation == "kind":
        note.pop("overnightLimits")
    if mutation == "date":
        note["date"] = data["official_pages"][-1]["last"]
    if mutation == "other":
        note["body"] = "Промо"
    if mutation == "ref":
        note["id"] = "site:" + note["event"]
    if mutation == "duplicate":
        data["notifications"].append(deepcopy(note))
    with pytest.raises(ValueError):
        page_archive.verify(data)


def test_reformat_or_change_in_only_the_other_section():
    store.initialize()
    save(0, body())
    data = save(1, body("500 тыс.", "10 000 000", "11"))
    assert not recent(data) and len(recent(data, "deposit")) == 1
    edited = save(2, body("750 тыс.", "10 млн", "11"))
    assert len(recent(edited)) == 1 and len(recent(edited, "deposit")) == 1
    assert "750 тыс." in recent(edited)[0]["body"]


@pytest.mark.parametrize("team", [None, "rko"])
def test_personal_and_team_follow_overnight_only(users, monkeypatch, team):
    store.initialize()
    clock = START
    monkeypatch.setattr(identity, "now", lambda: clock)
    save(0, body())
    rule = interpret(WATCH, clock)
    assert rule.sources == ["sites"] and rule.products == ["overnight"]
    key = tasks.update(tasks.Save(action="confirm", task=rule, team=team))["id"]
    for day, screen in enumerate(
        [
            body(),
            body(rate="11"),
            body(rate="11").replace("500 000", "650 000", 1),
            body("650 000", rate="12"),
            body("650 000", rate="12"),
        ],
        1,
    ):
        save(day, screen)
        assert task_runner.dispatch()
        drain()
        clock += 3600
    runs = tasks.get(key)["history"][::-1]
    assert [r["alert"] for r in runs] == [False, False, False, True, False]
    assert "650 тыс." in runs[3]["message"] and "%" not in runs[3]["message"]
    report = research.details(runs[3]["studies"][0]["study"])
    [step] = report["outputs"]
    assert (
        step["tool"] == "sites"
        and step["count"] == 1
        and step["siteProduct"] == "overnight"
    )

    def count():
        return sum(i["kind"] == "task" for i in inbox.view()["items"])

    assert count() == 1
    identity.current.set(users["observer"])
    assert count() == int(bool(team))
    identity.current.set(users["other"])
    assert count() == 0


@pytest.mark.parametrize(
    "breaking",
    [
        body().replace("с любой платной подпиской", "с подпиской для новых клиентов"),
        body().replace("без ограничения по сумме", "с ограничением по сумме"),
        body().replace("Для новых клиентов", "Условия акции для клиентов"),
        body().replace("всех остальных", "частных клиентов"),
    ],
)
def test_different_eligibility_breaks_comparability(breaking):
    store.initialize()
    save(0, body())
    data = save(1, breaking)
    assert not recent(data) and status(data, 1)["gaps"]
    data = save(2, body("800 000"))
    assert not recent(data)
    assert not status(data, 2)["gaps"]


def test_lost_material_is_not_a_limit_change():
    store.initialize()
    data = save(0, body())
    check = data["checks"]["sber"]
    from app import page_alerts

    original = check["attempts"][0]
    for invalid in ({"deferredAt": check["date"]}, {"channel": "news"}):
        altered = dict(check, attempts=[dict(original, **invalid)])
        assert not page_alerts.observed(data["official_pages"][0], altered)
    file = next((store.ROOT / "page-text").glob("*.txt"))
    file.write_text("damaged")
    assert status(data)["gaps"]
    data = save(1, body("700 000"))
    assert not recent(data)
    with pytest.raises(ValueError):
        page_archive.verify(data)
