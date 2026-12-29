"""Provenance, automatic verification, escalation and reversible decisions."""

from copy import deepcopy

import pytest

from app import main, market, resolution, store, triage, verification

URL = "https://www.tbank.ru/business/tariffs/"
TODAY = "2027-01-12"
HEADER = "Тарифный пакет «Старт»\nДействует с 01.01.2027\nРегион: Россия\nСегмент: ИП\n"
TEXT = "Переводы физическим лицам 2 %"


def capture(value="2", day="01", *, extra="", url=URL, n=0, header=HEADER):
    text = header.replace("с 01.", f"с {day}.") + TEXT.replace("2", value) + extra
    market.save_check(
        "tbank",
        dict(
            captureId=store.uid(),
            date="2027-01-13T10:00:00+03:00",
            tables=[[url, n, text]],
            count=0,
            logs=[],
        ),
    )
    return store.load()["docs"][0]


def test_first_verified_condition_and_anomaly_do_not_require_manual_work():
    d = capture()
    [row] = d["rows"]
    assert row["auto"] and row["approved"] and row["proof"]["digest"] == d["hash"]
    assert row["proof"]["effective"]["quote"] == "Действует с 01.01.2027"
    assert not store.load().get("notifications")
    for _ in range(4):
        second = capture("0,2", "20")
    s = store.load()
    assert len(s["docs"]) == 2
    assert [
        store.active_rows(s, dt)[0]["amount"] for dt in ("2027-01-19", "2027-01-20")
    ] == [2, 0.2]
    [event] = s["history"]
    assert (
        event["attention"]
        and event["before"] == 2
        and event["id"] == second["rows"][0]["id"]
    )
    assert (
        event["examples"][0]["volume"] == 62000
        and event["examples"][0]["delta"] == "-1116.00"
    )
    [alert] = [n for n in s["notifications"] if n.get("kind") == "tariff.anomaly"]
    assert alert["event"] == event["eventKey"] and alert["start"] == "2027-01-20"
    summary = triage.summarize(s, TODAY)
    assert (
        summary["counts"]["auto"] == 1 and summary["total"] == summary["pending"] == 0
    )
    assert [a["action"] for a in s["audit"]] == ["auto", "auto"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"url": "https://example.org/tariffs/"},
        {"url": "https://www.tbank.ru/business/news/"},
        {"header": HEADER.replace("Сегмент: ИП", "")},
        {"header": HEADER.replace("Регион: Россия", "")},
        {"header": HEADER.replace("ИП", "ИП и ЮЛ")},
        {"header": HEADER.replace("01.01.2027", "01.01.2027 по 10.01.2027")},
        {"header": HEADER.replace("Действует с", "Опубликовано")},
        {"extra": "*"},
        {"extra": "\nно не менее 500 руб."},
        {"extra": "\nПереводы физическим лицам 5 %"},
        {"extra": " с 1 млн рублей"},
        {"extra": "\nЛимит 5 000 ₽"},
        {"extra": "\nпри наличии подписки"},
    ],
)
def test_not_enough_evidence_cannot_affect_verified_matrix(kwargs):
    d = capture(**kwargs)
    assert d["rows"] and not any(r["approved"] for r in d["rows"])
    assert not store.active_rows(store.load(), TODAY)


def test_cannot_substitute_number_or_unit_or_trust_a_model_flag():
    d = capture()
    [r] = d["rows"]
    pages = store.pages(d)
    assert verification.independent(r, pages)
    for change in [
        {"amount": 0.2},
        {"unit": "₽"},
        {"period": "месяц"},
        {"service": "withdraw"},
        {"loc": "Стр. 5"},
    ]:
        assert not verification.independent(
            dict(r, method="llm", confidence=1, **change), pages
        )
    assert verification.reason(dict(r, method="ocr"), d, pages)
    assert not verification.registered(store.load(), dict(d, capture=None))


def test_escalation_consolidates_same_exception_but_keeps_all_distinct_questions():
    d = capture(extra="*")
    s = store.load()
    other = deepcopy(d)
    other["id"] = store.uid()
    other["rows"][0]["id"] = store.uid()
    s["docs"].append(other)
    [q] = triage.summarize(s, TODAY)["questions"]
    assert (
        q["count"] == 2 and "сноска" in q["reason"] and q["row"] == d["rows"][0]["id"]
    )
    assert not store.active_rows(s, TODAY)
    for i in range(1, 13):
        copy = deepcopy(other)
        copy["rows"][0].update(plan=f"Старт {i}", id=store.uid())
        s["docs"].append(copy)
    t = triage.summarize(s, TODAY)
    assert t["total"] == 13 and t["pageSize"] == 10 and t["counts"]["duplicate"] == 1
    assert not store.active_rows(s, TODAY)


def test_ambiguous_fact_retracts_alert_until_audited_ruling(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: "2027-01-12T09:00:00+03:00")
    capture()
    future = capture("4", "20", n=1)
    row = future["rows"][0]["id"]
    assert len(store.load()["history"]) == 1
    capture("5", "20", n=2)
    s = store.load()
    assert not s["history"] and not s.get("notifications")
    assert not store.active_rows(s, "2027-01-20")
    [q] = triage.summarize(s, TODAY)["questions"]
    assert q["on"] == "2027-01-20" and len(q["options"]) == 2
    for params in [
        {"row": "unknown", "reason": "Сверено"},
        {"row": row, "reason": " "},
    ]:
        with pytest.raises(main.HTTPException) as exc:
            main.resolve(q["id"], main.Ruling(**params))
        assert exc.value.status_code == 422
    action = main.Ruling(row=row, reason="Сверено с редакцией для ИП")
    main.resolve(q["id"], action)
    s = store.load()
    assert not triage.summarize(s, TODAY)["questions"]
    assert triage.summarize(s, TODAY)["decisions"] == dict(
        auto=3, human=1, total=4, humanPercent=25
    )
    [choice] = store.active_rows(s, "2027-01-20")
    assert choice["amount"] == 4 and choice["ruling"]["reason"] == action.reason
    assert s["audit"][-1]["question"] == q["id"]
    assert len(s["history"]) == len(s["notifications"]) == 1
    with pytest.raises(main.HTTPException) as conflict:
        main.resolve(q["id"], action)
    assert conflict.value.status_code == 409
    capture("6", "20", n=3)
    assert not store.active_rows(store.load(), "2027-01-20")
    assert triage.summarize(store.load(), TODAY)["questions"][0]["id"] != q["id"]


def test_anomaly_threshold_is_an_attention_rule_only():
    assert resolution.noteworthy(10, 13) and resolution.noteworthy(0, 1)
    assert not resolution.noteworthy(None, 0) and not resolution.noteworthy(10, 12.999)


def test_same_edition_in_three_cities_keeps_one_display_issue_and_three_geographies():
    from app import regions

    capture()
    capture("4", "20")
    d = capture("3", "21", extra="*")
    state = store.load()
    [e] = state["history"]
    grouped_state = store.defaults({})
    events = []
    for city in ["Москва", "Новосибирск", "Санкт-Петербург"]:
        doc = deepcopy(d)
        doc["id"] = store.uid()
        doc["capture"]["areaEvidence"] = dict(
            region=city, caption="Тарифы " + city, source=URL
        )
        doc["rows"][0].update(id=store.uid(), region=city)
        grouped_state["docs"].append(doc)
        events.append(dict(e, eventKey=store.uid(), region=city))
    result = triage.summarize(grouped_state, TODAY)
    [q] = result["questions"]
    assert q["count"] == len(q["members"]) == 3 and result["counts"]["expert"] == 3
    [shown] = regions.group_events(events)
    assert len(shown["areas"]) == len(events) == 3
    assert "areas" not in events[0]
    events[1]["before"] = 1
    assert len(regions.group_events(events)) == 2
    grouped_state["docs"][1]["rows"][0]["start"] = "2027-02-01"
    assert triage.summarize(grouped_state, TODAY)["total"] == 2
