"""Read complete public deposit originals through the same offline entry as grouped cases."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_deposit_grid import BOOK, CATALOG, DETAIL, PROMO
from test_edition_placements import original, primary
from test_editions import DAY, observation
from test_tochka_grid import document, source_text

from app import deposit_grid, tochka_grid, ubrr_history
from qa import candidate, editions, quality


def lines(s):
    return "".join(f"<p>{line}</p>" for line in s.splitlines())


def page(root, url, text, day=DAY):
    return original(
        root, "html", url, ("<main>" + lines(text) + "</main>").encode(), day=day
    )


def values(root, ref, *companions, bank="ubrr", product="deposit"):
    return candidate.infer(
        observation(primary(ref, *companions), bank, product), root
    ).facts


def test_associate_every_quote_with_period_and_amount(tmp_path):
    ref = page(tmp_path, ubrr_history.DETAIL, DETAIL)
    catalog = page(tmp_path, ubrr_history.CATALOG, CATALOG + "\n" + PROMO)
    result = values(tmp_path, ref, catalog)
    assert len(result) == 15
    assert {f.plan for f in result} == {"айДепозит"}
    for index, f in enumerate(result):
        row, col = divmod(index, 5)
        item = DETAIL.splitlines()[-4 + row].split()
        interval = item[0].replace("-", "–")
        assert f.number == Decimal(item[2 + col].strip("%").replace(",", "."))
        assert f.unit == "% годовых"
        assert f"срок {interval} дн. · {deposit_grid.HEADERS[col]} ₽" in f.condition
        assert not f.auto and f.start is f.end is None
        assert f.anchor == ref.digest[:12] + " · На сайте банка"
    assert not values(tmp_path, catalog, ref)
    assert not values(tmp_path, ref)
    assert not values(tmp_path, ref, catalog, product="savings")
    assert not values(tmp_path, ref, catalog, bank="tochka")
    older = catalog.model_copy(update=dict(observed=DAY - timedelta(days=1)))
    assert not values(tmp_path, ref, older)
    other = catalog.model_copy(update=dict(url=tochka_grid.URL))
    assert not values(tmp_path, ref, other)


@pytest.mark.parametrize(
    "before,after",
    [
        ("4-7 дней", "5-7 дней"),
        ("8-180 дней", "7-180 дней"),
        ("8-180 дней", "8-179 дней"),
        ("8,70%", ""),
        ("9,70%", "9,90%"),
        ("Ваши деньги застрахованы государством", ""),
        ("1-10 млн", "1-11 млн"),
    ],
)
def test_broken_grid_or_inconsistent_limit_is_not_an_offer(tmp_path, before, after):
    ref = page(tmp_path, ubrr_history.DETAIL, DETAIL.replace(before, after))
    catalog = page(tmp_path, ubrr_history.CATALOG, CATALOG)
    assert not values(tmp_path, ref, catalog)


def test_bound_campaign_to_book_not_product_or_opening_window(tmp_path, monkeypatch):
    ref = original(tmp_path, "document", deposit_grid.PROMOTION, b"pinned")
    catalog = page(tmp_path, ubrr_history.CATALOG, CATALOG + "\n" + PROMO)
    detail = page(tmp_path, ubrr_history.DETAIL, DETAIL)
    monkeypatch.setattr(deposit_grid, "PROMO_HASH", ref.digest)
    monkeypatch.setattr(
        editions, "document", lambda raw: editions.Pages("pdf", {"Стр. 1": BOOK}, {})
    )
    [campaign] = values(tmp_path, ref, catalog, detail)
    assert campaign.anchor == ref.digest[:12] + " · Стр. 1"
    assert campaign.plan == "Свои в прибыли" and campaign.number == Decimal("12.65")
    assert campaign.start == date(2026, 12, 1) and campaign.end == date(2027, 1, 15)
    assert not campaign.auto and "по приглашению" in campaign.condition
    assert "по 30.12.2026" in campaign.condition
    assert not values(tmp_path, ref, detail)
    assert values(tmp_path, detail, catalog, ref) == values(tmp_path, detail, catalog)
    other = original(tmp_path, "document", deposit_grid.PROMOTION, b"new")
    assert not values(tmp_path, other, catalog)
    expired = dict(observed=date(2027, 1, 16))
    assert not values(
        tmp_path, ref.model_copy(update=expired), catalog.model_copy(update=expired)
    )
    monkeypatch.setattr(
        editions,
        "document",
        lambda raw: editions.Pages(
            "pdf", {"Стр. 1": BOOK.replace("12,65", "12,77")}, {}
        ),
    )
    assert not values(tmp_path, ref, catalog)


def tabs(monkeypatch, automatic="7.25"):
    text = source_text(monkeypatch, automatic)
    left, right = text.split(tochka_grid.HEAD + "\n" + tochka_grid.COLUMN + "\n")
    end = right.split(tochka_grid.NEXT + "\n")[1]
    html = document(automatic).replace(
        'data-at="rate-tabs"', 'data-at="rate-tabs" aria-hidden="true"'
    )
    return lines(left) + html + lines(end)


def test_tabs_are_independent_of_auto_overnight_and_example(tmp_path, monkeypatch):
    def compare_sample(automatic):
        ref = original(
            tmp_path, "html", tochka_grid.URL, tabs(monkeypatch, automatic).encode()
        )
        result = values(tmp_path, ref, bank="tochka")
        assert not values(tmp_path, ref, bank="tochka", product="overnight")
        assert len(result) == 11
        assert all(not f.auto and f.start is f.end is None for f in result)
        assert all(f.anchor.startswith(ref.digest[:12] + " · ") for f in result)
        return {(f.plan, f.condition.split(" · ")[1]): f.number for f in result}

    expected = {}
    for number, (_, name, bands) in enumerate(tochka_grid.TABS[:2]):
        for j, band in enumerate(bands):
            expected[(name, "срок " + tochka_grid.term(band) + " дн.")] = (
                Decimal(12 - number) + Decimal(j + 1) / 100
            )
    assert compare_sample("7.25") == expected == compare_sample("8.10")


@pytest.mark.parametrize(
    "before,after",
    [
        ("12,01%", "12,02%"),
        ("12.01", "12.02"),
        ("UNIVERSAL_PLUS", "AUTOOVERNIGHT"),
        ("Срок депозита для бизнеса", "Условия акции"),
    ],
)
def test_conflicting_components_are_not_joined(tmp_path, monkeypatch, before, after):
    text = tabs(monkeypatch)
    assert before in text
    ref = original(
        tmp_path, "html", tochka_grid.URL, text.replace(before, after, 1).encode()
    )
    assert not values(tmp_path, ref, bank="tochka")


def test_new_rate_on_the_site_is_not_an_effective_change(tmp_path):
    catalog = page(tmp_path, ubrr_history.CATALOG, CATALOG)
    old = page(tmp_path, ubrr_history.DETAIL, DETAIL)
    new = page(
        tmp_path,
        ubrr_history.DETAIL,
        DETAIL.replace("8,70%", "8,72%"),
        DAY + timedelta(days=1),
    )
    fresh = catalog.model_copy(update=dict(observed=new.observed))
    assert (
        values(tmp_path, old, catalog)[12].number
        != values(tmp_path, new, fresh)[12].number
    )
    obs = quality.Observation(
        id="two",
        bank="ubrr",
        kind="pair",
        product="deposit",
        materials=[primary(old, catalog), primary(new, fresh)],
    )
    assert not candidate.infer(obs, tmp_path).changes
