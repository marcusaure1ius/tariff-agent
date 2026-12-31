import hashlib
from datetime import datetime, timedelta

import pytest

from app import official_pages, sources, store
from app import placement_data as coverage
from app.source_map import PLACEMENTS

NOW = datetime(2026, 12, 29, 15, tzinfo=store.TZ)


def source(bank="alfa", product="deposit", state="ok", timestamp=NOW):
    return dict(
        url=PLACEMENTS[bank][product],
        kind="page",
        channel="tariffs",
        state=state,
        at=timestamp.isoformat(),
    )


def page(s, text, *, bank="alfa", product="deposit", active=True):
    key = hashlib.sha256(text.encode()).hexdigest()
    official_pages.store_text(key, text)
    url = PLACEMENTS[bank][product]
    entry = dict(
        source=url,
        url=url,
        id=store.uid(),
        bank=bank,
        title="Для бизнеса",
        first=NOW.isoformat(),
        last=NOW.isoformat(),
        hash=key,
        active=active,
    )
    s.setdefault("official_pages", []).append(entry)
    return entry


def find(s, *, product="deposit", bank="alfa", at=NOW, offers=()):
    return next(
        row
        for row in coverage.coverage(s, at=at, offers=offers)["items"]
        if row["bank"] == bank and row["product"] == product
    )


def test_full_plan_tracks_each_direction_even_when_the_source_does_not_exist():
    s = store.defaults(
        {
            "sources": [
                {
                    "name": "Дополнительный",
                    "bank": "extra",
                    "url": "https://example.org/",
                    "kind": "page",
                }
            ]
        }
    )
    data = coverage.coverage(s, at=NOW)
    assert (
        len(data["items"])
        == len(set((r["bank"], r["product"]) for r in data["items"]))
        == 105
    )
    assert all(
        r["reason"] and r["asOf"] == "2026-12-29" and r["checkedAt"] is None
        for r in data["items"]
    )
    assert data["totals"]["pairs"] == 100 and data["totals"]["complete"] == 0
    assert find(s, bank="tbank", product="savings")["status"] == "unknown"
    assert find(s)["status"] == "waiting"


@pytest.mark.parametrize(
    "line,status",
    [
        ("Ставка по депозиту определяется индивидуально.", "individual"),
        ("Условия по депозитам доступны только в личном кабинете.", "private"),
        ("Банк не предлагает депозиты для бизнеса.", "absent"),
        ("Условия по депозитам для физических лиц не публикуются.", "review"),
        ("Ставка по овернайту согласовывается индивидуально.", "review"),
        ("Ставка до 25% в год. Отправьте заявку.", "review"),
        ("Ранее банк не предлагал депозиты для бизнеса.", "review"),
    ],
)
def test_material_not_inferred_from_missing_links_or_promotional_copy(line, status):
    s = store.defaults({"checks": {"alfa": {"attempts": [source()]}}})
    page(s, line)
    result = find(s)
    assert result["status"] == status
    assert result["complete"] == (status in coverage.FINAL)
    assert result["comparable"] is False and result["terms"] == 0
    if result["complete"]:
        assert result["proof"][0]["quote"] == line
    assert find(s, at=NOW + timedelta(days=2))["status"] == "stale"


def test_failed_parser_and_deferred_link_never_make_prior_declarations_current():
    s = store.defaults(
        {"checks": {"alfa": {"attempts": [source(), source(state="parse_error")]}}}
    )
    page(s, "Ставка по депозиту устанавливается индивидуально.")
    assert find(s)["status"] == "failed"
    s["checks"]["alfa"]["attempts"] = [source(state="deferred")]
    waiting = find(s)
    assert waiting["status"] == "waiting" and waiting["checkedAt"] is None
    s["checks"]["alfa"]["attempts"] = [source()]
    page(s, "Банк не предлагает депозиты для бизнеса.")
    assert find(s)["status"] == "review"


def test_catalog_is_a_clue_not_automatic_rate_or_confirmed_absence():
    sample = dict(
        bank="tbank",
        url="https://www.tbank.ru/business/save/",
        title="Накопительный счёт для бизнеса",
        seen=NOW.isoformat(),
    )
    s = store.defaults(
        {
            "products": [
                sample,
                dict(sample, url="https://other.tld/savings"),
                dict(
                    sample,
                    title="Накопительный счёт для физических лиц",
                    url="https://www.tbank.ru/savings/",
                ),
            ]
        }
    )
    r = find(s, bank="tbank", product="savings")
    assert len(r["candidates"]) == 1 and r["status"] == "candidate"
    assert r["checkedAt"] is None and not r["complete"] and not r["comparable"]
    s["products"] = []
    s["checks"]["tbank"] = dict(
        attempts=[
            dict(
                kind="catalog",
                url=sources.CATALOGS["tbank"],
                state="error",
                at=NOW.isoformat(),
            )
        ]
    )
    r = find(s, bank="tbank", product="savings")
    assert r["catalog"]["at"] and r["status"] == "failed" and r["checkedAt"] is None


@pytest.mark.parametrize(
    "fault",
    ["page", "visit", "last", "segment", "profile", "redirect", "scope", "first"],
)
def test_status_cannot_be_certified_by_a_stale_or_out_of_scope_text(fault):
    receipt = source()
    s = store.defaults({"checks": {"alfa": {"attempts": [receipt]}}})
    body = page(s, "Банк не предлагает депозиты для бизнеса.")
    assert find(s)["status"] == "absent"
    if fault == "page":
        body["first"] = body["last"] = (NOW - timedelta(days=1)).isoformat()
    elif fault == "visit":
        receipt["at"] = (NOW + timedelta(seconds=1)).isoformat()
    elif fault == "last":
        body["last"] = (NOW + timedelta(seconds=1)).isoformat()
    elif fault == "profile":
        body["profile"] = {"segment": "ИП"}
    elif fault == "scope":
        body["region"] = "Москва"
    elif fault == "segment":
        receipt["segment"] = "ИП"
    elif fault == "redirect":
        body["url"] += "?person=retail"
    else:
        body["first"] = (NOW + timedelta(seconds=1)).isoformat()
    item = find(s)
    assert not item["complete"] and not item["proof"] and not item["comparable"]
    if fault == "visit":
        assert item["status"] == "waiting" and "будущем" in item["reason"]


def test_terms_and_comparability_are_separate_from_freshness():
    s = store.defaults({"checks": {"alfa": {"attempts": [source()]}}})
    fact = dict(verified=True, bank="alfa", product="deposit", comparable=False)
    r = find(s, offers=[fact])
    assert r["complete"] and not r["comparable"]
    assert find(s, offers=[dict(fact, comparable=True)])["comparable"]
    s["checks"]["alfa"]["attempts"] = [source(state="error")]
    assert not find(s, offers=[dict(fact, comparable=True)])["comparable"]


def test_catalog_can_also_be_a_business_page_without_impersonating_a_product_check():
    s = store.defaults(
        {
            "checks": {
                "tbank": dict(
                    date=NOW.isoformat(),
                    attempts=[
                        dict(
                            kind="page",
                            url=sources.CATALOGS["tbank"],
                            state="ok",
                            at=NOW.isoformat(),
                        )
                    ],
                )
            }
        }
    )
    row = find(s, bank="tbank", product="savings")
    assert row["catalog"] == {
        "at": NOW.isoformat(),
        "url": sources.CATALOGS["tbank"],
        "status": "ok",
    }
    assert row["checkedAt"] is None and row["bankCheckedAt"] == NOW.isoformat()
    assert row["status"] == "unknown"


def test_postponing_a_document_does_not_replace_last_attempt_or_resolve_error():
    before = NOW - timedelta(hours=4)
    s = store.defaults(
        dict(
            checks={"alfa": {"attempts": [source(state="deferred")]}},
            check_history=[
                dict(key="alfa", attempts=[source(state="error", timestamp=before)])
            ],
        )
    )
    row = find(s)
    assert row["checkedAt"] == before.isoformat() and row["status"] == "failed"
    assert row["sources"][0]["deferredAt"] == NOW.isoformat()
    s["check_history"][0]["attempts"] = [source(timestamp=before)]
    row = find(s)
    assert row["checkedAt"] == before.isoformat() and row["status"] == "waiting"
    s["checks"]["alfa"]["attempts"].append(source())
    row = find(s)
    assert not row["sources"][0]["deferredAt"] and row["checkedAt"] == NOW.isoformat()


def test_business_product_hints_exclude_custody_machines_and_duplicate_campaigns():
    b = "https://www.tbank.ru/business/"
    state = store.defaults(
        dict(
            products=[
                dict(bank="tbank", url=b + path, title=name)
                for name, path in (
                    ("Депозитарные услуги", "custody"),
                    ("Депозитарий", "depository"),
                    ("Автоматизированная депозитная машина", "atm"),
                    ("Депозит с пополнением", "classic"),
                    ("Депозиты для бизнеса", "classic?internal_source=menu"),
                    ("Депозиты для бизнеса", "classic?region=16"),
                    ("Депозит для физических лиц", "personal"),
                    ("Автоматически откладывать средства на налоги", "savetax"),
                )
            ]
        )
    )
    assert {x["url"] for x in find(state, bank="tbank")["candidates"]} == {
        b + "classic",
        b + "classic?region=16",
    }
    assert [
        x["url"] for x in find(state, bank="tbank", product="tax")["candidates"]
    ] == [b + "savetax"]


def test_same_results_for_single_pair_and_request_snapshot(monkeypatch):
    from app import placements

    s = store.defaults({})
    s["checks"]["alfa"] = dict(attempts=[source()])
    s["products"] = [
        dict(
            bank="alfa",
            url="https://alfabank.ru/business/deposit/test/",
            title="Депозит для малого бизнеса",
        ),
        dict(
            bank="sber",
            url="https://www.sberbank.ru/business/deposit/other/",
            title="Депозит для юридических лиц",
        ),
    ]
    page(s, "Ставки по депозиту для бизнеса не публикуются")
    page(s, "Для бизнеса действует вклад", bank="sber")
    before = find(s)
    originals = coverage.attempts, coverage.official_pages.read_text
    visits = []
    reads = []

    def visit(*args, **kwargs):
        visits.append(True)
        return originals[0](*args, **kwargs)

    def read(item):
        reads.append(item["bank"])
        return originals[1](item)

    monkeypatch.setattr(coverage, "attempts", visit)
    monkeypatch.setattr(coverage.official_pages, "read_text", read)
    ev = coverage.prepare(s, banks={"alfa"}, product="deposit")
    data = coverage.coverage(s, at=NOW, evidence=ev)
    assert data["items"] == [before] and data["totals"]["pairs"] == 1
    assert reads == ["alfa"]
    monkeypatch.setattr(
        store,
        "active_rows",
        lambda *args: pytest.fail("No need to resolve an RKO matrix"),
    )
    query = placements.Comparison(
        scenario=dict(start="2026-12-29", days=90, amount=100000, product="deposit"),
        banks=("alfa",),
    )
    placements.comparison(s, query, now=NOW)
    assert len(visits) == 2 and reads == ["alfa", "alfa"]


def test_placement_attempt_scope_includes_region_segment_and_bank():
    s = store.defaults({})
    row = source()
    s["checks"]["alfa"] = dict(
        attempts=[
            dict(row, region="Казань", segment="ИП"),
            dict(row, region="Казань", segment="ЮЛ", state="parse_error"),
            dict(row, region="Омск", segment="ИП", state="error"),
        ]
    )
    s["checks"]["sber"] = dict(attempts=[dict(row, region="Омск", segment="ИП")])
    index = coverage.attempts(s)
    assert len(index) == 4
    assert sorted(x["state"] for x in index.values()) == [
        "error",
        "ok",
        "ok",
        "parse_error",
    ]
    assert len(coverage.attempts(s, {"alfa"})) == 3


def snapshot_for_notices():
    s = store.defaults({})
    for bank, text in (
        (
            "tochka",
            "Условия размещения автоовернайта\n"
            "Ставка 7,25% годовых Независимо от суммы размещения\n"
            "Сумма от 3 млн до 1 млрд ₽ Если сумма на счёте меньше, деньги не уйдут на депозит\n"
            "Подходящий тариф «Развитие», «Селлер Про», «Корпоративный» и архивный тариф «Всё и сразу»\n"
            "Подключить автоматическое размещение могут:\nюридические лица и ИП;\n"
            "только резиденты РФ;\nклиенты на тарифах «Развитие», «Корпоративный», «Селлер Про», «Всё и сразу».",
        ),
        (
            "sber",
            "До 12,49% годовых Для новых клиентов по депозиту с плавающей ставкой\n"
            "Открыть овернайт можно на срок от 1 до 6 дней. Минимальная сумма:\n"
            "500 000 ₽ — для клиентов СберБизнеса с любой платной подпиской СберБизнес Прайм,\n"
            "10 млн ₽ — для всех остальных.",
        ),
    ):
        all_links = [source(bank, "overnight")]
        for spec in sources.inventory(s, bank):
            if spec["url"] != all_links[0]["url"] and spec.get("directions"):
                all_links.append(
                    dict(source(bank, "overnight"), url=spec["url"], kind=spec["kind"])
                )
        s["checks"][bank] = dict(attempts=all_links)
        page(s, text, bank=bank, product="overnight")
    return s


def test_website_indications_do_not_enter_returns_history_or_comparison_group():
    from app import placements
    from app.savings import Scenario

    s = snapshot_for_notices()

    def compare(day=NOW, currency="RUB", product="overnight", banks=("tochka", "sber")):
        scenario = Scenario(
            product=product, start=day.date(), days=1, amount=5300000, currency=currency
        )
        return placements.comparison(
            s, placements.Comparison(scenario=scenario, banks=banks), NOW
        )

    actual = compare()
    assert actual["compared"] == 0 and not actual["groups"] and not actual["rows"]
    assert len(actual["gaps"]) == 2
    by = {f["bank"]: f for f in actual["notices"]}
    assert "7,25%" in by["tochka"]["summary"] and len(by["tochka"]["proof"]) == 2
    assert "подписк" in by["sber"]["summary"]
    assert "7,25%" in by["tochka"]["proof"][0]["quote"]
    assert all(not {"rate", "income", "rank"}.intersection(x) for x in by.values())
    assert not compare(day=NOW - timedelta(days=1))["notices"]
    assert not compare(currency="CNY")["notices"]
    assert len(compare(banks=("tochka",))["notices"]) == 1
    [dep] = compare(product="deposit")["notices"]
    assert "до 12,49%" in dep["summary"]
    assert dep["proof"][0]["loc"] == "На сайте банка"
    assert not find(s, bank="tochka", product="overnight")["complete"]


@pytest.mark.parametrize(
    "reason",
    [
        "old",
        "future",
        "deferred",
        "failed",
        "redirect",
        "conflict",
        "inactive",
        "area",
        "news",
        "truncated",
        "missing eligibility",
        "wrong amount",
        "duplicate",
        "duplicate rate",
        "no attempt",
    ],
)
def test_indication_requires_fresh_scope_and_a_unique_unbroken_fragment(reason):
    s = snapshot_for_notices()
    entry = next(x for x in s["official_pages"] if x["bank"] == "tochka")
    attempt = s["checks"]["tochka"]["attempts"][0]
    text = official_pages.read_text(entry)
    if reason == "old":
        entry["last"] = (NOW - timedelta(days=1)).isoformat()
    if reason == "future":
        entry["last"] = (NOW + timedelta(days=1)).isoformat()
    if reason == "deferred":
        attempt["deferredAt"] = NOW.isoformat()
    if reason == "failed":
        attempt["state"] = "error"
    if reason == "no attempt":
        s["checks"].clear()
    if reason == "redirect":
        entry["url"] = "https://tochka.com/personal/"
    if reason == "conflict":
        s["official_pages"].append(dict(entry, id=store.uid()))
    if reason == "inactive":
        entry["active"] = False
    if reason == "area":
        entry["profile"] = dict(region="Москва")
    if reason == "news":
        entry["channel"] = "news"
    if reason == "truncated":
        text = text.replace("Сумма от", "[…]\nСумма от")
    if reason == "missing eligibility":
        text = text.replace("резиденты", "нерезиденты")
    if reason == "wrong amount":
        text = text.replace("3 млн", "5 млн")
    if reason == "duplicate":
        text = text + "\n" + text
    if reason == "duplicate rate":
        text += "\nСтавка 9% годовых Независимо от суммы размещения"
    if text != official_pages.read_text(entry):
        entry["hash"] = hashlib.sha256(text.encode()).hexdigest()
        official_pages.store_text(entry["hash"], text)
    assert not find(s, bank="tochka", product="overnight")["notice"]


def test_indicative_value_never_becomes_a_personal_rate_trigger(monkeypatch):
    from app import placements
    from app import research_tools as tools
    from app.savings import Scenario

    state = snapshot_for_notices()
    monkeypatch.setattr(tools.snapshots, "read", lambda *args: state)
    compare = placements.comparison
    monkeypatch.setattr(
        placements, "comparison", lambda state, request: compare(state, request, NOW)
    )
    r = tools.execute(
        tools.Read(
            tool="placement",
            question="Сравни овернайт",
            banks=["tochka", "sber"],
            scenario=Scenario(
                product="overnight", amount=5000000, days=1, start=NOW.date()
            ),
        )
    )
    assert not r["measurements"]
    assert len(r["items"]) == 2 and r["compared"] == 0
    assert all(
        not x["comparable"] and x["kind"] == "estimate" and x["rate"] is None
        for x in r["items"]
    )


def test_only_verified_auto_contract_can_add_web_banking_clause(monkeypatch):
    import json

    from app import fingerprints, placement_original
    from app import placement_notices as notices
    from app.capture_contract import identity

    # Exercise the raw copy, its text, the file receipt and the extraction manifest.
    blob = b"test-only rules"
    key = hashlib.sha256(blob).hexdigest()
    monkeypatch.setattr(notices, "AUTO_DIGEST", key)

    s = snapshot_for_notices()
    selected = list(coverage.prepare(s, banks={"tochka"}, product="overnight").files)
    rule = notices.AUTO_RULES
    now = NOW.isoformat()
    url = dict(
        id=store.uid(), url=rule, hash=notices.AUTO_DIGEST, active=True, date=now
    )
    book = coverage.Material(
        "tochka",
        ("overnight",),
        "book",
        url,
        dict(url=rule, at=now, state="ok", channel="tariffs"),
    )
    book.blocks = {
        "Стр. 1": "1.9. Актуальная продуктовая ставка на дату размещения денег на депозите\nуказана в интернет-банке в разделе «Авторазмещение»."
    }

    receipt = dict(
        id="test",
        url=rule,
        observed=now,
        revision=identity("revision.v1", "tochka", rule, "", "", key),
    )
    check = dict(captureId="test", files=[receipt], attempts=[book.attempt])
    book.item.update(bank="tochka", kind="pdf", capture=receipt.copy())
    monkeypatch.setattr(notices, "AUTO_TEXT", placement_original.digest(book.blocks))
    manifest = fingerprints.build("pdf", book.blocks)
    fingerprints.describe(book.item, manifest)
    output = fingerprints.manifest_path(store.ROOT, book.item)
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(manifest))
    file = store.ROOT / "files" / (key + ".pdf")
    file.parent.mkdir(exist_ok=True)

    def picked():
        return notices.notice(
            "tochka", "overnight", [*selected, book], NOW, check=check
        )

    assert "1.9" not in picked()["action"]
    file.write_bytes(b"not the same document")
    assert "1.9" not in picked()["action"]
    file.write_bytes(blob)
    assert "1.9" in picked()["action"]
    check["captureId"] = "new"
    assert "1.9" not in picked()["action"]
    check["captureId"] = "test"
    output.write_text("{")
    assert "1.9" not in picked()["action"]
    output.write_text(json.dumps(manifest))
    assert picked()["originalChecked"]
    assert picked()["proof"][-1]["url"] == rule
    book.attempt["state"] = "error"
    assert "1.9" not in picked()["action"]
    book.attempt["state"] = "ok"
    book.item["hash"] = "1" * 64
    assert len(picked()["proof"]) == 2
    book.item["hash"] = notices.AUTO_DIGEST
    book.blocks["Стр. 1"] = ""
    assert len(picked()["proof"]) == 2


def test_read_eligible_lines_once_and_keep_literal_evidence_per_topic(monkeypatch):
    rows = [
        "БАНК НЕ ПРЕДЛАГАЕТ ДЕПОЗИТЫ ДЛЯ БИЗНЕСА.",
        "   Условия  по ОВЕРНАЙТУ не публикуются. ",
        "Ставка по накопительному счёту согласовывается индивидуально.",
        "Условия по налоговой копилке доступны только после авторизации.",
        "Банк не предлагает депозиты для бизнеса. " + "текст " * 100,
        "Открывайте вклад для физических лиц",
        "Банк предоставляет депозитарные услуги",
    ]
    book = coverage.Material(
        "test",
        ("deposit", "overnight", "savings", "tax"),
        "book",
        dict(
            id="first",
            hash="h",
            url="https://bank.test/file.pdf",
            active=True,
            date=NOW.isoformat(),
        ),
        {},
    )
    book.blocks = {"Стр. 1": "\r\n".join(rows), "Стр. 2": "Шкала ставок\n" * 1000}
    calls = []
    base = coverage.candidate_lines

    def track(blocks):
        calls.append(1)
        yield from base(blocks)

    monkeypatch.setattr(coverage, "candidate_lines", track)
    for i, (k, code) in enumerate(
        [
            ("deposit", "absent"),
            ("overnight", "private"),
            ("savings", "individual"),
            ("tax", "private"),
        ]
    ):
        (one,) = coverage.declarations([book], k)
        assert one["code"] == code
        assert one["proof"]["quote"] == rows[i].strip()
        assert one["proof"]["loc"] == "Стр. 1"
    assert len(calls) == 1
    fresh = coverage.Material(
        book.bank,
        book.topics,
        book.kind,
        dict(book.item, id="second", hash="other"),
        {},
    )
    fresh.blocks = {"Стр. 1": "Прежние условия больше не публикуются."}
    assert not coverage.declarations([fresh], "deposit")
    assert len(calls) == 2


def test_declaration_lines_cannot_move_a_book_below_a_web_page():
    materials = []
    for kind, line in [
        ("page", "Ставка по депозиту определяется индивидуально."),
        ("book", "Банк не открывает депозиты для бизнеса."),
    ]:
        m = coverage.Material(
            "alfa",
            ("deposit",),
            kind,
            dict(
                id=kind,
                hash=kind,
                url="https://bank.test",
                date=NOW.isoformat(),
                active=True,
            ),
            {},
        )
        m.blocks = {"Условия": line}
        materials.append(m)
    for ordered in (materials, list(reversed(materials))):
        (one,) = coverage.declarations(ordered, "deposit")
        assert one["code"] == "absent" and one["proof"]["kind"] == "book"


def test_repeated_timestamps_are_decoded_once_and_timezone_order_is_preserved(
    monkeypatch,
):
    first = "2026-12-30T03:00:00+00:00"
    failed = "2026-12-30T06:00:00+03:00"
    waiting = "2026-12-30T04:00:00+00:00"
    link = source()
    rows = [
        dict(link, at=t, state=st)
        for t, st in [
            (first, "ok"),
            (failed, "parse_error"),
            (first, "error"),
            (waiting, "deferred"),
            (first, "deferred"),
        ]
    ]
    calls = []
    read = coverage.stamp

    def parse(value):
        calls.append(value)
        return read(value)

    monkeypatch.setattr(coverage, "stamp", parse)
    states = {"checks": {"alfa": {"attempts": rows * 40}}}
    (attempt,) = coverage.attempts(states).values()
    assert (attempt["state"], attempt["at"], attempt["deferredAt"]) == (
        "parse_error",
        failed,
        waiting,
    )
    assert sorted(calls) == sorted([first, failed, waiting])


def test_each_page_uses_manifest_for_its_own_scope_not_bank_latest():
    state = store.defaults({})
    item = page(state, "Ставки по депозиту для бизнеса не публикуются")
    item["latestCheck"] = "round-one"
    relevant = dict(
        key="alfa",
        date=NOW.isoformat(),
        captureId="round-one",
        pageIds=[item["id"]],
        attempts=[source()],
    )
    state["check_history"] = [relevant]
    newer = NOW + timedelta(minutes=5)
    partial = dict(
        date=newer.isoformat(),
        captureId="round-two",
        pageIds=[],
        attempts=[
            source(product="tax", timestamp=newer),
            dict(source(timestamp=newer), region="Москва"),
        ],
    )
    state["checks"]["alfa"] = partial
    before = find(state, at=newer)
    assert before["status"] == "private" and len(before["proof"]) == 1
    partial["attempts"].append(source(timestamp=newer))
    blank = find(state, at=newer)
    assert blank["status"] == "review" and not blank["proof"] and not blank["materials"]
    assert not blank["complete"] and not blank["comparable"]
    assert item in state["official_pages"] and item["active"]
    partial["pageIds"] = [item["id"]]
    assert find(state, at=newer)["status"] == "review"
    item.update(last=partial["date"], latestCheck=partial["captureId"])
    assert find(state, at=newer)["status"] == "private"
