from datetime import datetime, timedelta

import pytest
from test_city_packages import book as book
from test_city_packages import editions as editions
from test_city_packages import grid as grid
from test_city_packages import tiered as tiered
from test_marginal_watch import ASK

from app import (
    placement_data,
    research_tools,
    store,
)
from app import transfer_answers as transfer
from app.task_spec import Task

NOW = datetime(2026, 12, 15, 11, 30, tzinfo=store.TZ)
SCALES = "Какие тарифы на переводы физлицам в Казани у Райффайзенбанка?"
SINGLE = "Какая ставка за переводы физлицам по пакету «Максимум» в Казани в Райффайзенбанке в диапазоне для 800 000 ₽ в месяц?"


def ask(data, q):
    return transfer.answer(data, q, research_tools.banks_for, NOW)


def capture(state, doc, at):
    url = doc["url"]
    rev = placement_data.Material("raif", (), "book", doc, {}).revision
    doc["capture"]["revision"] = rev
    state["checks"] = {
        "raif": dict(
            captureId="run",
            date=at,
            attempts=[dict(url=url, at=at, channel="tariffs", state="ok")],
            files=[dict(url=url, observed=at, id="run", revision=rev)],
        )
    }


@pytest.fixture
def data(editions):
    capture(editions, editions["docs"][0], (NOW - timedelta(hours=5)).isoformat())
    return editions


def test_all_plans(data):
    r = ask(data, SCALES)
    assert len(r.get("transferScales", [])) == 3, r["text"]
    assert len(r["refs"]) == 1 and r["refs"][0]["loc"] == "Стр. 10"
    assert "Казань" in r["text"] and "15.12.2026 06:30" in r["text"]
    assert not r.get("watch")
    assert [x["activeLower"] for x in r["transferScales"]] == [None] * 3


def test_one_valid_tier(data):
    result = ask(data, SINGLE)
    assert len(result.get("transferScales", [])) == 1, result["text"]
    [row] = result["transferScales"]
    assert (
        row["activeLower"] == 700000
        and "3,2 %" in result["text"]
        and not result["watch"]
    )
    assert row["plan"] == "Максимум"
    assert (
        "на часть суммы" in result["text"]
        and "3 млн" in result["text"]
        and "СБП" in result["text"]
    )
    assert result["refs"][0]["date"] == "2026-12-01"
    assert len(result["refs"][0]["fragments"]) >= 2


def test_threshold_task(data):
    result = ask(data, ASK)
    assert result.get("watch"), result["text"]
    task = Task.model_validate(result["watch"])
    assert (
        task.condition.fee.plan == "Максимум"
        and task.condition.fee.monthly_rub == 800000
    )
    assert task.condition.kind == "fee_above" and task.condition.threshold == 2.5
    assert (
        task.area == "Казань" and task.sources == ["rates"] and task.banks == ["raif"]
    )


@pytest.mark.parametrize(
    "text",
    [
        SCALES.replace("Казани", "Казани и Москве"),
        SCALES.replace("в Казани", ""),
        SCALES.replace("Казани", "Магадане"),
        SINGLE.replace("Максимум", "Случайный"),
        SINGLE.replace("Максимум", "Оптимум» и «Максимум"),
        SINGLE.replace("в диапазоне для", "за один платеж на"),
        SINGLE.replace("800 000", "0"),
        SINGLE.replace("месяц", "день"),
        SINGLE.replace("800 000 ₽", "$ 8000"),
        SINGLE.replace("ставка", "итоговая комиссия"),
        SINGLE + " на 01.11.2026",
        SINGLE + " за прошлый месяц",
        SINGLE + " и по зарплатным выплатам",
        SINGLE + " и при снятии наличных",
        ASK.replace("2,5%", "2,5% или 3%"),
        ASK.replace("по пакету «Максимум»", ""),
        ASK.replace("превысит", "не превысит"),
        ASK + " каждый вечер",
    ],
)
def test_ambiguous_question_never_suggests_scope_or_cost(data, text):
    reply = ask(data, text)
    assert (
        reply["text"]
        and not reply["refs"]
        and not reply.get("watch")
        and not reply.get("transferScales")
    )


@pytest.mark.parametrize(
    "extra",
    [
        "на сайте",
        "по новости",
        "и в ВТБ",
        "что изменилось",
        "как в истории",
        "накопительный счет",
        "загрузить https://example.invalid",
        "где источник",
        "с подпиской",
        "из пресс-релиза",
    ],
)
def test_leaves_other_topics_on_their_own_route(extra):
    assert not research_tools.wants_transfer(SCALES + " " + extra)


@pytest.mark.parametrize(
    "wrong",
    [
        "missing",
        "expired",
        "future",
        "receipt",
        "region",
        "id",
        "wrong_link",
        "duplicate",
        "missing_grid",
        "failed",
        "deferred",
        "unknown",
        "stale_document",
        "no_proof",
        "capture",
    ],
)
def test_same_pdf_must_have_been_verified(data, wrong):
    record = data["checks"]["raif"]
    receipt = record["files"][0]
    attempt = record["attempts"][0]
    doc = data["docs"][0]
    if wrong == "missing":
        data["checks"].clear()
    if wrong in {"expired", "future"}:
        shifted = NOW + timedelta(hours=-24 if wrong == "expired" else 1)
        receipt["observed"] = record["date"] = attempt["at"] = shifted.isoformat()
    if wrong == "receipt":
        receipt["revision"] = "f" * 64
    if wrong == "region":
        receipt["region"] = attempt["region"] = "Москва"
    if wrong == "id":
        receipt["id"] = "again"
    if wrong == "wrong_link":
        receipt["url"] = attempt["url"] = doc["url"] + "?later=1"
    if wrong == "duplicate":
        record["files"].append(dict(receipt))
    if wrong == "missing_grid":
        for row in doc["rows"]:
            row["tiers"] = []
    if wrong == "failed":
        attempt["state"] = "error"
    if wrong == "deferred":
        record["attempts"].append(dict(attempt, state="deferred", at=NOW.isoformat()))
    if wrong == "unknown":
        record["files"].clear()
    if wrong == "stale_document":
        doc["active"] = False
    if wrong == "capture":
        doc["capture"]["revision"] = "0" * 64
    if wrong == "no_proof":
        for row in doc["rows"]:
            row["proof"] = None
    reply = ask(data, ASK)
    assert not reply["refs"] and not reply.get("watch") and "%" not in reply["text"]


def local_clock(monkeypatch, data):
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return NOW.astimezone(tz)

    monkeypatch.setattr(transfer, "datetime", Clock)
    monkeypatch.setattr(research_tools.snapshots, "read", lambda *keys: data)


@pytest.mark.parametrize("remote", [True, False])
def test_answer_from_both_agent_paths_is_local_and_bound_to_book(
    data, monkeypatch, remote
):
    from app import agent, agent_service, main

    local_clock(monkeypatch, data)

    def forbid(*args, **kwargs):
        pytest.fail("unexpected routing to model")

    monkeypatch.setattr(main.model_settings, "active", forbid)
    monkeypatch.setattr(agent_service.assistant, "ask", forbid)
    monkeypatch.setattr(agent_service.assistant, "fallback", forbid)
    calls = []

    def rpc(path, req):
        calls.append(path)
        return agent_service.ask(req)

    monkeypatch.setattr(agent_service, "call", rpc)
    monkeypatch.setenv("RADAR_AGENT_URL", "http://example.invalid" if remote else "")
    reply = main.ask(main.Query(text=SINGLE))
    assert reply["transferLookup"] and "3,2 %" in reply["text"]
    assert calls == (["ask"] if remote else [])
    assert (
        agent_service.lookup(
            agent_service.Routed(text=SINGLE, intent=agent.Intent(section="unknown"))
        )
        == reply
    )


@pytest.mark.parametrize("q,n", [(SCALES, 3), (SINGLE, 1)])
def test_rates_including_reports(data, monkeypatch, q, n):
    from app import research_plan

    local_clock(monkeypatch, data)
    req = research_plan.Request(question=q)
    plan = research_plan.prepare(req, None)
    assert plan["plan"] == ["rates", "coverage"] and plan["product"] == "rko"
    read = research_plan.read_request(req, plan, "rates")
    out = research_tools.execute(read)
    assert out["transferLookup"] and out["count"] == n and not out["gaps"]
    assert "Казань" in out["summary"]
    assert all(
        r["url"] == transfer.URL and r["location"] == "Стр. 10" for r in out["items"]
    )
    assert all("None" not in r["text"] for r in out["items"])
    if n == 1:
        assert (
            "800 000 ₽" in out["items"][0]["text"]
            and "3,2 %" in out["items"][0]["text"]
        )
    else:
        assert all(i["text"].count("%") == 4 for i in out["items"])
    data["checks"].clear()
    out = research_tools.execute(read)
    assert not out["count"] and out["gaps"] and "сутки" in out["summary"]


@pytest.mark.parametrize(
    "filters",
    [
        {"area": "Москва"},
        {"banks": ["vtb"]},
        {"segment": "ИП"},
        {"query": "все"},
        {"market": True},
        {"independent": True},
    ],
)
def test_never_expands_explicit_scope(filters):
    from app import research_plan

    req = research_plan.Request(question=SINGLE, **filters)
    assert not research_tools.transfer_request(req, "rko")


def test_old_receipt_cannot_move_a_saved_alarm(data, monkeypatch):
    from app import research_plan, task_signals

    local_clock(monkeypatch, data)
    task = Task.model_validate(ask(data, ASK)["watch"])
    req = next(task.requests(int(NOW.timestamp())))
    ctx = research_plan.prepare(req, None)
    read = research_plan.read_request(req, ctx, "rates")
    monkeypatch.setattr(store, "now", NOW.isoformat)
    result = research_tools.execute(read)
    assert result["count"] == 1 and not result["gaps"]
    item = result["items"][0]
    prior = dict(fees={item["series"]: dict(amount="2", basis=item["basis"])})

    def evaluate():
        step = research_tools.execute(read)
        return task_signals.evaluate(task.condition, prior, [dict(step, tool="rates")])

    assert evaluate()[1]
    check = data["checks"]["raif"]
    check["files"][0]["revision"] = "d" * 64
    assert evaluate()[0:2] == (prior, False) and evaluate()[-1]
    capture(data, data["docs"][0], (NOW - timedelta(hours=24)).isoformat())
    assert evaluate()[0:2] == (prior, False) and evaluate()[-1]
    capture(data, data["docs"][0], (NOW - timedelta(hours=1)).isoformat())
    assert evaluate()[1]
