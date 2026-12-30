"""A transport success and a usable business condition are different events."""

from datetime import datetime, timedelta

import pytest
from test_placement_data import NOW, find, page, source

from app import crawl, market, observations, sources, store

LINK = sources.PLACEMENTS["fora"]["deposit"]
TEXT = "<main><h1>Депозиты для предпринимателей</h1><p>Срок от одного дня</p></main>"
EMPTY = "<html><head><title>Размещение средств</title></head><body><main></main><footer>Банк</footer></body></html>"


def scan(monkeypatch, http, browser=None, documents=None):
    record = next(x for x in sources.inventory({}, "fora") if x["url"] == LINK)
    monkeypatch.setattr(crawl, "inventory", lambda *_: [record])

    def fetch(url, domains):
        if url.endswith(".pdf"):
            return b"%PDF document", url
        assert url == LINK
        return http.encode(), url

    monkeypatch.setattr(crawl, "fetch_retry", fetch)
    monkeypatch.setattr(crawl, "fetch", fetch)
    monkeypatch.setattr(
        crawl.Browser,
        "visit",
        lambda self, u, *args: (
            http if browser is None else browser,
            u,
            documents or {},
        ),
    )
    saved = []
    report = crawl.collect(
        "fora", {}, lambda *a, **kw: saved.append(a[1]) or "Получено"
    )
    return report, saved


@pytest.mark.parametrize(
    "html",
    [
        "<html><script>stub()</script></html>",
        EMPTY,
        "<body><nav><a href='#'>Меню</a></nav></body>",
        '<body><div aria-hidden="true">Старая ставка 7%</div></body>',
        "<main><span hidden>Услуги</span><form>Заявка</form><input></main>",
        '<header>Банк</header><div role="navigation">Меню</div><footer>Справка</footer>',
        '<title>Новости</title><iframe src="https://example.org/terms.pdf"></iframe>',
        '<main><!-- Недоступные условия --><a href="#"></a><div> </div></main>',
    ],
)
def test_empty_product_page_is_not_a_success(monkeypatch, html):
    report, saved = scan(monkeypatch, html)
    assert not saved and not report["officialPages"]
    assert report["failed"] == [LINK]
    (visit,) = report["attempts"]
    assert visit["state"] == "error" and visit["method"] == "HTTP + Chromium"
    assert visit["reason"].count("На странице нет доступного текста") == 1
    assert observations.failure_cause(visit) == "emptyPage"
    market.save_check("fora", dict(report, captureId="one", date=store.now()))
    state = store.load()
    pair = find(state, bank="fora", at=datetime.now(store.TZ))
    assert pair["status"] == "failed" and not pair["complete"]
    assert "нет читаемого текста" in pair["reason"]
    (spec,) = pair["sources"]
    assert spec["issue"]["code"] == "emptyPage" and not spec["receivedAt"]
    assert not pair["materials"] and not pair["proof"] and not pair["notice"]


@pytest.mark.parametrize("http,browser", [(TEXT, EMPTY), (EMPTY, TEXT), (TEXT, TEXT)])
def test_keep_readable_transport(monkeypatch, http, browser):
    report, _ = scan(monkeypatch, http, browser)
    assert not report["failed"] and len(report["officialPages"]) == 1
    assert report["attempts"][0]["state"] == "ok"
    market.save_check("fora", dict(report, captureId="one", date=store.now()))
    state = store.load()
    pair = find(state, bank="fora", at=datetime.now(store.TZ))
    (spec,) = pair["sources"]
    assert spec["receivedAt"] == state["checks"]["fora"]["date"]
    assert spec["retained"] and not spec.get("issue") and not pair["complete"]


def test_page_with_unrelated_text_keeps_transport_only(monkeypatch):
    report, _ = scan(monkeypatch, "<main>Список услуг для юридических лиц</main>")
    assert not report["failed"] and not report["officialPages"]
    market.save_check("fora", dict(report, captureId="one", date=store.now()))
    pair = find(store.load(), bank="fora", at=datetime.now(store.TZ))
    (spec,) = pair["sources"]
    assert spec["state"] == "ok" and not spec["retained"] and not spec["receivedAt"]
    assert not pair["complete"] and "сохранить" in pair["reason"]


@pytest.mark.parametrize(
    "element",
    [
        '<iframe src="/business/tariff.pdf"></iframe>',
        '<object data="/business/tariff.pdf"></object>',
        '<embed src="/business/tariff.pdf">',
        '<a href="/business/tariff.pdf">Условия размещения депозитов</a>',
    ],
)
def test_link_only_page_still_schedules_the_book(monkeypatch, element):
    report, saved = scan(monkeypatch, "<html><body>" + element + "</body></html>")
    assert not report["failed"]
    assert saved == ["https://www.forabank.ru/business/tariff.pdf"]


def test_empty_wrapper_with_browser_attachment_does_not_drop_document(monkeypatch):
    file = "https://www.forabank.ru/business/tariff.pdf"
    report, saved = scan(monkeypatch, EMPTY, EMPTY, {file: b"%PDF bank"})
    assert not report["failed"] and saved == [file] and not report["officialPages"]


def test_earlier_copy_is_visible_as_history_after_missing_content():
    state = store.defaults({})
    saved = page(state, "Ставка по депозиту определяется индивидуально.")
    saved["latestCheck"] = "old"
    later = NOW + timedelta(hours=1)
    check = dict(
        date=later.isoformat(),
        captureId="new",
        pageIds=[],
        attempts=[source(timestamp=later)],
    )
    state["checks"]["alfa"] = check
    pair = find(state, at=later)
    assert not pair["complete"] and not pair["materials"] and not pair["proof"]
    (link,) = pair["sources"]
    assert link["at"] == later.isoformat() and link["receivedAt"] == NOW.isoformat()
    assert not link["retained"] and "сохранить" in pair["reason"]
    saved["region"] = "Москва"
    (federal,) = find(state, at=later)["sources"]
    assert not federal["receivedAt"]


def test_product_header_is_retained_when_it_is_part_of_main(monkeypatch):
    report, _ = scan(
        monkeypatch,
        "<main><header><h1>Страница</h1><p>Условия размещения депозита для ИП</p></header></main>",
    )
    assert not report["failed"] and len(report["officialPages"]) == 1


def test_diagnostic_preserves_why_the_bank_refused_and_deduplicates_only_identical_failures(
    monkeypatch,
):
    report, _ = scan(monkeypatch, EMPTY, "<html>Доступ ограничен</html>")
    visit = report["attempts"][0]
    assert "нет доступного текста" in visit["reason"]
    assert "ограничил доступ" in visit["reason"]
    assert observations.failure_cause(visit) == "access"
    market.save_check("fora", dict(report, captureId="one", date=store.now()))
    pair = find(store.load(), bank="fora", at=datetime.now(store.TZ))
    assert pair["reason"] == "Сайт ограничил доступ."
    assert pair["sources"][0]["issue"]["code"] == "access"


@pytest.mark.parametrize("delta", [-96, -4, 0, 1])
@pytest.mark.parametrize("status", ["deferred", "error", "ok", "parse_error"])
def test_receipt_remembers_actual_copy_without_retaining_it_for_success_at_another_time(
    delta, status
):
    state = store.defaults({})
    saved = page(state, "Ставка по депозиту определяется индивидуально.")
    when = (NOW + timedelta(hours=delta)).isoformat()
    saved.update(first=when, last=when)
    check = dict(date=NOW.isoformat(), attempts=[source(state=status)])
    state["checks"]["alfa"] = check
    result = find(state)
    (link,) = result["sources"]
    assert result["complete"] == (delta == 0 and status == "ok")
    assert link["retained"] == (delta == 0 and status == "ok")
    assert link["receivedAt"] == (when if delta <= 0 else None)
    assert link["at"] == NOW.isoformat()
    if status in {"error", "parse_error"}:
        assert link["issue"]["hint"] and link["issue"]["label"]
    else:
        assert "issue" not in link
