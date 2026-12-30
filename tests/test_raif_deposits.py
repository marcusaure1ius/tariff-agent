"""The register, the terms and the time sheet serve different purposes."""

import hashlib
from copy import deepcopy
from datetime import timedelta

import pytest
from test_placement_data import NOW, find

from app import (
    crawl,
    official_pages,
    placements,
    raif_deposits,
    raif_register,
    sources,
    store,
)
from app.capture_contract import identity
from app.raif_register import ORDER, REGISTER, RULES, TIMES
from app.savings import Scenario

URLS = (REGISTER, RULES, TIMES)
PROFILE = dict(kind="page", url=REGISTER)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def directory(monkeypatch):
    items = []
    for i, url in enumerate(ORDER):
        items.append(
            '<div class="File">'
            f'<a href="{url}">pdf</a><div class="FileInfo">'
            f'<a class="FileName" href="{url}">Приложение {i + 1}</a>'
            + ("С 30 января" if not i else "")
            + '<span class="FileSize">130 Кб</span></div></div>'
        )
    body = " ".join(items)
    monkeypatch.setattr(
        raif_register,
        "SECTION",
        digest(
            "pdf Приложение 1 С 30 января 130 Кб pdf Приложение 2 130 Кб pdf Приложение 3 130 Кб"
        ),
    )
    return '<h6>Депозиты</h6><div class="AccordeonItem">' + body + "</div>"


def test_index_is_limited_to_the_reviewed_directory_and_detects_changed_targets(
    directory,
):
    body = official_pages.sample(directory, PROFILE, REGISTER)
    assert body["text"].splitlines() == [
        "Депозиты",
        "Приложение 1 С 30 января",
        RULES,
        "Приложение 2",
        ORDER[1],
        "Приложение 3",
        TIMES,
    ]
    assert not body["clipped"] and not official_pages.sample(
        directory, PROFILE, REGISTER + "old"
    )
    for change in (
        directory.replace(TIMES, RULES, 1),
        directory.replace(RULES, RULES + "?v=2", 1),
        directory.replace("30 января", "31 января"),
        directory.replace("Депозиты", "Вклады"),
        directory + directory,
        '<base href="https://example.invalid/">' + directory,
        directory.replace("FileName", "Other", 1),
        directory.replace("Приложение 3", "Приложение 1"),
        directory.replace("Приложение 2", "архив"),
        directory + '<a href="' + raif_register.ROOT + 'update.pdf">Новая версия</a>',
    ):
        assert official_pages.sample(change, PROFILE, REGISTER) is None


def test_only_three_registered_sources_and_no_other_corporate_documents(
    directory, monkeypatch
):
    entries = [e for e in sources.inventory({}, "raif") if e["url"] in URLS]
    assert len(entries) == 3 and all(e["directions"] == ["deposit"] for e in entries)
    assert all(sources.placement_only(dict(bank="raif", url=e["url"])) for e in entries)
    html = directory + '<a href="/forms/unrelated-rate.pdf">Сборник тарифов</a>'
    monkeypatch.setattr(crawl, "inventory", lambda *_: entries)
    reads = []

    def fetch(url, domains):
        reads.append(url)
        return (html.encode() if url == REGISTER else b"%PDF document"), url

    monkeypatch.setattr(crawl, "fetch_retry", fetch)
    monkeypatch.setattr(
        crawl.Browser, "visit", lambda *args: pytest.fail("unexpected browser request")
    )
    report = crawl.collect("raif", {}, lambda *args, **kwargs: "Сохранено")
    assert not report["failed"] and sorted(reads) == sorted(URLS)
    assert set(report["downloaded"]) == {RULES, TIMES}
    assert (
        len(report["officialPages"]) == 1
        and not report["products"]
        and not report["tables"]
    )
    assert "unrelated" not in str(report)


def test_an_unrecognised_register_fails_instead_of_importing_generic_links(monkeypatch):
    item = next(r for r in sources.inventory({}, "raif") if r["url"] == REGISTER)
    monkeypatch.setattr(crawl, "inventory", lambda *_: [item])
    html = '<a href="/forms/old.pdf">Депозиты. Общие условия</a>'
    monkeypatch.setattr(crawl, "fetch_retry", lambda *a: (html.encode(), REGISTER))
    monkeypatch.setattr(
        crawl.Browser, "visit", lambda *args: (html, REGISTER, {RULES: b"%PDF"})
    )
    report = crawl.collect(
        "raif", {}, lambda *a, **kw: pytest.fail("unexpected document")
    )
    assert report["failed"] == [REGISTER] and not report["officialPages"]
    assert not report["downloaded"] and not report["found"]


def table():
    header = [
        "Тест",
        ", ".join("Город " + str(n) for n in range(40)),
        *[f"Место {i}" for i in range(6)],
    ]
    paper = [f"{n}:00" for n in range(11, 18)]
    online = [f"{n}:00" for n in range(14, 21)]
    return [header, *[[str(i), *(online if i % 2 else paper)] for i in range(6)]]


def test_geometry_must_match_each_operation_and_do_not_shift_time_zones(monkeypatch):
    sample = table()
    assert not raif_deposits.groups(sample)
    monkeypatch.setattr(raif_deposits, "MATRIX", raif_deposits.digest(sample))
    groups = raif_deposits.groups(sample)
    assert len(groups) == 7 and sum(len(x["cities"]) for x in groups) == 46
    assert groups[1] == dict(cities=["Место 0"], paper="12:00", digital="15:00")
    assert groups[6] == dict(cities=["Место 5"], paper="17:00", digital="20:00")
    for row, column, value in [
        (0, 1, "Новый"),
        (0, 3, "Место 0"),
        (0, 3, "Место 3, Место 3"),
        (6, 2, "10:00"),
        (1, 1, ""),
    ]:
        other = deepcopy(sample)
        other[row][column] = value
        assert not raif_deposits.groups(other)
        monkeypatch.setattr(raif_deposits, "MATRIX", raif_deposits.digest(other))
        assert not raif_deposits.groups(other)
    for n in (1, 3, 5):
        sample[n][6] = "24:00"
    monkeypatch.setattr(raif_deposits, "MATRIX", raif_deposits.digest(sample))
    assert not raif_deposits.groups(sample)
    assert not raif_deposits.clock_table(b"Not a PDF")


@pytest.fixture
def state(monkeypatch, directory):
    stamp = NOW.isoformat()
    s = store.defaults({})
    index = official_pages.sample(directory, PROFILE, REGISTER)
    monkeypatch.setattr(raif_deposits, "INDEX", index["hash"])
    refs = official_pages.merge(s, "raif", [index], stamp, "batch")
    (store.ROOT / "files").mkdir(exist_ok=True)
    receipts = []
    for n, url in enumerate([RULES, TIMES]):
        data = f"test bank publication {n}"
        key = digest(data)
        body = {
            f"Стр. {k}": "\n".join(f"Пункт {k}.{i}." for i in range(55))
            for k in (1, 2, 4)
        }
        (store.ROOT / "files" / (key + ".pdf")).write_text(data)
        body["Стр. 2"] = body["Стр. 2"].replace(
            "Пункт 2.4.", "Пункт 2.4. При этом применяется исключение."
        )
        store.save_text(key, body)
        monkeypatch.setitem(
            raif_deposits.DOCUMENTS, url, (key, raif_deposits.digest(body))
        )
        receipt = dict(
            id="batch",
            url=url,
            observed=stamp,
            revision=identity("revision.v1", "raif", url, "", "", key),
        )
        receipts.append(receipt)
        s["docs"].append(
            dict(
                id=store.uid(),
                kind="pdf",
                bank="raif",
                hash=key,
                date=stamp,
                url=url,
                capture=receipt.copy(),
                rows=[],
                active=True,
            )
        )
    s["checks"]["raif"] = dict(
        key="raif",
        date=stamp,
        captureId="batch",
        pageIds=refs,
        files=receipts,
        attempts=[
            dict(
                url=url,
                kind="page" if url == REGISTER else "file",
                at=stamp,
                state="ok",
                channel="tariffs",
            )
            for url in URLS
        ],
    )
    monkeypatch.setattr(
        raif_deposits.fingerprints, "matches_manifest", lambda *args: True
    )
    monkeypatch.setattr(
        raif_deposits,
        "clock_table",
        lambda raw: [dict(cities=["Город 1"], digital="20:00", paper="16:00")],
    )
    return s


def test_publication_is_neither_a_payable_rate_nor_an_rko_fee(state):
    row = find(state, bank="raif")
    assert not row["terms"] and not row["complete"] and not row["comparable"]
    item = row["notice"]
    assert item["submissionTimes"][0]["paper"] == "16:00" and len(item["proof"]) == 9
    assert "submissionNote" not in item
    assert set(URLS) == {p["url"] for p in item["proof"]}
    assert not set(item) & {"rate", "rank", "comparable", "income"}
    assert not find(state, bank="raif", product="overnight")["notice"]
    scenario = Scenario(product="deposit", start=NOW.date(), days=14, amount=500000)
    result = placements.comparison(
        state, placements.Comparison(scenario=scenario, banks=["raif"]), NOW
    )
    assert not result["rows"] and not result["groups"] and len(result["notices"]) == 1
    assert not find(state, bank="raif", at=NOW + timedelta(days=1))["notice"]


@pytest.mark.parametrize("url", [RULES, TIMES])
@pytest.mark.parametrize(
    "case",
    [
        "blob",
        "raw",
        "receipt",
        "missing",
        "scope",
        "ocr",
        "failed",
        "redirect",
        "rejected",
        "other_capture",
        "file_link",
    ],
)
def test_stale_or_incomplete_files_do_not_leak_times_or_impersonate_a_contract(
    state, case, url
):
    check = state["checks"]["raif"]
    doc = next(d for d in state["docs"] if d["url"] == url)
    row = next(d for d in check["files"] if d["url"] == url)
    visit = next(v for v in check["attempts"] if v["url"] == url)
    file = store.ROOT / "files" / (doc["hash"] + ".pdf")
    if case == "blob":
        file.write_bytes(b"replaced")
    elif case == "raw":
        file.with_suffix(".json").write_text("{}")
    elif case == "receipt":
        row["revision"] = "a" * 64
    elif case == "missing":
        check["files"].remove(row)
    elif case == "scope":
        doc["region"] = "Москва"
    elif case == "ocr":
        doc["ocr"] = {"Стр. 1": "авто"}
    elif case == "failed":
        visit["state"] = "error"
    elif case == "redirect":
        doc["source"] = url
        doc["url"] = url + "?redirect"
    elif case == "rejected":
        doc["rows"] = [dict(status="rejected", approved=False)]
    elif case == "other_capture":
        row["id"] = "old"
    else:
        copy = file.with_suffix(".data")
        file.rename(copy)
        file.symlink_to(copy)
    result = find(state, bank="raif")["notice"]
    if url == RULES:
        assert result is None
    else:
        assert result and "submissionTimes" not in result
        assert "не удалось сверить" in result["submissionNote"]


@pytest.mark.parametrize(
    "case", ["hash", "capture", "missing", "clipped", "region", "failed", "manifest"]
)
def test_cannot_use_an_unconfirmed_index_or_an_unverified_manifest(
    state, case, monkeypatch
):
    index = state["official_pages"][0]
    if case == "hash":
        index["hash"] = "f" * 64
    elif case == "capture":
        index["latestCheck"] = "previous"
    elif case == "missing":
        state["checks"]["raif"]["pageIds"] = []
    elif case == "clipped":
        index["clipped"] = True
    elif case == "region":
        index["region"] = "Омск"
    elif case == "failed":
        state["checks"]["raif"]["attempts"][0]["state"] = "error"
    else:
        monkeypatch.setattr(
            raif_deposits.fingerprints, "matches_manifest", lambda *args: False
        )
    assert not find(state, bank="raif")["notice"]
