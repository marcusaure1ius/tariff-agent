"""The fetched address alone cannot renew an older deposit document."""

from datetime import timedelta, timezone

import pytest
from test_placements import NOW, dataset, request
from test_sber_reserve import DOCUMENT

from app import placement_data, placement_terms, placements, sources, store
from app.capture_contract import identity

URL = next(
    i["url"]
    for i in sources.inventory({}, "sber")
    if "savings" in i.get("directions", ()) and i["kind"] == "file"
)
FIRST = (NOW - timedelta(days=3)).isoformat()
LATEST = (NOW - timedelta(hours=1)).isoformat()
REVISION = identity("revision.v1", "sber", URL, "", "", placement_terms.SBER)


def captured(at, cid):
    return dict(
        key="sber",
        captureId=cid,
        date=at,
        pageIds=[],
        attempts=[dict(url=URL, at=at, state="ok", kind="file", channel="tariffs")],
        files=[dict(url=URL, observed=at, id=cid, revision=REVISION)],
    )


@pytest.fixture
def state(monkeypatch):
    s = dataset("sber")
    monkeypatch.setattr(store, "pages", lambda _: {"Стр. 1": DOCUMENT})
    s["docs"] = [
        dict(
            id="first",
            bank="sber",
            url=URL,
            kind="pdf",
            active=True,
            hash=placement_terms.SBER,
            date=FIRST,
            title="Контроль",
            rows=[],
            capture=dict(id="first", revision=REVISION, observed=FIRST),
        )
    ]
    old = captured(LATEST, "reread")
    fresh = captured(NOW.isoformat(), "most-recent")
    fresh["attempts"].extend(
        item for item in s["checks"]["sber"]["attempts"] if item["url"] != URL
    )
    s["checks"]["sber"] = fresh
    s["check_history"] = [captured(FIRST, "first"), old]
    return s


def read(s):
    (book,) = placement_data.prepare(s, banks={"sber"}, product="savings").files
    return book


def compare(s, day=NOW.date()):
    result = placements.comparison(s, request(days=1, start=day), NOW)
    (row,) = result["rows"]
    return row


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "missing",
        "different",
        "duplicate",
        "region",
        "segment",
        "id",
        "parser",
        "url",
        "future",
        "wrong_time",
        "malformed",
        "missing_id",
        "channel",
        "book_time",
    ],
)
def test_request_cannot_extend_last_reading_or_enable_old_income(state, fault):
    check = state["checks"]["sber"]
    receipt = check["files"][0]
    if fault == "empty":
        check["files"].clear()
    elif fault == "missing":
        del check["files"]
    elif fault == "different":
        receipt["revision"] = identity("revision.v1", "sber", URL, "", "", "a" * 64)
    elif fault == "duplicate":
        check["files"].append(dict(receipt, revision="b" * 64))
    elif fault in {"region", "segment", "id"}:
        receipt[fault] = "another"
    elif fault == "parser":
        receipt["parseFailure"] = "UnreadablePDF"
    elif fault == "url":
        receipt["url"] += "?ref=other"
    elif fault == "future":
        receipt["observed"] = (NOW + timedelta(hours=1)).isoformat()
    elif fault == "wrong_time":
        receipt["observed"] = LATEST
    elif fault == "malformed":
        check["files"] = [None]
    elif fault == "missing_id":
        check.pop("captureId")
    elif fault == "book_time":
        check["date"] = LATEST
    else:
        check["attempts"][0]["channel"] = "other"
    m = read(state)
    assert m.last == LATEST and m.first == FIRST
    assert m.reading_status(NOW) == "waiting" and not m.current_at(URL, NOW)
    current = compare(state)
    assert not current["offer"]["verified"] and not current["offer"]["comparable"]
    assert "редакци" in current["offer"]["reason"].lower()
    assert current["result"]["income"] is None and current["rank"] is None
    assert current["observations"][0]["last"] == LATEST
    assert current["history"] and current["alternative"] is None
    assert compare(state, NOW.date() + timedelta(days=1))["result"]["income"] is None
    historical = compare(state, NOW.date() - timedelta(days=1))
    assert historical["result"]["income"] > 0 and not historical["rank"]
    assert len(state["docs"]) == 1 and not state["docs"][0].get("last")


def test_repeat_same_bytes_new_check_and_unrelated_regions(state):
    check = state["checks"]["sber"]
    check["files"].append(dict(check["files"][0], region="Москва", revision="b" * 64))
    check["files"][0]["observed"] = NOW.astimezone(timezone.utc).isoformat()
    m = read(state)
    assert m.last == NOW.isoformat() and m.first == FIRST
    assert m.reading_status(NOW) == "read"
    current = compare(state)
    assert current["offer"]["verified"] and current["offer"]["comparable"]
    assert (
        current["result"]["income"] > 0
        and current["observations"][0]["last"] == NOW.isoformat()
    )


@pytest.mark.parametrize(
    "latest", ["failed", "different_area", "different_link", "deferred"]
)
def test_keep_latest_actual_receipt_by_scope_after_partial_visit(state, latest):
    check = state["checks"]["sber"]
    item = check["attempts"][0]
    if latest == "failed":
        item["state"] = "error"
    elif latest == "deferred":
        item["state"] = "deferred"
    elif latest == "different_area":
        item["region"] = "Москва"
    else:
        item["url"] += "?ref=other"
    check["files"] = []
    m = read(state)
    assert m.last == LATEST
    assert m.reading_status(NOW) == {"failed": "failed", "deferred": "waiting"}.get(
        latest, "read"
    )


def test_real_region_and_segment_are_part_of_revision_identity(state):
    check = state["checks"]["sber"]
    area = dict(region="Москва", segment="ИП")
    state["docs"][0]["profile"] = area
    check["attempts"][0].update(area)
    check["files"][0].update(area)
    assert read(state).last == FIRST
    check["files"][0]["revision"] = identity(
        "revision.v1", "sber", URL, *area.values(), placement_terms.SBER
    )
    assert read(state).last == NOW.isoformat()
    assert not read(state).current_at(URL, NOW)


def test_pre_capture_data_does_not_fabricate_new_dates(state):
    state["check_history"].clear()
    check = state["checks"]["sber"]
    del check["captureId"], check["files"]
    assert read(state).last == FIRST
    assert read(state).reading_status(NOW) != "read"


def test_product_screen_data_api_and_agent_use_the_same_last_observation(
    monkeypatch, state
):
    from datetime import datetime

    from app import exchange_calculations, research_tools, snapshots

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

    monkeypatch.setattr(placements, "datetime", Frozen)
    monkeypatch.setattr(snapshots, "read", lambda *args, **kw: state)

    def check_apis(active):
        overview = placements.overview(state, NOW)
        main = next(
            x
            for x in overview["items"]
            if x["bank"] == "sber" and x["product"] == "savings"
        )
        assert main["complete"] == main["comparable"] == active
        assert main["status"] == ("verified" if active else "waiting")
        assert main["terms"] == int(active)
        if not active:
            assert "редакци" in main["reason"]
        args = dict(scenario=request(days=1).scenario, banks=["sber"])
        out = exchange_calculations.income(exchange_calculations.PlacementQuery(**args))
        (item,) = out.items
        assert item.comparable == active and (item.income is not None) == active
        assert datetime.fromisoformat(item.evidence[0].observed_at) == (
            NOW if active else NOW - timedelta(hours=1)
        )
        run = research_tools.execute(
            research_tools.Read(
                tool="placement", question="Что известно о ставке?", **args
            )
        )
        (source,) = run["items"]
        assert (
            source["comparable"] == active and (source["income"] is not None) == active
        )
        assert (source["rate"] is not None) == active
        if not active:
            assert source["kind"] == "estimate" and "редакци" in source["text"]

    check_apis(True)
    files = state["checks"]["sber"]["files"]
    held = files.pop()
    check_apis(False)
    files.append(held)
    check_apis(True)


def test_inconsistent_product_availability_keeps_book_for_reference_only(state):
    from test_placement_data import page

    check = state["checks"]["sber"]
    site = page(
        state,
        "Банк не предлагает накопительные счета для бизнеса.",
        bank="sber",
        product="savings",
    )
    site.update(
        first=NOW.isoformat(), last=NOW.isoformat(), latestCheck=check["captureId"]
    )
    check["pageIds"] = [site["id"]]
    main = next(
        x
        for x in placements.overview(state, NOW)["items"]
        if x["bank"] == "sber" and x["product"] == "savings"
    )
    assert main["status"] == "review" and main["terms"] == 1 and not main["comparable"]
    row = compare(state)
    assert row["offer"]["proof"][0]["url"] == URL and row["result"]["income"] > 0
    assert not row["offer"]["comparable"] and "сборнику" in row["offer"]["reason"]
    assert row["rank"] is None
