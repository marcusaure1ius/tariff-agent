"""RKO website terms have a source location even with no HTML table."""

from dataclasses import replace
from decimal import Decimal

import pytest
from test_edition_placements import original, primary
from test_editions import observation

from app import site_packages
from qa import candidate, quality, site_candidate, site_fees


def item(service, *lines, line=1, plan="Демо"):
    return dict(service=service, plan=plan, line=line, lines=list(lines))


@pytest.mark.parametrize(
    "bank,panel", [(bank, panel) for (bank, _), panel in site_packages.PANELS.items()]
)
def test_each_declared_label_has_typed_numeric_positions(bank, panel):
    expected = {name for _, name, _, _ in panel.cells}
    assert set(site_fees.SCHEMAS[bank]) == expected
    assert all(site_fees.SCHEMAS[bank][service] for service in expected)


def test_all_three_ladder_lines_are_one_joint_published_condition():
    service = site_packages.TBANK.cells[2][1]
    lines = [
        "1,25% + 45 ₽ — до 100 000 ₽",
        "5% + 45 ₽ — до 300 000 ₽",
        "12% + 45 ₽ — от 300 000 ₽",
    ]
    rows = [item(service, *lines, line=2)]
    facts = site_fees.panel_facts("tbank", rows)
    assert [x.number for x in facts] == [
        Decimal("1.25"),
        45,
        100000,
        5,
        45,
        300000,
        12,
        45,
        300000,
    ]
    assert [x.unit for x in facts] == ["%", "₽", "₽"] * 3
    site_candidate.check_source(facts, ["Снятие", *lines])
    assert all(
        f.service == "other" and all(t in f.condition for t in lines) for f in facts
    )
    assert "Ступень 2 · порог до" in facts[5].condition
    assert "Ступень 3 · порог от" in facts[8].condition
    assert facts[4].anchor == "На сайте банка · строка 3 · число 2"
    assert len(set(f.mapping() for f in facts)) == 9
    assert not site_fees.panel_facts("tbank", [item(service, *lines[:2])])
    assert not site_fees.panel_facts("tochka", rows)
    assert not site_fees.panel_facts("tbank", rows + [item("Другое", "8%")])


def test_step_is_distinct_from_fee_even_when_numbers_match():
    row = item(
        "Снятие наличных",
        "До 100 000 ₽ в месяц бесплатно",
        "Свыше — 500 ₽ за каждые 500 ₽",
    )
    limit, charge, step = site_fees.panel_facts("tochka", [row])
    assert (limit.number, charge.number, step.number) == (100000, 500, 500)
    assert charge.anchor != step.anchor and "Шаг" in step.condition
    assert all(x.service == "withdraw" and x.unit == "₽" for x in (limit, charge, step))
    assert not site_fees.panel_facts("tochka", [dict(row, lines=row["lines"][:1])])


def test_minimum_is_not_a_percentage_and_zero_is_preserved():
    rows = [
        item("Обслуживание", "0 ₽/мес"),
        item("Пополнение наличными", "0,55%", "мин. 450 ₽", line=2),
        item(
            "Рублёвые платежи", "25 бесплатных платежей", "25 ₽ за последующие", line=4
        ),
    ]
    fee, share, minimum, count, price = site_fees.panel_facts("raif", rows)
    assert fee.number == 0 and fee.unit == "₽/мес."
    assert (share.number, share.unit) == (Decimal("0.55"), "%")
    assert (minimum.number, minimum.unit) == (450, "₽")
    assert "Минимальная комиссия" in minimum.condition
    assert (
        count.unit == "шт."
        and price.unit == "₽/платёж"
        and count.number == price.number
    )
    invalid = item("Рублёвые платежи", "2,5 бесплатных платежей", "25 ₽ за последующие")
    assert not site_fees.panel_facts("raif", [*rows, invalid])


def example(root, body, url):
    html = (
        "<main><h1>Тарифы для бизнеса</h1>"
        + "".join("<p>" + s + "</p>" for s in body.splitlines())
        + "</main>"
    )
    return primary(original(root, "html", url, html.encode()))


@pytest.fixture
def synthetic(monkeypatch):
    (url,) = [link for bank, link in site_packages.PANELS if bank == "tochka"]
    panel = site_packages.Panel(
        "Тарифы", "Снятие наличных", (("Демо", "Платежи ИП и юрлицам", 1, 2),), ""
    )
    text = (
        "Тарифы\n17 платежей в месяц бесплатно\nДалее 30 ₽ за каждый\nСнятие наличных"
    )
    fingerprint, _ = site_packages.layout(panel, text)
    panel = replace(panel, fingerprint=fingerprint)
    monkeypatch.setitem(site_packages.PANELS, ("tochka", url), panel)
    return url, text


def test_whole_original_is_read_without_a_tariff_decision(tmp_path, synthetic):
    url, body = synthetic
    old = example(tmp_path, body, url)
    new = example(tmp_path, body.replace("30 ₽", "42 ₽"), url)

    def read(ref):
        return candidate.infer(observation(ref, bank="tochka"), tmp_path).facts

    for ref, price in [(old, 30), (new, 42)]:
        fees = read(ref)
        assert [(f.service, f.unit, f.number) for f in fees] == [
            ("limit", "шт./мес.", 17),
            ("payment", "₽/платёж", price),
        ]
        assert all(
            not f.auto and not f.start and not f.end and f.plan == "Демо" for f in fees
        )
        assert all("17 платежей в месяц бесплатно" in f.condition for f in fees)
    assert not candidate.infer(
        quality.Observation(
            id="pair", bank="tochka", kind="pair", product="rko", materials=[old, new]
        ),
        tmp_path,
    ).changes
    assert not read(example(tmp_path, body, url + "old"))
    assert not candidate.infer(observation(old, bank="sber"), tmp_path).facts
    assert not candidate.infer(
        observation(old, bank="tochka", product="deposit"), tmp_path
    ).facts


@pytest.mark.parametrize("count", ["12,5", "2.25", "3,00"])
def test_fractional_count_produces_no_text_alert_or_numbers(tmp_path, synthetic, count):
    url, body = synthetic
    changed = body.replace("17 платежей", count + " платежей")
    assert not site_packages.edits("tochka", url, body, changed)
    ref = example(tmp_path, changed, url)
    assert not candidate.infer(observation(ref, bank="tochka"), tmp_path).facts


@pytest.mark.parametrize(
    "corruption", ["от 30 ₽", "30 ₽*", "30 ₽ в месяц", "только 30 ₽", "[…]", "−30 ₽"]
)
def test_changed_qualifier_prevents_entire_panel(tmp_path, synthetic, corruption):
    url, body = synthetic
    ref = example(tmp_path, body.replace("30 ₽", corruption), url)
    assert not candidate.infer(observation(ref, bank="tochka"), tmp_path).facts
