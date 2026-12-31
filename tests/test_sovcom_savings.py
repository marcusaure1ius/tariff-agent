from datetime import datetime, timedelta

import pytest

from app import placement_data, placement_notices, placements, sources, store
from app.savings import Scenario
from app.source_map import SOVCOM_SAVINGS_RULES as RULES

NOW = datetime(2026, 12, 29, 9, tzinfo=store.TZ)
AT = NOW.isoformat()


def setup_book(monkeypatch):
    # Synthetic fragments exercise the contract only. The original and
    # parsed content fingerprints are checked separately on the public DOCX.
    blocks = {f"Абзац {n}": f"Учебное условие {n}" for n in range(1, 90)}
    monkeypatch.setattr(
        placement_notices, "SOVCOM_TEXT", placement_notices.text_digest(blocks)
    )
    doc = dict(
        id=store.uid(),
        bank="sovcom",
        kind="docx",
        url=RULES,
        title="Накопительный счёт",
        date=AT,
        active=True,
        rows=[],
        hash=placement_notices.SOVCOM_DOCX,
    )
    attempt = dict(url=RULES, state="ok", at=AT, channel="tariffs", kind="file")
    file = placement_data.Material("sovcom", ("savings",), "book", doc, attempt)
    file.blocks = blocks
    return file


def test_official_savings_form_is_not_a_rate_or_tax_reserve(monkeypatch):
    book = setup_book(monkeypatch)
    assert sources.placement_topics("sovcom", RULES) == ("savings",)
    assert not sources.placement_topics("sovcom", RULES + "?other=1")
    assert sources.placement_only(book.item)
    section = [s for s in sources.inventory({}, "sovcom") if s["url"] == RULES]
    assert len(section) == 1 and section[0]["kind"] == "file"
    page = sources.PLACEMENTS["sovcom"]["savings"]
    attempts = [book.attempt, dict(url=page, state="error", at=AT, reason="HTTP 401")]
    monkeypatch.setattr(store, "pages", lambda doc: book.blocks)
    s = store.defaults(
        dict(docs=[book.item], checks=dict(sovcom=dict(date=AT, attempts=attempts)))
    )

    def compare(product="savings", start=NOW.date()):
        scenario = Scenario(
            product=product,
            days=1,
            amount=1000000,
            start=start,
            share=6 if product == "tax" else None,
        )
        return placements.comparison(
            s, placements.Comparison(scenario=scenario, banks=("sovcom",)), NOW
        )

    report = compare()
    assert not report["rows"] and not report["compared"] and not report["groups"]
    (notice,) = report["notices"]
    assert "дата" in notice["action"] and "10 млн" in notice["summary"]
    assert not {"income", "rank", "rate"}.intersection(notice)
    locations = [5, 13, 77, 78, 79, 80, 81, 86, 87]
    assert [item["loc"] for item in notice["proof"]] == [
        f"Абзац {n}" for n in locations
    ]
    assert all(
        item["quote"] == book.blocks[item["loc"]] and item["url"] == RULES
        for item in notice["proof"]
    )
    assert not compare("tax")["notices"]
    assert not compare(start=NOW.date() - timedelta(days=1))["notices"]
    assert not s["history"]
    book.attempt["state"] = "parse_error"
    assert not compare()["notices"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("hash", "0" * 64),
        ("active", False),
        ("url", RULES + "/new"),
        ("ocr", True),
        ("kind", "pdf"),
        ("clipped", True),
        ("region", "Москва"),
    ],
)
def test_changed_form_is_not_carried_forward(field, value, monkeypatch):
    book = setup_book(monkeypatch)
    book.item[field] = value
    assert placement_notices.notice("sovcom", "savings", [book], NOW) is None


def test_unreliable_text_and_duplicate_active_versions_are_suppressed(monkeypatch):
    book = setup_book(monkeypatch)

    def read(*items, at=NOW):
        return placement_notices.notice("sovcom", "savings", items, at)

    assert read(book)
    assert not read(book, book) and not read(book, at=NOW + timedelta(days=2))
    book.attempt["deferredAt"] = AT
    assert not read(book)
    del book.attempt["deferredAt"]
    book.blocks["Абзац 5"] = "Указана иная дата"
    assert not read(book)
    del book.blocks["Абзац 5"]
    assert not read(book)
