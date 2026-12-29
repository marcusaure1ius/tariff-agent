"""Background agent tests use an isolated account store and a local model double."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import (
    agent_service,
    identity,
    identity_db,
    model_gateway,
    model_settings,
    store,
)
from app import research as runs
from app import research_tools as tools
from app.research_plan import Request


@pytest.fixture(autouse=True)
def account(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    identity_db.initialize()
    with identity_db.connect(write=True) as c:
        uid = identity.account(c, "analyst", "Аналитик", "unused", admin=True)
        user = identity.lookup(c, uid)
    token = identity.current.set(user)
    yield user
    identity.current.reset(token)


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    model_settings.update(
        model_settings.Setup(
            action="save",
            revision="",
            endpoint="https://example.org/v1",
            model="test/model",
            key=identity.uid(),
            daily=100000,
        )
    )
    with identity_db.connect(write=True) as c:
        c.run("UPDATE model_runtime SET verified=1, enabled=1")
    calls = []

    def send(req):
        calls.append(req.payload)
        name = "coverage" if len(calls) == 1 else "news"
        return answer(name, str(len(calls)))

    monkeypatch.setattr(agent_service, "complete", send)
    return calls


def answer(name, key, arguments="{}", tokens=85):
    call = dict(type="function", id=key, function=dict(name=name, arguments=arguments))
    return model_gateway.Answer(message=dict(tool_calls=[call]), tokens=tokens)


def run(**params):
    item = runs.create(
        Request(**{"question": "Какие новости у Сбера?", "steps": 2, **params})
    )
    for _ in range(24):
        if not runs.once():
            break
    item = runs.details(item["id"])
    assert item["status"] == "done", item
    return item


def test_local_run_is_personal_immutable_and_has_no_model_charges(provider):
    report = run(requestId="sample")
    assert not provider and report["spent"] == report["reserved"] == 0
    assert [s["tool"] for s in report["steps"]] == ["news", "coverage"]
    assert [s["bank"] for s in report["outputs"][1]["items"]] == ["sber"]
    with identity_db.connect(write=True) as c:
        other = identity.account(c, "second", "Директор", "unused", admin=True)
        principal = identity.lookup(c, other)
    identity.current.set(principal)
    assert runs.recent()["items"] == []
    for f in [
        lambda: runs.details(report["id"]),
        lambda: runs.change(report["id"], resume=False),
    ]:
        with pytest.raises(identity.AccessError) as e:
            f()
        assert e.value.status == 404
    assert (
        runs.create(Request(question="Другая проверка", requestId="sample"))["id"]
        != report["id"]
    )


def test_repeat_submit_and_limits():
    req = Request(question="Сравните источники", requestId="retry-one")
    r = runs.create(req)
    assert runs.create(req)["id"] == r["id"]
    with pytest.raises(identity.AccessError):
        runs.create(req.model_copy(update={"question": "Другой вопрос"}))
    for _ in range(4):
        runs.create(Request(question="Другой вопрос"))
    with pytest.raises(identity.AccessError) as e:
        runs.create(Request(question="Слишком много задач"))
    assert e.value.status == 429
    assert runs.change(r["id"], resume=False)["status"] == "cancelled"
    assert runs.change(r["id"], resume=False)["status"] == "cancelled"


def test_concurrent_lease_and_crash_do_not_repeat_completed_steps(monkeypatch):
    seen = []
    read = runs.read

    def capture(r):
        seen.append(r.tool)
        return read(r)

    monkeypatch.setattr(runs, "read", capture)
    key = runs.create(Request(question="Новости и состояние источников", steps=2))["id"]
    assert runs.once() and seen == ["coverage"]
    identity_db.initialize()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [r for r in pool.map(lambda _: runs.claim(), range(4)) if r]
    [(k, lease, req, _)] = jobs
    assert k == key and runs.claim() is None
    with identity_db.connect(write=True) as c:
        c.run("UPDATE research SET expires=0")
    assert runs.once()
    runs.complete(k, lease, req, {"summary": "не сохранять"})
    r = runs.details(key)
    assert (
        r["status"] == "done" and r["recoveries"] == 1 and seen == ["coverage", "news"]
    )
    assert r["done"] == len(r["outputs"]) == 2 and "не сохранять" not in str(r)


def test_revocation_during_work_discards_result(account):
    key = runs.create(Request(question="Состояние источников"))["id"]
    k, lease, req, _ = runs.claim()
    assert k == key
    with identity_db.connect(write=True) as c:
        c.run("UPDATE accounts SET active=0 WHERE id=?", (account.id,))
    runs.complete(key, lease, req, {"summary": "закрытый ответ"})
    with identity_db.connect() as c:
        assert c.one("SELECT status FROM research")["status"] == "cancelled"
        assert not runs.outputs(c, key)
    with pytest.raises(identity.AccessError):
        runs.recent()


def test_cancellation_during_read_stops_late_result():
    key = runs.create(Request(question="Как менялись тарифы?"))["id"]
    k, lease, req, _ = runs.claim()
    runs.change(key, resume=False)
    runs.complete(k, lease, req, {})
    assert not runs.once() and runs.details(key)["outputs"] == []


def test_failed_read_can_resume_without_replaying_previous_step(monkeypatch):
    key = runs.create(Request(question="Сравнить ставки", steps=2))["id"]
    assert runs.once()
    first = runs.details(key)["steps"]

    def broken(req):
        raise TimeoutError("Внешние данные не сохраняются")

    with monkeypatch.context() as ctx:
        ctx.setattr(runs, "read", broken)
        clock = [identity.now()]
        ctx.setattr(identity, "now", lambda: clock[0])
        for delay in [5, 20, 0]:
            assert runs.once()
            assert not runs.once()
            clock[0] += delay
    failed = runs.details(key)
    assert (
        failed["status"] == "failed"
        and failed["steps"] == first
        and "Внешние данные" not in str(failed)
    )
    runs.change(key, resume=True)
    assert runs.once()
    assert runs.details(key)["steps"][:1] == first and runs.details(key)["done"] == 2


def test_two_provider_decisions_receive_only_tool_facts_not_source_text(provider):
    r = run(model=True)
    assert len(provider) == 2 and not r["local"] and r["spent"] == 170
    assert [s["tool"] for s in r["steps"]] == ["coverage", "news"]
    assert all(s["tokens"] == 85 for s in r["steps"]) and r["reserved"] == 0
    assert "coverage" not in [t["function"]["name"] for t in provider[1]["tools"]]
    msg = provider[1]["messages"][-1]
    assert msg["role"] == "tool" and msg["tool_call_id"] == "1"
    assert set(json.loads(msg["content"])) == {"count", "references"}
    assert "https" not in str(provider)
    assert model_settings.describe()["spent"] == 170


@pytest.mark.parametrize(
    "name,args", [("publish", "{}"), ("coverage", '{"url":"https://example.org/"}')]
)
def test_no_arbitrary_actions_or_invented_links(provider, monkeypatch, name, args):
    monkeypatch.setattr(agent_service, "complete", lambda q: answer(name, "1", args))
    r = run(model=True)
    assert r["local"] and "Продолжили" in r["note"] and r["spent"] == 85
    assert "example.org" not in str(r)
    assert r["steps"][0]["tool"] == "news"


def test_budget_and_disable_are_checked_for_each_decision(provider):
    r = run(model=True, tokens=1)
    assert not provider and r["spent"] == 0 and r["local"]
    key = runs.create(Request(question="Что нового?", steps=2, model=True))["id"]
    assert runs.once()
    with identity_db.connect(write=True) as c:
        c.run("UPDATE model_runtime SET enabled=0")
    assert runs.once()
    assert runs.details(key)["local"] and len(provider) == 1
    with pytest.raises(identity.AccessError):
        runs.create(Request(question="Что нового?", model=True))


def test_interrupted_model_call_does_not_spend_again(provider):
    key = runs.create(Request(question="Какие новости?", steps=1, model=True))["id"]
    state = runs.claim()[3]
    with identity_db.connect(write=True) as c:
        c.run("UPDATE research SET expires=0")
        c.run(
            """INSERT INTO model_usage(id,day,revision,scope,created,reserved,result)
              VALUES(?,?,?,'research',?,1200,'pending')""",
            (
                state["active"]["modelRequest"],
                model_settings.day(),
                state["revision"],
                identity.now(),
            ),
        )
    assert runs.once()
    result = runs.details(key)
    assert not provider and result["status"] == "done" and result["recoveries"] == 1
    assert result["spent"] == result["reserved"] == 1200


def test_missing_token_report_explains_reserve(provider, monkeypatch):
    monkeypatch.setattr(
        agent_service, "complete", lambda r: answer("news", "1", tokens=None)
    )
    result = run(model=True, steps=1)
    assert result["reserved"] == result["spent"] > 500


@pytest.mark.parametrize(
    "params",
    [
        {"steps": 0},
        {"steps": 51},
        {"tokens": -1},
        {"model": "yes"},
        {"owner": "b"},
        {"banks": ["a", "a"]},
    ],
)
def test_strict_limits(params):
    with pytest.raises(ValidationError):
        Request(question="Новости", **params)


def test_agent_rpc_is_private_even_for_a_read(monkeypatch):
    monkeypatch.setenv("RADAR_AGENT_TOKEN", identity.uid())
    url = "/internal/v1/research"
    request = {"question": "Что у Альфы?", "tool": "coverage"}
    with TestClient(agent_service.app) as client:
        assert client.post(url, json=request).status_code == 401
        import os

        client.headers["Authorization"] = "Bearer " + os.environ["RADAR_AGENT_TOKEN"]
        result = client.post(url, json=request)
        assert result.status_code == 200
        assert [x["bank"] for x in result.json()["items"]] == ["alfa"]
        assert client.post(url, json={**request, "tool": "write"}).status_code == 422


def test_readers_keep_news_fragments_and_official_prices_separate():
    for day, value in [("2024-01-01", 3), ("2025-01-01", 2)]:
        text = f"Тарифный пакет «Старт»\nДействует с {day}\nПереводы физическим лицам {value} %"
        store.ingest(
            "alfa",
            "https://alfabank.ru/sme/tariffs/" + day + ".pdf",
            text.encode(),
            "Тарифы",
            text={"Стр. 1": text},
            profile=dict(segment="ИП", region="Москва"),
        )
        doc = store.load()["docs"][0]
        row = doc["rows"][0]
        if not row["approved"]:
            store.approve(doc["id"], row["id"], {})
    r = run(
        question="Что изменилось по переводам физическим лицам в Москве у Альфы для ИП? Сверь документ и тариф.",
        steps=4,
        query="Переводы",
    )
    results = {o["tool"]: o["items"] for o in r["outputs"]}
    assert len(results["rates"]) == len(results["changes"]) == 1
    assert "→" in results["changes"][0]["text"]
    note = results["changes"][0]["analysis"]
    assert note["before"]["amount"] == 3 and note["after"]["amount"] == 2
    assert "1 п. п." in note["impact"]
    assert note["before"]["doc"] != note["after"]["doc"]
    assert note["action"]
    assert results["changes"][0]["url"].endswith("2025-01-01.pdf")
    assert (
        results["documents"][0]["url"].startswith("/api/file/")
        and results["documents"][0]["kind"] == "fragment"
    )
    assert r["report"]["highlights"]


def test_savings_run_does_not_filter_or_rank_by_rko():
    result = run(question="Сопоставь овернайт у Сбера", steps=5)
    assert result["outputs"][0]["example"]
    assert result["outputs"][0]["scenario"]["days"] == 1
    assert {x["tool"] for x in result["steps"]} == {
        "coverage",
        "documents",
        "news",
        "placement",
    }


def test_coverage_uses_last_success_not_attempt_as_freshness():
    with store.LOCK:
        s = store.load()
        s["checks"]["sber"] = dict(
            date=store.now(),
            attempts=[
                dict(at=store.now(), url="https://sberbank.ru", state="ok"),
                dict(at="2020-01-01", url="https://sberbank.ru/old", state="ok"),
                dict(
                    at=store.now(), url="https://sberbank.ru/unavailable", state="error"
                ),
            ],
        )
        store.commit(s)
    report = run(question="Покажи источники Сбера", steps=1)["outputs"][0]
    assert report["totalRead"] == report["totalErrors"] == 1
    assert report["items"][0]["url"].endswith("/unavailable")


def test_cancel_between_claim_and_model_budget_request_prevents_disclosure(provider):
    key = runs.create(Request(question="Остановите до отправки", model=True))["id"]
    job = runs.claim()
    runs.change(key, resume=False)
    assert runs.route(*job) is None and not provider
    assert model_settings.describe()["spent"] == 0


def test_no_question_data_in_unrelated_provider_metadata(provider, account):
    key = runs.create(Request(question="Проверить Т-Банк", model=True))["id"]
    job = runs.claim()
    with identity_db.connect(write=True) as c:
        c.run("UPDATE accounts SET active=0 WHERE id=?", (account.id,))
    assert runs.route(*job) is None and not provider
    with identity_db.connect() as c:
        assert (
            c.one("SELECT status FROM research WHERE id=?", (key,))["status"]
            == "cancelled"
        )


def test_cold_start_preserves_attempts_and_queued_work_until_ready(monkeypatch):
    key = runs.create(Request(question="Новости", steps=1))["id"]
    seen = []

    class Stop:
        def is_set(self):
            return len(seen) >= 4

        def wait(self, n):
            seen.append((n, runs.details(key)["done"]))

    monkeypatch.setattr(runs, "ready", lambda: len(seen) == 3)
    runs.loop(Stop())
    assert seen == [(2, 0), (2, 0), (2, 0), (0.15, 1)]
    assert runs.details(key)["steps"][0]["attempts"] == 1


def test_old_postgres_headlines_are_cleaned_only_in_the_display(monkeypatch):
    raw = "Изменения по ,StopSel=переводам</b> и ,StopSel=перевод</b> средств"
    evidence = tools.cite(
        "sber", "Сборник", raw, "https://example.org/a.pdf", "fragment"
    )
    monkeypatch.setattr(runs, "read", lambda _: tools.result([evidence], "Найдено"))
    r = run(question="Поищи в сборнике", steps=1)
    assert (
        r["outputs"][0]["items"][0]["text"]
        == "Изменения по переводам и перевод средств"
    )
    with identity_db.connect() as c:
        assert ",StopSel=" in c.one("SELECT evidence FROM research_outputs")["evidence"]
