"""A date for reserve transfers is not an effective date for interest."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from test_business_balances import page
from test_placements import NOW, book

from app import bspb_rules as b
from app import official_pages, placement_terms, sources
from app.savings import Scenario, calculate


def projection(
    rows, *, visible="", url=b.REGISTER, tab_name="Правила и условия", raw=False
):
    tab = dict(
        name=tab_name,
        page_tab=dict(
            url="rules",
            contentSections=[
                {"__component": "sections.document-list-section", "list": rows}
            ],
        ),
    )
    state = {
        "props": {
            "pageProps": {"collectionData": {"contentSections": [dict(tabs=[tab])]}}
        }
    }
    html = (
        "<html><body><main><h1>Тарифы РКО для бизнеса</h1><p>Стоимость обслуживания</p>"
        f'<p>{visible}</p></main><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(state, ensure_ascii=False)
        + "</script></body></html>"
    )
    if raw:
        return html
    return official_pages.sample(html, dict(kind="terms", url=b.REGISTER), url)["text"]


def entry(**values):
    return (
        dict(
            label=b.LABEL + " ",
            status="ACTIVE",
            url=None,
            startDate="2026-11-05",
            endDate=None,
            file={"url": b.RULES, "other": "DO_NOT_STORE"},
            internal="hidden",
        )
        | values
    )


def test_only_an_exact_active_row_from_rules_tab_is_projected():
    text = projection([entry(status="ARCHIVE"), entry()])
    assert text.splitlines()[0] == b.REGISTRY_ROW
    assert "DO_NOT_STORE" not in text and "hidden" not in text
    assert b.REGISTRY_ROW not in projection([entry()], tab_name="Акции")
    assert b.REGISTRY_ROW not in projection([entry()], url=b.SERVICE)
    profile = next(x for x in sources.inventory({}, "bspb") if x["url"] == b.REGISTER)
    assert profile["kind"] == "terms" and profile["directions"] == [
        "tax",
        "deposit",
        "overnight",
    ]
    assert not sources.placement_only({"bank": "bspb", "url": b.REGISTER})
    assert sources.placement_only({"bank": "bspb", "url": b.RULES})


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [entry(status="ARCHIVE")],
        [entry(status="SCHEDULED")],
        [entry(), entry()],
        [entry(startDate=None)],
        [entry(startDate="2026-09-28")],
        [entry(endDate="2026-11-30")],
        [entry(url=b.RULES)],
        [entry(file=dict(url=b.RULES + "?variant=2"))],
        [entry(label="Правила акции")],
        [entry(file=None)],
        [None],
    ],
)
def test_visible_page_text_cannot_stand_in_for_the_register(rows):
    assert b.REGISTRY_ROW not in projection(rows, visible=b.REGISTRY_ROW)


def materials():
    appendix = book("bspb", "tax")
    appendix.item.update(url=b.APPENDIX, hash=placement_terms.BSPB)
    full = book("bspb", "tax")
    full.item.update(url=b.RULES, hash=b.DIGEST)
    blocks = [
        "Приложение 5. Порядок перечисления денег в резерв",
        """ежедневно по рабочим дням (в 9:00 местного времени клиента)
за предыдущий рабочий день, за исключением
2.4.2. При недостаточности на начало Операционного дня списание не осуществляется.
перечисление денежных средств в валюте Российской Федерации на Счета Клиента, открытые в Банке
фактический минимальный входящий ежедневный остаток""",
        """по ставке, размещенной на Сайте Банка
не позднее третьего рабочего дня после окончания Расчетного периода
проценты за неполный календарный месяц не начисляются и не выплачиваются""",
    ]
    for m, origin in [(full, 37), (appendix, 1)]:
        m.__dict__["blocks"] = {
            f"Стр. {i}": f"{i}\n{s}" for i, s in enumerate(blocks, origin)
        }
    register = page("bspb", "tax", b.REGISTER, projection([entry()]))
    grid = page(
        "bspb",
        "tax",
        b.SERVICE,
        """Процентные ставки на минимальный остаток по счету
до 100 000 ₽ Не начисляется
100 000 – 500 000 ₽ 2% годовых
500 000 – 2 000 000 ₽ 3% годовых
от 2 000 000 ₽ Не начисляется""",
    )
    grid.item.update(first="2026-12-28T22:30:00+00:00", last=NOW.isoformat())
    for m in (appendix, full, register, grid):
        m.attempt["url"] = m.url
    return appendix, full, register, grid


def test_rate_and_transfer_dates_do_not_overwrite_each_other():
    docs = materials()
    offers, issues = placement_terms.extract(docs, now=NOW)
    assert not issues and len(offers) == 2
    assert placement_terms.edition_count(offers) == 1
    assert all(placement_terms.edition_count([o]) == 1 for o in offers)
    from copy import deepcopy

    other = deepcopy(offers[0])
    other.sources[0].item["hash"] = "a" * 64
    assert placement_terms.edition_count([*offers, other]) == 2
    assert placement_terms.choose(offers, date(2026, 11, 4)) == (None, False)
    before, conflict = placement_terms.choose(offers, b.EFFECTIVE)
    assert (
        not conflict
        and before.transfer_from == b.EFFECTIVE
        and before.rate_seen is None
    )
    assert before.rules.base is None
    assert {p["url"] for p in before.proof} == {b.REGISTER, b.APPENDIX, b.RULES}
    assert {p["loc"] for p in before.proof if p["url"] == b.RULES} == {
        "Стр. 37",
        "Стр. 38",
        "Стр. 39",
    }
    assert placement_terms.choose(offers, date(2026, 12, 28))[0] is before
    after, conflict = placement_terms.choose(offers, date(2026, 12, 29))
    assert not conflict and after.rules.base and after.transfer_from == b.EFFECTIVE
    assert after.start is None and after.rate_from is None
    assert after.as_dict(NOW)["rateSeen"] == date(2026, 12, 29)
    assert not after.as_dict(NOW)["comparable"]
    assert not list(placement_terms.current_facts(offers, issues, NOW))
    assert not list(placement_terms.points(offers))
    for o, day in [(before, date(2026, 12, 28)), (after, date(2026, 12, 29))]:
        scenario = Scenario(
            product="tax",
            amount="0",
            days=33,
            share="6",
            start=day,
            flows=[dict(day=day, kind="sales", amount=2000000)],
        )
        result = calculate(scenario, o.rules)
        assert result["transferred"] == Decimal("120000")
        assert (result["income"] is None) == (o is before)


@pytest.mark.parametrize(
    "change",
    [
        lambda a, f, r, g: f.blocks.update(
            {"Стр. 38": f.blocks["Стр. 38"].replace("9:00", "8:00")}
        ),
        lambda a, f, r, g: f.blocks.pop("Стр. 39"),
        lambda a, f, r, g: f.item.update(hash="a" * 64),
        lambda a, f, r, g: f.attempt.update(state="error"),
        lambda a, f, r, g: f.attempt.update(at=(NOW - timedelta(days=2)).isoformat()),
        lambda a, f, r, g: f.attempt.update(deferredAt=NOW.isoformat()),
        lambda a, f, r, g: a.item.update(active=False),
        lambda a, f, r, g: r.item.update(segment="ИП"),
        lambda a, f, r, g: r.item.update(url=b.SERVICE),
        lambda a, f, r, g: r.blocks.update(
            {b.PANEL: b.REGISTRY_ROW + "\n" + b.REGISTRY_ROW}
        ),
        lambda a, f, r, g: r.attempt.update(url=b.SERVICE),
    ],
)
def test_unknown_editions_and_stale_links_do_not_certify_dates(change):
    docs = materials()
    change(*docs)
    offers, _ = placement_terms.extract(docs, now=NOW)
    assert offers and not any(o.transfer_from for o in offers)
    assert all(not o.as_dict(NOW)["comparable"] for o in offers)


def test_no_rate_from_a_second_or_failed_grid():
    a, f, r, g = materials()
    for group in [(a, f, r), (a, f, r, g, g)]:
        offers, _ = placement_terms.extract(group, now=NOW)
        assert len(offers) == 1 and not offers[0].rules.base
    g.blocks[b.PANEL] += "\n" + g.blocks[b.PANEL]
    offers, issues = placement_terms.extract([a, f, r, g], now=NOW)
    assert issues == [g] and len(offers) == 1 and not offers[0].rules.base


@pytest.mark.parametrize(
    "mode", ["same", "redirect", "replaced", "unconfirmed", "different"]
)
def test_index_with_browser_capture_never_mixes_two_documents(mode, monkeypatch):
    from hashlib import sha256

    from app import crawl

    direct = projection(
        [entry(status="ARCHIVE" if mode == "unconfirmed" else "ACTIVE")], raw=True
    )
    thin = "<main><h1>Тарифы РКО для бизнеса</h1><p>Стоимость обслуживания в новом интерфейсе</p></main>"
    if mode == "different":
        thin = projection([entry(startDate="2027-01-01")], raw=True)
    if mode == "replaced":
        direct = projection([entry()], visible="Условия до замены", raw=True)
        thin = projection([entry()], visible="Заменено на новые тарифы", raw=True)
    profile = next(x for x in sources.inventory({}, "bspb") if x["url"] == b.REGISTER)
    monkeypatch.setattr(crawl, "inventory", lambda *_: [profile])
    monkeypatch.setattr(crawl, "fetch_retry", lambda u, d: (direct.encode(), u))
    monkeypatch.setattr(
        crawl.Browser,
        "visit",
        lambda self, u, *args: (thin, b.SERVICE if mode == "redirect" else u, {}),
    )
    result = crawl.collect("bspb", {}, lambda *args: pytest.fail("unexpected file"))
    [saved] = result["officialPages"]
    assert (b.REGISTRY_ROW in saved["text"]) == (mode in ("same", "replaced"))
    assert ("новом интерфейсе" in saved["text"]) == (
        mode in ("redirect", "unconfirmed")
    )
    assert ("Заменено" in saved["text"]) == (mode == "replaced")
    assert "DO_NOT_STORE" not in saved["text"]
    assert saved["hash"] == sha256(saved["text"].encode()).hexdigest()


@pytest.mark.parametrize(
    "boundary", ["age", "deferred", "error", "missing", "conflict"]
)
def test_loss_of_the_registry_cannot_extend_the_validity_window(boundary):
    appendix, full, registry, grid = materials()
    appendix.item.update(date="2026-12-28T22:30:00+00:00", last=NOW.isoformat())
    effective = b.EFFECTIVE
    registry.attempt["at"] = (
        NOW - timedelta(days=1) + timedelta(seconds=1)
    ).isoformat()
    docs = [appendix, full, registry, grid]
    valid, _ = placement_terms.extract(docs, now=NOW)
    assert not placement_terms.choose(valid, date(2026, 10, 19))[0]
    assert placement_terms.choose(valid, effective)[0].transfer_from == effective
    if boundary == "age":
        registry.attempt["at"] = (NOW - timedelta(days=1)).isoformat()
    elif boundary == "error":
        registry.attempt.update(state="error")
    elif boundary == "deferred":
        registry.attempt["deferredAt"] = NOW.isoformat()
    elif boundary == "missing":
        docs.remove(registry)
    else:
        docs.append(registry)
    uncertain, issues = placement_terms.extract(docs, now=NOW)
    assert not issues and len(uncertain) == 2
    for day in [
        date(2026, 10, 19),
        effective - timedelta(days=1),
        effective,
        date(2026, 12, 28),
    ]:
        assert placement_terms.choose(uncertain, day) == (None, False)
    estimate, conflict = placement_terms.choose(uncertain, date(2026, 12, 29))
    assert not conflict and estimate and estimate.rules.base
    assert not estimate.transfer_from and not estimate.start
    assert (
        not estimate.as_dict(NOW)["verified"]
        and not estimate.as_dict(NOW)["comparable"]
    )
    assert not list(placement_terms.points(uncertain))
    assert not list(placement_terms.current_facts(uncertain, issues, NOW))
    registry.attempt.update(state="ok", at=NOW.isoformat())
    registry.attempt.pop("deferredAt", None)
    restored, _ = placement_terms.extract([appendix, full, registry, grid], now=NOW)
    assert placement_terms.choose(restored, effective)[0].transfer_from == effective
    assert placement_terms.choose(restored, date(2026, 10, 19)) == (None, False)


def test_an_early_copy_of_the_appendix_does_not_authorise_a_prelaunch_quote():
    appendix, *_ = materials()
    appendix.item["date"] = "2026-10-13T11:00:00+03:00"
    offers, _ = placement_terms.extract([appendix], now=NOW)
    assert not placement_terms.choose(offers, date(2026, 10, 19))[0]
    estimated = placement_terms.choose(offers, b.EFFECTIVE)[0]
    assert (
        estimated
        and not estimated.transfer_from
        and not estimated.as_dict(NOW)["verified"]
    )


def test_estimate_without_a_verifiable_first_observation_is_skipped():
    appendix, *_ = materials()
    appendix.item["date"] = ""
    offers, issues = placement_terms.extract([appendix], now=NOW)
    assert not offers and issues == [appendix]
