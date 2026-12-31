"""Synthetic adjacent product tabs. No rates copied from the bank."""

import hashlib
import json
from datetime import timedelta

import pytest
from bs4 import BeautifulSoup
from test_placement_data import NOW, find, page, snapshot_for_notices

from app import official_pages, placements, sources
from app import tochka_grid as grid
from app.savings import Scenario

PROFILE = dict(url=grid.URL, kind="page")


def document(automatic="7.25"):
    labels, rows, cells = [], [], []
    for i, (code, name, bands) in enumerate(grid.TABS):
        style = ' class="r_active"' if not i else ""
        labels.append(f'<a data-at="tab" role="tab"{style}>{name}</a>')
        item = dict(productType=code, name=name, rates=[])
        for j, (start, end) in enumerate(bands):
            rate = automatic if i == 2 else f"{12 - i}.{j + 1:02d}"
            item["rates"].append(dict(rate=rate, dayFrom=start, dayTo=end))
            cell = '<p class="m_hideRateItem">' if i else "<p>"
            cells.extend(
                [
                    cell + grid.term((start, end)) + "</p>",
                    cell + rate.replace(".", ",") + "%</p>",
                ]
            )
        rows.append(item)
    data = json.dumps(
        dict(products=rows, rates=rows), separators=(",", ":"), ensure_ascii=False
    )
    frame = json.dumps([1, "0:" + data], separators=(",", ":"), ensure_ascii=False)
    return (
        '<div data-at="rates"><div data-at="rate-tabs">' + " ".join(labels) + "</div>"
        '<div data-at="rate-content"><div data-at="rates-table">'
        f'<div data-at="rates-table-header"><p>{grid.HEAD}</p><p>{grid.COLUMN}</p></div>'
        '<div data-at="rates-table-body">' + "".join(cells) + "</div>"
        f"</div></div></div><p>{grid.NEXT}</p>"
        f"<script>self.__next_f.push({frame})</script>"
    )


def source_text(monkeypatch, automatic="7.25"):
    # Pin a self-contained test context in place of the public copy.
    parts = [
        "Депозиты и овернайты для бизнеса",
        "Расчёт предварительный. Тестовая ставка из калькулятора 19,99%.",
        "В Точка Банке есть два вида депозитов.",
        "Срок депозита для бизнеса в примере.",
        "Размещать деньги на депозитах для бизнеса в примере.",
        "В обоих случаях открыть вклад можно в приложении.",
        "Депозиты для бизнеса похожи на тренировочный пример.",
        "В Точка Банке депозиты можно открыть в рублях.",
    ]
    block = [
        grid.INTRO,
        *[f"Условия депозита {n}" for n in range(1, 18)],
        grid.HEAD,
        grid.COLUMN,
    ]
    context = "\n".join([*parts[:2], *block, grid.NEXT, *parts[2:]])
    monkeypatch.setattr(grid, "CONTEXT", hashlib.sha256(context.encode()).hexdigest())
    doc = official_pages.sample(document(automatic), PROFILE, grid.URL)
    table = doc["text"].splitlines()
    return "\n".join(
        [*parts[:2], *block, *table[table.index(grid.COLUMN) + 1 :], *parts[2:]]
    )


def compare(s, **values):
    args = dict(product="deposit", start=NOW.date(), amount=500000, days=14)
    scenario = Scenario(**(args | values))
    return placements.comparison(
        s, placements.Comparison(scenario=scenario, banks=["tochka"]), NOW
    )


def test_every_tab_is_checked_against_both_embedded_components():
    html = document()
    s = BeautifulSoup(html, "html.parser")
    assert len(grid.table(s)) == 24
    for i, cell in enumerate(s.select('[data-at="rates-table-body"] p')):
        value = cell.string
        cell.string = "22,15%" if i % 2 else "3"
        assert not grid.table(s)
        cell.string = value
    assert grid.table(s)
    for i in (1, 2):
        # Even if both hidden components agree, the corresponding visible cell must agree too.
        invalid = html.replace("11.03", "11.04", i)
        assert not grid.table(BeautifulSoup(invalid, "html.parser"))
    assert not grid.table(BeautifulSoup(html + html, "html.parser"))


@pytest.mark.parametrize(
    "old,new",
    [
        ("12,02%", "12,22%"),
        ("11,02%", "12,02%"),
        ("7,25%", "0,00%"),
        ("2–13", "1–13"),
        ("r_active", "r_idle"),
        ("Универсальный+", "Срочный"),
        ("m_hideRateItem", "display"),
        ("<p>12,01%", '<p style="display:none">12,01%'),
        ("<p>12,01%", "<p><b>12,01%</b>"),
        (grid.COLUMN, "Ставка"),
        ('\\"rate\\":', '\\"rate\\":\\"10.00\\",\\"rate\\":'),
        ('\\"dayFrom\\":1,', '\\"dayFrom\\":true,'),
        ('\\"dayTo\\":44', '\\"dayTo\\":43'),
        ('\\"dayTo\\":44', '\\"dayTo\\":44,\\"promo\\":true'),
        ('\\"products\\":', '\\"rates\\":'),
        ("self.__next_f.push(", "ignored("),
        ('"0:', '"0:invalid\\"productType\\"'),
    ],
)
def test_invalid_rows_never_get_product_boundaries(old, new):
    html = document()
    assert old in html
    data = official_pages.sample(html.replace(old, new, 1), PROFILE, grid.URL)
    assert data is not None and grid.MARK not in data["text"]


def test_no_marker_can_be_supplied_by_the_bank_or_a_redirect():
    html = f"<p>{grid.MARK}Универсальный</p>" + document()
    for url in (grid.URL, grid.URL + "other/"):
        data = official_pages.sample(html, PROFILE, url)
        assert grid.MARK not in data["text"]
    text = official_pages.sample(document(), PROFILE, grid.URL)["text"]
    assert (
        text.count(grid.MARK) == 3
        and "productType" not in text
        and "script" not in text
    )
    assert grid.annotate([grid.HEAD], ["1", "3%"]) == [grid.HEAD]
    assert not grid.read(grid.HEAD)


@pytest.mark.parametrize(
    "extra",
    [
        "Для физлиц",
        "для нерезидентов",
        "Архивные условия",
        "Промоставка",
        "Условия акции",
        grid.INTRO,
        grid.NEXT,
        grid.MARK + "Вклад",
        grid.COLUMN,
    ],
)
def test_reject_ambiguous_context(monkeypatch, extra):
    text = source_text(monkeypatch)
    assert grid.read(text)
    assert not grid.read(text + "\n" + extra)
    assert not grid.read(text.replace("Условия депозита 5", "Только новым клиентам"))
    assert not grid.read(text.replace("11,03%", "0%"))
    assert not grid.read(
        text.replace(grid.MARK + "Универсальный+", grid.MARK + "Универсальный")
    )
    assert not grid.read(text.replace("2–13", "1–13"))


def test_a_scriptless_second_capture_only_preserves_the_identical_whole_page(
    monkeypatch,
):
    text = source_text(monkeypatch)
    prev = dict(PROFILE, source=grid.URL, text=text)
    stripped = "\n".join(s for s in text.splitlines() if not s.startswith(grid.MARK))
    new = dict(prev, text=stripped)
    assert official_pages.capture_page(prev, new, PROFILE, "<html>") is prev
    assert official_pages.capture_page(prev, new, PROFILE, document()) is new
    for change in (
        dict(region="Омск"),
        dict(clipped=True),
        dict(text=stripped.replace("11,03%", "10,05%")),
        dict(url=grid.URL + "other/"),
    ):
        candidate = new | change
        assert (
            official_pages.capture_page(prev, candidate, PROFILE, "<html>") is candidate
        )


def test_coverage_and_scenario_do_not_promote_preliminary_terms(monkeypatch):
    s = snapshot_for_notices()
    text = source_text(monkeypatch)
    page(s, text, bank="tochka")
    links = [i for i in sources.inventory(s, "tochka") if i["url"] == grid.URL]
    assert len(links) == 1 and links[0]["directions"] == ["deposit", "overnight"]
    row = find(s, bank="tochka")
    assert not row["complete"] and not row["comparable"] and not row["terms"]
    item = row["notice"]
    assert len(item["termTable"]) == 6 and "termSelection" not in item
    assert not (item.keys() & {"rate", "income", "rank"})
    assert all(
        v["quote"] in text and grid.MARK not in v["quote"] for v in item["proof"]
    )
    assert item["termTable"][0] == dict(
        start=1, end=1, standard="12,01%", flexible=None
    )
    assert item["termTable"][-1] == dict(
        start=180, end=365, standard="12,06%", flexible="11,05%"
    )
    comp = compare(s)
    assert not comp["rows"] and not comp["groups"] and not comp["compared"]
    assert comp["notices"][0]["termSelection"]["row"] == 2
    for change in (dict(start=NOW.date() - timedelta(days=1)), dict(currency="USD")):
        assert not compare(s, **change)["notices"]


@pytest.mark.parametrize(
    "amount,days,index",
    [
        (100000, 1, 0),
        (1000000000, 2, 1),
        (110000, 13, 1),
        (110000, 14, 2),
        (110000, 44, 2),
        (110000, 45, 3),
        (110000, 89, 3),
        (110000, 90, 4),
        (110000, 179, 4),
        (110000, 180, 5),
        (110000, 365, 5),
        (110000, 366, None),
        (99999, 14, None),
        (1000000001, 21, None),
    ],
)
def test_selector_never_interpolates(amount, days, index):
    sc = Scenario(product="deposit", start=NOW.date(), amount=amount, days=days)
    picked = grid.selection(sc)
    assert picked["row"] == index
    assert bool(picked["note"]) == (index in (0, None))


def test_no_ordinary_rates_selected_for_promo_or_early_exit(monkeypatch):
    s = snapshot_for_notices()
    page(s, source_text(monkeypatch), bank="tochka")
    for change in (dict(early=NOW.date() + timedelta(days=5)), dict(promo=True)):
        item = compare(s, **change)["notices"][0]
        assert item["termSelection"]["row"] is None and item["termSelection"]["note"]


@pytest.mark.parametrize(
    "change", ["clipped", "scope", "old", "failed", "elsewhere", "duplicate", "corrupt"]
)
def test_only_one_identified_current_publication_counts(monkeypatch, change):
    s = snapshot_for_notices()
    text = source_text(monkeypatch)
    item = page(s, text, bank="tochka")
    if change == "clipped":
        item["clipped"] = True
    elif change == "scope":
        item["segment"] = "Персональный тариф"
    elif change == "old":
        item["first"] = item["last"] = (NOW - timedelta(days=9)).isoformat()
    elif change == "failed":
        next(a for a in s["checks"]["tochka"]["attempts"] if a["url"] == grid.URL)[
            "state"
        ] = "error"
    elif change == "elsewhere":
        item["url"] = grid.URL + "second/"
    elif change == "duplicate":
        page(s, text.replace("11,03%", "11,50%"), bank="tochka")
    else:
        item["hash"] = "d" * 64
    assert not compare(s)["notices"]


def test_overlapping_auto_publications_must_agree_and_remain_separate(monkeypatch):
    for rate, disagree in [("7.25", False), ("8.25", True)]:
        s = snapshot_for_notices()
        page(s, source_text(monkeypatch, rate), bank="tochka")
        comp = compare(s, product="overnight", days=1)
        assert not comp["rows"] and not comp["groups"]
        item = comp["notices"][0]
        assert "termTable" not in item and len(item["proof"]) == 4
        assert {p["url"] for p in item["proof"]} == {
            grid.URL,
            grid.URL + "avtomaticheskiy-overnight/",
        }
        assert bool(item.get("discrepancy")) == disagree
        if disagree:
            assert "%" not in item["summary"] and "расходятся" in item["title"]
        else:
            assert "7,25%" in item["summary"] and "Вручную" in item["summary"]
        assert compare(s)["notices"][0]["termTable"][0]["standard"] == "12,01%"
