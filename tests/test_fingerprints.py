from copy import deepcopy

import pytest

from app import consolidate, extraction, knowledge, store, terms
from app import fingerprints as fp


def put(
    text,
    url="https://example.test/document",
    bank="alfa",
    plan="Основной",
    profile=None,
    extra=b"",
):
    pages = text if isinstance(text, dict) else {"Стр. 1": text}
    return store.ingest(
        bank,
        url,
        "\n".join(pages.values()).encode() + extra,
        "РКО",
        plan,
        text=pages,
        profile=profile,
    )


def enqueue():
    with store.LOCK:
        s = store.load()
        extraction.enqueue(s)
        store.commit(s)
        return s


def test_repeated_upload_alias_and_scopes(monkeypatch):
    text = "Ведение счёта 800 руб."
    put(text)
    with monkeypatch.context() as m:
        m.setattr(store, "extract", lambda *a: pytest.fail("reparsed"))
        for _ in range(2):
            assert put(text, url="https://example.test/copy") == "Без изменений"
    assert len(store.load()["docs"][0]["origins"]) == 1
    put(text, bank="sber")
    put(text, profile={"segment": "ИП"})
    put(text, profile={"segment": "ЮЛ"})
    put(text, plan="Особый")
    s = enqueue()
    assert len(s["docs"]) == 5 and all(d["active"] for d in s["docs"])
    assert not s["queue"]


def test_layout_and_moved_evidence():
    text = "Индивидуально по тарифу клиента"
    put(text)
    with store.LOCK:
        s = store.load()
        row = terms.prepare(
            dict(
                id="original",
                quote=text,
                method="LLM",
                service="other",
                plan="",
                approved=False,
                amount=None,
                loc="Стр. 1",
            ),
            s["docs"][0],
        )
        s["docs"][0].update(queued=True, rows=[row])
        store.commit(s)
    put(text + "   ", extra=b"metadata")
    s = enqueue()
    assert not s["history"] and not s["queue"]
    d = s["docs"][0]
    assert d["changeType"] == "layout" and d["rows"][0]["reusedFrom"] == "original"
    put({"Стр. 1": "Титульный лист", "Стр. 2": text})
    s = enqueue()
    assert not s["queue"]
    assert s["docs"][0]["rows"][0]["loc"] == "Стр. 2"


def test_clause_changes_and_shared_dependency():
    old = {"p": "1.1 Выдача карты 250 ₽\n1.2 Перевод 3 %", "q": "Подписка 300 ₽"}
    put(old)
    with store.LOCK:
        s = store.load()
        s["docs"][0]["queued"] = True
        store.commit(s)
    put(dict(old, p=old["p"].replace("3 %", "4 %")))
    d = store.load()["docs"][0]
    assert list(extraction.chunks(d)) == [({"p": "1.2 Перевод 4 %"}, False)]
    put(dict(old, p=old["p"] + "\n* Общий лимит 300 ₽"))
    d = store.load()["docs"][0]
    assert d["sensitive"] and len(list(extraction.chunks(d))) == 2


def test_sheet_header_and_scans():
    old = {"А · строка 1": "Пакет", "А · строка 2": "100"}
    new = {**old, "А · строка 1": "Другая валюта"}
    assert fp.delta(fp.build("xls", old), fp.build("xls", new), old, new)[
        "changed"
    ] == list(old)
    pages = {"Стр. 1": ""}
    assert (
        fp.build("pdf", pages, {"Стр. 1": "image"})["content"]
        != fp.build("pdf", pages, {"Стр. 1": "other"})["content"]
    )


def test_rule_boundaries():
    a = dict(amount=None, tiers=[{"lower": 10, "percent": 2.5, "minimum": 100}])
    b = dict(amount=None, tiers=[{"lower": 10.0, "percent": 2.50, "minimum": 100.0}])
    assert fp.rule(a) == fp.rule(b) and terms.event(a, b) is None
    b["tiers"][0]["minimum"] = 110
    assert fp.rule(a) != fp.rule(b) and terms.event(a, b) == "Условия"
    assert terms.event(a, dict(a, limit=80000)) == "Лимит"
    assert terms.event(a, dict(a, end="2030-01-01")) == "Условия"


def test_offline_migration_keeps_approved_and_progress():
    put("Ведение счёта 900 руб.", url="https://example.test/active/")
    s = store.load()
    d = s["docs"][0]
    d["queued"] = True
    dupe = deepcopy(d)
    dupe.update(id="dup", url="https://example.test/other", key="other")
    dupe["rows"][0].update(id="verified", approved=True, status="approved")
    s["docs"].append(dupe)
    s["queue"] = [dict(doc=d["id"], index=0, loc="Стр. 1")]
    result = consolidate.migrate(s)
    assert result["after"]["verified"] == 1 and not s["queue"]
    assert len(d["rows"]) == 1 and d["rows"][0]["id"] == "verified"
    snapshot = deepcopy(s)
    assert not consolidate.migrate(s)["merged"] and snapshot == s
    assert knowledge.catalogue(s)["records"][0]["kind"] == "active"


def test_incomplete_chunk_keeps_only_pending_slice():
    text = "Тариф за перевод 1 % " * 40
    put(text)
    s = enqueue()
    with store.LOCK:
        s["queue"][0].update(offset=200, stop=600)
        store.commit(s)
    put({"Стр. 1": "Обложка", "Стр. 2": text})
    s = enqueue()
    assert len(s["queue"]) == 1
    t = s["queue"][0]
    assert (t["loc"], t["offset"], t["stop"], t["doc"]) == (
        "Стр. 2",
        200,
        600,
        s["docs"][0]["id"],
    )


def test_scoped_cache_rebinds_location(monkeypatch):
    calls = []

    def mock(d, content, image):
        calls.append(d["bank"])
        return (
            [dict(amount=13, loc=next(iter(content)), quote="Комиссия 13 ₽")],
            0,
            False,
        )

    monkeypatch.setattr(extraction, "parse_chunk", mock)
    doc = dict(bank="sber", hash="a", kind="txt")
    extraction.run(doc, {"p": "Комиссия 13 ₽"}, False)
    r = extraction.run(dict(doc, hash="b"), {"q": "Комиссия  13 ₽"}, False)
    assert r[0][0]["loc"] == "q" and len(calls) == 1
    for extra in [
        dict(bank="alfa"),
        dict(profile={"segment": "ЮЛ"}),
        dict(plan="Старт"),
        dict(start="2030-01-01"),
    ]:
        extraction.run(dict(doc, **extra), {"q": "Комиссия 13 ₽"}, False)
    assert len(calls) == 5


def test_knowledge_suggestions_are_not_approvals():
    put("Ведение счёта 900 руб.")
    s = store.load()
    r = s["docs"][0]["rows"][0]
    r.update(
        service="person",
        name="Перевод на собственный счет физического лица",
        segment="ИП",
    )
    record = knowledge.catalogue(s)["records"][0]
    assert (
        record["service"] == "own"
        and record["suggested"]
        and record["kind"] == "review"
    )
    assert r["service"] == "person" and not store.active_rows(s)


def test_recover_legacy_queue_across_editions():
    put({"a": "Тариф 100 ₽", "b": "Платёж 12 ₽"})
    old = enqueue()
    d = old["docs"][0]
    row = terms.prepare(
        dict(
            id="original",
            quote="Тариф 100 ₽",
            method="LLM",
            service="other",
            plan="",
            approved=False,
            amount=100,
            loc="a",
        ),
        d,
    )
    d.update(active=False, rows=[row])
    put({"a": "Тариф 100 ₽", "b": "Платёж 15 ₽"})
    new = store.load()["docs"][0]
    new.update(pendingPages=[], transferred=[], queued=True)
    old["docs"].insert(0, new)
    old["queue"].append(dict(doc=new["id"], index=0, loc="b", image=False))
    result = consolidate.migrate(old)
    assert result["recovered"][0]["rows"] == 1
    assert result["recovered"][0]["retired"] == 1
    assert new["rows"][0]["reusedFrom"] == "original"
    assert [(t["index"], t["loc"]) for t in old["queue"]] == [(0, "a"), (1, "b")]
    assert not consolidate.migrate(old)["recovered"]
