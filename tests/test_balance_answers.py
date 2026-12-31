"""A share of sales, a yield on a balance and the tax payable are distinct."""

from datetime import timedelta

import pytest
from test_alfa_savings import sample as sample
from test_bspb_rules import materials
from test_deposit_answers import NOW as LOCAL_CLOCK
from test_deposit_answers import local as local
from test_placement_data import page
from test_sber_reserve import pair
from test_tochka_reserve import NOW, example

from app import agent_service, main, placement_data, sources, store
from app import balance_answers as answers
from app import research_tools as tools

SALES = (
    "Сколько отложит налоговая копилка Т-Банка с выручки 123 456,78 ₽ при доле 6,25%?"
)
TOCHKA = "Как работает налоговая копилка Точки?"
BSPB = "Какая ставка по налоговой копилке БСПБ при минимальном остатке {} ₽?"
SBER = (
    "Сколько отложит налоговая копилка Сбера при отчислениях 6% с выручки 100 тыс. ₽?"
)
TEXT = {
    "tbank": """Бизнес-копилка
Автоматические накопления на любые цели: налоги, аренду, зарплату и другие
С каждого поступления
Деньги с любого дохода.
Вы определяете процент, который комфортно откладывать
Процент откладывается с поступлений от клиентов, интернет-эквайринга , процентов с депозита — любого дохода
Забрать деньги — когда угодно""",
    "raif": """Налоговая копилка
Поможет откладывать деньги на крупные платежи
В настройках копилки укажите, какой процент доходов хотите откладывать в копилку
Указанный процент будет откладываться на счет копилки с каждой доходной операции
Пополнить копилку и снять деньги со счета можно в любой момент
дополнительный рублевый счет""",
}


def state(bank="tbank", body=None, when=NOW):
    s = store.defaults({})
    stamp = when.isoformat()
    pg = page(s, TEXT[bank] if body is None else body, bank=bank, product="tax")
    pg.update(
        first=stamp,
        last=stamp,
        capture="round",
        latestCheck="round",
        clipped=False,
        segment="",
        region="",
    )
    attempt = dict(url=pg["url"], state="ok", kind="page", at=stamp, channel="tariffs")
    s["checks"][bank] = dict(
        date=stamp, pageIds=[pg["id"]], captureId="round", attempts=[attempt]
    )
    return s


def respond(s, q=SALES, when=NOW):
    bank, product = tools.balance_target(q)
    return answers.answer(s, bank, product, q, when)


@pytest.mark.parametrize(
    "q,bank",
    [
        (SALES, "tbank"),
        ("Бизнес-копилка Т-Банка и сумма перевода", "tbank"),
        (TOCHKA, "tochka"),
        ("Копилка на налоги в Точке", "tochka"),
        ("Как пополняется налоговая копилка Альфа-Банка?", "alfa"),
        ("Как пополняется налоговая копилка Райффайзенбанка?", "raif"),
        ("Можно ли оплатить налог со счёта-копилки Сбера?", "sber"),
        (BSPB.format("750 тыс."), "bspb"),
    ],
)
def test_selected_scope(q, bank):
    assert tools.balance_target(q) == (bank, "tax")
    assert tools.product_for(q) == "tax"
    assert "placement" in tools.plan(q)


@pytest.mark.parametrize(
    "q",
    [
        "Сравни налоговые копилки Точки и Сбера",
        "Что изменилось в налоговой копилке Точки?",
        "Какие новости о налоговой копилке Точки?",
        "Что нового на рынке налоговых копилок?",
        "Добавь налоговую копилку Точки https://example.invalid",
        "Налоговая копилка или депозит Сбера?",
        "Куда пропал источник по налоговой копилке Точки?",
        "Мониторь налоговую копилку Сбера каждый день",
        "Как пополняется налоговая копилка?",
        "Сколько стоит РКО и налоговая копилка Точки?",
        "Какие условия у накопительного счёта и налоговой копилки Точки?",
    ],
)
def test_do_not_hijack_other_requests(q):
    assert not tools.balance_target(q)


@pytest.mark.parametrize("bank", ["raif", "tbank"])
def test_uses_only_user_supplied_sales_and_share(bank):
    s = state(bank)
    q = SALES.replace("Т-Банка", sources.BANKS[bank][0])
    text, refs = respond(s, q)
    assert len(refs) == 1 and refs[0]["page"] == s["official_pages"][0]["id"]
    assert refs[0]["bank"] == bank and refs[0]["url"] == sources.PLACEMENTS[bank]["tax"]
    assert "123 456,78 ₽" in text and "6,25%" in text and "7 716,05 ₽" in text
    assert "Ставка дохода на остаток в копилке не подтверждена" in text
    assert "0% годовых" not in text and "Размер налога" in text
    basic, refs = respond(
        s, f"Как работает налоговая копилка {sources.BANKS[bank][0]}?"
    )
    assert "₽" not in basic and "%" not in basic
    assert "Долю выбирает клиент" in basic


@pytest.mark.parametrize(
    "cash,share,part",
    [
        ("100 тыс.", "6", "6 000"),
        ("1 000 000", "6,5", "65 000"),
        ("1,25 млн", "1.25", "15 625"),
        ("100", "0,005", "0,01"),
        ("100,01", "100", "100,01"),
    ],
)
def test_share_math_and_half_kopeck(cash, share, part):
    q = SALES.replace("123 456,78", cash).replace("6,25", share)
    text, refs = respond(state(), q)
    assert refs and f"составит {part} ₽" in text


@pytest.mark.parametrize(
    "tail",
    [
        "выручки 100 тыс. ₽ и УСН 6%",
        "долей до 6% от 100 тысяч рублей выручки",
        "долей 6% от почти 100 тысяч рублей выручки",
        "долей 6% от 100 тысяч рублей выручки за квартал",
        "выручки 100 тыс. ₽ при доле 6% и какой размер налога",
        "выручки 100 тыс. ₽ при ставке налога 6%",
        "выручки 100 тыс. ₽ при доле 6% за месяц",
        "выручки 100 тыс. ₽ при доле 6% и 5%",
        "выручки 100 тыс. ₽ и 30 тыс. ₽ при доле 6%",
        "выручки 100 тыс. ₽ и возврата при доле 6%",
        "выручки от 100 до 200 тыс. ₽ при доле 6%",
        "выручки -1000 ₽ при доле 6%",
        "выручки 100.003 рубля при доле 6%",
        "выручки 100 рублей при доле 101%",
        "выручки 100 рублей при доле -1%",
        "выручки 1 000 000 рублей при доле 6,1111118%",
        "выручки 100 рублей при доле 6% годовых",
        "выручки 100 долларов при доле 6%",
        "выручки 100 рублей",
        "наличных 200 тыс. ₽ при доле 6%",
        "перевода со своего счёта 100000 ₽ при доле 6%",
        "выручки 100 тыс. ₽ при доле 6% на 18.12.2026",
    ],
)
def test_no_implicit_taxes_or_unsupported_qualification(tail):
    text, refs = respond(
        state(), "Сколько отложит налоговая копилка Т-Банка с " + tail + "?"
    )
    assert not refs and "составит" not in text


@pytest.mark.parametrize(
    "hazard",
    [
        "failed",
        "archive",
        "future",
        "deferred",
        "segment",
        "foreign",
        "text",
        "stale",
        "duplicate",
        "missing",
    ],
)
def test_cannot_use_uncertain_receipt(hazard):
    s = state()
    item = s["official_pages"][0]
    check = s["checks"]["tbank"]
    attempt = check["attempts"][0]
    if hazard == "failed":
        attempt["state"] = "error"
    if hazard == "archive":
        item["active"] = False
    if hazard == "future":
        item["last"] = (NOW + timedelta(minutes=2)).isoformat()
    if hazard == "deferred":
        attempt["deferredAt"] = NOW.isoformat()
    if hazard == "segment":
        item["segment"] = attempt["segment"] = "ИП"
    if hazard == "foreign":
        item["url"] = "https://example.invalid"
    if hazard == "text":
        item["hash"] = "1" * 64
    if hazard == "duplicate":
        s["official_pages"].append(dict(item, id=store.uid()))
    if hazard == "missing":
        check["pageIds"] = []
    text, refs = respond(s, when=NOW + timedelta(days=1) if hazard == "stale" else NOW)
    assert not refs and "7 716" not in text and "1 000 000" not in text


def test_target_based_balance_does_not_have_a_fixed_share(monkeypatch):
    text, refs = respond(example(monkeypatch), SALES.replace("Т-Банка", "Точки"))
    assert len(refs) == 1 and "сроки платежей" in text and "ИП" in text
    assert "составит" not in text and "6,25%" not in text


def test_alfa_commission_is_not_a_percentage(sample):
    text, refs = respond(
        sample, "Что стоит обслуживание налоговой копилки Альфа-Банка?"
    )
    assert len(refs) == 8 and len({r["title"] for r in refs}) == 8
    assert "0 ₽ в месяц" in text and "0%" not in text
    assert "подключение закрыто" in text and "процентную ставку" in text
    assert all("Пакет" in ref["title"] for ref in refs)
    assert "Часть источников" in text


def reading(monkeypatch, group):
    # Preserve the real document parser and current-edition selector, but do
    # not download a registry or create any credentials in the test suite.
    evidence = placement_data.Evidence(
        {}, tuple(group), frozenset((group[0].bank,)), ("tax",), {}
    )
    monkeypatch.setattr(placement_data, "prepare", lambda *a, **kw: evidence)


@pytest.mark.parametrize(
    "amount,rate",
    [
        ("70 000", "не начисляются"),
        ("99 999,99", "не начисляются"),
        ("100 000", "на границе"),
        ("100 000,01", "2% годовых"),
        ("499 999,99", "2% годовых"),
        ("500 000", "на границе"),
        ("500 000,01", "3% годовых"),
        ("1,5 млн", "3% годовых"),
        ("1 999 999,99", "3% годовых"),
        ("2 млн", "на границе"),
        ("2 000 000,01", "не начисляются"),
    ],
)
def test_bspb_yield_uses_only_an_explicit_minimum(monkeypatch, amount, rate):
    reading(monkeypatch, materials())
    text, refs = respond(store.defaults({}), BSPB.format(amount))
    assert len(refs) == 4 and len({r["title"] for r in refs}) == 4
    assert all(r["bank"] == "bspb" and r["loc"] for r in refs)
    assert "05.11.2026" in text and "09:00" in text and rate in text
    if rate == "на границе":
        assert "годовых" not in text
    else:
        assert "Дата начала действия шкалы" in text


@pytest.mark.parametrize(
    "issue", ["grid", "rules", "register", "appendix", "future", "wrong"]
)
def test_bspb_missing_proofs_suppress_only_their_own_fact(monkeypatch, issue):
    a, b, c, d = materials()
    group = [a, b, c, d]
    if issue == "grid":
        d.attempt["state"] = "error"
    if issue == "rules":
        b.item["hash"] = "1" * 64
    if issue == "register":
        c.attempt["state"] = "error"
    if issue == "appendix":
        a.attempt["state"] = "error"
    if issue == "future":
        d.attempt["at"] = (NOW + timedelta(minutes=2)).isoformat()
    if issue == "wrong":
        d.item["source"] = d.url + "?personal"
    reading(monkeypatch, group)
    text, refs = respond(store.defaults({}), BSPB.format("150 тыс."))
    if issue == "appendix":
        assert not refs and "09:00" not in text
    elif issue in ("register", "rules"):
        assert "05.11.2026" not in text and "Начало действия порядка" in text
    else:
        assert "2% годовых" not in text and "3% годовых" not in text
        assert "05.11.2026" in text and "шкалы" in text


def test_only_minimum_can_resolve_a_rate_and_share_is_not_rate(monkeypatch):
    reading(monkeypatch, materials())
    s = store.defaults({})
    text, refs = respond(s, BSPB.format("150 000").replace("минимальном ", ""))
    assert not refs and "минимальный входящий остаток" in text
    text, refs = respond(s, SALES.replace("Т-Банка", "БСПБ"))
    assert "7 716,05 ₽" in text and "6,25% годовых" not in text
    assert "нехватке средств" in text and "отдельно" in text


def separate_sber_editions():
    pdf, site = pair()
    pdf.item["url"] = pdf.attempt["url"] = next(
        r["url"]
        for r in sources.inventory({}, "sber")
        if "tax" in r.get("directions", ()) and r["url"].endswith(".pdf")
    )
    return [pdf, site]


def test_sber_distinguishes_contract_yield_description_and_floor(monkeypatch):
    reading(monkeypatch, separate_sber_editions())
    text, refs = respond(store.defaults({}), SBER)
    assert len(refs) == 2
    assert "6 000 ₽" in text and "ежедневный входящий остаток" in text
    assert "минимум за день" in text and "условие сборника" in text
    assert "6% годовых" not in text and "от 1%" in text
    under, _ = respond(store.defaults({}), SBER.replace("6%", "0,5%"))
    assert "Минимальная доля" in under and "составит 500" not in under


@pytest.mark.parametrize("issue", ["title", "url", "partial", "offline", "unreadable"])
def test_sber_needs_two_independent_sources(monkeypatch, issue):
    pdf, site = separate_sber_editions()
    if issue == "title":
        site.blocks["На сайте банка"] = "Чужая копилка"
    if issue == "url":
        site.attempt["url"] = "https://example.invalid"
    if issue == "partial":
        site.item["clipped"] = True
    if issue == "offline":
        pdf.attempt["state"] = "error"
    if issue == "unreadable":
        pdf.item["hash"] = "0" * 64
    reading(monkeypatch, [pdf, site])
    text, refs = respond(store.defaults({}), SBER)
    assert not refs and "годовых" not in text and "6 000" not in text


@pytest.mark.parametrize(
    "p,expected",
    [
        ("Банк не предлагает налоговую копилку для бизнеса", "отсутств"),
        (
            "Ставка по налоговой копилке для бизнеса согласовывается индивидуально",
            "индивидуально",
        ),
        ("Ставки по налоговой копилке доступны только в личном кабинете", "кабинете"),
    ],
)
def test_explicit_bank_declaration_includes_reference(p, expected):
    text, refs = respond(state(body=p))
    assert refs and p in text and "годовых" not in text and "7 716" not in text


def test_percent_of_one_receipt_is_exact():
    q = "Сколько отложит налоговая копилка Т-Банка, если перечислять 6 % от 100 тыс. ₽ выручки?"
    text, refs = respond(state(), q)
    assert refs and "составит 6 000 ₽" in text


def test_multiple_editions_at_one_sber_url_do_not_masquerade_as_two_sources(
    monkeypatch,
):
    reading(monkeypatch, pair())
    text, refs = respond(store.defaults({}), SBER)
    assert not refs and "годовых" not in text and "6 000" not in text


def test_question_and_background_research_use_same_inputs(local):
    local(state(when=LOCAL_CLOCK))
    web = main.ask(main.Query(text=SALES))
    agent = agent_service.ask(agent_service.Question(text=SALES))
    assert (
        web == agent and web["balanceLookup"] == "tax" and web["balanceBank"] == "tbank"
    )
    req = tools.Read(tool="placement", question=SALES)
    research = tools.execute(req)
    [entry] = research["items"]
    assert entry["text"] == research["summary"] == web["text"].removesuffix(" [1]")
    assert (
        not research["measurements"]
        and not research["example"]
        and not research["compared"]
    )
    assert (
        not entry["comparable"]
        and entry["income"] is entry["rank"] is entry["rate"] is None
    )
    assert "scenario" not in research and entry["kind"] == "estimate"
    assert "7 716,05 ₽" in entry["text"]
    assert "refs" in web and "model" not in web


@pytest.mark.parametrize(
    "settings",
    [
        dict(independent=True),
        dict(market=True),
        dict(segment="ЮЛ"),
        dict(area="Москва"),
        dict(query="отдельное условие"),
        dict(banks=["sber"]),
        dict(
            scenario=dict(
                product="tax", amount=5000, start="2026-12-30", days=14, share=8
            )
        ),
    ],
)
def test_editor_is_authoritative(local, settings):
    local(state(when=LOCAL_CLOCK))
    report = tools.execute(tools.Read(tool="placement", question=SALES, **settings))
    assert "balanceLookup" not in report
    if "scenario" in settings:
        assert report["scenario"]["share"] == "8" and not report["example"]


def test_controller_does_not_publish_a_rate_on_unavailable_pages(local):
    local(state(body="Недостаточно данных", when=LOCAL_CLOCK))
    web = main.ask(main.Query(text=SALES))
    assert not web["refs"] and "7 716" not in web["text"]
    report = tools.execute(tools.Read(tool="placement", question=SALES))
    assert not report["items"] and not report["measurements"] and not report["example"]


@pytest.mark.parametrize(
    "mutation",
    [
        dict(url="http://example.invalid"),
        dict(bank="bspb"),
        dict(active=False),
        dict(quote=""),
        dict(kind="news"),
        dict(last="not-a-date"),
        dict(last=(NOW + timedelta(days=1)).isoformat()),
        dict(id=""),
        dict(loc=""),
    ],
)
def test_corrupted_reference_is_not_silently_dropped(mutation):
    offer = answers.read(state(), "tbank", "tax", NOW)[1][0]
    bad = dict(offer.proof[0], **mutation)
    assert not answers.references("tbank", "tax", [*offer.proof, bad], NOW)
