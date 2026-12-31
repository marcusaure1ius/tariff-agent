"""Replay is a reader upgrade, not a new publication, capture or decision."""

import json

import pytest

from app import market, recheck, store


def legacy(monkeypatch, *, rejected=False, keep=False):
    monkeypatch.setenv("RADAR_ENV", "test")
    text = (
        "Тарифный пакет «Старт»\nДействует с 01.01.2027\nРегион: Россия\nСегмент: ИП\n"
        "Переводы физическим лицам 2 %"
    )
    market.save_check(
        "tbank",
        dict(
            captureId="batch",
            date="2027-01-01T06:03:00+03:00",
            tables=[["https://www.tbank.ru/business/tariffs/", 0, text]],
            count=0,
            logs=[],
        ),
    )
    with store.LOCK:
        s = store.load()
        d = s["docs"][0]
        d.pop("reader")
        if not keep:
            row = d["rows"][0]
            row.update(approved=False, status="rejected" if rejected else "review")
            for field in ["auto", "verified", "proof"]:
                row.pop(field, None)
            s.update(audit=[], aliases={})
        store.commit(s)
    return d


def test_replay_does_not_fabricate_a_capture_or_duplicate_ids(monkeypatch):
    d = legacy(monkeypatch)
    before = store.load()
    assert recheck.run()["auto"] == 1
    assert store.load() == before
    assert not (store.ROOT / "reader-archive").exists()
    result = recheck.run(True)
    assert result["kept"] == result["auto"] == 1
    state = store.load()
    [saved] = state["docs"]
    assert saved["rows"][0]["id"] == d["rows"][0]["id"]
    for key in ("id", "hash", "url", "date", "capture"):
        assert saved[key] == d[key]
    assert not state["history"] and not state.get("document_events")
    assert (
        state["checks"] == before["checks"]
        and state["check_history"] == before["check_history"]
    )
    assert [e["action"] for e in state["audit"]] == ["auto", "reread"]
    archive = state["audit"][-1]["archive"]
    assert (
        json.loads((store.ROOT / "reader-archive" / f"{archive}.json").read_text()) == d
    )
    assert not recheck.run(True).get("checked")
    assert state == store.load()


@pytest.mark.parametrize("options", [dict(rejected=True), dict(keep=True)])
def test_replay_preserves_decisions_and_non_parser_evidence(monkeypatch, options):
    d = legacy(monkeypatch, **options)
    with store.LOCK:
        state = store.load()
        x = dict(
            d["rows"][0],
            id="labelled",
            method="LLM",
            approved=False,
            status="review",
            note="на сверке",
        )
        state["docs"][0]["rows"].append(x)
        store.commit(state)
    assert recheck.run(True)["auto"] == 0
    assert store.load()["docs"][0]["rows"] == [d["rows"][0], x]


@pytest.mark.parametrize("corrupt", ["txt", "json"])
def test_replay_hard_stops_if_evidence_was_changed(monkeypatch, corrupt):
    d = legacy(monkeypatch)
    before = store.load()
    path = store.ROOT / "files" / (d["hash"] + "." + corrupt)
    path.write_text(path.read_text().replace("2 %", "3 %"))
    assert recheck.run(True)["errors"] == [
        dict(doc=d["id"], bank=d["bank"], reason="ValueError")
    ]
    assert store.load() == before


def test_replay_refuses_busy_or_non_test_target(monkeypatch):
    legacy(monkeypatch)
    monkeypatch.setenv("RADAR_ENV", "production")
    with pytest.raises(RuntimeError, match="тестовом"):
        recheck.run(True)
    monkeypatch.setenv("RADAR_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/radar")
    with pytest.raises(RuntimeError, match="тестовом"):
        recheck.run(True)
    monkeypatch.delenv("DATABASE_URL")
    with store.LOCK:
        state = store.load()
        state["jobs"] = [dict(status="running")]
        store.commit(state)
    with pytest.raises(RuntimeError, match="завершения"):
        recheck.run(True)


def test_replay_conflict_keeps_concurrent_analyst_decision(monkeypatch):
    d = legacy(monkeypatch)
    original = recheck.reread

    def edit(document):
        store.approve(
            d["id"], d["rows"][0]["id"], dict(action="reject", note="Не подходит")
        )
        return original(document)

    monkeypatch.setattr(recheck, "reread", edit)
    with pytest.raises(RuntimeError, match="изменились"):
        recheck.run(True)
    state = store.load()
    assert state["docs"][0]["rows"][0]["reason"] == "Не подходит"
    assert [r["action"] for r in state["audit"]] == ["reject"]


def test_same_blob_two_region_tables_keep_their_own_citations():
    for i, area in enumerate(("Москва", "Казань"), 1):
        store.ingest(
            "tbank",
            f"https://www.tbank.ru/business/tariffs/#table-{i}",
            b"body",
            "Test",
            profile=dict(region=area),
            text={f"Таблица {i}": "body"},
        )
    a, b = store.load()["docs"]
    assert a["hash"] == b["hash"] and a["textKey"] != b["textKey"]
    assert store.pages(a) == {"Таблица 2": "body"}
    assert store.pages(b) == {"Таблица 1": "body"}


@pytest.mark.parametrize("rejected", [False, True])
def test_native_date_can_be_recovered_without_redating_a_decision(
    monkeypatch, rejected
):
    d = legacy(monkeypatch, rejected=rejected)
    with store.LOCK:
        state = store.load()
        doc = state["docs"][0]
        doc["start"] = ""
        doc["rows"][0]["start"] = ""
        store.commit(state)
    preview = recheck.run()
    assert preview.get("dates", 0) == int(not rejected)
    assert not store.load()["docs"][0]["start"]
    recheck.run(True)
    stored = store.load()["docs"][0]
    assert stored["id"] == d["id"]
    if rejected:
        assert not stored["start"]
        assert stored["rows"][0]["status"] == "rejected"
        assert not stored["rows"][0]["start"]
    else:
        assert stored["start"] == "2027-01-01"
        assert stored["rows"][0]["approved"]
        assert stored["rows"][0]["proof"]["effective"]["loc"]
