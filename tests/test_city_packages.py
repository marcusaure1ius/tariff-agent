"""Use a synthetic layout in CI. The test deployment checks the full original."""

from copy import deepcopy

import pytest

from app import (
    change_notes,
    exchange,
    reading,
    recheck,
    regions,
    store,
    terms,
    verification,
)
from app import city_packages as city


@pytest.fixture
def book(monkeypatch):
    pages = {
        city.page(1): (
            "Учебный пример\nТАРИФНАЯ КНИГА\nдля юридических лиц\n"
            "и индивидуальных предпринимателей\nАО «Райффайзенбанк»\n"
            "Договоры\nВступает в силу 01 ноября 2026 г."
        )
    }
    for part, first in ((1, 5), (2, 9)):
        root = f"1.{part}."
        cities = (
            "Москва, города, относящиеся к Московской области (Видное, Видное), Санкт-Петербург, а также Клиентов"
            if part == 1
            else "Казань, Омск, заключивших Договор"
        )
        fees = (
            "7 600 руб. 2 800 руб. 0 руб."
            if part == 1
            else "5 200 руб. 1 600 руб. 0 руб."
        )
        rules = {
            i: ["Строка " + str(n) for n in range(50)] for i in range(first, first + 4)
        }
        rules[first][0:5] = [
            f"I.{part}. Обслуживание в городах: {cities} с 6 апреля 2022 г.",
            "№",
            "Пакет",
            city.HEADER,
            root + "1. " + city.TITLE + " " + fees,
        ]
        if part == 1:
            rules[first + 1][10] = "310 платежей 65 платежей Не применимо"
            rules[first + 1][16] = "26 руб. 0 руб."
        else:
            rules[first][39] = "330 платежей 130 платежей Без лимита"
            rules[first + 1][4] = "26 руб. 50 руб. 0 руб."
        for i, lines in rules.items():
            pages[city.page(i)] = "\n".join(lines)
    monkeypatch.setattr(city, "FROZEN", city.template(pages))
    return pages


def read(book, **changes):
    state = store.defaults({})
    rows = reading.enrich("raif", book, [], profile=changes.get("profile"))
    doc = dict(
        id="book",
        bank="raif",
        kind="pdf",
        title="Пример",
        plan="",
        hash="a" * 64,
        start="2026-11-01",
        date="2026-10-20",
        active=True,
        url="https://www.raiffeisen.ru/static/common/business/tariff_book.pdf",
        capture=dict(id="proof"),
        rows=rows,
        profile={},
    )
    doc.update(changes)
    state["docs"].append(doc)
    store.prepare_rows(state, doc, rows)
    return state, doc


def test_clauses_are_scoped_to_each_city_and_basis(book):
    s, d = read(book)
    assert verification.approve_verified(s, d, book) == 25
    assert not s["history"]
    rates = terms.projection(s, "2026-11-01")
    assert len(rates) == 25
    assert set(x["region"] for x in rates) == {
        "Москва",
        "Видное",
        "Санкт-Петербург",
        "Казань",
        "Омск",
    }
    assert not terms.projection(s, "2026-10-31")
    assert len(regions.zones(rates)) == 9
    data = {(r["region"], r["service"], r["plan"]): r for r in rates}
    for name, fee, limit, price in [("Видное", 2800, 65, 26), ("Омск", 1600, 130, 50)]:
        r = data[name, "monthly", "Оптимум"]
        assert r["amount"] == fee and "regional_section" in r["proof"]["checked"]
        assert r["footnotes"][0]["quote"] in book[r["footnotes"][0]["loc"]]
        assert not terms.comparable(r, r)
        p = data[name, "payment", "Оптимум"]
        assert p["amount"] == price and p["limit"] == limit
        assert p["supplements"][0]["quote"] in book[p["supplements"][0]["loc"]]
        assert not terms.charge_for(p, 500)
        assert exchange.conditions(p)["limit"] == limit
        assert exchange.conditions(p)["supplements"][0] == p["supplements"][0]
        assert data[name, "monthly", "Суперноль"]["amount"] == 0
        assert (name, "payment", "Суперноль") not in data
        assert (
            "полный месяц"
            in change_notes.implication(dict(r, before=100))[0].casefold()
        )
    assert verification.approve_verified(s, d, book) == 0


def test_price_change_supported_but_a_note_or_scope_change_is_not(book):
    book[city.page(5)] = book[city.page(5)].replace("2 800 руб.", "3 800 руб.")
    s, d = read(book, profile={"region": "Видное"})
    assert verification.approve_verified(s, d, book) == 5
    assert any(r["amount"] == 3800 and r["approved"] for r in d["rows"])
    assert not list(city.packages(book, {"region": "Архангельск"}))
    moved = dict(book)
    moved[city.page(9)] = moved[city.page(9)].replace(
        city.HEADER, "«ОПТИМУМ» «МАКСИМУМ» «СУПЕРНОЛЬ»"
    )
    assert not list(city.packages(moved))
    for n in (1, 5, 7, 9, 11, 12):
        altered = dict(book)
        altered[city.page(n)] += "\nНовые условия"
        assert not list(city.packages(altered))


@pytest.mark.parametrize(
    "changes",
    [
        {"ocr": {"Стр. 7": {"status": "read"}}},
        {"kind": "txt"},
        {"bank": "wb"},
        {"capture": None},
        {"url": "https://example.org/book.pdf"},
        {"start": "2026-11-25"},
        {"end": "2026-12-31"},
        {"profile": {"segment": "ИП"}},
        {"profile": {"region": "Россия"}},
    ],
)
def test_origin_date_and_unlisted_profiles_fail_closed(book, changes):
    s, d = read(book, **changes)
    assert verification.approve_verified(s, d, book) == 0


@pytest.mark.parametrize(
    "key,value",
    [
        ("region", "Казань"),
        ("amount", 2800),
        ("plan", "Оптимум"),
        ("method", "vision"),
        ("service", "opening"),
        ("exception", ""),
        ("limit", 1),
        ("variant", "Стандарт"),
        ("supplements", ["оценка"]),
        ("footnotes", []),
        ("packagePrice", {}),
    ],
)
def test_never_certify_moved_amount_or_injected_condition(book, key, value):
    s, d = read(book)
    selected = d["rows"][0]
    selected[key] = value
    assert verification.approve_verified(s, d, book, [selected]) == 0
    assert not selected["approved"]


def test_city_expansion_respects_previous_rejection(book):
    s, d = read(book)
    old = deepcopy(d["rows"][0])
    old.update(
        plan="Максимум · Москва",
        status="rejected",
        region="",
        quote=old["quote"] + "\nпрежний разбор",
    )
    d["rows"] = [old]
    fresh = list(city.packages(book))
    selected = recheck.merge(s, d, fresh)
    assert old in d["rows"] and not old["approved"]
    assert not any(r["loc"] == "Стр. 5" and r["plan"] == "Максимум" for r in selected)
    assert any(r["loc"] == "Стр. 9" and r["plan"] == "Максимум" for r in selected)


@pytest.fixture
def tiered(book, monkeypatch):
    from app import raif_transfers as transfer

    for section, loc, i, j in ((1, 6, 26, 55), (2, 10, 14, 35)):
        lines = book[city.page(loc)].splitlines()
        lines.extend(["Учебный текст"] * (j - len(lines)))
        lines[i] = (
            transfer.CLAUSE[section]
            + ". Перечисление денежных средств на счета физических лиц, кроме зарплаты"
        )
        lines[i + 1] = " ".join([transfer.NO_FEE] * 4)
        for k, (a, b) in enumerate(
            zip((0, *transfer.LIMITS[:4]), transfer.LIMITS[:5]), 2
        ):
            lines[i + k] = f"от {a} до {b} рублей включительно"
        lines[i + 7] = "2.5% 2% 4% 4.5% 1.5% 2.9%"
        last = "свыше 6 млн. рублей за календарный месяц 10% 10% 10%"
        if section == 1:
            next_page = book[city.page(7)].splitlines()
            next_page[2] = last
            book[city.page(7)] = "\n".join(next_page)
        else:
            lines[i + 8] = last
        book[city.page(loc)] = "\n".join(lines)
    monkeypatch.setattr(city, "FROZEN", city.template(book))
    monkeypatch.setattr(transfer, "LAYOUT", city.template(book, transfers=True))
    return book


def checked_grid():
    # Independently specified physical cells. The original PDF is exercised
    # by qa.raif_transfer_replay outside of the portable synthetic test.
    return [
        [dict(lower=a, upper=b, percent=p) for a, b, p in rows]
        for rows in (
            (
                (0, 700000, 0),
                (700000, 1500000, 2),
                (1500000, 6000000, 4),
                (6000000, None, 10),
            ),
            (
                (0, 500000, 0),
                (500000, 1500000, 2.5),
                (1500000, 6000000, 4.5),
                (6000000, None, 10),
            ),
            (
                (0, 1500000, 0),
                (1500000, 3000000, 1.5),
                (3000000, 6000000, 2.9),
                (6000000, None, 10),
            ),
        )
    ]


@pytest.fixture
def grid(monkeypatch):
    from app import raif_transfers as transfer

    grids = {1: checked_grid(), 2: checked_grid()}
    monkeypatch.setattr(transfer, "evidence", lambda *args: grids)
    return grids


def test_both_sections_need_physical_column_evidence(tiered):
    s, d = read(tiered)
    assert verification.approve_verified(s, d, tiered) == 25
    proposals = [r for r in d["rows"] if r["service"] == "person"]
    assert len(proposals) == 15
    for r in proposals:
        assert not r["approved"] and "в оригинале PDF" in r["checkReason"]
        assert r.get("proof") is None


def test_verified_bands_are_not_one_flat_fee(tiered, grid):
    s, d = read(tiered)
    assert verification.approve_verified(s, d, tiered) == 40
    confirmed = terms.projection(s, "2026-11-01")
    people = [r for r in confirmed if r["service"] == "person"]
    assert len(people) == 15 and len(regions.zones(people)) == 3
    assert not terms.projection(s, "2026-10-31")
    assert verification.approve_verified(s, d, tiered) == 0
    for r in people:
        assert r["amount"] is None and not terms.comparable(r, r)
        assert terms.charge_for(r, 900000) is None
        assert "pdf_grid" in r["proof"]["checked"]
        assert len(r["tiers"]) == 4 and r["tiers"][-1]["upper"] is None
        assert exchange.conditions(r)["tiers"] == r["tiers"]
        assert r["packagePrice"]["capRub"] == 3000000
        assert terms.verified_numbers(r, reading.evidence_text(r))
        assert all(
            x["quote"] in tiered[x["loc"]]
            for x in [r, *r["supplements"], *r["footnotes"]]
        )
        if r["region"] in ("Казань", "Омск"):
            assert r["clause"] == "1.2.10" and not r["supplements"]
            assert r["loc"] == "Стр. 10" and r["footnotes"][0]["loc"] == "Стр. 11"
        else:
            assert r["clause"] == "1.1.11" and r["supplements"][0]["loc"] == "Стр. 7"


@pytest.mark.parametrize(
    "name,expected",
    [("Москва", 3), ("Казань", 3), ("Тула", 0), ("Россия", 0), ("г. Омск", 3)],
)
def test_city_transfer_never_falls_back_to_a_national_price(
    tiered, grid, name, expected
):
    s, d = read(tiered, profile={"region": regions.canonical(name)})
    verification.approve_verified(s, d, tiered)
    prices = [r for r in d["rows"] if r["service"] == "person" and r["approved"]]
    assert len(prices) == expected
    assert all(r["region"] == regions.canonical(name) for r in prices)


@pytest.mark.parametrize(
    "field,wrong",
    [
        ("tiers", checked_grid()[2]),
        ("tiers", []),
        ("clause", "1.2.10"),
        ("amount", 0),
        ("variant", "Стандарт"),
        ("limitUnit", "₽"),
        ("footnotes", []),
        ("supplements", []),
        ("exception", ""),
        ("packagePrice", {}),
        ("unit", "₽"),
        ("period", "месяц"),
        ("cell", "A1"),
        ("plan", "Оптимум"),
        ("method", "llm"),
        ("region", "Омск"),
    ],
)
def test_impossible_to_autoapprove_an_altered_band(tiered, grid, field, wrong):
    s, d = read(tiered)
    r = next(
        r
        for r in d["rows"]
        if r["service"] == "person"
        and r["region"] == "Москва"
        and r["plan"] == "Максимум"
    )
    r[field] = wrong
    assert not verification.approve_verified(s, d, tiered, [r])
    assert not r["approved"]


def test_price_edit_column_mismatch_and_example(tiered, grid):
    grid[2][0][1]["percent"] = 3.2
    # Geometry and text disagree in one plan, in one regional section.
    s, d = read(tiered)
    assert verification.approve_verified(s, d, tiered) == 38
    assert {(r["plan"], r["region"]) for r in d["rows"] if not r["approved"]} == {
        ("Максимум", "Казань"),
        ("Максимум", "Омск"),
    }
    tiered["Стр. 10"] = tiered["Стр. 10"].replace(" 2% ", " 3,2% ")
    s, d = read(tiered)
    assert verification.approve_verified(s, d, tiered) == 40
    selected = next(
        r
        for r in d["rows"]
        if r["region"] == "Омск"
        and r["plan"] == "Максимум"
        and r["service"] == "person"
    )
    assert selected["tiers"][1]["percent"] == 3.2
    tiered["Стр. 10"] = tiered["Стр. 10"].replace("2.5%", "4%")
    grid[2][1][1]["percent"] = 4
    # The numeric illustration of Оптимум still shows a different fee.
    assert not any(r["region"] == "Омск" for r in city.packages(tiered))


@pytest.mark.parametrize("n", [1, 5, 6, 7, 8, 9, 10, 11, 12])
def test_revision_of_any_linked_clause_requires_review(tiered, n):
    tiered[city.page(n)] += "\nСтавка применяется только по рабочим дням"
    assert not list(city.packages(tiered))


def test_upper_limit_cannot_turn_into_an_adjacent_price():
    phrase = "от 500 000 до 1 540 300 рублей\nвключительно"
    assert terms.number_in(phrase, 1540300)
    assert not terms.number_in(phrase, 1540)
    assert not terms.number_in(phrase, 300)
    table = "до 1 540 300 руб."
    assert terms.number_in(table, 1540) and terms.number_in(table, 300)
    assert not terms.number_in(table, 1540300)


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "no_grid",
        "hidden_rate",
        "two_rates",
        "wrong_order",
        "missing_band",
        "wrong_currency",
        "column_span",
        "wrong_bounds",
        "rotation",
    ],
)
def test_reading_order_does_not_define_the_pdf_column(fault):
    """Off-screen layout double for I.2, with independently placed cell labels."""
    from app import raif_transfers as t

    levels = (239, 266, 295, 324, 351, 378, 400)
    bars = (461, 595, 716, 830)
    separators = (
        {239, 266, 295, 324, 378, 400},
        {239, 266, 324, 378, 400},
        {239, 324, 351, 378, 400},
    )
    content = {
        (0, 239): t.NO_FEE,
        (0, 266): t.NO_FEE,
        (0, 295): "2%",
        (0, 324): "4%",
        (0, 378): "10 %",
        (1, 239): t.NO_FEE,
        (1, 266): "2.5%",
        (1, 324): "4.5%",
        (1, 378): "10 %",
        (2, 239): t.NO_FEE,
        (2, 324): "1.5%",
        (2, 351): "2.9%",
        (2, 378): "10 %",
    }

    def col(x):
        return next(i for i in range(3) if bars[i] < x < bars[i + 1])

    class Page:
        def close(self):
            pass

        def get_textpage(self):
            return self

        def get_width(self):
            return 595.2 if fault == "rotation" else 842.4

        def get_height(self):
            return 595.2

        def render(self, **opts):
            return self

        def to_pil(self):
            return self

        def getpixel(self, xy):
            x, y = (n / 2 for n in xy)
            i = col(x)
            if fault == "no_grid":
                return 255
            if fault == "column_span" and i == 1 and y == 295:
                return 0
            if fault == "missing_band" and i == 2 and y == 351:
                return 255
            return 0 if y in separators[i] else 255

    def rectangle(text, left, top, right, bottom):
        if left < 400:
            j = levels.index(top - 1)
            if j == 5:
                return "свыше 6 млн. рублей за календарный месяц"
            a, b = [0, 500000, 700000, 1500000, 3000000, 6000000][j : j + 2]
            return f"от {a} до {b + int(fault == 'wrong_bounds')} рублей включительно"
        c = col(left)
        if top < 200:
            pos = (c + int(fault == "wrong_order")) % 3
            return "«" + city.LABELS[pos].upper() + "»"
        if c == 2 and top == 353:
            return {
                "two_rates": "2.9% 10%",
                "wrong_currency": "2.9 руб.",
                "hidden_rate": "",
            }.get(fault, "2.9%")
        return content.get((c, top - 2), "")

    from unittest.mock import patch

    with patch.object(t, "native", rectangle):
        found = t.geometry([Page() for _ in range(10)], 2, city.LABELS)
    if fault:
        assert found is None
    else:
        assert found == checked_grid()


@pytest.fixture
def editions(tiered, grid):
    s, old = read(tiered, id="0" * 32)
    assert verification.approve_verified(s, old, tiered) == 40
    tiered["Стр. 1"] = tiered["Стр. 1"].replace("01 ноября", "01 декабря")
    tiered["Стр. 10"] = (
        tiered["Стр. 10"].replace(" 2% ", " 3,2% ").replace(" 4% ", " 3,9% ")
    )
    grid[2][0][1]["percent"] = 3.2
    grid[2][0][2]["percent"] = 3.9
    _, new = read(
        tiered, id="1" * 32, hash="b" * 64, start="2026-12-01", date="2026-11-20"
    )
    s["docs"].insert(0, new)
    assert verification.approve_verified(s, new, tiered) == 40
    return s


def test_progressive_change_inbox_and_agent(editions, monkeypatch):
    from app import inbox, research_tools

    s = editions
    assert len(s["history"]) == 2
    (grouped,) = regions.group_events(s["history"])
    assert {a["region"] for a in grouped["areas"]} == {"Омск", "Казань"}
    edits = grouped["bandChanges"]
    assert edits == [
        dict(lower=700000, upper=1500000, before=2, after=3.2, deltaPp="1.2"),
        dict(lower=1500000, upper=6000000, before=4, after=3.9, deltaPp="-0.1"),
    ]
    assert grouped["attention"] and "examples" not in grouped
    assert len(s["notifications"]) == 2
    assert all("None" not in n["body"] for n in s["notifications"])
    (notice,) = list(inbox.public_changes(s))
    assert notice["kind"] == "rate" and notice["attention"]
    assert "700 000 ₽ до 1 500 000 ₽ включительно" in notice["body"]
    assert "+1,2 п. п." in notice["body"] and "−0,1 п. п." in notice["body"]
    assert "Омск" in notice["scope"] and "Казань" in notice["scope"]
    monkeypatch.setattr(research_tools.snapshots, "read", lambda *args: s)

    def ask(area=""):
        return research_tools.execute(
            research_tools.Read(
                tool="changes",
                question="Какие изменения в РКО?",
                product="rko",
                banks=["raif"],
                area=area,
            )
        )

    found = ask()
    assert found["count"] == 1
    (row,) = found["items"]
    assert "2 % → 3,2 %" in row["text"] and "None" not in row["text"]
    assert row["analysis"]["bandChanges"] == edits
    assert (
        row["analysis"]["before"]["doc"] == "0" * 32
        and row["analysis"]["after"]["doc"] == "1" * 32
    )
    assert ask("Москва")["count"] == 0
    assert "Омск" not in ask("Казань")["items"][0]["text"]


@pytest.mark.parametrize(
    "problem",
    ["old_proof", "new_proof", "tier", "digest", "scope", "delta", "page", "doc_id"],
)
def test_changed_band_advice_requires_both_verified_books(editions, problem):
    s = editions
    event = deepcopy(s["history"][0])
    new, old = s["docs"]
    prev = next(r for r in old["rows"] if r["id"] == event["previousRow"])
    row = next(r for r in new["rows"] if r["id"] == event["id"])
    if problem == "old_proof":
        prev["proof"]["checked"].remove("pdf_grid")
    elif problem == "new_proof":
        row.pop("proof")
    elif problem == "tier":
        row["tiers"][1]["percent"] = 3.21
    elif problem == "digest":
        old["hash"] = "0" * 64
    elif problem == "scope":
        prev["region"] = "Тула"
    elif problem == "delta":
        event["bandChanges"][0]["deltaPp"] = "9.9"
    elif problem == "page":
        old.update(kind="html", url="https://www.raiffeisen.ru/terms")
    else:
        new["rows"].append(deepcopy(row))
    assert "analysis" not in change_notes.annotate(s, [event])[0]


def test_exact_data_api_marginal_changes_and_limits(editions, monkeypatch):
    monkeypatch.setattr(exchange.snapshots, "read", lambda *args: editions)
    q = exchange.EventQuery(bank="raif", service="person", region="Казань")
    (row,) = exchange.changes(q).items
    assert row.previous is None and row.amount is None and row.unit == "%"
    assert row.previous_document == "0" * 32 and row.evidence.document == "1" * 32
    a, b = row.transfer_band_changes
    assert a.above_rub == 700000 and a.through_rub == 1500000 and a.delta_pp == "1.2"
    assert (
        b.previous_percent == "4.0"
        and b.current_percent == "3.9"
        and b.delta_pp == "-0.1"
    )
    assert exchange.changes(exchange.EventQuery(region="Тула")).total == 0
    for r in editions["docs"][1]["rows"]:
        r.pop("proof", None)
    assert exchange.changes(q).total == 0


@pytest.mark.parametrize(
    "bad",
    [
        "bound",
        "rate",
        "negative",
        "equal",
        "zero",
        "flag",
        "extra",
        "segment",
        "cap",
        "hash",
        "same",
        "doc",
        "section",
    ],
)
def test_bands_keep_the_verified_grid_and_cannot_cross_profiles(editions, bad):
    from app import progressive_changes as subject

    e = editions["history"][0]
    row = next(r for r in editions["docs"][1]["rows"] if r["id"] == e["previousRow"])
    before = deepcopy(dict(row, bank="raif", sourceType="book", digest="a" * 64))
    assert subject.changes(before, e) == e["bandChanges"]
    t = before["tiers"][1]
    if bad == "bound":
        t["lower"] += 1
    elif bad == "rate":
        t["percent"] = float("nan")
    elif bad == "negative":
        t["percent"] = -1
    elif bad == "equal":
        before["tiers"] = deepcopy(e["tiers"])
    elif bad == "zero":
        t["percent"] = 0
    elif bad == "flag":
        t["percent"] = True
    elif bad == "extra":
        t["fixed"] = 50
    elif bad == "segment":
        before["segment"] = "ИП"
    elif bad == "cap":
        before["packagePrice"]["capRub"] = 999
    elif bad == "hash":
        before["digest"] = "8" * 64
    elif bad == "same":
        before["digest"] = before["proof"]["digest"] = e["digest"]
    elif bad == "doc":
        before["sourceType"] = "upload"
    elif bad == "section":
        before["packagePrice"]["section"] = 1
    assert not subject.changes(before, e)


def test_last_band_small_change_visible_without_attention(editions):
    from app import inbox, resolution

    s = editions
    for doc in s["docs"]:
        for row in doc["rows"]:
            if (
                row["service"] == "person"
                and row["plan"] == "Суперноль"
                and row["region"] == "Казань"
                and doc["id"] == "1" * 32
            ):
                row["tiers"][-1]["percent"] = 9.955
                fresh = resolution.refresh_history(s, "raif", row)
                resolution.notify(s, fresh)
                resolution.notify(s, fresh)
    (shown,) = [r for r in inbox.public_changes(s) if "Суперноль" in r["title"]]
    assert "свыше 6 000 000 ₽" in shown["body"] and "−0,045 п. п." in shown["body"]
    assert not shown["attention"] and len(s["notifications"]) == 2


@pytest.mark.parametrize("today", ["2026-11-21", "2026-12-01"])
def test_history_uses_validity_status_and_local_assistant_respects_scope(
    editions, today, monkeypatch
):
    from app import agent, assistant, main

    monkeypatch.setattr(store, "now", lambda: today + "T14:15:00+03:00")
    grouped = regions.group_events(main.history(editions))
    (row,) = change_notes.annotate(editions, grouped)
    assert row["status"] == ("scheduled" if today < "2026-12-01" else "effective")
    assert row["analysis"]["bandChanges"] == row["bandChanges"]
    intent = agent.Intent(section="history", service="person")

    def ask(tail):
        return assistant.fallback(
            "Какие изменения в Райффайзенбанке по переводам физлицам " + tail,
            editions,
            intent=intent,
        )

    assert len(ask("")["rows"]) == 1
    answer = ask("Казань на 01.12.2026")
    assert answer["rows"][0]["region"] == "Казань"
    assert len(answer["rows"][0]["areas"]) == 1
    assert answer["rows"][0]["analysis"]["bandChanges"] == row["bandChanges"]
    assert not ask("Москва").get("rows")
    assert not ask("Казань на 30.11.2026").get("rows")


def test_confirm_both_city_editions_before_grouping_in_assignment(
    editions, monkeypatch
):
    from app import research_tools, task_signals
    from app.task_spec import Condition

    state = editions
    rows = state["history"]
    others = dict(rows[1], previous="3" * 32)
    state["history"] = [rows[0], others]
    monkeypatch.setattr(research_tools.snapshots, "read", lambda *args: state)

    def read_window(known):
        q = research_tools.Read(
            tool="changes",
            question="Какие изменения в РКО?",
            product="rko",
            banks=["raif"],
            changeWatch={"known": known},
        )
        return dict(research_tools.execute(q), tool="changes")

    initial = read_window(None)
    assert initial["count"] == 1 and initial["unverifiedTransitions"] == 1
    condition = Condition(kind="changed")
    old, hit, _, gap = task_signals.evaluate(condition, None, [initial])
    assert not hit and gap and old["rkoEvents"] == [rows[0]["eventKey"]]
    state["history"] = rows
    latest = read_window(old["rkoEvents"])
    assert latest["newTransitions"] == 1
    assert latest["items"][0]["addedRegions"] == [rows[1]["region"]]
    assert len(latest["items"][0]["analysis"]["bandChanges"]) == 2
    saved, hit, _, gap = task_signals.evaluate(condition, old, [latest])
    assert hit and not gap and len(saved["rkoEvents"]) == 2
    assert not read_window(saved["rkoEvents"])["newTransitions"]
