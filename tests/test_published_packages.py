"""A published example can fill a gap without changing the comparable set."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from app import main, reviewed, store
from app import published_packages as pack
from app.capture_contract import identity

DAY = "2026-12-30"
LINK = (
    "https://www.ubrr.ru/sites/default/files/pril.3_tarify_v_rublyah_s_25.12.2026.pdf"
)


def source():
    # Synthetic text in a different layout, with deliberately different prices.
    lines = {k: ["Условие"] * 94 for k in (2, 3, 11, 19)}
    for n, (name, cells, (p, i), fee, _) in enumerate(pack.BUNDLES):
        for j, (page, x) in enumerate(cells):
            lines[page][x] = f"{name} {130 + n * 5 + j} руб. Текст"
        lines[p][i] = name
        if fee:
            lines[11][fee[1]] = f"{name} {20 + n} руб.1"
    return {f"Стр. {k}": "\n".join(v) for k, v in lines.items()}


@pytest.fixture()
def example(monkeypatch):
    text = source()
    monkeypatch.setattr(pack, "LAYOUT", pack.layout(text)[0])
    monkeypatch.setattr(store, "pages", lambda _: text)
    monkeypatch.setattr(store, "now", lambda: DAY + "T14:02:03+03:00")
    monkeypatch.setattr(
        pack.official_pages, "read_text", lambda _: "Тарифы в рублях с 25.12.2026"
    )
    check_id = "a" * 64
    stamp = store.now()
    rev = identity("revision.v1", "ubrr", LINK, "", "", "e" * 64)
    page = dict(
        bank="ubrr",
        url=pack.INDEX,
        source=pack.INDEX,
        hash="b" * 64,
        active=True,
        id="i",
        latestCheck=check_id,
        last=stamp,
        clipped=False,
    )
    doc = dict(
        bank="ubrr",
        url=LINK,
        hash="e" * 64,
        active=True,
        id="d",
        kind="pdf",
        capture=dict(id="earlier", revision=rev),
        rows=[],
    )
    recorded = dict(id=check_id, url=LINK, parent=pack.INDEX, revision=rev)
    check = dict(
        captureId=check_id,
        date=stamp,
        files=[recorded],
        fileOrigins={LINK: pack.INDEX},
        pageIds=["i"],
        attempts=[
            dict(url=u, channel="tariffs", state="ok") for u in (LINK, pack.INDEX)
        ],
    )
    return dict(
        official_pages=[page], docs=[doc], checks={"ubrr": check}, sources=[]
    ), text


def test_only_when_receipt_page_layout_and_period_match(example, monkeypatch):
    s, text = example
    for profile in ("ИП", "ЮЛ", ""):
        q = main.Compare(segment=profile, region="Казань", detail=True)
        refs = reviewed.offers(s, DAY, q)["ubrr"]
        assert [r["amount"] for r in refs["monthly"]] == [130, 135, 140, 145]
        assert [r["limit"] for r in refs["payment"]] == [50, 30, 10]
        assert [r["amount"] for r in refs["payment"]] == [20, 22, 23]
        assert [r["amount"] for r in refs["monthly"][0]["prepaid"]] == [131, 132, 133]
        assert all(
            r["kind"] == "published"
            and not r["comparable"]
            and not r["region"]
            and r["quote"] in text[r["loc"]]
            and r["doc"] == "d"
            and r["start"] == "2026-12-25"
            for k in refs.values()
            for r in k
        )

    def public_facts(*keys, facts=False):
        assert "check_history" in keys and facts
        return deepcopy(s)

    monkeypatch.setattr(main.snapshots, "read", public_facts)
    actual = main.compare(main.Compare(region="Москва", detail=True))
    assert actual["references"]["ubrr"] == refs
    assert not actual["rows"] and not actual["zones"]
    assert not main.compare(main.Compare(region="Москва", detail=False))
    assert not s["docs"][0]["rows"]


def test_restrictions_and_secondary_dates(example):
    s, _ = example
    for k in ["cash", "person"]:
        assert not reviewed.offers(s, DAY, main.Compare(service=k))
    for day in ("2026-12-29", "2026-12-31"):
        assert not reviewed.offers(s, day, main.Compare())
    assert set(reviewed.offers(s, DAY, main.Compare(service="payment"))["ubrr"]) == {
        "payment"
    }
    assert not reviewed.offers(s, DAY, main.Compare(category="loan"))
    assert not reviewed.offers(
        s, DAY, SimpleNamespace(region="", service="", category="", segment="Другое")
    )


def test_rate_change_is_read_but_a_note_change_stops_the_reader(example):
    _, text = example
    text["Стр. 2"] = text["Стр. 2"].replace("130 руб.", "1 213 руб.")
    assert pack.read(text)[0]["amount"] == 1213
    text["Стр. 19"] += "\nДругие правила для части отделений"
    assert not pack.read(text)
    assert not pack.read({})


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d, p, c: d.update(kind="docx"),
        lambda d, p, c: d.update(active=False),
        lambda d, p, c: d.update(hash="3" * 64),
        lambda d, p, c: d.update(ocr={"Стр. 2": {"status": "read"}}),
        lambda d, p, c: d.update(start="2026-12-23"),
        lambda d, p, c: d.update(profile={"region": "Москва"}),
        lambda d, p, c: d.update(capture={}),
        lambda d, p, c: p.update(latestCheck="previous"),
        lambda d, p, c: p.update(active=False),
        lambda d, p, c: p.update(clipped=True),
        lambda d, p, c: p.update(source="https://www.ubrr.ru/"),
        lambda d, p, c: c["files"][0].update(revision="other"),
        lambda d, p, c: c["files"][0].update(parseFailure="ValueError"),
        lambda d, p, c: c["attempts"][0].update(state="parse_error"),
        lambda d, p, c: c["attempts"][1].update(state="deferred"),
        lambda d, p, c: c.update(pageIds=[]),
        lambda d, p, c: c.update(date="2026-12-29T21:00:00+03:00"),
        lambda d, p, c: c.update(fileOrigins={LINK: "https://www.ubrr.ru/"}),
        lambda d, p, c: c["fileOrigins"].update(
            {LINK.replace("25.12", "01.10"): pack.INDEX}
        ),
    ],
)
def test_incomplete_or_conflicting_proof_cannot_be_displayed_as_an_example(
    example, mutate
):
    s, _ = example
    mutate(s["docs"][0], s["official_pages"][0], s["checks"]["ubrr"])
    assert not reviewed.offers(s, DAY, main.Compare())


@pytest.mark.parametrize(
    "text",
    [
        "Услуги с 25.12.2026",
        "Тарифы в рублях с 24.12.2026",
        "Тарифы в рублях с 25.12.2026\nТарифы в рублях с 21.12.2026",
    ],
)
def test_header_does_not_supply_a_unique_date(example, monkeypatch, text):
    s, _ = example
    monkeypatch.setattr(pack.official_pages, "read_text", lambda _: text)
    assert not list(pack.edition(s, DAY))


@pytest.mark.parametrize("layout", ["", "clauses-v1"])
def test_matrix_distinguishes_previous_visit_from_historical_filter(
    example, monkeypatch, layout
):
    state, _ = example
    before = deepcopy(state)
    monkeypatch.setattr(main.snapshots, "read", lambda *a, **kw: deepcopy(state))
    monkeypatch.setattr(store, "now", lambda: "2026-12-31T00:00:01+03:00")

    def compare(day, **options):
        return main.compare(
            main.Compare(region="Казань", as_of=day, detail=True, **options),
            x_radar_layout=layout,
        )

    current = compare("2026-12-31")
    assert current["referenceGaps"]["ubrr"] == dict(
        reason="earlier", services=["monthly", "payment"], lastCheckedDay=DAY
    )
    for day in (DAY, "2027-01-01"):
        selection = compare(day)
        assert selection["referenceGaps"]["ubrr"] == dict(
            reason="otherDay", services=["monthly", "payment"]
        )
        assert not selection["references"] and not selection["rows"]
    assert not current["references"] and not current["rows"]
    assert not main.compare(main.Compare(region="Казань", as_of="2026-12-31"))
    assert state == before
    monkeypatch.setattr(store, "now", lambda: DAY + "T23:59:59+03:00")
    fresh = compare(DAY)
    assert (
        "ubrr" not in fresh["referenceGaps"]
        and len(fresh["references"]["ubrr"]["monthly"]) == 4
    )
    # A successful attempt today still requires an unambiguous file receipt.
    state["checks"]["ubrr"]["files"] = []
    unlinked = compare(DAY)
    assert "ubrr" not in unlinked["referenceGaps"] and not unlinked["references"]


@pytest.mark.parametrize(
    "stamp",
    [
        None,
        "",
        "secret-value",
        "2026-12-31T00:00:00+03:00",
        "2026-12-29T23:59:59+00:00",
        "2026-12-30bad",
        "2026-12-30!00:30",
        "2026-12-30T00:30:45+02:60",
        "2026-02-31",
        [],
        {},
    ],
)
def test_unconfirmed_reference_dates_never_repeat_input_or_release_prices(
    example, stamp
):
    state, _ = example
    state["checks"]["ubrr"]["date"] = stamp
    response = reviewed.matrix(
        state, DAY, main.Compare(service="payment", segment="ИП")
    )
    assert not response["references"]
    assert response["referenceGaps"]["ubrr"] == dict(
        reason="unconfirmed", services=["payment"]
    )


def test_notice_uses_reader_scope_without_exposing_unrelated_services(example):
    state, _ = example
    state["checks"]["ubrr"].pop("captureId")

    def gaps(**options):
        return reviewed.matrix(state, DAY, main.Compare(**options))["referenceGaps"]

    assert not gaps(service="cash")
    assert not gaps(category="loan")
    assert not gaps(segment="other")
    assert not gaps(segment="ЮЛ", service="own")
    assert set(gaps(segment="ИП", service="own")) == {"alfa"}
    assert set(gaps(service="payment")) == {"alfa", "sber", "tochka", "ubrr"}
    assert set(gaps(service="monthly")) == {
        "alfa",
        "sber",
        "tochka",
        "ubrr",
        "fora",
        "sovcom",
    }
    assert gaps(service="payment")["ubrr"] == dict(
        reason="unconfirmed", services=["payment"]
    )
