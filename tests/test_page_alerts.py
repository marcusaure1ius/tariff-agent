"""Official site wording is an observation, never a tariff decision."""

import pytest
from test_placement_data import snapshot_for_notices

from app import inbox, market, official_pages, page_alerts, store
from app.source_map import PLACEMENTS

SBER = PLACEMENTS["sber"]["deposit"]
RKO = "https://www.tbank.ru/business/tariffs/"
PRODUCT = "До {}% годовых Для новых клиентов по депозиту с плавающей ставкой"


def save(
    day,
    value,
    *,
    link=SBER,
    final=None,
    scope=None,
    receipt=None,
    capture=True,
    title="Депозит для бизнеса",
):
    at = f"2026-12-{day:02d}T10:00:00+03:00"
    profile = dict(url=link, kind="page", **(scope or {}))
    body = value if link == RKO else PRODUCT.format(value)
    page = official_pages.sample(
        f"<h1>{title}</h1><p>{body}</p>", profile, final or link
    )
    attempt = dict(profile, state="ok")
    if receipt:
        attempt.update(receipt)
    check = dict(
        date=at,
        logs=[],
        count=0,
        officialPages=[page],
        attempts=[] if receipt is False else [attempt],
    )
    if capture:
        check["captureId"] = store.uid() if capture is True else capture
    market.save_check("tbank" if link == RKO else "sber", check)


def notes():
    return list(inbox.public_changes(store.load()))


def test_return_to_first_rate_retains_exact_pair_and_deduplicates_without_new_prices():
    store.initialize()
    save(1, "9,83")
    assert not notes()
    save(2, "10,10", capture="batch")
    save(2, "15,3", capture="batch")
    save(3, "10,10")
    save(1, "8")
    [change] = notes()
    assert change["kind"] == "site" and change["url"] == SBER
    assert change["body"] == "до 9,83% → до 10,10% годовых"
    assert change["at"] == inbox.moment("2026-12-02T10:00:00+03:00")
    assert not {"start", "doc", "event", "income", "rate"}.intersection(change)
    save(4, "9,83")
    recent, first = notes()
    assert first == change and recent["id"] != first["id"]
    assert recent["body"] == "до 10,10% → до 9,83% годовых"
    data = store.load()
    a, b, c = data["official_pages"]
    assert (a["id"], b["id"]) == (recent["page"], recent["previous"])
    assert (b["id"], c["id"]) == (first["page"], first["previous"])
    detail = official_pages.details(b, data["official_pages"])
    assert detail["added"] == [PRODUCT.format("10,10")]
    assert detail["removed"] == [PRODUCT.format("9,83")]
    assert (
        not data["history"]
        and not data["news"]
        and not data["docs"]
        and not data["events"]
    )


@pytest.mark.parametrize(
    "case",
    [
        dict(receipt=False),
        dict(receipt=dict(state="error")),
        dict(receipt=dict(state="deferred")),
        dict(receipt=dict(state="parse_error")),
        dict(receipt=dict(segment="ИП")),
        dict(receipt=dict(region="Тула")),
        dict(receipt=dict(kind="press")),
        dict(receipt=dict(url=SBER + "/")),
        dict(receipt=dict(url=PLACEMENTS["sber"]["tax"])),
        dict(capture=False),
        dict(final=SBER + "/retail"),
        dict(title="Депозит для физических лиц"),
        dict(title="Депозит для ИП"),
    ],
)
@pytest.mark.parametrize("first", [False, True])
def test_each_side_must_be_observed_for_same_source_scope_and_product(case, first):
    store.initialize()
    save(1, "12", **(case if first else {}))
    save(2, "13", **({} if first else case))
    assert not notes()


def test_only_first_success_not_failed_attempt_can_report_new_edition():
    store.initialize()
    save(1, "12")
    save(2, "14", receipt=dict(state="error"))
    assert not notes()
    save(3, "14")
    [edit] = notes()
    assert edit["at"] == inbox.moment("2026-12-03T10:00:00+03:00")
    assert edit["body"] == "до 12% → до 14% годовых"


def test_regional_interest_is_separate_even_with_same_page_and_title():
    store.initialize()
    scope = dict(region="Тула", segment="ИП")
    with store.LOCK:
        s = store.load()
        s["sources"] = [dict(url=SBER, name="Сбер", bank="sber", kind="page", **scope)]
        store.commit(s)
    save(1, "12")
    save(2, "10", scope=scope)
    assert not notes()
    save(3, "11", scope=scope)
    [notice] = notes()
    assert notice["scope"] == "Тула · ИП"
    assert notice["body"] == "до 10% → до 11% годовых"


def test_corrupt_baseline_does_not_break_collection_or_invent_a_change():
    store.initialize()
    save(1, "9,5")
    [p] = store.load()["official_pages"]
    (store.ROOT / "page-text" / (p["hash"] + ".txt")).write_text("bad evidence")
    save(2, "8")
    assert not notes()
    save(3, "7,25")
    [notice] = notes()
    assert notice["body"] == "до 8% → до 7,25% годовых"


def test_time_tie_cannot_establish_chronology():
    store.initialize()
    save(1, "9,5")
    save(1, "12")
    assert not notes()


@pytest.mark.parametrize(
    "target",
    [
        PRODUCT.format("12.40"),
        PRODUCT.format("0"),
        PRODUCT.format("100"),
        PRODUCT.format("11,5").replace("новых", "действующих"),
        PRODUCT.format("13") + "\n" + PRODUCT.format("12"),
        "пример расчёта\n" + PRODUCT.format("13"),
        "для физических лиц\n" + PRODUCT.format("13"),
        "Условия акции\n" + PRODUCT.format("13"),
        "Вклад до 12% на 90 дней",
        "До 14% годовых Для новых клиентов по депозиту с плавающей ставкой*",
    ],
)
def test_marketing_qualifiers_ambiguity_or_simply_formatting(target):
    assert not page_alerts.describe(
        "sber", SBER, PRODUCT.format("12,4"), target, complete=True
    )


def test_genuine_overnight_block_requires_unchanged_eligibility_and_limits():
    s = snapshot_for_notices()
    page = next(p for p in s["official_pages"] if p["bank"] == "tochka")
    before = official_pages.read_text(page)

    def compare(after):
        return page_alerts.describe(
            "tochka", page["url"], before, after, complete=False
        )

    now = before.replace("7,25", "7.75")
    title, body = compare(now)
    assert "Автоовернайт" in title and body == "7,25% → 7,75% годовых"
    assert not compare(now.replace("резиденты РФ", "резиденты"))
    assert not compare(now.replace("3 млн", "2 млн"))
    assert not compare(now + "\n" + now)


@pytest.mark.parametrize(
    "row",
    [
        "Ведение счёта {} ₽/мес.",
        "Обслуживание счета {} руб. в месяц",
        "Переводы физлицам до {} ₽ в месяц без комиссии",
        "Переводы физическим лицам сверх лимита {}%",
        "Снятие наличных в банкоматах {} %",
        "Платёж в другой банк сверх лимита {} ₽",
    ],
)
def test_unambiguous_full_fee_rows(row):
    store.initialize()
    save(1, row.format(5), link=RKO, title="Пакет Старт")
    save(2, row.format(0), link=RKO, title="Пакет Старт")
    [entry] = notes()
    assert entry["body"] == f"{row.format(5)} → {row.format(0)}"
    assert entry["bank"] == "tbank" and entry["kind"] == "site"


def test_group_fee_changes_by_page_and_reject_interleaved_packages_or_limits():
    first = "Обслуживание счёта 1 490 ₽/мес.\nСнятие наличных 2,4%"
    second = first.replace("1 490", "2 000").replace("2,4", "1,1")

    def compare(after, before=first, complete=True):
        return page_alerts.describe("tbank", RKO, before, after, complete=complete)

    assert compare(second)[1].count("→") == 2
    assert not compare(second, complete=False)
    assert not compare(second + "\nСнятие наличных 0,1%")
    assert not compare(second + "\nТолько для новых клиентов")
    assert not compare(second.replace("месяц", "год").replace("/мес.", "/год"))
    assert not compare(second.replace("1,1%", "от 1,1%"))
    assert not compare(first.replace("1 490", "1490.00"))
    assert not compare(second + "\n" + second, first + "\n" + first)
    assert not page_alerts.describe(
        "tbank", RKO + "promo", first, second, complete=True
    )
