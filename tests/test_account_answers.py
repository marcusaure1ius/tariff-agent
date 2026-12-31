"""A savings lookup can explain a schedule. It cannot activate a price signal."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from test_alfa_savings import NOW as ALFA_NOW
from test_alfa_savings import sample as sample
from test_balance_answers import separate_sber_editions
from test_balance_closure import doc as doc
from test_balance_closure import handbooks as handbooks
from test_business_balances import agreement_pair
from test_deposit_answers import local as local
from test_placement_data import NOW as LOCAL_NOW
from test_placement_data import page
from test_placements import NOW
from test_psb_balance import NOW as PSB_NOW
from test_psb_balance import state as state
from test_sovcom_savings import NOW as SOV_NOW
from test_sovcom_savings import setup_book

from app import account_answers as accounts
from app import agent_service, main, placement_data, sources, store
from app import balance_answers as answers
from app import research_tools as tools

UBRR = "Какая ставка на остаток на расчётном счёте УБРиР для {} ₽?"
SBER = "Какая ставка по накопительному счёту Сбера?"
DELO = "Какая ставка по накопительному счёту Делобанка для {} ₽?"
PSB = "Какая ставка по накопительному счёту ПСБ при открытии сегодня с остатком {} ₽?"
VTB = "Какая ставка по накопительному счёту ВТБ для 155 000 ₽?"
EXAMPLE = """сумму ежедневного входящего остатка денежных средств на счете исходя из прогрессивной шкалы
Рассмотрим пример с остатком 1 млн ₽, первые 50 тыс. ₽ — проценты не начисляются
(от 50 тыс. до 100 тыс.) по ставке 0,5%
(от 100 тыс. до 500 тыс.) по ставке 1,5%
(от 500 тыс. до 1 млн) по ставке 2,5%
свыше 1 млн ₽ — проценты не начисляются"""


def respond(q, data=None, at=NOW):
    return answers.answer(
        data if data is not None else store.defaults({}),
        *tools.balance_target(q),
        q,
        at,
    )


def provide(monkeypatch, files):
    for item in files:
        item.attempt.setdefault("url", item.url)
    raw = placement_data.Evidence(
        {}, tuple(files), frozenset((files[0].bank,)), ("savings",), {}
    )
    monkeypatch.setattr(placement_data, "prepare", lambda *a, **kw: raw)


@pytest.mark.parametrize(
    "bank,q",
    [
        ("ubrr", UBRR.format("1 млн")),
        ("ubrr", "УБРиР, проценты на остаток на р/с?"),
        ("ubrr", "Накопительный счёт в УБРиР"),
        ("sber", SBER),
        ("sber", "Как открыть счёт-копилку Сбербанка?"),
        ("alfa", "Как работает накопительный счёт Альфы?"),
        ("delo", DELO.format("1 500 000")),
        ("delo", "Накопительный счёт в Дело-Банке"),
        ("psb", PSB.format("500 000")),
        ("psb", "Что такое Деньги в деле у Промсвязьбанка?"),
        ("vtb", VTB),
        ("vtb", "Как работает Копилка для бизнеса ВТБ?"),
        ("ozon", "Озон Банк, накопительный счёт для ИП"),
        ("sovcom", "Что за накопительный счёт в Совкомбанке?"),
    ],
)
def test_scope(bank, q):
    assert tools.balance_target(q) == (bank, "savings")
    assert tools.product_for(q) == "savings"
    assert "placement" in tools.plan(q)


@pytest.mark.parametrize(
    "q",
    [
        "Сравни накопительные счета Точки и Сбера",
        "Что поменялось у Делобанка по накопительному счёту?",
        "Перечисли все источники о накопительном счёте ВТБ",
        "Как сработал мониторинг накопительных счетов Альфы?",
        "Каждое утро присылай условия по накопительному счету ПСБ",
        "Как открыть накопительный счёт и налоговую копилку Сбера?",
        "Овернайт или накопительный счёт ВТБ",
        "УБРиР и ставка по депозиту с остатком на расчётном счёте",
        "Счёт и остаток у Альфы",
        "Накопительный счёт",
        "Какая новость про накопительный счёт у Совкомбанка?",
        "Накопительный счет по адресу https://example.invalid Сбера",
    ],
)
def test_not_a_single_current_lookup(q):
    assert not tools.balance_target(q)


def test_sber_displays_both_bases_but_uses_dated_document(monkeypatch):
    pdf, site = separate_sber_editions()
    provide(monkeypatch, [pdf, site])
    text, refs = respond(SBER)
    assert {r["url"] for r in refs} == {pdf.url, site.url}
    assert all(
        t in text
        for t in (
            "7% годовых",
            "10.04.2026",
            "капитализац",
            "минимум за день",
            "входящий остаток",
            "сверки",
        )
    )
    assert "налог" not in text and "автопополн" not in text
    assert "Стр." in refs[0]["loc"] and "page" in refs[1]


def test_only_contract_can_confirm_rate(monkeypatch):
    pdf, site = separate_sber_editions()
    provide(monkeypatch, [pdf])
    text, refs = respond(SBER)
    assert len(refs) == 1 and "7% годовых" in text and "минимум за день" not in text
    provide(monkeypatch, [site])
    text, refs = respond(SBER)
    assert not refs and "7%" not in text
    provide(monkeypatch, [pdf, site])
    site.attempt["state"] = "error"
    text, refs = respond(SBER)
    assert len(refs) == 1 and "7%" in text and "минимум за день" not in text


@pytest.mark.parametrize(
    "amount,term",
    [
        ("499999,99", "ставка не указана"),
        ("500 000", "строго выше"),
        ("500000,01", "3,65%"),
        ("1 млн", "3,65%"),
        ("1 000 000,01", "4%"),
        ("2 млн", "4%"),
        ("2000000,01", "4,2%"),
        ("3 млн", "4,2%"),
        ("3 000 000,01", "4,4%"),
        ("5 млн", "4,4%"),
        ("5 000 000,01", "5%"),
    ],
)
def test_ubrr_thresholds(monkeypatch, amount, term):
    provide(monkeypatch, agreement_pair())
    text, refs = respond(UBRR.format(amount))
    assert len(refs) == len({r["title"] for r in refs}) == 3
    assert (
        term in text
        and "на начало дня" in text
        and "дополнительным соглашением" in text
    )
    assert "Бизнес-Класс" in text and "Премиум-Класс" in text and "Дату начала" in text
    assert "0%" not in text and "заработа" not in text


def test_ubrr_grid_is_not_a_promised_yield(monkeypatch):
    provide(monkeypatch, agreement_pair())
    text, refs = respond("Какие ставки действуют по накопительному счёту УБРиР?")
    assert len(refs) == 3 and text.count("%") == 5 and text.count("включительно") == 4
    assert "к расчё" not in text and "класс" in text.lower()
    for missing in range(3):
        group = agreement_pair()
        del group[missing]
        provide(monkeypatch, group)
        text, refs = respond(UBRR.format("1 млн"))
        assert not refs and "%" not in text


@pytest.mark.parametrize(
    "fault",
    [
        "disagreement",
        "revision",
        "stale",
        "failed",
        "future",
        "region",
        "wrong",
        "duplicate",
    ],
)
def test_ubrr_rejects_an_inconsistent_or_partial_set(monkeypatch, fault):
    group = agreement_pair()
    a = group[1]
    if fault == "disagreement":
        key = next(iter(a.blocks))
        a.blocks[key] = a.blocks[key].replace("4,40", "6,50")
    if fault == "revision":
        a.item["hash"] = "4" * 64
    if fault == "stale":
        a.attempt["at"] = (NOW - timedelta(hours=25)).isoformat()
    if fault == "failed":
        a.attempt["state"] = "error"
    if fault == "future":
        a.attempt["at"] = (NOW + timedelta(days=1)).isoformat()
    if fault == "region":
        a.item["region"] = "Москва"
    if fault == "wrong":
        a.attempt["url"] = "https://example.invalid"
    if fault == "duplicate":
        group.append(a)
    provide(monkeypatch, group)
    text, refs = respond(UBRR.format("1 млн"))
    assert not refs and "%" not in text


@pytest.mark.parametrize(
    "modifier",
    [
        "от 500 000 до 1 млн ₽",
        "вчера",
        "1 тыс. ₽ при 7%",
        "100 EUR",
        "1 000 USD",
        "0 ₽",
        "100 ₽ на 30 дней",
        "100 ₽ и ещё 500 ₽",
        "23.12.2026",
        "выручка 1 млн ₽",
        "минимальный остаток 1 млн ₽",
        "1 млн ₽ за год",
    ],
)
def test_do_not_substitute_cash_flow_for_balance(monkeypatch, modifier):
    provide(monkeypatch, agreement_pair())
    text, refs = respond("Ставка по накопительному счёту УБРиР, " + modifier)
    assert not refs and "%" not in text


@pytest.mark.parametrize(
    "amount,expected",
    [
        ("999 999,99", ("0%", "0%", "0%")),
        ("1 млн", ("3%", "4%", "5%")),
        ("9 999 999,99", ("3%", "4%", "5%")),
        ("10 млн", ("6%", "7%", "8%")),
        ("49 999 999,99", ("6%", "7%", "8%")),
        ("50 000 000,01", ("9%", "9,5%", "10%")),
    ],
)
def test_delo_handbook_has_three_columns_not_three_inconsistent_editions(
    monkeypatch, doc, amount, expected
):
    provide(monkeypatch, [doc])
    text, refs = respond(
        DELO.format(amount), at=datetime.fromisoformat(doc.attempt["at"])
    )
    assert len(refs) == 1 and "Стр. 271" in refs[0]["loc"]
    for name, rate in zip(("ДелоЛайт", "ДелоПро", "ДелоУльтра"), expected, strict=True):
        assert f"«{name}» — {rate}" in text
    assert all(
        k in text
        for k in (
            "09.03.2026",
            "12.12.2026",
            "месяц закрытия",
            "Начало действия ставок не указано",
        )
    )


def test_delo_package_selection_and_ambiguous_threshold(monkeypatch, doc):
    provide(monkeypatch, [doc])
    at = datetime.fromisoformat(doc.attempt["at"])
    for spelling in ("ДелоПро", "Дело-про", "Дело про"):
        q = DELO.format("1 млн").rstrip("?") + " по пакету «" + spelling + "»?"
        text, refs = respond(q, at=at)
        assert (
            refs
            and "4%" in text
            and "ДелоЛайт" not in text
            and "ДелоУльтра" not in text
        )
    for unknown in ("ДелоПро Плюс", "ДелоПлюс", "ДелоПро или ДелоЛайт"):
        text, refs = respond(
            DELO.format("1 млн").rstrip("?") + " по пакету «" + unknown + "»?", at=at
        )
        assert not refs and "4%" not in text
    text, refs = respond(DELO.format("50 млн"), at=at)
    assert refs and "между диапазонами" in text and "%" not in text
    text, refs = respond("Какая ставка по накопительному счёту Делобанка?", at=at)
    assert refs and "Укажите один остаток" in text and "%" not in text


@pytest.mark.parametrize("reverse", [True, False])
def test_delo_never_extends_expired_edition_on_moscow_date_change(
    monkeypatch, handbooks, reverse
):
    after = datetime(2027, 1, 1, tzinfo=store.TZ)
    before = after - timedelta(seconds=1)
    for book in handbooks:
        book.attempt["at"] = book.item["date"] = before.isoformat()
    provide(monkeypatch, list(handbooks)[:: (-1 if reverse else 1)])
    query = DELO.format("1 млн")
    december, refs = respond(query, at=before)
    assert len(refs) == 1 and "4%" in december and "4,2%" not in december
    january, refs = respond(query, at=after)
    assert len(refs) == 2 and "4,2%" in january and "с 01.01.2027" in january
    handbooks[1].attempt["state"] = "error"
    closed, refs = respond(query, at=after)
    assert not refs and "%" not in closed


@pytest.fixture
def psb(state):
    return state


def test_psb_filter_effective_edition_and_day_of_opening(psb):
    q = PSB.format("1 млн")
    text, refs = respond(q, psb, PSB_NOW)
    assert len(refs) == 1 and refs[0]["url"] == psb["docs"][0]["url"]
    assert all(
        word in text
        for word in (
            "28.12.2026",
            "3,2% годовых",
            "2% годовых",
            "60 дней",
            "с 61-го дня",
        )
    )
    assert "11.01.2027" not in text and "5%" not in text
    after = datetime(2027, 1, 11, tzinfo=store.TZ)
    before = after - timedelta(seconds=1)
    check = psb["checks"]["psb"]
    check["date"] = before.isoformat()
    assert "3,2%" in respond(q, psb, before)[0]
    text, refs = respond(q, psb, after)
    assert len(refs) == 1 and refs[0]["url"] == psb["docs"][1]["url"]
    assert "11.01.2027" in text and "5% годовых" in text and "3,2%" not in text
    check["files"][1]["parseFailure"] = "unreadable"
    text, refs = respond(q, psb, after)
    assert not refs and "%" not in text


@pytest.mark.parametrize("amount", ["10000", "1 500 000", "10 млн"])
def test_psb_does_not_interpolate_at_ambiguous_boundaries(psb, amount):
    text, refs = respond(PSB.format(amount), psb, PSB_NOW)
    assert refs and "границе" in text and "%" not in text


@pytest.mark.parametrize(
    "change,expected",
    [
        ("", "уточните"),
        ("с акцией", "право на участие"),
        ("с надбавкой за ВЭД", "право на участие"),
        ("для нового клиента", "право на участие"),
    ],
)
def test_psb_opening_cohort_never_assumed(psb, change, expected):
    q = PSB.format("1 млн").replace("при открытии сегодня ", change + " ")
    text, refs = respond(q, psb, PSB_NOW)
    assert refs and "%" not in text and expected in text


def test_psb_no_interest_is_not_a_zero_rate(psb):
    text, refs = respond(PSB.format("100"), psb, PSB_NOW)
    assert refs and "с 61-го дня — проценты не начисляются" in text and "0%" not in text


def test_alfa_package_fees_not_apr(sample):
    text, refs = respond(
        "Накопительный счёт Альфы, сколько стоит обслуживание?", sample, ALFA_NOW
    )
    assert len(refs) == 8
    assert "8 из 8" in text and "0 ₽ в месяц" in text and "Специальный выбор" in text
    assert "подключение закрыто" in text and "прекратил открывать" in text
    assert "процентную ставку" in text and "годовых" not in text
    assert all("Пакет" in r["title"] for r in refs)


def test_sovcom_different_payment_dates_no_claim_to_promotional_interest(monkeypatch):
    book = setup_book(monkeypatch)
    site = sources.PLACEMENTS["sovcom"]["savings"]
    attempts = [
        book.attempt,
        dict(url=site, state="error", at=SOV_NOW.isoformat(), reason="ошибка"),
    ]
    monkeypatch.setattr(store, "pages", lambda d: book.blocks)
    s = store.defaults(
        dict(
            docs=[book.item],
            checks=dict(sovcom=dict(date=SOV_NOW.isoformat(), attempts=attempts)),
        )
    )
    text, refs = respond(
        "Какая ставка по накопительному счёту Совкомбанка?", s, SOV_NOW
    )
    assert len(refs) == 1 and refs[0]["url"] == book.url
    assert "Абзац 87" in refs[0]["loc"] and "%" not in text
    assert all(
        t in text
        for t in (
            "Каждый день",
            "Каждый месяц",
            "не заполнена дата",
            "Часть источников",
        )
    )


def synthetic_page(bank="vtb", text=EXAMPLE):
    s = store.defaults({})
    pg = page(s, text, bank=bank, product="savings")
    pg.update(
        capture="round", latestCheck="round", clipped=False, segment="", region=""
    )
    stamp = LOCAL_NOW.isoformat()
    s["checks"][bank] = dict(
        date=stamp,
        pageIds=[pg["id"]],
        captureId="round",
        attempts=[
            dict(url=pg["url"], kind="page", state="ok", channel="tariffs", at=stamp)
        ],
    )
    return s


def test_vtb_only_a_worked_example_not_a_tariff_in_chat_or_background(local):
    local(synthetic_page())
    web = main.ask(main.Query(text=VTB))
    assert web == agent_service.ask(agent_service.Question(text=VTB))
    assert web["balanceLookup"] == "savings" and web["balanceBank"] == "vtb"
    assert "пример" in web["text"] and "%" not in web["text"] and len(web["refs"]) == 1
    report = tools.execute(tools.Read(tool="placement", question=VTB))
    assert report["summary"] == web["text"].removesuffix(" [1]")
    assert (
        not report["measurements"]
        and not report["compared"]
        and "scenario" not in report
    )
    [row] = report["items"]
    assert row["rate"] is row["income"] is None and not row["comparable"]


def test_ozon_source_never_substitutes_advertised_yield_or_offers_an_account(local):
    local(synthetic_page("ozon", "До 42% годовых для новых клиентов"))
    q = "Какая ставка по накопительному счёту Озон Банка?"
    web = main.ask(main.Query(text=q))
    assert (
        not web["refs"] and "не подтверждены" in web["text"] and "%" not in web["text"]
    )
    assert "копилке" not in web["text"]


def test_single_tier_calculation_will_not_flatten_progressive_scale():
    from app.savings import Scale

    value = Scale(tiers=[dict(rate=5, until=10000), dict(rate=6)], progressive=True)
    assert accounts.single_band(value, Decimal("35000")) is None


@pytest.mark.parametrize(
    "segment",
    ["для физлиц", "для физических лиц", "для граждан", "для частных лиц", "B2C"],
)
def test_retail_conditions_need_separate_evidence(segment):
    text, refs = respond(SBER.rstrip("?") + " " + segment)
    assert not refs and "для бизнеса" in text


def test_psb_negative_or_existing_account_not_assumed_new(psb):
    for wording in (
        "не открываю сегодня",
        "если уже открыт, при открытии сегодня",
        "открывал ранее",
    ):
        q = PSB.format("1 млн").replace("при открытии сегодня", wording)
        text, refs = respond(q, psb, PSB_NOW)
        assert refs and "уточните" in text and "%" not in text


def test_ubrr_no_rate_for_other_packages(monkeypatch):
    provide(monkeypatch, agreement_pair())
    for name in ("Старт", "VIP", "Эконом"):
        text, refs = respond(
            UBRR.format("2 млн").rstrip("?") + " по пакету «" + name + "»?"
        )
        assert not refs and "%" not in text and "Уточните пакет" in text
    for name in ("Бизнес-Класс", "Премиум класс"):
        text, refs = respond(
            UBRR.format("2 млн").rstrip("?") + " по пакету «" + name + "»?"
        )
        assert refs and "4% годовых" in text


def test_fragments_keep_each_actual_location_and_no_duplicate_clause(monkeypatch):
    pdf, site = separate_sber_editions()
    provide(monkeypatch, [pdf, site])
    _, (doc, pg) = respond(SBER)
    assert len(doc["fragments"]) == 5 and len(pg["fragments"]) == 1
    for ref, m in [(doc, pdf), (pg, site)]:
        for f in ref["fragments"]:
            assert not f["shortened"] and f["text"] in m.blocks[f["loc"]]
    assert "Процентная ставка" in doc["excerpt"]


def test_long_excerpts_are_identified_as_shortened_and_invalid_fragments_fail_closed(
    monkeypatch,
):
    provide(monkeypatch, separate_sber_editions())
    offer = answers.read(store.defaults({}), "sber", "savings", NOW)[1][0]
    hook = offer.proof[0]

    def call(entry):
        return answers.references("sber", "savings", [entry], NOW)

    for bad in (dict(quote="  "), dict(loc=[]), dict(quote=123), dict(id={})):
        assert not call({**hook, **bad})
    full = call(dict(hook, quote="A" * 1200))[0]["fragments"][0]
    assert not full["shortened"]
    clipped = call(dict(hook, quote="A" * 1201))[0]["fragments"][0]
    assert clipped["shortened"] and clipped["text"] == "A" * 1200
