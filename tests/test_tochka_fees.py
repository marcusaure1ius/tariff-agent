"""A licence and a transfer belong to separate official books, even in one package."""

import hashlib
import json
from copy import deepcopy

import pytest

from app import fingerprints, main, reviewed, store
from app import tochka_fees as fees
from app.capture_contract import identity

DEC = "2026-12-30"
JAN = "2027-01-01"


def edition(entry, single):
    licence = entry.path.startswith("ao")
    n = 6 if single else 7
    table = ["тест"] * 42
    table[4] = "«Можно всё»" if single else "Развитие Начало Ноль"
    if licence:
        table[10 if single else 13] = "8 000 рублей" if single else "4 200 рублей"
        if not single:
            table[16] = "950 рублей"
    elif single:
        table[13] = (
            "200 штук – входит в Тарифный пакет, свыше - 40 рублей за каждый платеж"
        )
    else:
        for row, count, amount in [
            (17, 60, 50),
            (20, 30, 75 if entry.start != JAN else 79),
        ]:
            table[row : row + 3] = [
                f"{count} шт. бесплатно,",
                f"свыше - {amount} рублей",
                "за каждый платеж",
            ]
    pages = {
        "Стр. 1": entry.path + " " + entry.start,
        "Стр. 2": "\n".join(table),
        f"Стр. {n}": "1. На Тарифном пакете действует единый лимит",
        ("Стр. 7" if single else "Стр. 9"): ("10. Включая" if single else "16. Включая")
        + " переводы",
    }
    raw = json.dumps(pages).encode()
    digest = hashlib.sha256(raw).hexdigest()
    folder = store.ROOT / "files"
    folder.mkdir(exist_ok=True)
    (folder / (digest + ".pdf")).write_bytes(raw)
    (folder / (digest + ".json")).write_bytes(raw)
    return fees.Edition(entry.path, entry.start, digest, fingerprints.digest(pages))


def prepare(monkeypatch, day, *, new=False):
    check = dict(captureId="visit", date=day + "T11:00:00+03:00", files=[], attempts=[])
    monkeypatch.setattr(store, "now", lambda: check["date"])
    state = dict(docs=[], checks={"tochka": check})
    for name in ("STANDARD", "ALL"):
        books = tuple(edition(e, name == "ALL") for e in getattr(fees, name))
        monkeypatch.setattr(fees, name, books)
        for e in (books[0], books[2 if new else 1]):
            root = fees.ROOT + e.path + "/"
            link = root + "update-" + e.start.replace("-", "") + "/"
            active = root + "active/"
            for url in [active, link]:
                revision = identity("revision.v1", "tochka", url, "", "", e.digest)
                check["files"].append(
                    dict(id="visit", revision=revision, url=url, parent=fees.INDEX)
                )
                check["attempts"].append(dict(url=url, state="ok", channel="tariffs"))
            state["docs"].append(
                dict(
                    id=e.path,
                    date=day,
                    bank="tochka",
                    hash=e.digest,
                    active=True,
                    kind="pdf",
                    url=link,
                    origins=[dict(url=active)],
                    start=e.start,
                    rows=[],
                    capture=dict(revision=revision),
                )
            )
    return state


def offers(s, day=DEC, **opts):
    return reviewed.offers(s, day, main.Compare(detail=True, **opts)).get("tochka", {})


def test_pairs_and_controls(monkeypatch):
    s = prepare(monkeypatch, DEC)
    data = offers(s, region="Москва", segment="ИП")
    assert [(x["plan"], x["amount"]) for x in data["monthly"]] == [
        ("Начало", 950),
        ("Развитие", 4200),
        ("Можно всё", 8000),
    ]
    assert [(x["limit"], x["amount"]) for x in data["payment"]] == [
        (30, 75),
        (60, 50),
        (200, 40),
    ]
    for fee, transfer in zip(data["monthly"], data["payment"], strict=True):
        assert not fee["comparable"] and not transfer["comparable"]
        assert (
            fee["doc"] != transfer["doc"]
            and fee["kind"] == transfer["kind"] == "paired"
        )
        for row, other in ((fee, transfer), (transfer, fee)):
            assert row["companion"]["doc"] == other["doc"]
            assert row["companion"]["quote"] == other["quote"]
            assert row["companion"]["digest"] == other["digest"]
            assert row["companion"]["amount"] == other["amount"]
            assert row["source"].startswith(fees.ROOT) and row["loc"] == "Стр. 2"
            assert not row["region"] and "delta" not in row
    assert data["payment"][2]["publishedStart"] == "2026-12-01"
    assert data["payment"][2]["companion"]["publishedStart"] == "2026-11-16"
    assert set(offers(s, service="monthly")) == {"monthly"}
    assert set(offers(s, service="payment")) == {"payment"}
    assert not offers(s, service="person") and not offers(s, category="loan")
    assert not offers(s, "2026-12-29") and not offers(s, JAN)
    assert not offers(s, segment="Розница")


@pytest.mark.parametrize(
    "change",
    [
        "failed-active",
        "different-hash",
        "second-download",
        "no-current",
        "old-visit",
        "parent",
        "detached",
        "region",
        "archive",
        "rejected",
        "changed-text",
        "changed-original",
        "two-active",
        "capture",
        "date",
        "missing-license",
        "segment",
        "missing-active",
    ],
)
def test_require_both_current_files_and_matching_publication(monkeypatch, change):
    s = prepare(monkeypatch, DEC)
    check = s["checks"]["tochka"]
    licence, bank = s["docs"][:2]
    first, published = check["files"][:2]
    if change == "failed-active":
        check["attempts"][0]["state"] = "error"
    elif change == "different-hash":
        first["revision"] = published["revision"]
    elif change == "second-download":
        check["files"].append(deepcopy(published))
    elif change == "no-current":
        check["files"].pop(0)
    elif change == "old-visit":
        published["id"] = "old"
    elif change == "parent":
        published["parent"] = "https://example.org/unrelated"
    elif change == "detached":
        bank["origins"][0]["detached"] = True
    elif change == "region":
        bank["profile"] = {"region": "Москва"}
    elif change == "archive":
        licence["referenceOnly"] = True
    elif change == "rejected":
        bank["rows"].append(dict(status="rejected"))
    elif change.startswith("changed-"):
        suffix = ".pdf" if change.endswith("original") else ".json"
        (store.ROOT / "files" / (licence["hash"] + suffix)).write_bytes(b"{}")
    elif change == "two-active":
        s["docs"].append(deepcopy(bank))
    elif change == "capture":
        licence["capture"]["revision"] = "unknown"
    elif change == "date":
        bank["start"] = JAN
    elif change == "missing-license":
        s["docs"].pop(0)
    elif change == "segment":
        check["attempts"][2]["segment"] = "ИП"
    elif change == "missing-active":
        bank["active"] = False
    else:
        raise AssertionError(change)
    for rows in offers(s).values():
        assert [r["plan"] for r in rows] == ["Можно всё"]
    assert len(offers(s)["monthly"]) == len(offers(s)["payment"]) == 1


@pytest.mark.parametrize(
    ("day", "new", "price"), [(DEC, True, None), (JAN, False, None), (JAN, True, 79)]
)
def test_january_is_never_activated_by_date_or_link_alone(monkeypatch, day, new, price):
    result = offers(prepare(monkeypatch, day, new=new), day)
    if price is None:
        assert not result
    else:
        assert result["payment"][0]["amount"] == price
        assert result["payment"][0]["publishedStart"] == JAN
        assert result["monthly"][0]["publishedStart"] == "2026-12-01"
