from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException

from app import assistant, browser, collect, crawl, main, sources, store
from app.source_map import BOOK_INDEX

ROOT = "https://www.bank-hlynov.ru/business/rko-dlya-biznesa/"


def test_every_bank_has_distinct_channels_and_trusted_domains():
    assert len(sources.BANKS) == 20
    assert set(sources.BANKS) == set(sources.PRESS) == set(BOOK_INDEX)
    for key, (_, urls) in sources.registry({}).items():
        rows = sources.inventory({}, key)
        assert {"terms", "press"} <= {r["kind"] for r in rows}
        assert len(rows) == len({sources.canonical(r["url"]) for r in rows})
        assert any(x["url"] == BOOK_INDEX[key] for x in rows)
        domain = urlsplit(urls[0]).hostname.removeprefix("www.")
        for r in rows:
            assert browser.valid_url(r["url"])
            assert collect.trusted(r["url"], [domain, *sources.EXTRA.get(key, [])])
            assert sources.owner({}, r["url"]) == key


def test_bank_twenty_through_agent_is_an_idempotent_read():
    for suffix in ["", "?utm_source=x#plan"]:
        answer = assistant.ask("Добавь банк Хлынов " + ROOT + suffix, store.load())
        assert answer["created"] is False and "proposal" not in answer
        assert answer["refs"][0]["url"] == ROOT
        assert not main.register(main.Source(url=ROOT + suffix, bank="hlynov"))[
            "created"
        ]
    assert not store.load()["sources"]
    assert len(sources.registry(store.load())) == 20


def test_agent_can_register_twentieth_from_scratch_and_retry(monkeypatch):
    monkeypatch.delitem(sources.BANKS, "hlynov")
    monkeypatch.setattr(browser, "public", lambda url: None)
    question = "Подключи банк Хлынов " + ROOT
    answer = assistant.ask(question, store.load())
    assert len(sources.registry(store.load())) == 19 and not store.load()["sources"]
    item = main.Source(**answer["proposal"])
    assert item.name == "Хлынов"
    assert main.register(item)["created"]
    assert not main.register(item)["created"]
    assert assistant.ask(question, store.load())["created"] is False
    assert (
        len(sources.registry(store.load())) == 20 and len(store.load()["sources"]) == 1
    )
    press = assistant.ask(
        "Добавь пресс-центр Хлынов https://www.bank-hlynov.ru/journal/news/",
        store.load(),
    )["proposal"]
    assert press["bank"] == item.bank and press["kind"] == "press"
    assert main.register(main.Source(**press))["created"]
    assert not main.register(main.Source(**press))["created"]


def test_different_region_is_not_a_retry_and_wrong_domain_is_not_accepted(monkeypatch):
    monkeypatch.setattr(browser, "public", lambda url: None)
    for zone in ("Казань", "Москва"):
        item = main.Source(bank="hlynov", url=ROOT, region=zone)
        assert main.register(item)["created"]
        assert not main.register(item)["created"]
    rows = [x for x in sources.inventory(store.load(), "hlynov") if x["url"] == ROOT]
    assert {x["region"] for x in rows} == {"", "Москва", "Казань"}
    for url, name in [
        (ROOT, "Сбер"),
        ("https://example.org", "Хлынов"),
        ("http://example.org", "Демо"),
        ("https://127.0.0.1/", "Демо"),
    ]:
        assert "proposal" not in assistant.ask(
            "Добавь банк " + name + " " + url, store.load()
        )
    with pytest.raises(HTTPException):
        main.register(main.Source(bank="sber", url=ROOT))
    with pytest.raises(HTTPException):
        main.register(main.Source(bank="hlynov", url=ROOT, kind="press"))


def test_bspb_can_only_use_public_document_path():
    base = "https://s3.ru-msk.k2.cloud/"
    file = base + "bucket-cms-prod/Tarifnyj_sbornik_12_2026.xlsx"
    assert collect.trusted(file, ["bspb.ru"])
    assert not collect.trusted(file, ["vtb.ru"])
    for suffix in [
        "other/Doc.xlsx",
        "bucket-cms-prod/../Doc.xlsx",
        "bucket-cms-prod/Doc.html",
        "bucket-cms-prod/Doc.xlsx?dest=bad",
    ]:
        assert not collect.trusted(base + suffix, ["bspb.ru"])


class Sample:
    def __init__(self, domains):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def visit(self, url, *args):
        return (
            self.html,
            url,
            {"https://example.org/news/report.pdf": b"%PDF-fake"}
            if url.endswith("/news")
            else {},
        )

    html = """<a href="/news/123">Изменения в тарифах</a>
        <a href="/news/report.pdf">Тарифный сборник</a>"""


def test_press_attachments_never_set_rates(monkeypatch):
    monkeypatch.setattr(crawl, "Browser", Sample)
    monkeypatch.setattr(
        crawl, "fetch", lambda url, domains: (Sample.html.encode(), url)
    )
    r = crawl.collect(
        "demo",
        dict(
            sources=[
                dict(
                    kind="press",
                    url="https://example.org/news",
                    name="Demo",
                    bank="demo",
                )
            ]
        ),
        lambda *a: pytest.fail("press file"),
    )
    assert not r["found"] and not r["tables"] and not r["count"] and not r["failed"]
    assert r["press"][0]["title"] == "Изменения в тарифах"


def test_queued_pages_and_files_move_forward_when_budget_is_tight(monkeypatch):
    monkeypatch.setattr(crawl, "Browser", Sample)
    monkeypatch.setattr(
        crawl,
        "fetch",
        lambda url, domains: (b"%PDF-fake" if url.endswith("pdf") else b"OK", url),
    )
    monkeypatch.setenv("CRAWL_PAGES", "1")
    monkeypatch.setenv("CRAWL_FILES", "1")
    state = dict(
        sources=[
            dict(kind=k, bank="demo", name="Demo", url="https://example.org/" + p)
            for k, p in [
                ("page", "a"),
                ("page", "b"),
                ("file", "a.pdf"),
                ("file", "b.pdf"),
            ]
        ]
    )
    first = crawl.collect("demo", state, lambda *a: "ok")
    state["checks"] = {"demo": first}
    second = crawl.collect("demo", state, lambda *a: "ok")
    assert {r["url"] for r in first["attempts"]}.isdisjoint(
        {r["url"] for r in second["attempts"]}
    )
    assert all(r["state"] == "ok" for row in [first, second] for r in row["attempts"])


def test_revisit_both_regional_editions_even_with_large_deferred_queue():
    files = {f"other{i}.pdf": f"Прочие условия {i}" for i in range(80)}
    waiting = [["file", url, caption] for url, caption in files.items()]
    regional = {u: [{"region": "Москва"}] for u in ("edition1.xlsx", "edition2.xlsx")}
    files.update({u: "Тарифы Москва" for u in regional})
    files["book.pdf"] = "Тарифы РКО"
    queue = crawl.file_queue(files, set(), {"book.pdf"}, waiting, regional, {}, 8)
    assert queue[:3] == ["book.pdf", "edition1.xlsx", "edition2.xlsx"]
    assert queue[3:8] == [f"other{i}.pdf" for i in range(5)]
    assert len(set(queue)) == len(queue) == len(files)
    assert (
        crawl.file_queue(files, set(), {"book.pdf"}, waiting, regional, {}, 1)[0]
        == "other0.pdf"
    )


def test_registration_links_never_displace_approved_urls_or_tariff_files(monkeypatch):
    base = "https://example.org"
    registration = "/business/registration-ip/v-"
    root = base + "/home"
    direct = base + registration + "tule/"
    html = """<a href="/business/registration-ooo/v-omske/">Регистрация ООО</a>
    <a href="/business/registration-ip/v-tule/">Регистрация ИП</a>
    <a href="/business/registration-ip/v-sochi/">Тарифы РКО в Сочи</a>
    <a href="/business/leasing/catalog/model">Авто в лизинг</a>
    <a href="/private/tariff.pdf">Сборник тарифов</a>"""
    monkeypatch.setattr(crawl, "Browser", Sample)
    monkeypatch.setattr(Sample, "html", html)
    monkeypatch.setattr(
        crawl,
        "fetch",
        lambda u, d: (html.encode() if not u.endswith(".pdf") else b"%PDF-qa", u),
    )
    state = dict(
        sources=[
            dict(kind="page", bank="demo", name="Demo", url=x) for x in [root, direct]
        ],
        checks={
            "demo": {
                "pending": [
                    ["product", base + registration + "perm/", "Регистрация ИП"],
                    ["product", base + registration + "kazan/", "Накопительный счёт"],
                ]
            }
        },
    )
    result = crawl.collect("demo", state, lambda *a: "ok")
    assert result["filteredNavigation"] == 3
    touched = {x["url"] for x in result["attempts"]}
    assert touched == {
        direct,
        root,
        base + registration + "sochi/",
        base + registration + "kazan/",
        base + "/private/tariff.pdf",
    }
    assert not result["failed"] and result["skipped"] == 0


def test_source_audit_cannot_expand_trust_from_a_candidate_hostname(
    monkeypatch, tmp_path
):
    import runpy

    audit = runpy.run_path("scripts/audit-sources.py")
    seen = []

    def fetch(url, domains):
        if not collect.trusted(url, domains):
            raise ValueError("Домен вне списка источников")
        seen.append(url)
        return b"<html><body>test</body></html>", url

    monkeypatch.setattr(collect, "fetch", fetch)
    good = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/qa.pdf"
    for bank, addr in [
        ("bspb", good),
        ("bspb", good.replace("-prod", "-staging")),
        ("alfa", good),
        ("vtb", "https://www.example.org/sample"),
    ]:
        audit["probe"](bank, "deposit", addr, tmp_path)
    assert seen == [good]


def test_shared_business_page_routes_multiple_products_without_shadowing_rko():
    from app import resolution

    wb = next(r for r in sources.inventory({}, "wb") if r["url"] == BOOK_INDEX["wb"])
    assert wb["kind"] == "terms"
    assert wb["directions"] == ["deposit", "overnight"]
    assert resolution.source_type(dict(bank="wb", url=wb["url"] + "#table-1")) == "page"
    sber = [r for r in sources.inventory({}, "sber") if "moneybox" in r["url"]]
    assert len(sber) == 1 and set(sber[0]["directions"]) == {"savings", "tax"}
    assert sources.placement_only(
        dict(bank="sber", url=sber[0]["url"] + "?utm_campaign=p#table-2")
    )
    assert not sources.placement_only(dict(bank="vtb", url=sber[0]["url"]))
    for key in sources.BANKS:
        rows = sources.inventory({}, key)
        # Maintain room for the queue of discovered links at default budget.
        assert sum(r["kind"] != "file" for r in rows) < 12
        assert sum(r["kind"] == "file" for r in rows) < 16


def test_deposit_books_keep_provenance_without_inventing_rko_charges(monkeypatch):
    from app import extraction, resolution
    from app.source_map import PLACEMENT_FILES

    url = next(u for u in PLACEMENT_FILES["wb"] if "percent-rates" in u)
    monkeypatch.setattr(
        store, "extract", lambda *a: pytest.fail("RKO reader on a deposit book")
    )

    def capture(value):
        text = f"Ведение счёта {value} рублей"
        store.ingest("wb", url, text.encode(), "Депозиты", text={"Стр. 1": text})

    capture(100)
    state = store.load()
    doc = state["docs"][0]
    assert set(doc["directions"]) == {"deposit", "overnight"} and doc["rows"] == []
    assert resolution.source_type(doc) is None
    assert "100" in store.pages(doc)["Стр. 1"]
    with pytest.raises(ValueError, match="РКО"):
        store.approve(doc["id"], None, {})
    extraction.enqueue(state)
    assert state["queue"] == []
    # A previous deployment may already have queued the same public PDF.
    del doc["directions"]
    job = dict(doc=doc["id"], index=1, loc="Стр. 1", attempts=2)
    state["queue"].append(job)
    with store.LOCK:
        store.commit(state)
    capture(200)
    state = store.load()
    latest, old = state["docs"]
    assert latest["previous"] == old["id"] and not old["active"]
    assert old["legacyRkoTasks"] == [job] and state["queue"] == []
    extraction.enqueue(state)
    assert old["legacyRkoTasks"] == [job] and state["queue"] == []
    assert not store.active_rows(state)


def test_current_branch_books_and_nearest_previous_leave_room_for_other_material():
    files = {f"stale{i}": f"Тарифы РКО до 02.11.202{i}" for i in range(5)}
    files["misc"] = "Прайс"
    pending = [["file", url, title] for url, title in files.items()]
    for suffix in ("north", "south"):
        for kind, when in (("old", "до"), ("new", "с")):
            files[kind + suffix] = f"Тарифы РКО ЮЛ/ИП {when} 30.11.2026 г."
    files["official"] = "Сборник"
    files["unclear"] = "Тарифы РКО с 30.12.2026"
    origins = {k: "https://example.org/rko" for k in files if k != "unclear"}
    order = crawl.file_queue(files, set(), {"official"}, pending, {}, origins, 10)
    assert order[:5] == ["official", "newnorth", "newsouth", "oldnorth", "oldsouth"]
    assert order[5:10] == [p[1] for p in pending[:5]]
    assert (
        crawl.file_queue(files, {"official"}, {"official"}, pending, {}, origins, 1)[0]
        == "stale0"
    )
    assert "official" not in crawl.file_queue(
        files, {"official"}, {"official"}, pending, {}, origins, 2
    )
    for caption in (
        "Архив тарифов РКО с 30.11.2026",
        "Тарифы РКО до 32.02.2026",
        "Тарифы РКО с 31.10.2026 до 01.12.2026",
        "Тарифы РКО 12.01.2027",
    ):
        assert crawl.rko_edition(caption) is None


@pytest.mark.parametrize(
    "path",
    [
        "/ufs/mobile/store/SberBusiness.apk",
        "/store/client%2EApK?from=tariff.pdf",
        "/mobile/tariffs.ipa#rates",
        "/downloads/agent.msi;version=1",
        "/docs/helper.DMG",
        "/business/installer.exe/",
    ],
)
def test_skip_bank_software_before_dns(path):
    with pytest.raises(ValueError, match="Установочные"):
        browser.public("https://example.org" + path)


def test_bank_application_is_not_a_tariff_appendix(monkeypatch):
    base = "https://example.org"
    html = """<a href="/app.apk">Приложение для бизнеса</a>
    <a download href="/tariff.exe">Приложение к тарифам</a>
    <a href="/doc.pdf?from=app.apk">Приложение к тарифам РКО</a>
    <a href="/press/new_app">Как установить приложение для бизнеса</a>"""
    targets = {
        (typ, url) for typ, url, _ in crawl.banking_links(html, base, ["example.org"])
    }
    assert targets == {
        ("file", base + "/doc.pdf?from=app.apk"),
        ("news", base + "/press/new_app"),
    }
    assert [(t, u) for t, u, _ in collect.discover(html, base, ["example.org"])] == [
        ("file", base + "/doc.pdf?from=app.apk")
    ]
    monkeypatch.setattr(crawl, "Browser", Sample)
    monkeypatch.setattr(Sample, "html", html)

    def get(url, domains):
        assert not browser.installer(url)
        return (
            b"%PDF-doc" if urlsplit(url).path.endswith(".pdf") else html.encode(),
            url,
        )

    monkeypatch.setattr(crawl, "fetch", get)
    state = dict(
        sources=[dict(kind="page", bank="demo", name="Demo", url=base + "/home")],
        checks={
            "demo": {
                "pending": [
                    ["terms", base + "/app.apk", "Приложение"],
                    ["file", base + "/older.apk", "Тарифы"],
                ]
            }
        },
    )
    result = crawl.collect("demo", state, lambda *a: "ok")
    assert (
        result["filteredNavigation"] == 3
        and not result["pending"]
        and not result["failed"]
    )
    assert {x["url"] for x in result["attempts"]} == {
        base + "/home",
        base + "/doc.pdf?from=app.apk",
    }
