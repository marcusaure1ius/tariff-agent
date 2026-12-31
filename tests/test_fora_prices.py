"""A refreshed price is context for a gap, never proof of the effective date."""

from copy import deepcopy

import pytest

from app import main, reviewed, store
from app import reference_fees as fees
from app.capture_contract import identity

DAY = "2026-12-30"
STAMP = DAY + "T10:00:00+03:00"


def layout(link):
    form = fees.FORMS[link]
    original = ["Условие"] * 59
    for idx, line in enumerate(form.amounts):
        original[line - 1] = f"Пакет {form.plan} {125 + idx * 150} руб."
    pages = {f"Стр. {j}": "Примечание" for j in range(1, form.pages + 1)}
    pages["Стр. 1"] = "\n".join(original)
    pages[f"Стр. {form.pages}"] += "\nДата актуализации 13.11.2026 г."
    return pages


@pytest.fixture()
def state(monkeypatch):
    monkeypatch.setattr(store, "now", lambda: STAMP)
    books = {link: layout(link) for link in fees.FORMS}
    monkeypatch.setattr(store, "pages", lambda doc: books[doc["url"]])
    docs = []
    check = dict(captureId="c" * 64, date=STAMP, attempts=[], files=[])
    for i, (link, form) in enumerate(fees.FORMS.items()):
        key = str(i + 1) * 64
        rev = identity("revision.v1", "fora", link, "", "", key)
        monkeypatch.setitem(
            fees.FORMS,
            link,
            form._replace(fingerprint=fees.inspect(books[link], form)[0]),
        )
        check["attempts"].append(
            dict(url=link, state="ok", channel="tariffs", segment="", region="")
        )
        check["files"].append(
            dict(url=link, id=check["captureId"], revision=rev, parent="")
        )
        docs.append(
            dict(
                url=link,
                id="file" + str(i),
                hash=key,
                bank="fora",
                kind="pdf",
                active=True,
                capture={"revision": rev},
                rows=[],
            )
        )
    return dict(docs=docs, sources=[], checks={"fora": check}), books


def example(state, day=DAY, **options):
    refs = reviewed.offers(state, day, main.Compare(**options, detail=True))
    return refs.get("fora", {}).get("monthly", [])


def test_price_and_stamp_never_become_effective_quotes(state):
    data, books = state
    unchanged = deepcopy(data)
    rows = example(data, region="Москва", segment="ИП")
    assert len(rows) == 2
    assert all(not r["comparable"] and not r["start"] and not r["region"] for r in rows)
    assert all(
        r["kind"] == "printed" and r["updatedOn"] == "2026-11-13" and r["amount"] == 125
        for r in rows
    )
    assert [r["amount"] for r in rows[0]["prepaid"]] == [275, 425, 575]
    assert not rows[1]["prepaid"]
    assert data == unchanged and not any(d["rows"] for d in data["docs"])
    assert example(data, region="Казань") == rows
    assert not example(data, "2026-12-29")
    assert not example(data, service="payment")
    assert not example(data, category="Кредиты")
    book = books[fees.ALL]
    book["Стр. 1"] = book["Стр. 1"].replace("125 руб.", "1 550 руб.")
    book["Стр. 5"] = book["Стр. 5"].replace("13.11", "20.12")
    adjusted = example(data)
    assert adjusted[0]["amount"] == 1550 and adjusted[0]["updatedOn"] == "2026-12-20"
    assert adjusted[1] == rows[1]


@pytest.mark.parametrize(
    "case",
    [
        "clock",
        "title",
        "note",
        "future",
        "invalid",
        "amount",
        "zero",
        "removed",
        "ocr",
        "start",
        "scoped",
        "rejected",
        "duplicate",
        "failure",
        "parent",
        "other_check",
        "revision",
        "disagree",
        "no_receipt",
        "stale",
        "unknown",
        "missing_page",
    ],
)
def test_each_package_requires_its_own_intact_receipt_and_entire_text(
    case, state, monkeypatch
):
    data, books = state
    first, other = example(data)
    check = data["checks"]["fora"]
    doc = data["docs"][0]
    record = check["files"][0]
    page = books[fees.ALL]
    if case == "clock":
        check["date"] = "2026-12-29T23:50:00+03:00"
        assert not example(data)
        return
    if case == "title":
        page["Стр. 1"] = page["Стр. 1"].replace("Пакет", "Другое")
    if case == "note":
        page["Стр. 2"] += " Новое условие"
    if case == "future":
        page["Стр. 5"] = page["Стр. 5"].replace("2026", "2027")
    if case == "invalid":
        page["Стр. 5"] = page["Стр. 5"].replace("13.11", "41.13")
    if case == "amount":
        page["Стр. 1"] = page["Стр. 1"].replace("125 руб.", "1,25 руб.")
    if case == "zero":
        page["Стр. 1"] = page["Стр. 1"].replace("125 руб.", "0 руб.")
    if case == "removed":
        doc.update(active=False)
    if case == "ocr":
        doc["ocr"] = {"Стр. 1": True}
    if case == "start":
        doc["start"] = "2026-12-01"
    if case == "scoped":
        doc["profile"] = {"region": "Москва"}
    if case == "rejected":
        doc["rows"] = [{"status": "rejected"}]
    if case == "duplicate":
        data["docs"].append(deepcopy(doc))
    if case == "failure":
        record["parseFailure"] = "ValueError"
    if case == "parent":
        record["parent"] = "https://example.org"
    if case == "other_check":
        record["id"] = "e" * 64
    if case == "revision":
        doc["capture"]["revision"] = "0" * 64
    if case == "disagree":
        check["attempts"].append(dict(check["attempts"][0], state="error"))
    if case == "no_receipt":
        check["files"].pop(0)
    if case == "stale":
        check["attempts"][0]["state"] = "deferred"
    if case == "unknown":
        monkeypatch.setattr(
            fees.sources, "inventory", lambda *args: [dict(url=fees.LUCKY, kind="file")]
        )
    if case == "missing_page":
        page.pop("Стр. 2")
    assert example(data) == [other]
    assert first["plan"] != other["plan"]
