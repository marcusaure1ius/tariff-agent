"""The matrix can show current Alfa excerpts without inventing applicability."""

import hashlib
import json
from copy import deepcopy

import pytest

from app import (
    alfa_books,
    alfa_packages,
    fingerprints,
    main,
    reviewed,
    scenarios,
    store,
)
from app.capture_contract import identity

DAY = "2026-12-30"
NOW = DAY + "T17:30:00+03:00"


def synthetic_pages(code):
    plan, fee, limit, rate, monthly, transfer = scenarios.ALFA[code]
    foot = "\n".join(f"Контрольная сноска {i}" for i in range(85))
    pages = {f"Стр. {n}": foot for n in (3, 4, 7, 15, 30, transfer - 1)}
    if code in ("SP383", "SP384"):
        line = "1.3.19.1.Ежемесячное обслуживание (при неавансовой форме оплаты) "
        if code == "SP384":
            line += "до 1 000 000 включительно 0 руб.\nсвыше 1 000 000 990 руб."
        else:
            line += "0 руб."
    else:
        line = f"1.3.19.2. Ежемесячное обслуживание (при авансовой форме\nоплаты) {fee} руб. За счет"
        if code in ("SP188", "SP397"):
            line += "\n1.3.19.3.Трехмесячное обслуживание (3 месяца) 1111 руб. За счет"
            line += "\n1.3.19.4.Полугодовое обслуживание (6 месяцев) 2222 руб. За счет"
        line += "\n1.3.19.5.Годовое обслуживание (12 месяцев) 3333 руб. За счет"
    pages[f"Стр. {monthly}"] = foot + "\n" + line
    header = "2.1.2.3. Переводы по распоряжениям Клиентов, полученным по Системе / ИС «Одно окно» в период, указанный в строке 4 Приложения №2 к настоящим Тарифам\n"
    pages[f"Стр. {transfer}"] = header + (
        "0 руб."
        if limit is None
        else f"- с 1 по {limit} перевод (включительно) 0 руб.\n- с {limit + 1} перевода {rate} руб. За каждый перевод"
    )
    pages["Стр. 1"] = plan
    return pages


@pytest.fixture
def books(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(store, "now", lambda: NOW)
    folder = tmp_path / "files"
    folder.mkdir()
    check = dict(captureId="test", date=NOW, attempts=[], files=[])
    docs = []
    for url, code in alfa_books.book_urls().items():
        blob = b"%PDF-test-only-" + code.encode()
        sha = hashlib.sha256(blob).hexdigest()
        monkeypatch.setitem(scenarios.EDITIONS, code, sha)
        pages = synthetic_pages(code)
        monkeypatch.setitem(alfa_packages.LAYERS, code, fingerprints.digest(pages))
        (folder / f"{sha}.json").write_text(json.dumps(pages))
        (folder / f"{sha}.pdf").write_bytes(blob)
        revision = identity("revision.v1", "alfa", url, "", "", sha)
        docs.append(
            dict(
                id=code,
                bank="alfa",
                kind="pdf",
                hash=sha,
                url=url,
                active=True,
                date=NOW,
                capture=dict(revision=revision),
                rows=[],
                title=code,
            )
        )
        check["attempts"].append(dict(url=url, channel="tariffs", state="ok"))
        check["files"].append(dict(id="test", revision=revision, url=url))
    return dict(docs=docs, checks={"alfa": check})


def offers(state, day=DAY, **options):
    return reviewed.offers(state, day, main.Compare(detail=True, **options)).get(
        "alfa", {}
    )


def test_current_packages_are_references_for_all_filters_and_moscow_only_once(books):
    original = deepcopy(books)
    groups = offers(books)
    assert (
        groups
        == offers(books, region="Москва", segment="ИП")
        == offers(books, region="Омск", segment="ЮЛ")
    )
    assert set(groups) == {"monthly", "payment"}
    for service, rows in groups.items():
        assert {service: rows} == offers(books, service=service)
        assert {r["plan"] for r in rows} == {p[0] for p in scenarios.ALFA.values()}
        assert len(rows) == 8 and sum(row["restricted"] for row in rows) == 3
        for row in rows:
            assert row["kind"] == "alfaBook" and row["comparable"] is False
            assert not row["region"] and "start" not in row and not row.get("approved")
            assert row["edition"] == (
                "2026-12-11" if row["doc"] == "SP377" else "2026-11-13"
            )
            pages = synthetic_pages(row["doc"])
            assert row["rule"] in pages and row["observed"] == NOW
            assert all(c["quote"] in pages[c["loc"]] for c in [row, *row["conditions"]])
    assert not store.active_rows(books, DAY)
    assert books == original
    assert not offers(books, "2026-12-29")
    assert not offers(books, "2026-12-31")
    assert not offers(books, segment="ФЛ")
    assert not offers(books, category="ВЭД")
    assert not offers(books, service="loan")


def test_waivers_paid_credits_and_unknown_payment_period_stay_attached(books):
    groups = offers(books)
    fees = {r["doc"]: r for r in groups["monthly"]}
    payments = {r["doc"]: r for r in groups["payment"]}
    assert scenarios.RISK_NOTE in fees["SP313"]["note"]
    assert sum(r["loc"] == "Стр. 15" for r in fees["SP313"]["conditions"]) == 2
    assert fees["SP384"]["amount"] == 990
    assert fees["SP384"]["waiver"] == dict(
        metric="monthlyIncomingAtMost", atMost=1000000, amount=0
    )
    assert fees["SP383"]["amount"] == payments["SP383"]["amount"] == 0
    assert (
        "зачисления" in fees["SP383"]["qualifier"]
        and payments["SP383"]["limit"] is None
    )
    assert sum(len(r.get("prepaid", ())) for r in fees.values()) == 10
    assert {v["months"]: v["amount"] for v in fees["SP397"]["prepaid"]} == {
        3: 1111,
        6: 2222,
        12: 3333,
    }
    assert payments["SP188"]["counterUnclear"] and payments["SP188"]["restricted"]
    assert not payments["SP397"]["counterUnclear"] and payments["SP397"]["limit"] == 200
    assert payments["SP397"]["conditions"][0]["loc"] == "Стр. 32"


@pytest.mark.parametrize(
    "cause",
    [
        "duplicate",
        "altered",
        "expired",
        "file",
        "rejected",
        "failed",
        "source",
        "territory",
        "parent",
        "layer",
        "ocr",
        "detached",
        "profile",
        "future",
        "start",
        "other",
        "other_run",
        "redirect",
        "hash",
    ],
)
def test_no_fallback_to_calculator_when_publication_is_unsafe(books, cause):
    doc = books["docs"][0]
    sha = doc["hash"]
    check = books["checks"]["alfa"]
    attempt = check["attempts"][0]
    receipt = check["files"][0]
    if cause == "duplicate":
        books["docs"].append(dict(doc, id="second"))
    elif cause == "altered":
        (store.ROOT / "files" / f"{sha}.pdf").write_bytes(b"changed")
    elif cause == "expired":
        doc["end"] = "2026-12-29"
    elif cause == "file":
        receipt["parseFailure"] = True
    elif cause == "rejected":
        doc["rows"] = [dict(status="rejected")]
    elif cause == "failed":
        attempt["state"] = "error"
    elif cause == "source":
        doc["url"] += "?new"
    elif cause == "territory":
        attempt["region"] = "Москва"
    elif cause == "parent":
        receipt["parent"] = "https://example.org/"
    elif cause == "layer":
        f = store.ROOT / "files" / f"{sha}.json"
        pages = json.loads(f.read_bytes())
        pages["Стр. 1"] += " Пакет закрыт"
        f.write_text(json.dumps(pages))
    elif cause == "ocr":
        doc["ocr"] = {"Стр. 1": {"status": "read"}}
    elif cause == "detached":
        doc["duplicateOf"] = "archive"
    elif cause == "profile":
        doc["profile"] = {"region": "Москва"}
    elif cause == "future":
        doc["date"] = "2026-12-31"
    elif cause == "start":
        doc["start"] = "2026-12-01"
    elif cause == "other":
        check["attempts"].append(dict(attempt))
    elif cause == "other_run":
        receipt["id"] = "previous"
    elif cause == "redirect":
        doc["textKey"] = "../invalid"
    elif cause == "hash":
        doc["capture"]["revision"] = "0" * 64
    for region in ("", "Москва"):
        rows = offers(books, region=region)["monthly"]
        assert len(rows) == 7 and not any(r["doc"] == doc["id"] for r in rows)


def test_never_use_yesterdays_check_or_future_edition(books, monkeypatch):
    check = books["checks"]["alfa"]
    check["date"] = "2026-12-29T23:59:59+03:00"
    assert not offers(books, region="Москва")
    check["date"] = "2026-12-10T08:00:00+03:00"
    for doc in books["docs"]:
        doc["date"] = check["date"]
    monkeypatch.setattr(store, "now", lambda: check["date"])
    assert len(offers(books, "2026-12-10")["payment"]) == 7
    del check["captureId"]
    assert not offers(books, "2026-12-10", region="Москва")


def scales():
    pages = synthetic_pages("SP313")
    padding = [f"Условие {i}" for i in range(85)]

    def add(page, start, value):
        lines = pages.get(f"Стр. {page}", "\n".join(padding)).splitlines()
        lines[start] = value
        pages[f"Стр. {page}"] = "\n".join(lines)

    add(27, 77, "Комиссия ИП · 2.1.1.2.2, 2.1.1.3.2")
    add(
        28,
        3,
        "2.1.1.2.2. Тест на собственный счет до 150 000 включительно 0 руб. свыше 150 000 до 500 000 включительно 1,50 % + 29 руб. свыше 500 000 4 % + 29 руб.",
    )
    add(28, 4, "2.1.1.3. Другая операция 8 %")
    add(29, 3, "2.1.2. Внешние переводы в валюте РФ")
    add(30, 28, "2.1.2.12 и 3.2.6 учитываются вместе.")
    pages["Стр. 31"] += (
        "\n2.1.2.12. Тест на счета по вкладам физических лиц до 500 000 включительно 1,50 % + 29 руб. свыше 500 000 4 % + 29 руб.\n2.1.2.13. Другая операция 7 %"
    )
    add(35, 55, "3.2.6 и 2.1.2.12 учитываются вместе.")
    add(
        36,
        3,
        "3.2.6. Тест в банкоматах Банка до 200 000 включительно 4% 159 руб. свыше 200 000 15%",
    )
    add(36, 4, "3.2.7. В других банкоматах 8%")
    return pages


def install_scales(books, monkeypatch, pages):
    doc = next(d for d in books["docs"] if d["id"] == "SP313")
    monkeypatch.setitem(alfa_packages.LAYERS, "SP313", fingerprints.digest(pages))
    (store.ROOT / "files" / f"{doc['hash']}.json").write_text(json.dumps(pages))
    return doc


def test_scale_scopes_sources_and_both_sides_of_thresholds(books, monkeypatch):
    pages = scales()
    doc = install_scales(books, monkeypatch, pages)
    result = offers(books, segment="ИП", region="Омск")
    assert set(result) == {"person", "own", "withdraw", "payment", "monthly"}
    own, person, cash = (result[k][0] for k in ("own", "person", "withdraw"))
    for r in [own, person, cash]:
        assert "amount" not in r and not r["comparable"] and not r["region"]
        assert r["doc"] == doc["id"] and r["quote"] in pages[r["loc"]]
        assert all(c["quote"] in pages[c["loc"]] for c in r["conditions"])
        assert r["counterLoc"] in {c["loc"] for c in r["conditions"]}
        assert "Другая операция" not in r["quote"]
    assert (own["segment"], own["counter"]) == ("ИП", "self")
    assert own["bands"] == [
        dict(over=0, through=150000, percent=0),
        dict(over=150000, through=500000, percent=1.5, perTransfer=29),
        dict(over=500000, through=None, percent=4, perTransfer=29),
    ]
    assert cash["counter"] == person["counter"] == "shared"
    assert person["bands"][0] == dict(
        over=0, through=500000, percent=1.5, perTransfer=29
    )
    assert cash["bands"] == [
        dict(over=0, through=200000, percent=4, minimum=159),
        dict(over=200000, through=None, percent=15),
    ]
    assert offers(books, service="own", segment="ЮЛ") == {}
    assert offers(books, category="cash") == dict(withdraw=[cash])
    assert set(offers(books, category="payments", segment="ЮЛ")) == {
        "payment",
        "person",
    }
    assert "own" in offers(books)
    assert offers(books, service="cash") == {}
    assert not store.active_rows(books, DAY)
    doc["rows"] = [dict(status="rejected")]
    assert not offers(books, service="withdraw")


@pytest.mark.parametrize(
    "service,page,old,new",
    [
        ("own", 28, "150 000 включительно", "150 000 исключая границу"),
        ("own", 28, "свыше 150 000", "свыше 140 000"),
        ("own", 28, "1,50 %", "1,55 %"),
        ("own", 28, "2.1.1.3.", "2.1.1.2.2."),
        ("own", 27, "2.1.1.3.2", "другой пункт"),
        ("person", 31, "+ 29 руб.", "+ 39 руб."),
        ("person", 31, "+ 29 руб.", "29 руб."),
        ("person", 30, "3.2.6", "другой пункт"),
        ("person", 29, "Внешние переводы", "Внутренние переводы"),
        ("withdraw", 36, "159 руб.", ""),
        ("withdraw", 36, "15%", "15% 159 руб."),
        ("withdraw", 36, "в банкоматах Банка", "в чужих банкоматах"),
        ("withdraw", 35, "2.1.2.12", "другой пункт"),
    ],
)
def test_unconfirmed_scale_is_suppressed_in_full(
    books, monkeypatch, service, page, old, new
):
    pages = scales()
    location = f"Стр. {page}"
    assert old in pages[location]
    pages[location] = pages[location].replace(old, new)
    install_scales(books, monkeypatch, pages)
    result = offers(books)
    assert set(result) == {"own", "person", "withdraw", "payment", "monthly"} - {
        service
    }
    assert len(result["monthly"]) == len(result["payment"]) == 8
