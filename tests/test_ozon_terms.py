"""Constructed examples, without the bank PDF or live requests."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app import ozon_terms as oz
from app import placement_data, placement_notices, resolution, sources
from app.source_map import OZON_BOOK
from qa import ozon_replay

NOW = datetime.fromisoformat("2026-12-31T12:00:00+03:00")


def test_same_book_still_feeds_rko_and_no_additional_visit():
    inv = sources.inventory({}, "ozon")
    [slot] = [item for item in inv if item["url"] == OZON_BOOK]
    assert slot["kind"] == "file" and set(slot["directions"]) == {"deposit", "savings"}
    assert sources.DIRECT["ozon"] == OZON_BOOK
    file = dict(bank="ozon", url=OZON_BOOK, kind="pdf")
    assert sources.shared_rko("ozon", OZON_BOOK)
    assert not sources.placement_only(file)
    assert resolution.source_type(file) == "book"
    for product in ("deposit", "savings", "rko", "tax", "overnight"):
        rows = placement_data.source_list({}, "ozon", product, {}, now=NOW)
        found = sum(row["url"] == OZON_BOOK for row in rows)
        assert found == int(product in ("deposit", "savings", "rko"))
    assert not sources.placement_topics("ozon", OZON_BOOK + "-retail")
    assert not sources.placement_topics("sber", OZON_BOOK)


def test_all_twenty_have_a_deposit_address_but_no_automatic_status():
    view = placement_data.coverage({"docs": []}, at=NOW)
    targets = [x for x in view["items"] if x["product"] == "deposit"]
    assert len(targets) == 20
    assert all(
        x["sources"]
        and not x["complete"]
        and not x["comparable"]
        and not x.get("notice")
        for x in targets
    )


@pytest.fixture
def grid():
    left = ["grid"] * 82
    right = ["grid"] * 91
    left[5:7] = ["Накопительный счёт", "в рублях РФ"]
    left[15] = "применяется с 31.07.2026"
    left[16] = " ".join(["4,3 % годовых"] * 4)
    left[22:24] = ["Счёт «Доход от", "поступлений»"]
    left[34] = " ".join(["87 % годовых"] * 4)
    left[42:44] = ["Депозит", "в рублях РФ"]
    left[52] = right[31] = "применяется с 05.08.2026"
    right[28:30] = ["Опции (функционала)", "досрочного закрытия"]
    right[80:82] = ["Размер процентной ставки при", "досрочном закрытии Депозита"]
    right[82] = " ".join(["0,02 % годовых"] * 4)
    right[85:87] = ["Минимальная", "сумма Депозита"]
    right[87] = " ".join(["1 000 ₽"] * 4)

    def table(base):
        return [
            f"{a} – {b - 1} дней – {i + base},70%"
            for i, (a, b) in enumerate(zip(oz.TERMS, oz.TERMS[1:], strict=False))
        ]

    left[53:77] = table(4)[:6] * 4
    right[1:25] = table(4)[6:] * 4
    right[1] = "с учётом капитализации процентов " + right[1]
    right[32:80] = table(3) * 4
    return left, right


def test_rates_are_independent_of_adjacent_offers(grid):
    left, right = grid
    assert oz.savings(left)["nominal"] == "4,3"
    values = oz.deposit(left, right)
    assert values["minimumRub"] == 1000
    assert values["onClosure"] == "0,02"
    assert values["termBands"][0] == dict(
        first=3, last=30, standard="4,70", withOption="3,70"
    )
    assert values["termBands"][6] == dict(
        first=181, last=210, standard="10,70", withOption="9,70"
    )
    assert values["termBands"][-1] == dict(
        first=331, last=364, standard="15,70", withOption="14,70"
    )
    assert "87" not in str(values)


@pytest.mark.parametrize(
    "page,index",
    [
        (0, 42),
        (0, 43),
        (0, 52),
        (0, 53),
        (0, 59),
        (0, 76),
        (1, 1),
        (1, 11),
        (1, 24),
        (1, 29),
        (1, 31),
        (1, 32),
        (1, 77),
        (1, 79),
        (1, 80),
        (1, 82),
        (1, 87),
    ],
)
def test_one_changed_heading_date_row_or_column_rejects_join(grid, page, index):
    grid[page][index] = "неполное условие"
    with pytest.raises(ValueError):
        oz.deposit(*grid)


@pytest.mark.parametrize("rate", ["-5", "129,9", "9 7", "4.2", "7,88%", "?"])
def test_invalid_unit_or_ambiguous_price(grid, rate):
    left, _ = grid
    left[16] = " ".join([rate + " % годовых"] * 4)
    with pytest.raises(ValueError):
        oz.savings(left)


def test_conflicting_prices_or_missing_package(grid):
    left, right = grid
    left[16] = left[16].replace("4,3", "3,4", 1)
    with pytest.raises(ValueError):
        oz.savings(left)
    right[43] = right[43].replace("14,70", "11,10")
    with pytest.raises(ValueError):
        oz.deposit(left, right)


def material(grid):
    pages = {
        1: ["head", "published"],
        10: ["notes"] * 30,
        11: ["header", "packages", " ".join(oz.PLANS)],
        14: grid[0],
        15: grid[1],
    }
    blocks = {f"Стр. {k}": "\n".join(v) for k, v in pages.items()}
    return SimpleNamespace(
        bank="ozon",
        kind="book",
        topics=("deposit", "savings"),
        url=OZON_BOOK,
        item={"active": True},
        blocks=blocks,
        last=NOW.isoformat(),
        current_at=lambda url, at: url == OZON_BOOK and at == NOW,
        evidence=lambda loc, quote: dict(loc=loc, quote=quote),
    )


@pytest.mark.parametrize("product", ["deposit", "savings"])
def test_shared_book_is_reference_only_and_requires_original(
    monkeypatch, grid, product
):
    m = material(grid)

    def run(*items):
        return placement_notices.notice(
            "ozon", product, items, NOW, check={"key": "ozon"}
        )

    assert not run(m)
    monkeypatch.setattr(oz, "original", lambda *a: b"verified")
    info = run(m)
    assert info["program"] == "ozon-" + product
    assert all("87 %" not in p["quote"] for p in info["proof"])
    assert not run(m, m)
    assert not oz.notice(product, m, {"key": "sber"}, NOW)
    assert not run()
    m.last = "2026-12-26T11:00:00+03:00"
    assert not run(m)
    m.last = NOW.isoformat()
    m.blocks["Стр. 11"] = "New order"
    assert not run(m)
    m.item["active"] = False
    assert not run(m)


def test_wrong_original(tmp_path):
    (tmp_path / oz.DOCUMENT[0]).write_bytes(b"not a bank pdf")
    with pytest.raises(ValueError):
        ozon_replay.run(tmp_path)
