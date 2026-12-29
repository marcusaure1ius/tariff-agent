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
