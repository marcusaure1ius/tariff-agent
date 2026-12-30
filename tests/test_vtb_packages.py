"""Only synthetic grids. The actual workbooks are checked outside the repository."""

import hashlib
from copy import deepcopy

import pytest

from app import (
    indices,
    official_pages,
    reading,
    resolution,
    rko_history,
    store,
    verification,
)
from app import vtb_packages as bank
from app import vtb_portfolio as portfolio
from app.capture_contract import identity

DAY = "2026-12-28"
AT = DAY + "T04:30:00+03:00"
URL = (
    "https://www.vtb.ru/media-files/vtb.ru/sitepages/tarify/korporativnym-klientam/"
    + DAY
    + "-sbornik-tarifov_smb.xlsx"
)
KEY = hashlib.sha256(b"test book").hexdigest()
CAPTURE = "2" * 64


@pytest.fixture
def source(monkeypatch):
    at = bank.location
    pages = {
        "Titl · строка 17": " | за услуги, оказываемые Банком ВТБ (ПАО)",
        "Titl · строка 18": " | клиентам среднего и малого бизнеса",
        bank.COVER: f" | {DAY} 00:00:00",
        at(3): "Учебный сборник для бизнеса",
        at(1512): " | 17.5. |  | Архивные пакеты услуг и опции",
        at(691): "Основная зона регистрации",
        at(1082): "Дополнительная зона регистрации",
    }
    for n in (1084, 1085, 1086, 1475, 1476, 1480, 1481, 1482):
        pages[at(n)] = f"Строка примечания {n}"
    for i, (n, (key, plan)) in enumerate(bank.CELLS.items()):
        pages[at(n - 1)] = f" | {key} |  | Пакет услуг «{plan}»"
        pages[at(n)] = (
            f" |  | {key}1. | Стоимость пакета услуг | {1 + i} 007 руб. в месяц"
        )
        for j in (1, 2, 3, 4, 8, 20, 24, 25, 26):
            pages[at(n + j)] = f"Строка {n + j}"
        pages[at(n + 27)] = " |  |  | 7 шт. (включительно) в месяц | Без комиссии"
        pages[at(n + 28)] = (
            " |  |  | свыше 7 шт. в месяц | 33 руб. за каждый расчетный документ"
        )
    pattern = bank.layout(pages)
    assert pattern
    monkeypatch.setattr(bank, "TEMPLATE", pattern)
    state = store.defaults({})
    listing = "Сборник тарифов ВТБ (ПАО) для обслуживания клиентов СМБ\nДействует с 28.12.2026"
    digest = hashlib.sha256(listing.encode()).hexdigest()
    official_pages.store_text(digest, listing)
    page = dict(
        id="4" * 32,
        url=bank.INDEX,
        source=bank.INDEX,
        bank="vtb",
        active=True,
        hash=digest,
        last=AT,
        latestCheck=CAPTURE,
    )
    state["official_pages"] = [page]
    rev = identity("revision.v1", "vtb", URL, "", "", KEY)
    state["checks"]["vtb"] = dict(
        captureId=CAPTURE,
        fileOrigins={URL: bank.INDEX},
        date=AT,
        files=[dict(url=URL, id=CAPTURE, parent=bank.INDEX, revision=rev)],
        attempts=[
            dict(url=target, channel="tariffs", state="ok", at=AT)
            for target in (bank.INDEX, URL)
        ],
        pageIds=[page["id"]],
    )
    doc = dict(
        id="3" * 32,
        bank="vtb",
        url=URL,
        kind="xlsx",
        date=AT,
        active=True,
        start="",
        hash=KEY,
        plan="",
        capture=dict(id="1" * 64, revision=rev, observed=AT),
    )
    state["docs"] = [doc]
    doc["rows"] = reading.enrich("vtb", pages, [])
    store.prepare_rows(state, doc, doc["rows"])
    monkeypatch.setattr(store, "pages", lambda d: pages)
    return state, doc, pages


def test_new_index_can_link_a_previous_capture_only_by_exact_revision(source):
    state, doc, pages = source
    assert not verification.registered(state, doc)
    original = deepcopy(doc["capture"])
    assert verification.reconcile(state, "vtb") == 12
    assert verification.reconcile(state, "vtb") == 0
    assert doc["capture"] == original and not doc["start"]
    assert len(state["audit"]) == 12
    for r in doc["rows"]:
        assert r["approved"] and r["auto"]
        proof = r["proof"]["effective"]
        assert proof["source"] == bank.INDEX and proof["receipt"] == CAPTURE
        assert proof["pageDigest"] == state["official_pages"][0]["hash"]
        assert r["cellText"] == pages[r["loc"]].split(" | ")[4]
        assert r["start"] == DAY
    assert not resolution.view(state, "2026-12-27")[0]
    assert len(resolution.view(state, DAY)[0]) == 12
    assert len(resolution.view(state, DAY, bank.SOUTH)[0]) == 6
    for region, south in [("Москва", False), ("Казань", False), ("Севастополь", True)]:
        rows, _ = resolution.view(state, DAY, region, "ЮЛ")
        assert len(rows) == 6
        for r in rows:
            assert r["geographicRule"] == "registration"
            assert r["plan"].endswith(". Юг") == south
            assert r["packagePrice"]["registration"]["listed"] == south
    assert not resolution.view(state, DAY, "Россия")[0]
    assert not resolution.view(state, DAY, "Неизвестный район")[0]


@pytest.mark.parametrize(
    "case",
    [
        "cover",
        "title",
        "book",
        "page",
        "receipt",
        "news",
        "missing",
        "invalid",
        "settings",
        "failure",
        "redirect",
        "fake_date",
        "unrelated",
        "scope",
        "archive",
        "other",
        "conflicting",
        "appendix",
        "manual",
    ],
)
def test_never_create_a_start_date_from_unlinked_or_wrong_scope_evidence(source, case):
    state, d, p = source
    index = state["checks"]["vtb"]
    page = state["official_pages"][0]
    if case == "cover":
        p[bank.COVER] = " | 2026-12-21 00:00:00"
    if case == "title":
        p["Titl · строка 18"] = " | клиентам крупного бизнеса"
    if case == "book":
        d["hash"] = "7" * 64
    if case == "page":
        page["hash"] = "8" * 64
    if case == "receipt":
        index["files"][0]["revision"] = "9" * 64
    if case == "news":
        d["channel"] = "news"
    if case == "missing":
        index["files"] = []
    if case == "invalid":
        index["attempts"][1]["state"] = "parse_error"
    if case == "settings":
        d["profile"] = {"region": "Казань"}
    if case == "failure":
        index["attempts"][0]["state"] = "error"
    if case == "redirect":
        page["url"] = "https://example.org"
    if case in ("fake_date", "unrelated", "conflicting"):
        s = official_pages.read_text(page)
        if case == "fake_date":
            s = s.replace("28.12", "29.12")
        if case == "unrelated":
            s = s.replace("клиентов СМБ", "другой группы")
        if case == "conflicting":
            s = s + "\n" + s
        page["hash"] = hashlib.sha256(s.encode()).hexdigest()
        official_pages.store_text(page["hash"], s)
    if case == "archive":
        p[bank.location(1512)] = "Новые исключения"
    if case == "scope":
        index["fileOrigins"][URL] = "https://example.org"
    if case == "other":
        page["latestCheck"] = "5" * 64
    if case == "appendix":
        p[bank.location(1481)] += " новая сноска"
    if case == "manual":
        d.pop("capture")
    assert not verification.approve_verified(state, d, p)
    assert not any(r["approved"] for r in d["rows"])


@pytest.mark.parametrize(
    "field,value",
    [
        ("amount", 998),
        ("plan", "Смена"),
        ("cell", "D140"),
        ("unit", "%"),
        ("status", "rejected"),
        ("region", "Россия"),
        ("method", "ocr"),
        ("tiers", [{}]),
        ("footnotes", []),
    ],
)
def test_approval_rechecks_the_cell_and_preserves_moderation(source, field, value):
    state, d, p = source
    row = d["rows"][0]
    row[field] = value
    assert not verification.approve_verified(state, d, p, [row])
    assert not row["approved"]


def test_monthly_price_can_change_but_not_units_or_footnotes(source):
    s, d, p = source
    loc = bank.location(140)
    assert d["rows"][0]["amount"] == 1007
    p[loc] = p[loc].replace("1 007", "2 045")
    assert list(bank.packages(p))[0]["amount"] == 2045
    assert not verification.approve_verified(s, d, p, d["rows"][:1])
    p[loc] = p[loc].replace("в месяц", "в квартал")
    assert not list(bank.packages(p))


def test_book_first_publication_last_reconciles_once_and_preserves_review(source):
    from app import market

    state, doc, _ = source
    doc["rows"][0].update(status="rejected")
    page = state["official_pages"].pop()
    result = state["checks"].pop("vtb")
    result.update(
        count=1,
        logs=[],
        officialPages=[
            dict(
                source=bank.INDEX,
                url=bank.INDEX,
                region="",
                segment="",
                title="Корпоративные тарифы",
                hash=page["hash"],
                text=official_pages.read_text(page),
            )
        ],
    )
    for attempt, kind in zip(result["attempts"], ("page", "file")):
        attempt["kind"] = kind
    store.initialize()
    with store.LOCK:
        store.commit(state)
    for _ in range(2):
        market.save_check("vtb", deepcopy(result))
    actual = store.load()
    assert len(actual["check_history"]) == len(actual["official_pages"]) == 1
    assert len(actual["audit"]) == 11
    assert actual["docs"][0]["rows"][0]["status"] == "rejected"
    assert (
        actual["docs"][0]["rows"][1]["proof"]["effective"]["page"]
        == actual["official_pages"][0]["id"]
    )
    assert len(resolution.view(actual, DAY, "Москва")[0]) == 5
    assert len(resolution.view(actual, DAY, "Севастополь")[0]) == 6


@pytest.mark.parametrize(
    "case,expected",
    [
        ("same", 12),
        ("no_link", 0),
        ("unregistered", 0),
        ("missing_date", 0),
        ("previous_day", 0),
        ("conflict", 0),
    ],
)
def test_blind_candidate_needs_both_a_link_and_the_matching_effective_date(
    source, monkeypatch, tmp_path, case, expected
):
    from qa import editions, quality

    _, _, blocks = source
    title = "Сборник тарифов ВТБ (ПАО) для обслуживания клиентов СМБ"
    heading = "Действует с " + (
        "21.12.2026" if case == "missing_date" else "28.12.2026"
    )
    link = URL if case != "no_link" else URL.replace("12-28", "12-21")
    html = f'<main><a href="{link}"><div>{title}</div><div>{heading}</div></a>'
    if case == "conflict":
        html += f'<a href="{link}">Архив тарифов овердрафта</a>'
    blob = (html + "</main>").encode()
    key = hashlib.sha256(blob).hexdigest()
    (tmp_path / key).write_bytes(blob)
    url = bank.INDEX if case != "unregistered" else "https://www.vtb.ru/other/"
    ref = quality.Source(
        url=URL,
        format="document",
        locator="*",
        observed=DAY,
        region="",
        segment="",
        digest=KEY,
        parent=quality.Related(
            url=url,
            format="html",
            observed="2026-12-27" if case == "previous_day" else DAY,
            digest=key,
        ),
    )
    monkeypatch.setattr(
        editions, "document", lambda b: editions.Pages("xlsx", blocks, {})
    )
    rows = list(editions.rko_rows("vtb", ref, b"test book", tmp_path))
    assert sum(f.auto for f in rows) == expected


@pytest.fixture
def approved(source, monkeypatch):
    state, doc, pages = source
    doc["title"] = "Учебное издание"
    assert verification.reconcile(state, "vtb") == 12
    monkeypatch.setattr(portfolio, "EDITIONS", {DAY: KEY})
    monkeypatch.setattr(portfolio, "SECTIONS", portfolio.sections(pages))
    return state, doc, pages


def quote_at(state, region="Москва", profile="ip0", customer="existing", **terms):
    q = indices.Query(
        start=DAY,
        end=DAY,
        banks=["vtb"],
        profile=profile,
        terms=dict(region=region, customer=customer, **terms),
    )
    return indices.analysis(state, q)


def test_index_enforces_full_month_and_two_separate_registration_groups(approved):
    state, doc, _ = approved
    rko_history.Capture(state, AT).finish()
    ordinary = quote_at(state)
    row = ordinary["detail"]["quotes"]["vtb"]
    assert row["costs"]["cash"] == "805.00"  # card, tax and ATM minimum
    assert row["total"] == "1812.00"
    assert row["plan"] == "Самое важное"
    assert len(ordinary["detail"]["options"]["vtb"]) == 3
    assert len(row["evidence"]) == 1
    proof = row["evidence"][0]
    assert proof["start"] == DAY and proof["hash"] == doc["hash"]
    assert "Москва" in proof["areas"] and "Севастополь" not in proof["areas"]
    assert "регистрации" in proof["scopeNote"]
    assert "Titl · B36" in proof["locs"]
    assert "адрес" not in ordinary["selected"]["gaps"].get("vtb", "")
    assert any("регистрация совпадает" in note for note in ordinary["notes"])
    south = quote_at(state, "Севастополь")["detail"]["quotes"]["vtb"]
    assert south["total"] == "4442.00"
    assert south["costs"]["cash"] == "435.00"  # card, tax, and 1% of 13,000
    assert south["plan"].endswith(". Юг")
    assert south["evidence"][0]["areas"] == list(bank.AREA)
    for unknown in ["Случайный город", "Россия"]:
        assert "vtb" not in quote_at(state, unknown)["selected"]["values"]
    for terms in [
        dict(customer="new"),
        dict(opened="2023-01-01"),
        dict(opened="2026-12-08"),
    ]:
        assert "vtb" not in quote_at(state, **terms)["selected"]["values"]


def test_all_portraits_keep_uncertain_person_transfers_out_of_the_rank(approved):
    state, _, _ = approved
    rko_history.Capture(state, AT).finish()
    all_profiles = rko_history.BUILTINS
    assert len(all_profiles) == 12
    for code, profile in all_profiles.items():
        result = quote_at(state, profile=code)
        if profile["person"] > 150000:
            assert "vtb" not in result["selected"]["values"]
            assert result["selected"]["gaps"]["vtb"] == portfolio.ABOVE
        else:
            row = result["detail"]["quotes"]["vtb"]
            assert row["costs"]["credit"] == "0"
            assert len(row["costs"]) == len(result["labels"])
    # 13 orders consume all 7 free payments in the synthetic tariff.
    row = quote_at(state, profile="org1")["detail"]["quotes"]["vtb"]
    assert row["costs"]["transfers"] == str(6 * 33)
    assert row["costs"]["person"] == "33"


@pytest.mark.parametrize(
    "case",
    [
        "date",
        "future",
        "amended",
        "unreviewed",
        "changed_text",
        "lost_link",
        "removed_proof",
        "contradiction",
        "inactive",
    ],
)
def test_workbook_fails_closed_for_unproved_costs(approved, case):
    state, doc, pages = approved
    if case == "date":
        doc["start"] = "2026-12-15"
    elif case == "future":
        doc["date"] = "2026-12-29"
    elif case == "amended":
        doc["hash"] = "2" * 64
    elif case == "unreviewed":
        doc["rows"][0]["status"] = "rejected"
    elif case == "changed_text":
        pages["1_4 · строка 200"] = "Иная стоимость карты"
    elif case == "lost_link":
        state["checks"]["vtb"]["pageIds"] = []
    elif case == "removed_proof":
        for row in doc["rows"]:
            row.pop("proof", None)
    elif case == "contradiction":
        state["docs"].append(dict(doc, id="6" * 32, hash="7" * 64))
    else:
        doc["active"] = False
    assert portfolio.edition(state, DAY) is None
    rko_history.Capture(state, AT).finish()
    assert not state[rko_history.OFFERS]


def test_approved_pair_must_match_stored_cells_and_original_decision(approved):
    state, doc, _ = approved
    row = next(r for r in doc["rows"] if r.get("cell") == "E168")
    row["amount"] += 1
    _, _, packages = portfolio.edition(state, DAY)
    assert len(packages) == 5 and all(n != 140 for n, _, _ in packages)
    rko_history.Capture(state, AT).finish()
    assert quote_at(state)["detail"]["quotes"]["vtb"]["plan"] == "Всё включено"
    state["checks"]["vtb"]["pageIds"] = []
    # The historical observation still has its evidence, including the start.
    assert quote_at(state)["detail"]["quotes"]["vtb"]["starts"] == DAY


def test_registration_catalogue_selects_exactly_one_zone_in_matrix_and_index(approved):
    from app import indices_api, regions, territories

    state, _, _ = approved
    rko_history.Capture(state, AT).finish()
    labels = set(territories.LABELS)
    listed = indices_api.catalogue()["regions"]
    assert len(labels) == 89 and set(bank.AREA) < labels <= set(listed)
    assert "Ненецкий автономный округ" in labels and "Архангельская область" in labels
    for name in sorted(labels):
        zone = bank.SOUTH if name in bank.AREA else bank.MAIN
        assert regions.canonical(name.upper()) == name
        assert regions.question_areas("Регион " + name, {}) == {name}
        quotes = quote_at(state, name)["detail"]["options"]["vtb"]
        assert len(quotes) == 3 and {q["registration"]["zone"] for q in quotes} == {
            zone
        }
        rows, _ = resolution.view(state, DAY, name)
        assert len(rows) == 6 and {row["region"] for row in rows} == {zone}
    assert portfolio.registration_scope({"zone": "unknown"}) == []
    for url in ("Россия", "Регион неизвестен", "Крымская область"):
        assert not resolution.view(state, DAY, url)[0]
        assert not quote_at(state, url)["detail"]["quotes"]


@pytest.mark.parametrize(
    ("text", "place"),
    [
        ("в Московской области", "Московская область"),
        ("Банк «Санкт-Петербург» в Севастополе", "Севастополь"),
        ("в Ярославле", "Ярославль"),
        ("в Краснодарском крае", "Краснодарский край"),
        ("в Ханты-Мансийском автономном округе", "Ханты-Мансийский автономный округ"),
        ("по всей России", "Россия"),
        ("в Ненецком автономном округе", "Ненецкий автономный округ"),
        ("г. Нижний Новгород", "Нижний Новгород"),
        ("в Удмуртии", "Удмуртская Республика"),
        ("в Татарстане", "Республика Татарстан"),
        ("в Крыму", "Республика Крым"),
        ("выбор между Москвой и Казанью", ""),
        ("для Москвы и Казани", ""),
        ("Банк Санкт-Петербург", ""),
        ("в городе Московский", ""),
    ],
)
def test_prompt_keeps_regions_distinct_from_bank_names_and_cities(text, place):
    from app import regions

    assert regions.question_area(text, {}) == place


def with_previous(approved):
    from app import scenarios, sources

    s, _, _ = approved
    for uid, link, sha in (
        ("previous", sources.SUPPORT["vtb"][0], sources.SUPPORT["vtb"][2]),
        ("leaflet", "https://www.vtb.ru/packages.pdf", scenarios.EDITIONS["vtb"]),
    ):
        s["docs"].append(
            dict(
                id=uid,
                title=uid,
                bank="vtb",
                hash=sha,
                url=link,
                active=True,
                date="2026-12-14",
                rows=[],
            )
        )
    return s


def test_workbook_is_shared_by_calculator_knowledge_and_both_registration_groups(
    approved, monkeypatch
):
    from app import knowledge, profiles, scenarios

    monkeypatch.setattr(store, "now", lambda: AT)
    s = with_previous(approved)
    knowledge.checkpoint(s, AT)
    assert len(s[rko_history.CALENDAR][DAY]["refs"]) == 5
    rows = list(knowledge.costs(s))
    assert len(rows) == 15 and all(item["docs"] == ["3" * 32] for item in rows)
    rules = list(knowledge.rulebook(s))
    assert len(rules) == 18 and all(x["evidence"][0]["doc"] == "3" * 32 for x in rules)
    for key, preset in rko_history.BUILTINS.items():
        options = quote_at(s, profile=key)["detail"]["options"].get("vtb", [])
        prices = profiles.compare(s, profiles.Profile(**preset))
        if preset["person"] > 150000:
            assert prices == [] and not options
            continue
        keys = s[rko_history.CALENDAR][DAY]["refs"][key]
        assert len(keys) == len(set(keys)) == 6
        assert len(prices) == len(options) == 3
        for price in prices:
            row = next(x for x in options if x["plan"] == price["plan"])
            assert price["registration"] == dict(
                start=DAY, zone=bank.MAIN, method=portfolio.MARK
            )
            assert price["access"] == "existing" and not price["estimate"]
            assert price["total"] == sum(price["costs"].values())
            assert {k: str(v) for k, v in price["costs"].items()} == {
                k: v for k, v in row["costs"].items() if k != "pro"
            }
            assert len(price["evidence"]) == 1 and "1_4" in price["evidence"][0]["loc"]
            assert price["evidence"][0]["url"] == "/api/file/" + "3" * 32
            assert ("own" in price["terms"]) == (preset["segment"] == "ИП")
    _, simple = scenarios.calculate(s, scenarios.Scenario(payments=8), all_bases=True)
    assert len(simple) == 3 and simple[0]["total"] == 1007 + 33
    assert not scenarios.calculate(s, scenarios.Scenario(region=""), all_bases=True)[1]
    assert all("/api/file/" + "3" * 32 == r["evidence"][0]["url"] for r in simple)


@pytest.mark.parametrize(
    "reason",
    [
        "unpublished",
        "unknown",
        "stale",
        "missing",
        "rejected",
        "changed",
        "unavailable",
    ],
)
def test_no_fallback_to_old_leaflet_if_new_basis_fails(approved, monkeypatch, reason):
    from app import knowledge, profiles, scenarios

    monkeypatch.setattr(store, "now", lambda: AT)
    s = with_previous(approved)
    doc = s["docs"][0]
    if reason == "unpublished":
        s["official_pages"] = []
    elif reason == "stale":
        s["checks"]["vtb"]["date"] = "2026-12-27T04:30:00+03:00"
        s["official_pages"][0]["last"] = s["checks"]["vtb"]["date"]
    elif reason == "unknown":
        s["docs"].append(dict(doc, id="other", hash="f" * 64))
    elif reason == "missing":
        s["checks"]["vtb"]["pageIds"] = []
    elif reason == "rejected":
        doc["rows"][0]["status"] = "rejected"
    elif reason == "changed":
        doc["hash"] = "a" * 64
    else:
        s["checks"]["vtb"]["attempts"][0]["state"] = "error"
    assert not profiles.compare(s, profiles.Profile(**rko_history.BUILTINS["org1"]))
    assert not scenarios.calculate(s, scenarios.Scenario(), all_bases=True)[1]
    assert not list(knowledge.rulebook(s))
    assert not list(knowledge.costs(s))
    assert portfolio.Schedule(s, DAY).coverage(s, [], [])["status"] == "missing"


def test_revised_pricing_does_not_generate_a_bank_change_and_old_prices_stay_auditable(
    approved, monkeypatch
):
    from app import knowledge

    monkeypatch.setattr(store, "now", lambda: AT)
    s = with_previous(approved)
    sample = next(x for x in knowledge.costs(s) if x["profile"] == "org1")
    k = knowledge.identity(sample)
    old = dict(sample, total="1", docs=["leaflet", "previous"])
    old.pop("pricingRevision")
    s["profile_prices"] = {k: old}
    older = [old["total"], 0, "all"]
    s["profile_days"] = {"2026-12-20": {k: older}, "2026-12-21": {k: older}}
    knowledge.checkpoint(s, AT)
    assert not s["profile_history"]
    assert s["profile_days"]["2026-12-21"][k] == older
    projected = knowledge.comparable_days(s)
    assert projected["2026-12-20"][k] == older
    assert k not in projected["2026-12-21"]
    assert projected[DAY][k] == [sample["total"], len(sample["paid"]), "existing"]
    assert s["profile_days"][DAY][k][3] == portfolio.MARK
    # The method is now the same. A genuine new price still raises an event.
    baseline = s["profile_prices"][k]
    baseline["total"] = "2"
    baseline["costs"]["monthly"] = "2"
    knowledge.checkpoint(s, AT)
    assert len(s["profile_history"]) == 1 and s["profile_history"][0]["fields"] == [
        "monthly"
    ]


def test_missing_alert_distinguishes_a_partial_coverage_gap_from_expiry(
    approved, monkeypatch
):
    from app import knowledge

    s = with_previous(approved)
    s["history"] = []
    previous = "2026-12-19T12:00:00+03:00"
    monkeypatch.setattr(store, "now", lambda: previous)
    knowledge.checkpoint(s, previous)
    assert len(s["profile_prices"]) == 48
    monkeypatch.setattr(store, "now", lambda: AT)
    knowledge.checkpoint(s, AT)
    alerts = knowledge.alerts(s)
    assert not s["profile_history"]
    assert {a["plan"] for a in alerts if a.get("partial")} == {
        "Самое важное",
        "Всё включено",
        "Большие обороты",
    }
    assert [a["plan"] for a in alerts if not a.get("partial")] == ["Всё по делу"]
    # A historical spelling is not a second loss of coverage.
    s["profile_prices"] = {
        key: row for key, row in s["profile_prices"].items() if row["profile"] == "org1"
    }
    assert [a["plan"] for a in knowledge.alerts(s)] == ["Всё по делу"]
    assert any(
        row.get("missing") and row["plan"] == "Все включено"
        for row in s["profile_prices"].values()
    )
    s["checks"] = {}
    knowledge.checkpoint(s, AT)
    assert len(knowledge.alerts(s)) == 4
    assert not any(a.get("partial") for a in knowledge.alerts(s))


def test_previous_auxiliary_schedule_has_closed_dates(approved):
    from app import profiles

    s = with_previous(approved)
    p = profiles.Profile(**rko_history.BUILTINS["org0"])
    assert not profiles.compare(s, p, as_of="2026-12-13")
    for day in ("2026-12-14", "2026-12-20"):
        legacy = profiles.compare(s, p, as_of=day)
        assert len(legacy) == 4 and all("registration" not in row for row in legacy)
    assert not profiles.compare(s, p, as_of="2026-12-21")
    assert not profiles.compare(s, p, as_of="2026-12-29")
    for uid in ("previous", "leaflet"):
        doc = next(d for d in s["docs"] if d["id"] == uid)
        doc["date"] = "2026-12-16T07:00:00+03:00"
        assert not profiles.compare(s, p, as_of="2026-12-15")
        assert len(profiles.compare(s, p, as_of="2026-12-16")) == 4
        doc["date"] = "2026-12-14"


def test_portrait_api_requires_a_published_edition(approved, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(store, "now", lambda: AT)
    with TestClient(main.app, headers={"X-Tariff": "local"}) as c:
        s = with_previous(approved)
        with store.LOCK:
            store.commit(s)
        panel = c.get("/api/profiles").json()
        assert len(panel["prices"]) == 15
        assert panel["vtb"]["start"] == DAY and len(panel["vtb"]["missing"]) == 7
        assert panel["vtb"]["missing"]["ip4"] == portfolio.ABOVE
        body = rko_history.BUILTINS["org1"]
        rows = c.post("/api/profiles/calculate", json=body).json()
        assert len(rows) == 3 and rows[0]["costs"]["cash"] == 835
        assert (
            c.post("/api/profiles/calculate", json=dict(body, own_count=3)).json() == []
        )
        with store.LOCK:
            s["checks"].clear()
            store.commit(s)
        panel = c.get("/api/profiles").json()
        assert not panel["prices"] and panel["vtb"]["status"] == "missing"
        assert c.post("/api/profiles/calculate", json=body).json() == []
