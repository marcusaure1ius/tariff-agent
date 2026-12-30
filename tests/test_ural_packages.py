"""Typed main packages, cover date, branch group and provenance go together."""

from hashlib import sha256

import pytest

from app import change_notes, reading, regions, resolution, store, verification
from app import ural_packages as bank
from app.capture_contract import identity

ROOT = "https://uralsib.ru/business/rko/ooo"
NOW = "2026-12-15T06:00:00+03:00"
EXCLUSION = 'Исключение: переводы, сформированные в сервисе "Цифровая зарплата".'


def sample(group, previous):
    rows = {
        bank.TITLE + "14": "Другие подразделения"
        if group == "2"
        else "Центральные подразделения",
        bank.TITLE + "15": "ЮЛ и ИП",
        bank.TITLE + "19": "Две столицы и области",
        bank.ORDER: " | " * 6 + "от 01.11.2026 №300-Э",
        bank.COVER: " | " * 6
        + "ВВЕДЕНО В ДЕЙСТВИЕ с "
        + ("02.11.2026" if previous else "30.11.2026"),
        bank.loc(84): "6. | Переводы через ДБО."
        + ("" if previous else " " + EXCLUSION),
    }

    def cells(n, values):
        row = [""] * 9
        for i, v in zip(bank.COLUMNS, values, strict=True):
            row[i] = v
        rows[bank.loc(n)] = " | ".join(row)

    cells(2, bank.COLUMNS.values())
    cells(4, ["Льгота", "601 руб.", "1 233 руб.", "7 123 руб."])
    cells(5, ["после льготы - 411 руб.", "", "", ""])
    cells(
        12,
        [
            f"до {n} шт. в месяц включительно - не тарифицируется"
            for n in (5, 10, 50, 70)
        ],
    )
    cells(13, [f"свыше - {n} руб." for n in (104, 72, 35, 22)])
    cells(25, ["не тарифицируется"] * 4)
    for n in (
        3,
        6,
        7,
        8,
        10,
        11,
        14,
        23,
        24,
        68,
        69,
        70,
        71,
        72,
        79,
        80,
        82,
        83,
        85,
        104,
        106,
    ):
        cells(n, [f"Сведения {n}"] * 4)
    return rows


@pytest.fixture
def prepare(monkeypatch):
    monkeypatch.setattr(
        bank, "COVERS", {bank.title(sample(g, False)): g for g in ("1", "2")}
    )
    monkeypatch.setattr(bank, "PREVIOUS", bank.layout(sample("1", True)))
    monkeypatch.setattr(bank, "PRESENT", bank.layout(sample("1", False)))
    state = store.defaults({})

    def add(g="1", previous=False):
        pages = sample(g, previous)
        digest = sha256(str(pages).encode()).hexdigest()
        url = f"https://uralsib.ru/api/directory-engine/files/rates/102-661_{g}_{digest[:9]}.xlsx"
        title = "Тарифы РКО ЮЛ/ИП " + ("до" if previous else "с") + " 30.11.2026 г."
        doc = dict(
            bank="uralsib",
            title=title,
            active=True,
            id=digest[:32],
            date=NOW,
            hash=digest,
            url=url,
            plan="",
            kind="xlsx",
            start="",
            capture=dict(
                id="a" * 64,
                revision=identity("revision.v1", "uralsib", url, "", "", digest),
                parent=ROOT,
            ),
        )
        doc["rows"] = reading.enrich("uralsib", pages, [])
        store.prepare_rows(state, doc, doc["rows"])
        state["docs"].insert(0, doc)
        return state, doc, pages

    return add


def test_footnote_only_change_and_branch_scope(prepare):
    for g in ("1", "2"):
        for previous in (False, True):
            s, d, p = prepare(g, previous)
            assert verification.approve_verified(s, d, p) == (48 if g == "1" else 12)
            assert verification.approve_verified(s, d, p) == 0
            assert all(
                r["proof"]["effective"]["loc"] == "Титул.лист · G6" for r in d["rows"]
            )
    assert resolution.view(s, "2026-11-01")[0] == []
    assert len(s["history"]) == 20
    grouped = regions.group_events(s["history"])
    assert len(grouped) == 8
    for event in change_notes.annotate(s, grouped):
        assert event["kind"] == "Условия" and event["service"] == "payment"
        assert event["before"] == event["amount"] and event["start"] == "2026-11-30"
        assert "Цифровую зарплату" in event["analysis"]["impact"]
        assert event["analysis"]["after"]["amendment"] == dict(
            loc=bank.loc(84), quote=EXCLUSION
        )
    old = next(d for d in s["docs"] if d["id"] == event["previous"])
    source = next(r for r in old["rows"] if r["id"] == event["previousRow"])
    source["footnotes"] = []
    assert not change_notes.payment_amendment(
        old, next(d for d in s["docs"] if d["id"] == event["doc"]), event
    )
    for day in ("2026-11-02", "2026-11-29", "2026-11-30"):
        for city in (*bank.CENTRAL, "Казань"):
            rows, conflicts = resolution.view(s, day, city)
            assert len(rows) == 12 and not conflicts
            assert {r["region"] for r in rows} == {
                city if city in bank.CENTRAL else bank.OUTSIDE
            }
            assert all(r["geographicRule"] == "branch" for r in rows)
            by_cell = {r["cell"]: r for r in rows}
            assert by_cell["G4"]["amount"] == 1233 and by_cell["I25"]["amount"] == 0
            assert by_cell["E13"]["limit"] == 10 and by_cell["E13"]["amount"] == 72
            assert by_cell["C5"]["amount"] == 411 and "льготы" in by_cell["C5"]["note"]
    row = by_cell["C5"]
    assert not regions.matches_region(dict(row, approved=False), "Казань")
    assert not regions.matches_region(row, "Москва")
    assert not regions.matches_region(row, "Неведомый регион")


@pytest.mark.parametrize(
    "name",
    [
        "digest",
        "archive",
        "start",
        "end",
        "ocr",
        "plan",
        "cover",
        "order",
        "date",
        "title",
        "source",
        "revision",
        "profile",
        "cell",
        "heading",
        "opened",
        "limit",
        "note",
        "channel",
    ],
)
def test_unconfirmed_provenance_or_layout_stays_pending(prepare, name):
    s, d, p = prepare()
    if name == "digest":
        d["hash"] = "a" * 64
    if name == "archive":
        d["title"] = "Тарифы РКО до 30.11.2026"
    if name == "start":
        d["start"] = "2026-11-29"
    if name == "end":
        d["end"] = "2026-12-31"
    if name == "ocr":
        d["ocr"] = True
    if name == "plan":
        d["plan"] = "План"
    if name == "cover":
        p[bank.COVER] = "ВВЕДЕНО В ДЕЙСТВИЕ с 30.11.2026"
    if name == "order":
        p[bank.ORDER] = p[bank.ORDER].replace("01.11", "01.12")
    if name == "date":
        p[bank.COVER] = p[bank.COVER].replace("30.11", "31.11")
    if name == "title":
        p[bank.TITLE + "14"] = "Другая зона"
    if name == "source":
        d["capture"]["parent"] = "https://example.org"
    if name == "revision":
        d["capture"].pop("revision")
    if name == "profile":
        d["profile"] = {"region": "Москва"}
    if name == "cell":
        p[bank.loc(4)] = p[bank.loc(4)].replace("601 руб.", "601%")
    if name == "heading":
        p[bank.loc(2)] += " другая колонка"
    if name == "opened":
        p[bank.loc(25)] += " за плату"
    if name == "limit":
        p[bank.loc(12)] += " исключение"
    if name == "note":
        p[bank.loc(84)] += " другая сноска"
    if name == "channel":
        d["channel"] = "news"
    assert verification.approve_verified(s, d, p) == 0


def test_replacement_requires_a_bound_end_and_prior_sheet(prepare):
    s, d, p = prepare(previous=True)
    d["title"] = "Тарифы РКО с 02.11.2026"
    assert verification.approve_verified(s, d, p) == 0
    assert not list(bank.packages(p, {"region": "Москва"}))
    assert not list(
        bank.packages({**p, bank.COVER: p[bank.COVER].replace("02.11", "30.11")})
    )


def test_amount_change_is_separable_from_a_column_or_unit_change(prepare):
    s, d, p = prepare()
    shifted = {**p, bank.loc(13): p[bank.loc(13)].replace("72 руб.", "2 115 руб.")}
    assert bank.layout(shifted) == bank.PRESENT
    assert (
        next(x for x in bank.packages(shifted) if x["cell"] == "E13")["amount"] == 2115
    )
    for row in d["rows"]:
        if row["cell"] == "E13":
            row["cellText"] = "свыше - 1 руб."
        if row["cell"] == "G4":
            row["amount"] = 123
        if row["cell"] == "I25":
            row["fixed"] = 0
    assert verification.approve_verified(s, d, p) == 36
    assert all(
        not r["approved"] for r in d["rows"] if r["cell"] in {"E13", "G4", "I25"}
    )
