from copy import deepcopy

import httpx
import pytest

from qa import placement_windows as checks


def require(product, label, predicate):
    assert predicate, (product, label)


def client(data):
    def answer(request):
        assert request.url.path == "/api/placements/compare"
        return httpx.Response(200, json=data)

    return httpx.Client(
        base_url="https://test.invalid", transport=httpx.MockTransport(answer)
    )


def gap(bank="modul", day="29.12.2026"):
    return dict(
        rows=[], compared=0, gaps=[dict(bank=bank, reason="Есть данные с " + day + ".")]
    )


def page(identifier, day, active, **opts):
    seen = f"2026-12-{day}T00:05:00+03:00"
    return dict(
        id=identifier,
        bank="modul",
        active=active,
        kind="page",
        url=checks.MODUL_SOURCE,
        first=seen,
        last=seen,
        hash=checks.MODUL_FIRST,
        **opts,
    )


def proposal(item, visits):
    offer = dict(
        code="modul-rub",
        bank="modul",
        validFrom=None,
        validTo=None,
        editionAsOf=None,
        estimateFrom=item["first"][:10],
        status="undated" if item["active"] else "archive",
        verified=False,
        comparable=False,
        proof=[dict(item, quote=f"item {idx}", loc="Page") for idx in range(6)],
    )
    return dict(
        offer=offer,
        observations=visits,
        rank=None,
        result=dict(income="1342.47", periods=[dict(paid="1342.47")]),
    )


def test_day_boundaries_require_a_timestamp_not_a_date():
    assert checks.observation_day("2026-12-29T20:59:59Z") == "2026-12-29"
    assert checks.observation_day("2026-12-29T21:00:00Z") == "2026-12-30"
    for stamp in ("2026-12-29", "2026-12-29T21:10:00"):
        with pytest.raises(ValueError):
            checks.observation_day(stamp)


@pytest.mark.parametrize("bad", ["rows", "compared", "bank", "date"])
def test_gap_requires_an_explanation_for_the_right_bank_and_date(bad):
    payload = gap()
    assert checks.before_first(payload, "modul", "29.12.2026")
    if bad == "rows":
        payload["rows"].append({})
    if bad == "compared":
        payload["compared"] = 1
    if bad == "bank":
        payload = gap("other")
    if bad == "date":
        payload = gap(day="30.12.2026")
    assert not checks.before_first(payload, "modul", "29.12.2026")


def test_same_hash_returning_later_uses_the_exact_receipt_and_active_flag(monkeypatch):
    old, latest = page("old", 29, False), page("latest", 30, True)
    visits = [latest, old]
    first, last = proposal(old, visits), proposal(latest, visits)
    monkeypatch.setattr(
        checks, "MODUL_TERMS", checks.terms_digest(first["offer"]["proof"])
    )
    seen = []

    def quote(product, code, **case):
        seen.append(case.get("start", "2026-12-29"))
        return last if case.get("start") else first

    with client(gap()) as api:
        checks.check_modul(api, quote, require, "RUB", 350)
    assert seen == ["2026-12-29", "2026-12-30"]
    for field, bad in [
        ("status", "undated"),
        ("verified", True),
        ("comparable", True),
        ("validFrom", "2026-12-29"),
        ("estimateFrom", "2026-12-28"),
        ("proof", last["offer"]["proof"]),
    ]:
        altered = deepcopy(first)
        altered["offer"][field] = bad
        assert not checks.modul_reference(altered, "modul-rub", old, current=False)
    for field in ("hash", "id", "quote", "loc", "first", "url"):
        altered = deepcopy(last)
        altered["offer"]["proof"][2][field] = "changed"
        assert not checks.modul_reference(altered, "modul-rub", latest, current=True)
    assert not checks.modul_reference(
        dict(last, rank=1), "modul-rub", latest, current=True
    )
    assert not checks.modul_reference(last, "modul-rub", latest, current=False)
    last["offer"]["status"] = "stale"
    with client(gap()) as api, pytest.raises(AssertionError, match="вне рейтинга"):
        checks.check_modul(api, quote, require, "RUB", 350)


def test_receipt_after_midnight_requires_an_empty_earlier_period():
    pdf = dict(hash="tariff", kind="book", active=True, first="2026-12-29T21:05:00Z")
    row = dict(observations=[pdf])
    missing = gap("tbank", "30.12.2026")
    with client(missing) as api:
        checks.tbank_window(api, row, pdf["hash"], require)
    with client(dict(missing, rows=[{}])) as api, pytest.raises(AssertionError):
        checks.tbank_window(api, row, pdf["hash"], require)
    pdf["first"] = "2026-12-29T20:55:00Z"
    with client(missing) as api, pytest.raises(AssertionError):
        checks.tbank_window(api, row, pdf["hash"], require)
    pdf["first"] = "2026-12-30T22:00:00Z"
    with client(missing) as api, pytest.raises(AssertionError, match="дата наблюдения"):
        checks.tbank_window(api, row, pdf["hash"], require)


def test_tax_uses_first_availability_and_checks_the_current_source(monkeypatch):
    first = page("one", 30, False)
    proof = dict(page("two", 31, True), loc="Page", quote="Term")
    offer = dict(
        status="undated", validFrom=None, estimateFrom="2026-12-31", proof=[proof]
    )
    row = dict(offer=offer, observations=[proof, first])
    monkeypatch.setitem(checks.RESERVE_TERMS, "tbank", checks.terms_digest([proof]))
    with client(gap("tbank", "30.12.2026")) as api:
        checks.reserve_window(api, row, "tbank-reserve", require)
        proof["quote"] = "Changed"
        with pytest.raises(AssertionError, match="актуальная страница"):
            checks.reserve_window(api, row, "tbank-reserve", require)
        row["observations"] = [proof]
        with pytest.raises(AssertionError, match="граница наблюдений"):
            checks.reserve_window(api, row, "tbank-reserve", require)
