"""An active rule book supports two independent, non-payable notices."""

import hashlib
from copy import deepcopy
from datetime import timedelta

import pytest
from test_bspb_rules import entry, projection
from test_placement_data import NOW, find

from app import bspb_deposits as deposits
from app import bspb_rules as b
from app import fingerprints, official_pages, placement_original, sources, store
from app.capture_contract import identity
from qa.bspb_replay import read

PRODUCTS = ("deposit", "overnight")
LINKS = (b.REGISTER, b.DEPOSITS)


def listing(**update):
    return (
        entry(label=b.DEPOSIT_LABEL, startDate="2025-06-01", file=dict(url=b.DEPOSITS))
        | update
    )


def test_archive_and_tax_have_independent_roles():
    archive = listing(status="ARCHIVE")
    indexed = projection([archive, listing(), entry()], visible=b.DEPOSIT_ROW)
    assert indexed.splitlines()[:2] == list(b.KNOWN)
    assert indexed.count(b.DEPOSIT_ROW) == 1
    assert b.DEPOSIT_ROW in projection([entry(), entry(), listing()])
    assert b.REGISTRY_ROW in projection([entry(), listing(), listing()])
    assert b.DEPOSIT_ROW not in projection([listing()], url=b.SERVICE)
    assert b.DEPOSIT_ROW not in projection([listing()], tab_name="Новости")
    assert sources.placement_only(dict(bank="bspb", url=b.DEPOSITS))
    assert not sources.placement_only(dict(bank="bspb", url=b.REGISTER))
    assert sources.placement_topics("bspb", b.DEPOSITS) == PRODUCTS
    assert [
        x["kind"] for x in sources.inventory({}, "bspb") if x["url"] == b.DEPOSITS
    ] == ["file"]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [listing(), listing()],
        [
            listing(),
            listing(label="Правила проведения депозитных операций юридических лиц"),
        ],
        [listing(status="ARCHIVE")],
        [listing(status="SCHEDULED")],
        [listing(startDate="2026-07-07")],
        [listing(endDate="2026-12-31")],
        [listing(file=None)],
        [listing(file={"url": b.DEPOSITS + "?other"})],
        [listing(url=b.DEPOSITS)],
        [listing(label="Правила вклада")],
    ],
)
def test_page_text_cannot_authorize_an_official_document(rows):
    text = projection([entry(), *rows], visible=b.DEPOSIT_ROW)
    assert b.DEPOSIT_ROW not in text
    assert b.REGISTRY_ROW in text


def test_deposit_only_listing_survives_script_stripping():
    profile = dict(url=b.REGISTER, kind="terms")
    html = projection([listing()], raw=True)
    full = official_pages.sample(html, profile, b.REGISTER)
    plain = "<main>Обновлены тарифы на услуги бизнеса в регионе</main>"
    page = official_pages.sample(plain, profile, b.REGISTER)
    assert official_pages.capture_page(full, page, profile, plain) == full
    assert official_pages.capture_page(full, page, profile, html) == page
    assert (
        official_pages.capture_page(full, page, dict(profile, region="77"), plain)
        == page
    )


@pytest.fixture()
def state(monkeypatch):
    now = NOW.isoformat()
    key = hashlib.sha256(b"fixture").hexdigest()
    pdf = store.ROOT / "files" / (key + ".pdf")
    pdf.parent.mkdir()
    pdf.write_bytes(b"fixture")
    body = {
        f"Стр. {n}": "\n".join(f"Раздел {n}, пункт {i}" for i in range(60))
        for n in range(1, 22)
    }
    body["Стр. 1"] = body["Стр. 1"].replace("Раздел 1, пункт 0", deposits.START)
    store.save_text(key, body)
    monkeypatch.setattr(deposits, "DOCUMENT", (key, placement_original.digest(body)))
    monkeypatch.setattr(fingerprints, "matches_manifest", lambda *args: True)
    s = store.defaults({})
    html = projection([entry(), listing()], raw=True)
    index = official_pages.sample(html, dict(url=b.REGISTER, kind="terms"), b.REGISTER)
    refs = official_pages.merge(s, "bspb", [index], now, "t")
    receipt = dict(
        id="t",
        url=b.DEPOSITS,
        observed=now,
        revision=identity("revision.v1", "bspb", b.DEPOSITS, "", "", key),
    )
    s["docs"].append(
        dict(
            id="publication",
            url=b.DEPOSITS,
            bank="bspb",
            hash=key,
            kind="pdf",
            date=now,
            capture=receipt.copy(),
            active=True,
            rows=[],
        )
    )
    s["checks"]["bspb"] = dict(
        key="bspb",
        date=now,
        captureId="t",
        files=[receipt],
        pageIds=refs,
        attempts=[
            dict(
                url=url,
                kind="terms" if i == 0 else "file",
                channel="tariffs",
                state="ok",
                at=now,
            )
            for i, url in enumerate(LINKS)
        ],
    )
    return s


@pytest.mark.parametrize("product", PRODUCTS)
def test_same_capture_serves_two_scopes_without_repricing_or_backdating(state, product):
    row = find(state, bank="bspb", product=product)
    assert not row["terms"] and not row["complete"] and not row["comparable"]
    (notice,) = read(state, product, NOW)
    assert notice["program"] == "bspb-" + product
    assert (
        "01.06.2025" in notice["editionNote"] and "07.07.2026" in notice["editionNote"]
    )
    assert notice["proof"][0]["quote"] == b.DEPOSIT_ROW
    assert {r["url"] for r in notice["proof"]} == set(LINKS)
    assert ("Невский" in notice["summary"]) == (product == "overnight")
    assert ("Стр. 21" in {r["loc"] for r in notice["proof"]}) == (
        product == "overnight"
    )
    assert not find(state, bank="bspb", product="tax")["notice"]
    assert not read(state, product, NOW + timedelta(days=1))


@pytest.mark.parametrize(
    "failure",
    [
        "stale",
        "redirect",
        "scope",
        "ocr",
        "book-duplicate",
        "other-manifest",
        "different-words",
        "other-text",
        "file",
        "date",
        "missing-index",
        "missing-book",
        "foreign-capture",
        "failed-index",
        "failed-book",
        "other-visit",
        "ambiguous",
        "no-proof",
    ],
)
def test_either_publication_can_invalidate_both_notices(state, monkeypatch, failure):
    page = state["official_pages"][0]
    book = state["docs"][0]
    visit = state["checks"]["bspb"]
    if failure == "stale":
        page["last"] = (NOW - timedelta(days=2)).isoformat()
    if failure == "redirect":
        page["url"] = b.SERVICE
    if failure == "scope":
        book["profile"] = {"region": "Москва"}
    if failure == "ocr":
        book["ocr"] = True
    if failure == "book-duplicate":
        state["docs"].append(dict(deepcopy(book), id="other"))
    if failure == "other-manifest":
        monkeypatch.setattr(fingerprints, "matches_manifest", lambda *args: False)
    if failure == "different-words":
        (store.ROOT / "files" / (book["hash"] + ".json")).write_text("{}")
    if failure == "other-text":
        book["textKey"] = store.save_text(book["hash"], {"Стр. 1": deposits.START})
    if failure == "file":
        (store.ROOT / "files" / (book["hash"] + ".pdf")).write_bytes(b"new")
    if failure == "date":
        monkeypatch.setattr(deposits, "EFFECTIVE", NOW.date() + timedelta(days=1))
    if failure == "missing-index":
        visit["pageIds"] = []
    if failure == "missing-book":
        visit["files"] = []
    if failure == "foreign-capture":
        visit["files"][0]["id"] = "other"
    if failure == "failed-index":
        visit["attempts"][0]["state"] = "error"
    if failure == "failed-book":
        visit["attempts"][1]["state"] = "error"
    if failure == "other-visit":
        page["latestCheck"] = "t2"
    if failure == "ambiguous":
        visit["attempts"].append(visit["attempts"][0].copy())
    if failure == "no-proof":
        book["rows"] = [dict(status="rejected")]
    for product in PRODUCTS:
        assert not read(state, product, NOW)
