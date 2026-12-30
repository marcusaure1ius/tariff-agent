"""Numerical contract for the five RKO indicators. Fixtures are hypothetical offers."""

from datetime import date

import pytest
from pydantic import ValidationError

from app import indices, profiles
from app import rko_history as history
from app import tariff_bundles as bundles

DAY1 = "2027-01-31"
DAY2 = "2027-02-01"
BANKS = ["alfa", "sber", "tbank", "vtb"]


def data():
    return {history.CALENDAR: {}, history.OFFERS: {}}


def add(
    s,
    day,
    bank,
    amount,
    plan="Пакет А",
    *,
    areas=None,
    access="all",
    addon="",
    subscription=0,
    segment="ИП",
    start="2027-01-01",
    end="",
    estimate=False,
):
    ref = history.CALENDAR
    key = "key-" + str(len(s[history.OFFERS]))
    s[history.OFFERS][key] = dict(
        segment=segment,
        bank=bank,
        plan=plan,
        addon=addon,
        total=str(amount),
        access=access,
        estimate=estimate,
        limits={},
        note="",
        costs={
            k: str(
                amount - subscription
                if k == "monthly"
                else subscription
                if k == "subscription"
                else 0
            )
            for k in profiles.LABELS
        },
        evidence=[
            dict(
                id=key,
                locs=["Стр. 1"],
                hash=key,
                title="Контрольная редакция",
                received=day,
                start=start,
                end=end,
                areas=["Россия"] if areas is None else areas,
            )
        ],
    )
    s[ref].setdefault(
        day,
        dict(
            observed=day + "T09:30:00+03:00",
            inputs=dict(ip0=history.BUILTINS["ip0"]),
            refs={"ip0": []},
            local=[],
            warnings={},
        ),
    )["refs"]["ip0"].append(key)
    return key


def query(**values):
    return indices.Query(**(dict(start=DAY1, end=DAY2, banks=BANKS) | values))


def test_fixed_and_best_switching_distinguishes_terms_and_composition():
    s = data()
    add(s, DAY1, "alfa", 1000)
    add(s, DAY2, "alfa", 1200)
    # Hypothetical price with a compatible transfer allowance already included.
    key = add(
        s, DAY2, "alfa", 950, "Быстрое развитие", addon="Альфа-платежи", subscription=50
    )
    fixed = indices.analysis(s, query(mode="fixed"))
    best = indices.analysis(s, query(mode="best"))
    assert fixed["selected"]["values"]["alfa"]["index"] == "120.00"
    assert best["selected"]["values"]["alfa"]["index"] == "95.00"
    assert fixed["changes"][0]["switched"] is False
    move = best["changes"][0]
    assert (
        move["switched"]
        and move["switching"] == "-250.00"
        and move["repricing"] == "200.00"
    )
    assert move["delta"] == "-50.00"
    assert best["detail"]["quotes"]["alfa"]["services"]["subscription"]["index"] is None
    assert (
        best["detail"]["quotes"]["alfa"]["services"]["subscription"]["delta"] == "50.00"
    )
    assert best["detail"]["quotes"]["alfa"]["starts"] == "2027-01-01"
    assert best["selected"]["observed"].startswith(DAY2)
    s[history.OFFERS][key]["access"] = "existing"
    assert (
        indices.analysis(s, query())["selected"]["values"]["alfa"]["index"] == "120.00"
    )


def test_changing_coverage_not_a_price_change_and_tied_ranks():
    s = data()
    for day in (DAY1, DAY2):
        add(s, day, "alfa", 1000)
        add(s, day, "tbank", 1000)
        add(s, day, "vtb", 1200)
    add(s, DAY1, "sber", 800)
    add(s, DAY2, "sber", 200, estimate=True)
    result = indices.analysis(s, query())
    first, second = result["series"]
    assert first["benchmarks"]["median"]["value"] == "1000.00"
    assert first["ranks"] == dict(alfa=2, sber=1, tbank=2, vtb=4)
    assert second["ranks"] == dict(alfa=1, tbank=1, vtb=3)
    assert second["benchmarks"]["median"]["value"] == "1100.00"
    assert second["benchmarks"]["mean"]["value"] == "1100.00"
    assert second["benchmarks"]["median"]["percent"] == "-9.09"
    assert second["benchmarks"]["best"]["delta"] == "0.00"
    assert second["leaders"] == ["tbank"] and second["count"] == 2
    assert second["left"] == ["sber"] and second["market"]["components"] == [
        "tbank",
        "vtb",
    ]
    assert second["market"]["index"] == "100.00"
    assert result["changes"] == [] and "состав выборки" in result["notes"][0]


def test_no_substitute_for_unavailable_fixed_package_or_missing_day():
    s = data()
    add(s, DAY1, "alfa", 1000)
    add(s, DAY2, "alfa", 950, "Пакет Б")
    fixed = indices.analysis(s, query(mode="fixed", end="2027-02-02", on=DAY2))
    assert (
        not fixed["selected"]["values"]
        and "недоступен" in fixed["selected"]["gaps"]["alfa"]
    )
    assert fixed["series"][-1]["observed"] is None
    best = indices.analysis(s, query())
    assert (
        best["changes"][0]["switching"] is None
        and best["changes"][0]["repricing"] is None
    )
    assert best["selected"]["values"]["alfa"]["index"] == "95.00"
    explicitly = indices.analysis(
        s, query(mode="fixed", fixed={"alfa": {"plan": "Пакет Б"}})
    )
    assert explicitly["selected"]["values"]["alfa"]["index"] is None
    assert explicitly["selected"]["values"]["alfa"]["total"] == "950.00"


def test_zero_price_area_document_period_and_one_bank_one_observation():
    s = data()
    add(s, DAY1, "alfa", 0)
    add(s, DAY1, "sber", 0)
    add(s, DAY2, "alfa", 20)
    add(s, DAY2, "sber", 0)
    add(s, DAY2, "sber", 100, "Другой пакет")
    add(s, DAY2, "tbank", 60, areas=["Казань"])
    add(s, DAY2, "vtb", 30, start="")
    p = indices.analysis(s, query())
    r = p["selected"]
    assert r["values"]["alfa"]["delta"] == "20.00"
    assert r["values"]["alfa"]["index"] is None and r["market"]["index"] is None
    assert r["benchmarks"]["median"]["percent"] is None and r["count"] == 1
    assert r["gaps"]["vtb"] == "Дата вступления в силу не подтверждена"
    assert "региону" in r["gaps"]["tbank"] and not p["detail"]["quotes"].get("tbank")
    city = indices.analysis(s, query(terms=bundles.Terms(region="Казань")))
    assert city["selected"]["benchmarks"]["median"]["value"] == "30.00"
    assert city["selected"]["count"] == 2
    s[history.CALENDAR][DAY2]["local"] = [["alfa", "Казань", "ИП", "Пакет А", "extra"]]
    city = indices.analysis(s, query(terms={"region": "Казань"}))
    assert "местное" in city["selected"]["gaps"]["alfa"]
    assert "alfa" in indices.analysis(s, query())["selected"]["values"]


def test_non_comparable_input_and_invalid_bank_filters_are_rejected():
    s = data()
    add(s, DAY1, "alfa", 100)
    add(s, DAY2, "alfa", 110)
    s[history.CALENDAR][DAY2]["inputs"]["ip0"] = dict(
        history.BUILTINS["ip0"], payments=88
    )
    assert (
        indices.analysis(s, query())["selected"]["gaps"]["alfa"]
        == "Изменились параметры портрета"
    )
    for fields in (
        dict(banks=["bad"]),
        dict(banks=["vtb", "vtb"]),
        dict(fixed={"wb": {"plan": "A"}}),
        dict(end=date(2029, 1, 1)),
        dict(on="2026-12-01"),
    ):
        with pytest.raises(ValidationError):
            query(**fields)


def test_recurring_portfolio_is_the_same_slice_and_partial_cohort_does_not_alarm(
    monkeypatch,
):
    from datetime import datetime

    from app import indices_api, research_plan, research_tools, task_signals, task_spec

    s = data()
    for day in (DAY1, DAY2):
        for bank, price in zip(BANKS, [1000, 900, 950, 1250], strict=True):
            key = add(s, day, bank, price)
            s[history.OFFERS][key]["evidence"][0]["id"] = format(
                len(s[history.OFFERS]), "032x"
            )
    monkeypatch.setattr(indices_api.snapshots, "read", lambda *keys: s)
    group = "Партнёры"
    task = task_spec.Task(
        title="Место Альфы",
        goal="Сравни расходы по портрету",
        products=["rko"],
        banks=BANKS,
        group=group,
        portfolio={"days": 2},
        when={"kind": "event"},
        condition={"kind": "rank", "bank": "alfa", "threshold": 2},
    )
    instant = datetime.fromisoformat(DAY1 + "T21:15:00+00:00").timestamp()
    req = next(task.requests(instant))
    read = research_plan.read_request(req, {"product": "rko"}, "indices")
    output = research_tools.execute(read)
    direct = indices_api.evaluate(query(group=group))
    assert output["portfolio"]["point"] == direct["selected"]
    assert output["portfolio"]["query"] == direct["query"]
    assert "950,00" in output["summary"]
    assert output["items"][0]["url"].endswith("#page=1")
    metric = output["measurements"]["alfa"]
    assert metric["rank"] == 3
    old = dict(value="2", cohort=metric["cohort"])
    previous, notify, _, unknown = task_signals.threshold(
        task.condition, old, [dict(output, tool="indices")]
    )
    assert previous["value"] == "3" and notify and not unknown
    s[history.CALENDAR][DAY2]["refs"]["ip0"].pop()
    partial = research_tools.execute(read)
    assert partial["gaps"] and not partial["measurements"]
    previous, notify, _, unknown = task_signals.threshold(
        task.condition, old, [dict(partial, tool="indices")]
    )
    assert previous == old and not notify and unknown


def test_conflicting_local_schedule_and_failed_source_keep_the_example_out_of_ranks():
    s = data()
    key = add(s, DAY1, "alfa", 1200)
    cal = s[history.CALENDAR][DAY1]
    cal["local"] = [["alfa", "Москва", "ИП", "Пакет А", key]]
    filtered = indices.analysis(s, query(end=DAY1))
    assert not filtered["selected"]["values"]
    assert "местное" in filtered["selected"]["gaps"]["alfa"]
    match = indices.analysis(s, query(end=DAY1, terms={"region": "Казань"}))
    assert "alfa" in match["selected"]["values"]
    assert not indices.analysis(s, query(end=DAY1, terms={"region": "Россия"}))[
        "selected"
    ]["values"]
    cal["local"] = []
    cal["warnings"] = {key: dict(attempted="2027-01-31T21:00:00+03:00", observed=DAY1)}
    stale = indices.analysis(s, query(end=DAY1))
    assert (
        not stale["selected"]["values"]
        and "обновить" in stale["selected"]["gaps"]["alfa"]
    )
    example = stale["detail"]["excluded"]["alfa"][0]["example"]
    assert example["warnings"] and int(example["total"]) == 1200


def test_non_regional_catalogue_and_regional_profile_do_not_conflict():
    doc = dict(
        id="test",
        title="Сборник",
        date=DAY1,
        bank="sber",
        hash="test",
        region="Россия",
        profile={"region": "Москва"},
    )
    assert history.reference(doc)["areas"] == ["Москва"]
    assert history.reference(dict(doc, region="Казань"))["areas"] == []
    assert history.reference(dict(doc, region="", profile="company"))["areas"] == []


def test_previews_are_reproducible_until_the_daily_observation_is_published(
    monkeypatch,
):
    from copy import deepcopy

    from app import exchange_calculations, indices_api

    s = data()
    add(s, DAY1, "alfa", 1000)

    def preview(local, stamp):
        add(local, DAY2, "alfa", 1050)
        local[history.CALENDAR][DAY2]["observed"] = stamp

    monkeypatch.setattr(indices_api.snapshots, "read", lambda *args: deepcopy(s))
    monkeypatch.setattr(history, "record", preview)
    clock = iter(
        DAY2 + t for t in ("T06:00:00+03:00", "T06:05:00+03:00", "T09:55:00+03:00")
    )
    monkeypatch.setattr(indices_api.store, "now", lambda: next(clock))
    chart = exchange_calculations.chart(query())
    assert chart.preview == DAY2 and chart.series[-1].observed is None
    assert chart.series[0].observed == DAY1 + "T09:30:00+03:00"
    assert chart == exchange_calculations.chart(query())
    assert DAY2 not in s[history.CALENDAR]
    add(s, DAY2, "alfa", 1170)
    published = exchange_calculations.chart(query())
    assert published.preview is None
    assert published.series[-1].observed == DAY2 + "T09:30:00+03:00"
    assert published.series[-1].values["alfa"].total == "1170.00"


@pytest.mark.parametrize("mode", ["fixed", "best"])
def test_single_competitor_is_not_presented_as_market_or_history_on_base_day(mode):
    s = data()
    add(s, DAY1, "vtb", 1250)
    add(s, DAY2, "vtb", 1500)
    initial = indices.analysis(s, query(on=DAY1, mode=mode))
    assert initial["selected"]["market"]["index"] == "100.00"
    note = " ".join(initial["notes"])
    assert "начало периода" in note and "один конкурент — ВТБ" in note
    assert "сохранилась" not in note and "обе даты" not in note
    final = indices.analysis(s, query(mode=mode))
    assert final["selected"]["market"]["index"] == "120.00"
    assert final["selected"]["market"]["delta"] == "250.00"
    assert "один конкурент — ВТБ" in " ".join(final["notes"])
    assert "Медиана" not in " ".join(final["notes"])


def test_unrounded_movement_survives_rounded_index_and_missing_base():
    s = data()
    for bank in ("sber", "vtb"):
        add(s, DAY2, bank, 100001)
    gaps = indices.analysis(s, query())
    assert "Нет исходной точки" in " ".join(gaps["notes"])
    assert "Изменился состав" not in " ".join(gaps["notes"])
    for bank in ("sber", "vtb"):
        add(s, DAY1, bank, 100000)
    report = indices.analysis(s, query())
    assert report["selected"]["market"]["index"] == "100.00"
    assert "изменилась на 1,00 ₽" in " ".join(report["notes"])
    only = indices.analysis(s, query(end=DAY1))
    assert "сохранилась" not in " ".join(only["notes"])
