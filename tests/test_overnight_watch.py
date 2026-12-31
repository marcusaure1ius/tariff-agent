"""A saved overnight observation reads one minimum, never a default example."""

import pytest
from test_assignments import drain
from test_assignments import users as users
from test_placement_data import NOW
from test_sber_overnight import body, save
from test_site_watch import START

from app import assignments, identity, inbox, research, store, task_runner
from app import research_tools as tools
from app import sber_overnight as limits
from app.task_spec import interpret

ASK = "Какая минимальная сумма овернайта у Сбера "
WATCH = "Следи за минимумом овернайта у Сбера "
HISTORY = "Что изменилось на сайте Сбера по овернайту "
BANDS = [
    ("без подписки", limits.WITHOUT),
    ("если нет подписки", limits.WITHOUT),
    ("без платной подписки", limits.WITHOUT),
    ("без подписки «СберБизнес Прайм»", limits.WITHOUT),
    ("без Прайма", limits.WITHOUT),
    ("для остальных клиентов", limits.WITHOUT),
    ("платная подписка", limits.WITH),
    ("с подпиской «СберБизнес Прайм»", limits.WITH),
    ("с Праймом", limits.WITH),
    ("с любой платной подпиской", limits.WITH),
    ("с подпиской и без неё", ""),
    ("с Праймом и без Прайма", ""),
    ("без подписки и с ней", ""),
    ("оба минимума", ""),
    ("", ""),
]


def init_example():
    store.initialize()
    save(-1, body())
    save(0, body("800 000", "15 млн"))


@pytest.mark.parametrize("words,expected", BANDS)
def test_question_and_monitor_choose_same_minimum(words, expected):
    init_example()
    question = ASK + words + "?"
    result = tools.balance_answer(question, "sber", "overnight", now=NOW)
    assert result["minimumWatch"] and result["watch"]["query"] == expected
    task = interpret(WATCH + words, START)
    assert (
        task.query == expected
        and task.sources == ["sites"]
        and task.products == ["overnight"]
    )
    [req] = task.requests(START)
    assert req.independent and req.query == expected and req.scenario is None
    history = tools.site_answer(HISTORY + words + "?")
    assert history["watch"]["query"] == expected
    assert ("800 тыс." in history["text"]) == (expected != limits.WITHOUT)
    assert ("15 млн" in history["text"]) == (expected != limits.WITH)


def test_draft_is_private_inert_idempotent_and_preserves_the_requested_band(users):
    init_example()
    result = tools.balance_answer(
        ASK + "без подписки на 9 млн ₽?", "sber", "overnight", now=NOW
    )
    assert not assignments.directory(team="")["items"]
    spec = assignments.Save(
        action="draft", requestId="minimum-test", task=result["watch"]
    )
    assert "9 млн" not in str(result["watch"])
    assert spec.task.query == limits.WITHOUT
    draft = assignments.update(spec)
    assert assignments.update(spec)["id"] == draft["id"]
    assert draft["status"] == "draft" and not draft["next"] and not draft["history"]
    assert not task_runner.dispatch()
    [req] = spec.task.requests(START)
    assert (
        req.readers == ["sites"]
        and req.product == "overnight"
        and req.scenario is None
        and req.banks == ["sber"]
    )
    identity.current.set(users["other"])
    with pytest.raises(identity.AccessError):
        assignments.get(draft["id"])


@pytest.mark.parametrize("tail", ["вчера", "для физлиц", "в евро", "на 5 или 7 млн"])
def test_no_offer_from_unresolved_questions(tail):
    init_example()
    result = tools.balance_answer(ASK + tail, "sber", "overnight", now=NOW)
    assert not result.get("watch") and not result["refs"]


def test_no_draft_on_partial_publication():
    store.initialize()
    save(0, body().replace("500 000", "740 000", 1))
    assert not tools.balance_answer(ASK, "sber", "overnight", now=NOW).get("watch")


@pytest.mark.parametrize(
    "question",
    [
        "Следи за новостями о минимуме овернайта Сбера",
        "Уведоми если ставка овернайта Сбера выше 7%",
        "Следи за минимумом овернайта у Точки",
        "Отслеживай минимум овернайта Сбера и Точки",
        "Следи за минимумом овернайта в сборнике Сбера",
        "Следи за минимумом овернайта Сбера в юанях",
    ],
)
def test_other_requests_do_not_switch_to_minimum(question):
    assert interpret(question, START).sources != ["sites"]


def test_explicit_editor_settings_override_prose():
    init_example()
    row = tools.execute(
        tools.Read(
            question=HISTORY + "без подписки?",
            product="overnight",
            banks=["sber"],
            query=limits.WITH,
            independent=True,
            tool="sites",
        )
    )
    assert row["count"] == 1 and "800 тыс." in row["items"][0]["text"]
    assert "15 млн" not in row["items"][0]["text"]
    user_phrase = tools.site_answer(HISTORY + "«вклады»?")
    assert user_phrase["watch"]["query"] == "вклады" and not user_phrase["refs"]
    assert not limits.describe(
        dict(before=[500000, 10000000], after=[700000, 10000000]), "без подписки"
    )
    task = interpret(WATCH + "без подписки", START)
    task.sources.append("placement")
    [req] = task.requests(START)
    assert req.scenario and req.scenario.product == "overnight"


@pytest.mark.parametrize("team", [None, "rko"])
@pytest.mark.parametrize("query", [limits.WITH, limits.WITHOUT])
def test_two_schedules_only_fire_for_their_minimum(users, monkeypatch, team, query):
    store.initialize()
    clock = START
    monkeypatch.setattr(identity, "now", lambda: clock)
    initial = body()
    save(-1, initial)
    rule = interpret(WATCH + query, START)
    key = assignments.update(assignments.Save(action="confirm", task=rule, team=team))[
        "id"
    ]
    snapshots = [
        initial,
        body("600 000"),
        body("600 000", "12 млн"),
        body("700 000", "15 млн"),
        body("700 000", "15 млн", rate="11"),
    ]
    for i, text in enumerate(snapshots):
        save(i, text)
        assert task_runner.dispatch()
        drain()
        clock += 3600
    runs = assignments.get(key)["history"][::-1]
    assert [row["alert"] for row in runs] == [
        False,
        query == limits.WITH,
        query == limits.WITHOUT,
        True,
        False,
    ]
    history = research.details(runs[3]["studies"][0]["study"])
    [output] = history["outputs"]
    assert output["count"] == 2
    phrase = output["items"][0]["text"]
    assert ("700 тыс." in phrase) == (query == limits.WITH)
    assert ("15 млн" in phrase) == (query == limits.WITHOUT)
    assert "сумма" not in phrase or "10 млн" not in phrase
    assert len([r for r in inbox.view()["items"] if r["kind"] == "task"]) == 2
