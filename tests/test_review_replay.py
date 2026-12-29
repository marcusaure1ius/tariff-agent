"""Exercise both the queue classifier and the isolated upload replay on real storage paths."""

import json
from copy import deepcopy

import pytest

from app import store, triage
from qa.review import experiment, legacy_filter, measure

DAY = "2026-12-18"


def test_exclusive_buckets_preserve_rejected_decisions_and_flag_bad_dates():
    text = "Платёж в другой банк 50 руб."
    store.ingest(
        "alfa",
        "https://example.org/a.pdf",
        text.encode(),
        "Сборник",
        "Старт",
        text={"Стр. 1": text},
    )
    s = store.load()
    [doc] = s["docs"]
    [r] = doc["rows"]

    def clone(**kw):
        obj = dict(r, id=store.uid(), **kw)
        doc["rows"].append(obj)
        return obj

    r.update(start="2026-12-01", region="Москва")
    clone()
    clone(region="Псков")
    clone(status="rejected", plan="Закрытый")
    clone(amount=3)
    clone(end="2026-11-01")
    clone(end="2026-12-15")
    clone(plan="2.12.1", quote="2.12.1. " + text)
    clone(region="Россия", segment="ЮЛ", exception="Кроме операций по акции")
    s["docs"].append(
        dict(doc, id=store.uid(), rows=[dict(r, id=store.uid())], referenceOnly=True)
    )
    s["docs"].append(
        dict(doc, id=store.uid(), rows=[dict(r, id=store.uid())], active=False)
    )
    s0 = deepcopy(s)
    result = triage.summarize(s, DAY, include_ids=True)
    assert result["counts"] == dict(
        duplicate=1,
        research=2,
        expert=1,
        obsolete=2,
        error=3,
        reference=1,
        auto=0,
        manual=0,
    )
    assert result["pending"] == len(result["ids"]) == 10
    assert len(result["errors"]) == 3
    assert result["total"] == 1
    assert s == s0
    assert not legacy_filter(doc, dict(r, plan="2.4.01."), DAY)
    assert legacy_filter(doc, dict(r, amount=0), DAY)
    assert not legacy_filter(doc, dict(r, start="2026-12-19"), DAY)


def test_replay_nonempty_history_three_times_never_modifies_source(tmp_path):
    for n, day in enumerate(("2026-11-01", "2026-12-15")):
        text = f"Платёж в другой банк {45 + n} руб."
        store.ingest(
            "alfa",
            f"https://example.org/doc{n}.pdf",
            text.encode(),
            "Сборник",
            "Старт",
            text={"Стр. 1": text},
            profile={"start": day, "segment": "ИП", "region": "Москва"},
        )
        d = store.load()["docs"][0]
        store.approve(d["id"], d["rows"][0]["id"], {})
    before = (tmp_path / "state.json").read_bytes()
    report = experiment(tmp_path / "state.json", tmp_path / "files", DAY)
    assert measure(json.loads(before), DAY)["history"] == 1
    assert len(report["copies"]) == 3
    for trial in report["copies"]:
        assert trial == dict(report["initial"], loaded=2)
    assert before == (tmp_path / "state.json").read_bytes()


def test_replay_refuses_networked_database(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/nodb")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        experiment(tmp_path / "missing", tmp_path, DAY)
