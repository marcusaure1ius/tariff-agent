"""Check product limits without treating a maximum as a contracted price."""

import hashlib
from datetime import timedelta

import pytest
from test_placements import NOW, dataset, request

from app import official_pages, placements, sources, store
from app import placement_notices as notices
from app.capture_contract import identity
from app.source_map import URAL_CLASSIC, URAL_CONDITIONS


def hexed(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def evidence(monkeypatch):
    lines = [f"Строка {idx}" for idx in range(30)]
    lines[0] = "Депозит «Классический»"
    lines[1] = "до 7,38%"
    lines[2] = "годовая ставка"
    lines[-1] = "Посмотреть все условия"
    lines[15] = "Минимум 500 000 ₽"
    key = hexed("\n".join([lines[0], "RATE", *lines[2:]]))
    monkeypatch.setattr(notices, "URAL_TEMPLATE", key)
    text = "Заголовок\n[…]\n" + "\n".join(lines) + "\nПодвал"
    seven = [f"Строка {idx}" for idx in range(60)]
    seven[28] = "5.1. Учебная ставка из заявки. В случае продления условия другие."
    seven[40] = "6.1. Обычный продукт"
    eight = [f"Новый текст {idx}" for idx in range(7)] + ["6.2. Другой продукт"]
    blocks = {"Стр. 7": "\n".join(seven), "Стр. 8": "\n".join(eight)}
    monkeypatch.setattr(notices, "URAL_TEXT", notices.text_digest(blocks))
    monkeypatch.setattr(store, "pages", lambda _: blocks)
    monkeypatch.setattr(official_pages, "read_text", lambda page: page["demo"])
    now = NOW.isoformat()
    s = dataset("uralsib")
    check = s["checks"]["uralsib"]
    digest = hexed("Контрольная редакция")
    monkeypatch.setattr(notices, "URAL_DIGEST", digest)
    file = dict(
        url=URAL_CONDITIONS,
        observed=now,
        id="both",
        revision=identity("revision.v1", "uralsib", URAL_CONDITIONS, "", "", digest),
    )
    check.update(captureId="both", pageIds=["page"], files=[file])
    s["official_pages"] = [
        dict(
            id="page",
            first=now,
            last=now,
            active=True,
            bank="uralsib",
            url=URAL_CLASSIC,
            source=URAL_CLASSIC,
            latestCheck="both",
            title=lines[0],
            clipped=True,
            hash=hexed(text),
            demo=text,
        )
    ]
    s["docs"] = [
        dict(
            id="book",
            date=now,
            bank="uralsib",
            url=URAL_CONDITIONS,
            title="Условия",
            kind="pdf",
            active=True,
            hash=digest,
            rows=[],
        )
    ]
    return s


def selected(s, amount=500000, **overrides):
    options = (
        dict(product="deposit", amount=amount, days=30, start=NOW.date()) | overrides
    )
    scenario = request(**options).scenario
    return placements.comparison(
        s, placements.Comparison(banks=["uralsib"], scenario=scenario), NOW
    )


def test_independent_sources_for_the_product_and_single_pdf():
    links = [
        r
        for r in sources.inventory({}, "uralsib")
        if r["url"] in {URAL_CLASSIC, URAL_CONDITIONS}
    ]
    assert sorted(x["kind"] for x in links) == ["file", "page"]
    assert all(x["directions"] == ["deposit"] for x in links)
    assert not sources.placement_topics("uralsib", URAL_CLASSIC + "-online")


@pytest.mark.parametrize(
    "amount,days,reason",
    [
        ("100000", 30, "400 000 ₽"),
        ("499999.99", 1, "0,01 ₽"),
        ("500000", 1, "Сумма и срок подходят"),
        ("500001", 730, "Сумма и срок подходят"),
    ],
)
def test_limits_only_and_two_originals(evidence, amount, days, reason):
    report = selected(evidence, amount, days=days)
    assert not report["rows"] and not report["compared"] and not report["groups"]
    assert len(report["gaps"]) == 1 and not report["archivedNotices"]
    (note,) = report["notices"]
    assert reason in note["eligibility"] and "до 7,38%" in note["summary"]
    assert {p["id"] for p in note["proof"]} == {"book", "page"}
    assert {p["loc"] for p in note["proof"]} == {"Стр. 7", "Стр. 8", notices.SITE}
    assert not any("Другой продукт" in p["quote"] for p in note["proof"])
    assert not set(note) & {"income", "rank", "rate", "grid", "comparable"}
    overview = placements.overview(evidence, NOW)
    item = next(
        x
        for x in overview["items"]
        if x["product"] == "deposit" and x["bank"] == "uralsib"
    )
    assert not item["terms"] and not item["comparable"] and not item["complete"]
    assert "eligibility" not in item["notice"]


def test_combined_limits_and_unsupported_scopes(evidence):
    (item,) = selected(
        evidence, "1000", early=NOW.date() + timedelta(days=4), promo=True
    )["notices"]
    note = item["eligibility"]
    assert (
        "не хватает" in note
        and "досрочное" in note
        and "акции" in note
        and "подходят" not in note
    )
    for query in (
        dict(product="overnight", days=1),
        dict(product="savings"),
        dict(start=NOW.date() - timedelta(days=1)),
        dict(currency="USD"),
    ):
        assert not selected(evidence, **query)["notices"]


@pytest.mark.parametrize(
    "before,after,allow",
    [
        ("до 7,38%", "до 9.1%", True),
        ("Заголовок", "Другое меню", True),
        ("до 7,38%", "7,38%", False),
        ("до 7,38%", "от 7,38%", False),
        ("до 7,38%", "до 108%", False),
        ("до 7,38%", "до 0%", False),
        ("до 7,38%", "до 01,7%", False),
        ("до 7,38%", "до 7,3845%", False),
        ("Депозит «Классический»", "Депозит «Классический-Online»", False),
        (
            "Депозит «Классический»",
            "Депозит «Классический»\nДепозит «Классический»",
            False,
        ),
        ("Минимум 500 000 ₽", "Минимум 600 000 ₽", False),
        ("Минимум 500 000 ₽", "[…]", False),
        ("Минимум 500 000 ₽", "Для новых клиентов", False),
        ("Подвал", "Посмотреть все условия", False),
    ],
)
def test_only_unambiguous_ceiling_can_vary(evidence, before, after, allow):
    item = evidence["official_pages"][0]
    item["demo"] = item["demo"].replace(before, after)
    item["hash"] = hexed(item["demo"])
    notes = selected(evidence)["notices"]
    assert bool(notes) == allow
    if after == "до 9.1%":
        assert "до 9,1%" in notes[0]["summary"]


@pytest.mark.parametrize(
    "fault",
    [
        "source",
        "old",
        "missing",
        "hash",
        "ocr",
        "archive",
        "clipped",
        "ambiguous",
        "scope",
        "wrong_pdf",
        "wrong_text",
        "expired",
        "later",
        "not_delivered",
    ],
)
def test_neither_a_web_page_nor_a_stale_book_can_publish_the_summary(evidence, fault):
    page = evidence["official_pages"][0]
    doc = evidence["docs"][0]
    check = evidence["checks"]["uralsib"]
    if fault == "source":
        page["url"] += "/other"
    elif fault == "old":
        page["latestCheck"] = "previous"
    elif fault == "missing":
        evidence["docs"] = []
    elif fault == "hash":
        page["hash"] = "a" * 64
    elif fault == "archive":
        doc["active"] = False
    elif fault == "ambiguous":
        evidence["docs"].append(dict(doc, id="second"))
    elif fault == "scope":
        doc["profile"] = dict(region="Москва")
    elif fault == "wrong_pdf":
        doc["hash"] = hexed("другой PDF")
    elif fault == "wrong_text":
        store.pages(doc)["Стр. 8"] += "ещё один пункт"
    elif fault == "expired":
        visit = next(r for r in check["attempts"] if r["url"] == URAL_CONDITIONS)
        doc["date"] = visit["at"] = check["files"][0]["observed"] = (
            NOW - timedelta(days=1)
        ).isoformat()
    elif fault == "later":
        check["pageIds"] = []
    elif fault == "not_delivered":
        check["files"] = []
    else:
        doc[fault] = True
    result = selected(evidence)
    assert not result["rows"] and not result["notices"]


def test_agent_can_explain_shortage_but_not_alert_on_headline(evidence, monkeypatch):
    from app import research_tools, snapshots

    monkeypatch.setattr(snapshots, "read", lambda *a, **k: evidence)
    actual = placements.comparison
    monkeypatch.setattr(
        placements, "comparison", lambda state, q: actual(state, q, NOW)
    )
    scenario = request(product="deposit", days=30, amount=450000).scenario
    report = research_tools.execute(
        research_tools.Read(
            tool="placement",
            question="Что предлагает Уралсиб?",
            scenario=scenario,
            banks=["uralsib"],
        )
    )
    (note,) = report["items"]
    assert "50 000 ₽" in note["text"]
    assert note["url"] == URAL_CLASSIC and note["kind"] == "estimate"
    assert (
        not report["compared"]
        and not note["comparable"]
        and note["income"] is None
        and note["rate"] is None
    )
