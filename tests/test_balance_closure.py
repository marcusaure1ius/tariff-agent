"""Closure semantics and sparse ranges on a synthetic, non-customer balance."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app import delo_balance, placement_data, placement_terms, placements, savings
from app.source_map import DELO_REFERENCE

NOW = datetime(2027, 1, 31, 9, tzinfo=UTC)


@pytest.fixture
def doc(monkeypatch):
    item = dict(
        id="book",
        title="Учебная редакция",
        hash="e" * 64,
        kind="pdf",
        date="2027-01-31T11:00:00+03:00",
        url=DELO_REFERENCE,
        active=True,
    )
    m = placement_data.Material(
        "delo", ("savings",), "book", item, dict(state="ok", at=item["date"])
    )
    texts = {
        1: "Справочник по состоянию на 12 декабря 2026 г.",
        174: "17. Тарифный справочник филиала «Дело» для договоров до «09» марта 2026 года (включительно)\nС 04.09.2023 для клиентов, пришедших через партнёра, согласно Приложению № 9",
        187: "17.1.2. Тарифные планы «ДелоЛайт», «ДелоПро», «ДелоУльтра»",
        188: "Начисление процентов по Накопительному счету тарифицируется согласно Приложения №12 справочника",
        271: (
            "Накопительный счет – дополнительный счет на платформе «LAB_Front»\nДелоЛайт ДелоПро ДелоУльтра\n"
            "⎯ до 999 999,99 рублей 0,0% 0,0% 0,0%\n"
            "⎯ от 1 000 000,00 до 9 999 999,99 рублей 3,0% 4,0% 5,0%\n"
            "⎯ от 10 000 000,00 до 49 999 999,99 рублей 6,0% 7,0% 8,0%\n"
            "⎯ свыше 50 000 000,00 рублей 9,0 % 9,5% 10,0%\n"
            "1 Проценты начисляются на фактический остаток утром. В месяц закрытия не выплачиваются.\n"
            "Процентная ставка, начисляемая на остаток денежных средств на счете, определяется тарифом на месяц, следующий за месяцем открытия Накопительного счета."
        ),
    }
    m.__dict__["blocks"] = {f"Стр. {k}": v for k, v in texts.items()}
    monkeypatch.setattr(
        delo_balance,
        "LAYOUT",
        {n: delo_balance.digest(texts[n]) for n in (174, 187, 188, 271)},
    )
    return m


def compare(o, amount, **extra):
    scenario = dict(product="savings", amount=amount, start="2027-01-30", days=29)
    q = placements.Comparison(scenario={**scenario, **extra})
    return placements.evaluate(o, [o], False, [], q, NOW, "review")


def test_cover_date_never_becomes_effective_date(doc):
    offers, issues = placement_terms.extract([doc])
    assert not issues and len(offers) == 3
    o = offers[0]
    assert o.start is None and o.edition_as_of == date(2026, 12, 12)
    assert not o.applies(date(2026, 12, 11))
    assert not list(placement_terms.points(offers))
    assert len(o.proof) == 10
    assert o.proof[0]["loc"] == "Стр. 271"
    for evidence in o.proof:
        assert evidence["quote"] in doc.blocks[evidence["loc"]]
    assert o.quality(NOW)[0] == "estimate"
    assert not o.as_dict(NOW)["verified"]
    doc.attempt["state"] = "error"
    assert o.quality(NOW)[0] == "failed"


@pytest.mark.parametrize(
    ("balance", "expected"),
    [
        ("999999.99", ["0", "0", "0"]),
        ("1000000", ["3", "4", "5"]),
        ("9999999.99", ["3", "4", "5"]),
        ("10000000", ["6", "7", "8"]),
        ("49999999.99", ["6", "7", "8"]),
        ("50000000.01", ["9", "9.5", "10"]),
    ],
)
def test_opening_balance_and_closure_on_last_day(doc, balance, expected):
    for o, rate in zip(delo_balance.read(doc), expected, strict=True):
        quote = compare(o, balance)
        r = quote["result"]
        assert r["rate"] == Decimal(rate)
        assert r["income"] == savings.money(Decimal(balance) * Decimal(rate) / 36500)
        assert r["forfeited"] == [
            dict(start=date(2027, 2, 1), end=date(2027, 2, 28), closingMonth=True)
        ]
        assert len(r["periods"]) == 1 and r["periods"][0]["days"] == 1
        assert "месяц закрытия" in quote["insight"]["summary"]
        assert not quote["offer"]["comparable"]


def test_amount_between_documented_bands_never_gets_next_rate(doc):
    o = next(delo_balance.read(doc))
    for amount, flows in [
        (50000000, []),
        (49000000, [dict(day="2027-01-29", kind="sales", amount=1000000)]),
    ]:
        info = compare(o, amount, start="2027-01-28", days=5, flows=flows)
        assert info["result"]["income"] is info["result"]["rate"] is None
        assert "границ" in info["insight"]["summary"]
        assert not info["offer"]["comparable"]
    # No interest can accrue in the final month, even on an ambiguous balance.
    q = compare(o, 50000000, start="2027-01-01", days=30)
    assert q["result"]["income"] == 0 and not q["result"]["periods"]


def test_two_changes_in_rates_keep_columns_but_a_changed_note_is_quarantined(doc):
    loc = "Стр. 271"
    doc.blocks[loc] = doc.blocks[loc].replace("3,0% 4,0%", "3,1% 4,7%")
    assert next(delo_balance.read(doc)).rules.base.tiers[1].rate == Decimal("3.1")
    doc.blocks[loc] += "\nКроме отдельных пакетов"
    offers, issues = placement_terms.extract([doc])
    assert not offers and issues == [doc]


def test_disallow_contradictory_loss_rules():
    for changes in [
        dict(payment="daily"),
        dict(forfeit_partial=True),
        dict(product="tax", transfer="each"),
    ]:
        with pytest.raises(ValidationError):
            savings.Rules(
                **(
                    dict(
                        product="savings",
                        base=savings.flat(5),
                        forfeit_closing_month=True,
                    )
                    | changes
                )
            )


def test_registered_identical_utf8_origin_attaches_without_creating_a_second_book(
    doc, monkeypatch
):
    from urllib.parse import unquote

    from app import store

    original = unquote(DELO_REFERENCE)
    item = dict(
        doc.item,
        bank="delo",
        url=original,
        origins=[dict(url=DELO_REFERENCE, key=DELO_REFERENCE)],
    )
    attempt = dict(
        state="ok", kind="file", channel="tariffs", at=item["date"], url=DELO_REFERENCE
    )
    state = dict(docs=[item], checks={"delo": dict(attempts=[attempt])})
    monkeypatch.setattr(store, "pages", lambda x: doc.blocks)
    summary = placement_data.prepare(state)
    [source] = summary.files
    assert source.attempt == attempt and source.url == DELO_REFERENCE
    assert "source" not in item
    assert source.link()["finalUrl"] == original and source.item["id"] == item["id"]
    offers, issues = placement_terms.extract(summary.files, now=NOW)
    assert not issues and len(offers) == 3
    assert all(
        o.quality(NOW)[0] == "estimate" and o.proof[0]["loc"] == "Стр. 271"
        for o in offers
    )
    attempt["state"] = "error"
    [failed] = placement_data.prepare(state).files
    assert failed.attempt["state"] == "error" and all(
        o.quality(NOW)[0] == "failed" for o in delo_balance.read(failed)
    )
    item["origins"][0]["detached"] = True
    assert not placement_data.prepare(state).files


@pytest.mark.parametrize(
    "change",
    [
        "query",
        "fragment",
        "slash",
        "unrelated",
        "other_bank",
        "host",
        "nested",
        "legacy_without_receipt",
        "press",
    ],
)
def test_similar_download_paths_must_not_borrow_rates(doc, change):
    from urllib.parse import unquote

    original = unquote(DELO_REFERENCE)
    item = dict(
        doc.item,
        bank="delo",
        url=original,
        origins=[dict(url=DELO_REFERENCE, key=DELO_REFERENCE)],
    )
    if change == "query":
        item["url"] += "?tariff=other"
    if change == "fragment":
        item["url"] += "#term"
    if change == "slash":
        item["url"] = original.replace("/documents/", "/documents%2F")
    if change == "unrelated":
        item["url"] = "https://delo.ru/another/тарифы.pdf"
    if change == "other_bank":
        item["bank"] = "vtb"
    if change == "host":
        item["url"] = original.replace("delo.ru", "example.org")
    if change == "nested":
        item["url"] = original.replace("Т", "%25D0%25A2")
    if change == "legacy_without_receipt":
        item.pop("origins")
    if change == "press":
        item["channel"] = "news"
    assert not placement_data.prepare(dict(docs=[item])).files


@pytest.fixture
def handbooks(doc, tmp_path, monkeypatch):
    import hashlib
    import json

    from app import fingerprints, store
    from app.source_map import DELO_JANUARY

    monkeypatch.setattr(store, "ROOT", tmp_path)
    (tmp_path / "files").mkdir()

    doc.blocks["Стр. 1"] += "\n" + delo_balance.TRANSITION
    copy = {"Стр. 1": "Справочник по состоянию на 01 января 2027 г."}
    for n in (174, 187, 188, 271):
        copy[f"Стр. {n + 1}"] = doc.blocks[f"Стр. {n}"]
    copy["Стр. 272"] = copy["Стр. 272"].replace("3,0% 4,0%", "3,5% 4,2%")
    item = dict(doc.item, id="next", url=DELO_JANUARY)
    later = placement_data.Material(
        "delo", ("savings",), "book", item, dict(doc.attempt, url=DELO_JANUARY)
    )
    later.__dict__["blocks"] = copy
    monkeypatch.setattr(
        delo_balance,
        "JANUARY_LAYOUT",
        {n: delo_balance.digest(copy[f"Стр. {n}"]) for n in (175, 188, 189, 272)},
    )
    for m, attr in ((doc, "ANNOUNCED"), (later, "JANUARY")):
        blob = json.dumps(m.blocks).encode()
        key = hashlib.sha256(blob).hexdigest()
        m.item["hash"] = key
        monkeypatch.setattr(delo_balance, attr, key)
        (tmp_path / "files" / (key + ".pdf")).write_bytes(blob)
        monkeypatch.setattr(fingerprints, "scans", lambda *_: {})
        fingerprints.describe(
            m.item, fingerprints.manifest(tmp_path, m.item, m.blocks, blob)
        )
    return doc, later


@pytest.mark.parametrize("reverse", [False, True])
def test_delo_dated_announcement_is_enough_only_with_both_originals(handbooks, reverse):
    base, new = handbooks
    pair = [new, base] if reverse else [base, new]
    offers, issues = placement_terms.extract(pair, now=NOW)
    assert len(offers) == 6 and not issues
    groups = placement_terms.group_offers(offers)
    assert len(groups) == 3
    versions = groups["delo-balance-1"]
    previous, bad = placement_terms.choose(versions, date(2026, 12, 31))
    assert not bad and previous.start is None and previous.end == date(2026, 12, 31)
    assert previous.proof[0]["loc"] == "Стр. 271"
    assert previous.rules.base.tiers[1].rate == Decimal(3)
    assert previous.proof[-1]["quote"] == delo_balance.TRANSITION
    chosen, bad = placement_terms.choose(versions, date(2027, 1, 1))
    assert not bad and chosen.start == date(2027, 1, 1) and chosen.end is None
    assert (
        chosen.proof[0]["loc"] == "Стр. 272"
        and chosen.proof[0]["hash"] == new.item["hash"]
    )
    assert chosen.proof[-1]["hash"] == base.item["hash"]
    assert chosen.rules.base.tiers[1].rate == Decimal("3.5")
    assert chosen.quality(NOW)[0] == "estimate"
    assert [when for when, _, _ in placement_terms.points(versions)] == [
        date(2027, 1, 1)
    ]
    assert not list(placement_terms.current_facts(offers, issues, NOW))
    observations = placements.observation_log(versions)
    assert len(observations) == 2
    old = next(row for row in observations if row["id"] == "book")
    assert old["validFrom"] is None and old["validTo"] == date(2026, 12, 31)


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "withdrawn",
        "duplicate",
        "tampered",
        "text",
        "unknown",
        "rejected",
        "redirect",
        "scope",
    ],
)
def test_delo_never_returns_expired_sheet_when_new_edition_cannot_be_verified(
    handbooks, tmp_path, problem
):
    base, new = handbooks
    materials = [base, new]
    if problem == "missing":
        materials.pop()
    elif problem == "withdrawn":
        new.item["active"] = False
    elif problem == "duplicate":
        materials.append(new)
    elif problem == "tampered":
        (tmp_path / "files" / (new.item["hash"] + ".pdf")).write_bytes(b"changed")
    elif problem == "text":
        new.blocks["Стр. 272"] = new.blocks["Стр. 272"].replace("3,5%", "9,0%")
    elif problem == "unknown":
        new.item["hash"] = "e" * 64
    elif problem == "rejected":
        new.item["rows"] = [dict(status="rejected")]
    elif problem == "redirect":
        new.item.update(source=new.url, url="https://example.org/other.pdf")
    elif problem == "scope":
        new.item["profile"] = {"region": "Казань"}
    offers, issues = placement_terms.extract(materials, now=NOW)
    assert len(offers) == 3
    assert not any(o.applies(date(2027, 1, 1)) for o in offers)
    if problem not in ("missing", "withdrawn"):
        assert new in issues


def test_delo_never_deduces_an_effective_date_from_a_future_cover_alone(handbooks):
    base, new = handbooks
    assert placement_terms.extract([new]) == ([], [new])
    base.blocks["Стр. 1"] = "Справочник по состоянию на 12 декабря 2026 г."
    offers, issues = placement_terms.extract([base, new])
    assert issues and all(o.start is None for o in offers)


def test_delo_registered_document_is_a_single_explicit_destination(monkeypatch):
    from app import bank_tls, collect, sources
    from app.source_map import DELO_JANUARY as url

    monkeypatch.setenv("RADAR_BANK_TLS", "1")
    assert bank_tls.enabled_for(url)
    assert collect.trusted(url, ["delo.ru"])
    assert not collect.trusted(url, ["other.ru"])
    assert not any(
        collect.trusted(u, ["delo.ru"])
        for u in (
            url + "?download",
            url + "#1",
            url + "/another",
            url.replace("cdn.", "test."),
        )
    )
    assert sources.owner({}, url) == "delo"
    [configured] = [
        item for item in sources.inventory({}, "delo") if item["url"] == url
    ]
    assert configured["kind"] == "file" and configured["directions"] == ["savings"]
