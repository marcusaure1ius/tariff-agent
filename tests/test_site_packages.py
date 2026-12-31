"""Named package slots stay distinct when the number multiset is unchanged."""

from dataclasses import replace

import pytest

from app import (
    inbox,
    market,
    official_pages,
    page_alerts,
    site_packages,
    sources,
    store,
)
from app.fingerprints import digest

URL = "https://www.tbank.ru/business/tariffs/"
BEFORE = """Счёт для ИП
Условия
Старт
49 ₽
Стандарт
29 ₽
Снятие
1,5% до 400 000 ₽
5% от 400 000 ₽
Архив ссылок
Документы"""

SHAPE = [
    "Условия",
    "Старт",
    ["", " ₽"],
    "Стандарт",
    ["", " ₽"],
    "Снятие",
    ["", "% до ", " ₽"],
    ["", "% от ", " ₽"],
    "Архив ссылок",
]
PANEL = site_packages.Panel(
    "Условия",
    "Архив ссылок",
    (
        ("Старт", "Платёж", 2, 2),
        ("Стандарт", "Платёж", 4, 4),
        ("Стандарт", "Снятие", 6, 7),
    ),
    digest(SHAPE),
)
SWAP = BEFORE.replace("49 ₽", "29 ₽").replace("Стандарт\n29 ₽", "Стандарт\n49 ₽")


@pytest.fixture
def fixture(monkeypatch):
    monkeypatch.setitem(site_packages.PANELS, ("tbank", URL), PANEL)


def compare(after, before=BEFORE):
    return site_packages.edits("tbank", URL, before, after)


def test_registered_packages_have_distinct_adjacent_slots():
    assert len(site_packages.PANELS) == 3
    assert sum(len(panel.cells) for panel in site_packages.PANELS.values()) == 24
    for (bank, url), spec in site_packages.PANELS.items():
        assert url in sources.BANKS[bank][1]
        assert spec.start != spec.end and len(spec.fingerprint) == 64
        positions = [
            i for _, _, first, last in spec.cells for i in range(first, last + 1)
        ]
        assert positions == sorted(set(positions))
        assert len({(p, name) for p, name, _, _ in spec.cells}) == len(spec.cells)


def test_swapped_allowances_cannot_cancel_each_other(fixture):
    first, second = compare(SWAP)
    assert first == dict(
        plan="Старт", service="Платёж", before=["49 ₽"], after=["29 ₽"]
    )
    assert second == dict(
        plan="Стандарт", service="Платёж", before=["29 ₽"], after=["49 ₽"]
    )
    title, note = page_alerts.describe("tbank", URL, BEFORE, SWAP, complete=False)
    assert "Старт" in title and "Ещё 1 изменение." in note
    assert "49 ₽ → 29 ₽" in note
    assert not site_packages.edits("tbank", URL + "alt", BEFORE, SWAP)
    assert not site_packages.edits("sber", URL, BEFORE, SWAP)


def test_payment_with_tiers_returns_entire_unchanged_context(fixture):
    after = BEFORE.replace("1,5%", "2.15%").replace("Документы", "Сервис")
    [fee] = compare(after)
    assert fee["service"] == "Снятие"
    assert fee["before"] == ["1,5% до 400 000 ₽", "5% от 400 000 ₽"]
    assert fee["after"] == ["2.15% до 400 000 ₽", "5% от 400 000 ₽"]
    assert not compare(BEFORE.replace("1,5%", "1.50%"))
    assert not compare(BEFORE.replace("400 000", "400000"))
    assert not compare(BEFORE + "\nНовый баннер")


@pytest.mark.parametrize(
    "before,now",
    [
        ("Условия", "Условия\nУсловия"),
        ("Архив ссылок", "Архив ссылок\nАрхив ссылок"),
        ("Старт", "Старт*"),
        ("Стандарт", "Старт"),
        ("Снятие", "[…]\nСнятие"),
        ("Стандарт", "[…]"),
        ("29 ₽", "29 ₽ в месяц"),
        ("49 ₽", "49 ₽*"),
        ("29 ₽", "[] ₽"),
        ("29 ₽", "-49 ₽"),
        ("29 ₽", "1 50 ₽"),
        ("29 ₽", "49,005 ₽"),
        ("1,5%", "100%"),
        ("1,5%", "0,123%"),
        ("1,5%", "1,5% + 90 ₽"),
        ("1,5%", "по запросу"),
        ("5% от", "5% до"),
        ("Документы", "Условия акции"),
        ("Документы", "Для физических лиц"),
    ],
)
def test_unrecognised_context_suppresses_all_named_fees(fixture, before, now):
    altered = SWAP.replace(before, now)
    assert not compare(altered)
    assert not compare(BEFORE, altered)


def test_archive_and_inbox_share_the_same_revision_pair(fixture):
    store.initialize()
    for day, text in enumerate([BEFORE, SWAP, SWAP, BEFORE], 1):
        html = "<h1>Тарифы на РКО</h1>" + "".join(
            f"<p>{s}</p>" for s in text.splitlines()
        )
        page = official_pages.sample(html, dict(url=URL, kind="page"), URL)
        market.save_check(
            "tbank",
            dict(
                date=f"2026-12-0{day}T09:00:00+03:00",
                captureId=store.uid(),
                count=0,
                logs=[],
                attempts=[dict(url=URL, kind="page", state="ok")],
                officialPages=[page],
            ),
        )
    data = store.load()
    latest, middle, first = data["official_pages"]
    new, prior = inbox.common()
    assert new["page"] == latest["id"] and prior["page"] == middle["id"]
    detail = official_pages.details(middle, data["official_pages"])
    assert not detail["removed"] and not detail["added"]
    assert detail["packageChanges"] == compare(SWAP)
    current = detail["packageTerms"]
    baseline = official_pages.details(first, data["official_pages"])["packageTerms"]
    assert [(r["plan"], r["lines"]) for r in current[:2]] == [
        ("Старт", ["29 ₽"]),
        ("Стандарт", ["49 ₽"]),
    ]
    assert [r["lines"] for r in baseline[:2]] == [["49 ₽"], ["29 ₽"]]
    assert len(current) == len(baseline) == 3 and current[-1] == baseline[-1]
    assert len(current[-1]["lines"]) == 2
    assert not official_pages.details(
        dict(first, siteReceipt=None), data["official_pages"]
    )["packageTerms"]
    assert not official_pages.details(first, data["official_pages"])["packageChanges"]
    assert not data["history"] and not data["docs"] and not data["news"]
    assert not site_packages.same_scope(dict(first, siteReceipt=None), middle)
    assert not site_packages.same_scope(dict(first, series="other"), middle)
    assert not site_packages.same_scope(dict(first, source=URL + "/"), middle)


def test_cited_lines_survive_omitted_banner_and_updated_title(fixture):
    text = "Банк\n[…]\n" + BEFORE
    page = dict(source=URL, url=URL, title="О бизнесе", clipped=True)
    rows = site_packages.published("tbank", page, text)
    assert [r["line"] for r in rows] == [6, 8, 10]
    for r in rows:
        i = r["line"] - 1
        assert text.split("\n")[i : i + len(r["lines"])] == r["lines"]
    for override in [
        dict(source=URL + "other"),
        dict(url=URL + "other"),
        dict(title="Для физических лиц"),
        dict(title=""),
    ]:
        assert not site_packages.published("tbank", page | override, text)
    assert not site_packages.published("raif", page, text)
    for invalid in [
        text.replace("49 ₽", "от 49 ₽"),
        text.replace("Старт", "[…]"),
        text.replace("Банк", "Архивные условия"),
        text.replace("Банк", "Банк\u2028"),
        text + "\nУсловия",
    ]:
        assert not site_packages.published("tbank", page, invalid)


def test_unbalanced_thresholds_and_zero_steps(monkeypatch):
    ladder = replace(
        PANEL,
        cells=(("Пакет", "Снятие", 1, 3),),
        fingerprint=digest(
            [
                "Условия",
                ["", "% + ", " ₽ до ", " ₽"],
                ["", "% + ", " ₽ до ", " ₽"],
                ["", "% + ", " ₽ от ", " ₽"],
                "Архив ссылок",
            ]
        ),
    )
    monkeypatch.setattr(site_packages, "TBANK", ladder)
    body = "Условия\n1% + 9 ₽ до 100 ₽\n2% + 40 ₽ до 200 ₽\n5% + 40 ₽ от 200 ₽\nАрхив ссылок"
    assert site_packages.read(ladder, body)
    assert not site_packages.read(ladder, body.replace("100 ₽", "300 ₽"))
    assert not site_packages.read(ladder, body.replace("от 200", "от 250"))
    assert not site_packages.read(ladder, body.replace("до 100", "до 0"))
    step = replace(
        ladder,
        cells=(("Пакет", "Внесение", 1, 1),),
        fingerprint=digest(
            ["Условия", ["до ", " ₽, затем ", " ₽ за ", " ₽"], "Архив ссылок"]
        ),
    )
    monkeypatch.setattr(site_packages, "TOCHKA", step)
    original = "Условия\nдо 1 000 ₽, затем 9 ₽ за 100 ₽\nАрхив ссылок"
    assert site_packages.read(step, original)
    assert not site_packages.read(step, original.replace("за 100", "за 0"))
