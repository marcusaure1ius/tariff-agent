from datetime import date

from app import assistant, briefing, catalog, catalog_scan, market, store
from app.product_catalog import family, indexed_pages, matrix

TODAY = date(2026, 12, 14)
MAP = catalog_scan.MAPS["sber"]
URL = "https://www.sberbank.ru/ru/s_m_business/nbs/ausn"


def test_public_business_pages_only():
    html = f"""
    <section><h3>Переход на АУСН</h3><a href="{URL.replace("https:", "http:")}?utm_source=x#offer">Бесплатно</a></section>
    <a href="{URL}">АУСН</a>
    <a href="http://www.sberbank.ru.example.org/ru/s_m_business/cards">Карты</a>
    <a href="https://user@www.sberbank.ru/ru/s_m_business/cards">Карты</a>
    <a href="/ru/person/cards">Виртуальная карта</a>
    <a href="/ru/s_m_business/franchises/a">Кофейня</a>
    <a href="/ru/s_m_business/nbs/file.pdf">Скачать</a>"""
    result = catalog_scan.links("sber", html, MAP)
    assert list(result) == [URL]
    assert result[URL]["title"] == "Переход на АУСН"


def test_pages_and_bank_comparison(monkeypatch):
    for title in (
        "АУСН",
        "Бухгалтерия для АвтоУСН",
        "Автоматизированная упрощённая система налогообложения",
    ):
        assert family(title) == "ausn"
    assert family("Бухгалтерия для УСН") == "book"
    assert family("Номинальный расчётный счёт") == "nominal"
    assert family("Расчётный счёт") == "account"
    assert all(family(t) for b in ("alfa", "sber") for _, t in indexed_pages(b))
    s = store.defaults({"checks": {"alfa": {}, "sber": {}}})
    s["products"].append(
        dict(
            id="a",
            bank="sber",
            url=URL,
            title="АУСН",
            source=MAP,
            seen=TODAY.isoformat(),
        )
    )
    rows = matrix(s, TODAY)
    cells = {r["key"]: r["cells"] for r in rows}
    assert cells["nominal"]["alfa"][0]["url"].endswith("/sme/rko/nomschet/")
    assert cells["nominal"]["sber"][0]["segments"] == ["ЮЛ"]
    assert cells["nominal"]["alfa"][0]["segments"] == ["ИП", "ЮЛ"]
    for b in ("alfa", "sber"):
        assert len(cells["ausn"][b]) == 1
        assert cells["ausn"][b][0]["segments"] == ["ИП", "ЮЛ"]
    assert cells["ausn"]["sber"][0]["kind"] == "catalog"
    assert cells["ausn"]["alfa"][0]["url"].endswith("/sme/abp/services/aysn/")
    raw = list(catalog.products(s, rows))
    assert raw[0]["analog"] and not raw[0]["gap"]
    assert sum(r["url"] == URL for r in raw) == 1
    assert any("qr" in r["families"] and "sbp" in r["families"] for r in raw)
    assert len(s["products"]) == 1 and not s["events"]
    monkeypatch.setattr(store, "now", lambda: "2026-12-14T16:00:00+03:00")
    answer = assistant.product_answer(
        "Сравни продукт «Номинальный счёт» в Сбере и Альфа-Банке", s
    )
    assert [r["bank"] for r in answer["refs"]] == ["alfa", "sber"]


def test_catalog_baseline_and_blocked_refresh(monkeypatch):
    class Stub:
        blocked = False

        def visit(self, url):
            if self.blocked:
                raise ValueError("Chromium HTTP 403")
            return f'<a href="{URL}">АУСН</a>', url, []

    stub = Stub()
    s = store.defaults({})
    monkeypatch.setattr(catalog_scan, "HUBS", {"sber": ()})
    for i in range(3):
        stub.blocked = i == 2
        scan = catalog_scan.collect("sber", stub)
        items = scan.pop("products")
        for item in items:
            item["collector"] = "catalog"
        scan["date"] = f"2026-12-{12 + i}"
        market.merge_products(s, "sber", scan, items, announce=bool(i))
    assert scan["failed"] == [MAP]
    assert len(s["products"]) == 1 and not s["events"]
    assert s["products"][0]["misses"] == 0
    assert s["products"][0]["seen"] == "2026-12-13"
    assert not briefing.build(s, TODAY)["highlights"]
