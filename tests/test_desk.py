from datetime import date, datetime, timedelta

from app import desk, main, market, store

AT = datetime.fromisoformat("2026-12-18T08:00:00+03:00")


def test_failed_tariff_download_never_inherits_the_press_timestamp():
    market.save_check(
        "tochka", dict(count=1, date="2026-12-14T18:06:00+03:00", logs=[])
    )
    page = "https://tochka.com/tariffs/"
    market.save_check(
        "tochka",
        dict(
            count=0,
            date="2026-12-18T06:04:00+03:00",
            logs=[[page, "HTTP 403"]],
            failed=[page],
            attempts=[dict(kind="press", state="ok", url="https://tochka.com/news/")],
            pending=[["file", "https://tochka.com/a.pdf", "Файл"]],
        ),
    )
    result = desk.summary(store.load(), [], AT)
    t = next(i for i in result["tariffs"]["rows"] if i["key"] == "tochka")
    assert t["status"] == "failed" and t["lastSuccess"].startswith("2026-12-14")
    assert (t["errors"], t["deferred"]) == (1, 1)
    assert [item["code"] for item in t["causes"]] == ["access"]
    assert not next(i for i in result["news"]["rows"] if i["key"] == "tochka")["causes"]
    assert result["tariffs"]["fresh"] == 0 and result["tariffs"]["old"] == 1
    assert result["news"]["fresh"] == 1 and result["feeds"]["fresh"] == 0
    assert result["confirmed"] == 0


def test_only_recent_successes_count_and_partial_shows_its_own_warning():
    market.save_check(
        "tbank", dict(count=1, failed=["x"], logs=[], date="2026-12-18T07:00:00+03:00")
    )
    s = store.load()
    early = desk.summary(s, [], AT)["tariffs"]
    assert early["fresh"] == early["partial"] == 1 and early["total"] == 20
    assert desk.summary(s, [], AT + timedelta(days=1))["tariffs"]["fresh"] == 0


def test_scoped_grid_can_explain_a_gap_without_revealing_a_candidate_amount():
    for n, fields in enumerate(
        [
            dict(region="Екатеринбург", segment="ИП"),
            dict(region="", segment="ИП"),
            dict(region="Россия", start="2027-02-01", segment="ИП"),
            dict(region="Москва", start="2025-01-01", end="2026-01-01", segment="ИП"),
            dict(region="Москва", segment="ИП"),
        ]
    ):
        text = f"Платёж в другой банк {70 + n} руб."
        store.ingest(
            "alfa",
            f"https://example.org/book{n}.pdf",
            text.encode(),
            "Документ",
            "Начало",
            profile=fields,
            text={"Стр. 1": text},
        )
    detail = main.compare(
        main.Compare(
            as_of=date(2026, 12, 18), region="Москва", segment="ИП", detail=True
        )
    )
    assert not detail["rows"]
    assert detail["missing"]["alfa"]["payment"] == dict(
        elsewhere=1, scope=1, future=1, expired=1, research=1
    )


def test_health_does_not_conflate_model_configuration_with_worker_liveness(monkeypatch):
    monkeypatch.delenv("RADAR_AGENT_URL", raising=False)
    assert desk.activity()["agent"] == "local"
    assert desk.heartbeat(AT)["state"] == "unknown"
    stamp = store.ROOT / ".heartbeat"
    stamp.touch()
    now = datetime.now(tz=store.TZ)
    assert desk.heartbeat(now)["state"] == "current"
    assert desk.heartbeat(now + timedelta(seconds=151))["state"] == "late"
    monkeypatch.setenv("RADAR_AGENT_URL", "http://agent:8732")
    monkeypatch.delenv("RADAR_AGENT_TOKEN", raising=False)
    assert desk.agent_state() == "unconfigured"
    monkeypatch.setenv("RADAR_AGENT_TOKEN", "test")

    def offline(url, **kwargs):
        assert url == "http://agent:8732/health" and kwargs["timeout"] < 2
        raise desk.httpx.ConnectError("unavailable")

    monkeypatch.setattr(desk.httpx, "get", offline)
    assert desk.activity()["agent"] == "unavailable"


def test_verified_calculator_evidence_shows_in_gaps_only_and_preserves_dates(
    monkeypatch,
):
    from app import scenarios

    monkeypatch.setattr(store, "now", lambda: "2026-12-29T08:00:00+03:00")
    text = {
        "Стр. 1": "Действует с 08.12.2026",
        "Стр. 3": "Простой Продвинутый Профессиональный\nОбслуживание Месяц 490 ₽ 1 990 ₽ 4 990 ₽\nГод —",
        "Стр. 4": "Простой Продвинутый Профессиональный\nИП и юр. лицам в другие банки по номеру счета\nили через Систему Быстрых Платежей (СБП) 49 ₽ 29 ₽ 19 ₽",
    }
    data = "\n".join(text.values()).encode()
    url = "https://cdn.tbank.ru/static/documents/business-tariffs-all.pdf"
    capture = dict(observed=store.now(), id="test", revision="v1")
    store.ingest("tbank", url, data, "Сборник", text=text, capture=capture)
    [d] = store.load()["docs"]
    monkeypatch.setitem(scenarios.EDITIONS, "tbank", d["hash"])

    def comparison(day, region="Москва"):
        return main.compare(main.Compare(region=region, as_of=day, detail=True))

    result = comparison("2026-12-12")
    assert not result["rows"] and not main.tariffs()
    [a, b, c] = result["references"]["tbank"]["payment"]
    assert [r["amount"] for r in (a, b, c)] == [49, 29, 19]
    assert a["quote"] in text[a["loc"]] and a["source"] == url
    assert not comparison("2026-12-01")["references"]
    assert not comparison("2026-12-12", "Казань")["references"]
    assert not comparison("2027-01-05")["references"]
    store.ingest(
        "tbank", url, data + b" revised", "Другая редакция", text=text, capture=capture
    )
    assert not comparison("2026-12-12")["references"]


def test_compact_view_lazy_loads_supporting_data_without_losing_evidence():
    from fastapi.testclient import TestClient

    text = "Тарифный пакет «Класс»\nРегион: Омск\nСегмент: ЮЛ\nДействует с 01.01.2026\nПереводы физическим лицам 1,9 %"
    url = "https://www.tbank.ru/business/tariffs/"
    with TestClient(main.app, headers={"x-tariff": "local"}) as client:
        market.save_check(
            "tbank",
            dict(
                count=0,
                date=store.now(),
                logs=[],
                captureId="one",
                tables=[[url, 0, text]],
                failed=[],
                pending=[["file", url + "a.pdf", "Сборник"]],
            ),
        )
        store.ingest(
            "tbank",
            "https://example.org/test",
            "Ведение счёта 991 ₽".encode(),
            "Образец",
            text={"Стр. 1": "Ведение счёта 991 ₽"},
        )
        data = client.get("/api/state").json()
        result = client.get("/api/state?view=desk").json()
        assert result["compact"] and "Омск" in result["knownAreas"]
        assert result["desk"]["confirmed"] == len(data["rows"]) == 1
        assert data["rows"] == result["rows"]
        assert result["review"] == data["review"]
        assert not result["checks"]["tbank"].get("pending")
        assert (
            result["checks"]["tbank"]["freshness"]
            == data["checks"]["tbank"]["freshness"]
        )
        assert result["products"] == []
        assert result["docs"][0]["rowCount"] == len(data["docs"][0]["rows"])
        assert not result["docs"][0]["rows"]
        assert result["docs"][1]["rows"][0]["approved"]
        v2 = client.get("/api/state?view=desk", headers={"X-Radar-Layout": "desk-v2"})
        assert v2.status_code == 200 and "X-Radar-Layout" in v2.headers["vary"]
        assert "private" in v2.headers["cache-control"]
        small = v2.json()
        assert small["rowLayout"] == "desk-v2"
        # A missing update produces a warning on the selected rate only.
        # Keep the original document row intact, without copying the warning.
        assert "warning" in small["rows"][0]
        assert "warning" not in result["docs"][1]["rows"][0]
        assert small["docs"][1]["rows"] == result["docs"][1]["rows"]
        assert small["rows"][0]["doc"] == result["docs"][1]["id"]
        for key in ("rows", "checks", "review", "alerts"):
            assert small[key] == result[key]
        legacy = client.get(
            "/api/state?view=desk", headers={"X-Radar-Layout": "clauses-v1"}
        ).json()
        assert legacy["docs"] == result["docs"] and "rowLayout" not in legacy
        output = client.get(
            "/api/state?view=records", headers={"X-Radar-Layout": "desk-v2"}
        ).json()
        assert output["docs"] == data["docs"] and "rowLayout" not in output
        assert client.get("/api/state?view=records").json()["docs"] == data["docs"]
        assert client.get("/api/state?view=sources").json()["checks"] == data["checks"]
        assert (
            client.get("/api/state?view=products").json()["products"]
            == data["products"]
        )
        docid = result["docs"][0]["id"]
        assert (
            client.get("/api/state?view=document&doc=" + docid).json()
            == data["docs"][0]
        )
        assert client.get("/api/state?view=document&doc=absent").status_code == 404
        assert client.get("/api/state?view=audit").status_code == 422


def test_display_cache_invalidates_on_day_evidence_ruling_and_decisions(monkeypatch):
    from app import triage

    calls = []
    fn = triage.summarize

    def count(*args):
        calls.append(True)
        return fn(*args)

    monkeypatch.setattr(triage, "summarize", count)
    s = store.defaults({"audit": [dict(action="approve")]})
    x = desk.review_snapshot(s, "2027-02-10")
    x["counts"]["auto"] = 99
    s["jobs"] = [{"stage": "Сбор"}]
    assert desk.review_snapshot(s, "2027-02-10")["counts"]["auto"] == 0
    assert len(calls) == 1
    s["audit"].append(dict(action="auto"))
    assert desk.review_snapshot(s, "2027-02-10")["decisions"]["auto"] == 1
    s["docs"].append(dict(id="b", bank="alfa", rows=[], active=True))
    desk.review_snapshot(s, "2027-02-10")
    s["rulings"] = {"q": dict(row="v")}
    desk.review_snapshot(s, "2027-02-10")
    desk.review_snapshot(s, "2027-02-11")
    assert len(calls) == 5


def test_step_details_are_server_timed_and_do_not_expose_payloads():
    value = dict(
        at="2026-12-18T04:48:07+00:00",
        kind="press",
        transport="Chromium",
        step=9,
        url="untrusted",
        body="ignored",
    )
    expect = dict(step=9, kind="press", transport="Chromium", seconds=713)
    assert desk.capture_progress(value, AT) == expect
    assert desk.capture_progress(value, AT - timedelta(days=1)) == dict(
        expect, seconds=0
    )
    for invalid in (
        None,
        "text",
        {},
        dict(value, step=True),
        dict(value, step=-1),
        dict(value, step=1.5),
        dict(value, kind="malformed"),
        dict(value, kind=["x"]),
        dict(value, transport="ssh"),
        dict(value, at="unavailable"),
        dict(value, at="2026-12-18T04:48:07"),
        dict(value, at=1),
    ):
        assert desk.capture_progress(invalid, AT) is None


def test_source_history_retains_interleaved_errors_and_ties():
    stamp = AT.isoformat()
    previous = dict(
        key="tochka",
        date=stamp,
        count=3,
        logs=[["one", "HTTP 404"]],
        failed=["one"],
        skipped=4,
    )
    other = dict(previous, key="sber", count=99)
    current = dict(
        key="tochka",
        date=stamp,
        count=1,
        attempts=[dict(state="parse_error", reason="Формат")],
        processingErrors=["two"],
    )
    with store.LOCK:
        store.commit({"check_history": [previous, other, current]})
    assert main.check_history("tochka") == [current, previous]
    assert main.check_history("sber") == [other]
    assert main.check_history("none", True) == []
    assert main.check_history("tochka", True) == [
        dict(
            date=stamp,
            count=1,
            tables=0,
            errors=0,
            parseErrors=1,
            deferred=0,
            reason="Формат",
        ),
        dict(
            date=stamp,
            count=3,
            tables=0,
            errors=1,
            parseErrors=0,
            deferred=4,
            reason="HTTP 404",
        ),
    ]
