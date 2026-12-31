"""First observation by the collector can share bytes with a manual import."""

from copy import deepcopy

import pytest

from app import market, store

ROOT = "https://www.tbank.ru/business/tariffs/"
URL = ROOT + "#table-0"
DAY = "2027-01-01"
QUOTE = """Тарифный пакет «Старт»
Действует с 01.01.2027
Регион: Россия
Сегмент: ИП
Переводы физическим лицам 2 %"""


def table(n, value=QUOTE, url=ROOT, *, legacy=False):
    record = dict(
        date=f"2027-01-0{n}T09:00:00+03:00",
        tables=[[url, 0, value]],
        logs=[],
        count=0,
    )
    if not legacy:
        record["captureId"] = f"check-{n}"
    market.save_check("tbank", record)
    return store.load()


def test_first_capture_verifies_legacy_table_once_and_preserves_original():
    (initial,) = table(1, legacy=True)["docs"]
    assert not initial.get("capture") and not initial["rows"][0]["approved"]
    s = table(2)
    [r] = store.active_rows(s, DAY)
    assert r["amount"] == 2 and r["auto"] and r["source"] == URL
    assert r["proof"]["digest"] == initial["hash"]
    official, old = s["docs"]
    assert official["capture"]["id"] == "check-2"
    assert official["date"] == "2027-01-02T09:00:00+03:00"
    assert official["previous"] == old["id"]
    assert old == dict(initial, active=False)
    assert not s.get("notifications") and not s.get("document_events")
    assert not s["history"]
    again = table(3)
    assert again["docs"] == s["docs"] and again["audit"] == s["audit"]
    assert len(again["check_history"]) == 3


def test_unverified_import_cannot_suppress_official_copy_or_lend_it_a_price():
    forged = QUOTE.replace("2 %", "7 %")
    store.ingest(
        "tbank", "upload:table", QUOTE.encode(), "Загрузка", text={"Таблица 1": forged}
    )
    [manual] = store.load()["docs"]
    assert manual["rows"][0]["amount"] == 7
    s = table(2)
    (selected,) = store.active_rows(s, DAY)
    assert selected["amount"] == 2 and selected["doc"] != manual["id"]
    official, old = s["docs"]
    assert old == manual
    assert selected["source"] == URL and selected["auto"]
    assert all(r["amount"] == 2 for r in official["rows"])
    assert not s.get("notifications") and not s.get("document_events")
    assert table(3)["docs"] == s["docs"]


def test_same_public_url_does_not_carry_a_non_official_candidate():
    table(1, legacy=True)
    with store.LOCK:
        current = store.load("docs")
        old = current["docs"][0]
        extra = deepcopy(old["rows"][0])
        extra.update(id="proposal", method="LLM", plan="Не подтверждён")
        old["rows"].append(extra)
        store.commit(current)
    official, original = table(2)["docs"]
    assert len(original["rows"]) == 2
    [row] = official["rows"]
    assert row["approved"] and row["plan"] == "Старт"


def test_explicit_rejection_is_not_reversed_when_receipt_arrives():
    original = table(1, legacy=True)["docs"][0]
    store.approve(
        original["id"],
        original["rows"][0]["id"],
        dict(action="reject", note="Другая услуга"),
    )
    s = table(2)
    assert not store.active_rows(s, DAY)
    row = s["docs"][0]["rows"][0]
    assert row["status"] == "rejected" and row["reason"] == "Другая услуга"


@pytest.mark.parametrize(
    "url", ["https://example.org/fake/", "https://www.tbank.ru/business/news/"]
)
def test_receipt_for_an_unregistered_page_does_not_confirm_a_tariff(url):
    table(1, url=url, legacy=True)
    assert not store.active_rows(table(2, url=url), DAY)


def test_only_subsequent_real_rate_change_notifies():
    table(1, legacy=True)
    table(2)
    update = QUOTE.replace("2 %", "3 %").replace("01.01.", "03.01.")
    table(3, update)
    s = table(4, update)
    assert len(s["document_events"]) == 1
    assert len(s["history"]) == 1
    assert s["history"][0]["before"] == 2 and s["history"][0]["amount"] == 3
