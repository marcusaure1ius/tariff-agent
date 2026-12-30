"""Scenario estimates. A transfer to a reserve is distinct from earning interest."""

import re
from decimal import Decimal

from . import observations, source_map
from .placement_terms import Offer, required
from .savings import Rules, Scale

PAGES = {
    "tbank": "https://www.tbank.ru/business/cashbox",
    "raif": "https://www.raiffeisen.ru/business/dist/piggy-bank",
}
UBRR = {
    "https://www.ubrr.ru/sites/default/files/ds_k_dbs_ezhednevn.pdf": "9f37b3f068f7b743205e970e99972ce3ec29eac16fcc240a390966cf04fa892f",
    "https://www.ubrr.ru/sites/default/files/ds_k_dkbo_ezhednevn_.pdf": "27d5a18763ea9852aeee49a2fdb4b766d42003967c966d2ccbf4d24a712a83ae",
}
UBRR_SOURCE = "https://www.ubrr.ru/dlya-biznesa/rasschetno-kassovoe-obsluzhivanie/nachislenie-procentov-na-ostatki-na-schetah"


MONEYBOX = source_map.PLACEMENTS["sber"]["tax"]


def current_pair(book, page, now):
    if now is not None and not book.applies(now.date()):
        return False
    return all(
        m.item["active"]
        and not m.item.get("clipped")
        and not m.item.get("ocr")
        and m.item.get("url") == m.url == m.attempt.get("url")
        and not any(
            (m.item.get("profile") or m.item).get(k) for k in ("region", "segment")
        )
        and m.attempt.get("state") == "ok"
        and not m.attempt.get("deferredAt")
        and m.attempt.get("at")
        and m.last
        and (
            now is None
            or all(
                not observations.age(when, now) and observations.instant(when) <= now
                for when in (m.last, m.attempt["at"])
            )
        )
        for m in (*book.sources, page)
    )


def balance_difference(book, page):
    """The service page describes another balance, without superseding the book."""
    try:
        required(page, r"Счёт-копилка для предпринимателей")
        site = required(page, r"Учитывается минимальная сумма остатка в течение дня\.")
        document = required(
            book.sources[0], r"ежедневный\s+входящий остаток на счете по вкладу"
        )
    except ValueError:
        return ()
    return document, site


def sber_reserve(book, page):
    if not book.balance_difference:
        raise ValueError("Проверьте редакцию условий счёта и способ начисления")
    service = (
        required(page, r"Счёт-копилка для предпринимателей"),
        required(page, r"автопополнение от 1% с каждого поступления"),
        required(page, r"Минимум 1% от входящих операций\."),
        required(page, r"Выводите средства без комиссии в любое время"),
        required(
            page,
            r"Напрямую оплатить налоги или перевести деньги контрагенту со счёта-копилки не получится\.",
        ),
        required(
            page, r"В редких случаях может потребоваться до одного рабочего дня\."
        ),
        required(
            page,
            r"Проценты начисляются на ежедневный остаток в первый рабочий день месяца за предыдущий месяц\.",
        ),
        required(
            page,
            r"Счёт в рублях может открыть физлицо, занимающееся частной практикой, ИП и юрлицо — резидент РФ\.",
        ),
    )
    return Offer(
        "sber-reserve",
        "sber",
        "Счёт-копилка · цель «Налоги»",
        Rules(
            product="tax",
            transfer="each",
            share_min=Decimal("1"),
            base=book.rules.base,
            compound=True,
            payment="monthly",
            unclear_receipts=("credit", "refund", "cash", "own", "interest"),
        ),
        None,
        None,
        (*book.proof, *service, book.balance_difference[1]),
        "В резерв уходит от 1% каждого поступления выручки. Чтобы заплатить налог, сначала верните деньги на расчётный счёт. Перевод без комиссии может занять до одного рабочего дня.",
        (*book.sources, page),
        "Сумму налога не рассчитываем. Возврат отражён в день зачисления. Модель предполагает капитализацию в конце месяца и закрытие в последний день сценария. Для резидентов РФ, кроме кредитных организаций.",
        rate_from=book.start,
        balance_difference=book.balance_difference,
    )


def reserve(m):
    if (
        m.bank not in PAGES
        or m.url.rstrip("/") != PAGES[m.bank]
        or "tax" not in m.topics
        or m.kind != "page"
    ):
        raise ValueError("Нужна карточка сервиса для бизнеса")
    ambiguous = ["credit", "cash", "refund", "own"]
    if m.bank == "tbank":
        proof = (
            required(
                m,
                r"Бизнес-копилка\s+Автоматические накопления на любые цели: налоги, аренду, зарплату и другие",
            ),
            required(m, r"С каждого поступления\s+Деньги с любого дохода\."),
            required(m, r"Вы определяете процент, который комфортно откладывать"),
            required(
                m,
                r"Процент откладывается с поступлений от клиентов, интернет-эквайринга\s*, процентов с депозита — любого дохода",
            ),
            required(m, r"Забрать деньги — когда угодно"),
        )
        name = "Бизнес-копилка · цель «Налоги»"
        detail = "Долю выбирает клиент. В расчёте участвуют выручка и проценты с депозита. Без ограничения по сроку возврата средств."
    else:
        name = "Налоговая копилка"
        proof = (
            required(
                m, r"Налоговая копилка\s+Поможет откладывать деньги на крупные платежи"
            ),
            required(
                m,
                r"В настройках копилки укажите, какой процент доходов хотите откладывать в копилку",
            ),
            required(
                m,
                r"Указанный процент будет откладываться на счет копилки\s+с каждой доходной операции",
            ),
            required(
                m, r"Пополнить копилку и снять деньги со счета можно в любой момент"
            ),
            required(m, r"дополнительный рублевый счет"),
        )
        ambiguous.append("interest")
        detail = "Долю выбирает клиент. Копилка откладывает часть каждого доходного поступления на отдельный рублёвый счёт. Средства можно вернуть в любой момент."
    return Offer(
        m.bank + "-reserve",
        m.bank,
        name,
        Rules(product="tax", transfer="each", unclear_receipts=tuple(ambiguous)),
        None,
        None,
        proof,
        detail,
        (m,),
        "Считаем резерв по поступлениям, которые прямо описал банк. Ставка дохода по самой копилке не подтверждена. Размер налога не рассчитываем.",
    )


def ubrr(pages, books):
    if len(pages) != 1 or len(books) != 2 or {m.url for m in books} != set(UBRR):
        raise ValueError("Нужны обе формы договора и одна карточка банка")
    page = pages[0]
    if (
        page.url.rstrip("/") != UBRR_SOURCE
        or page.bank != "ubrr"
        or page.kind != "page"
    ):
        raise ValueError("Не подтверждено назначение страницы")
    grid = required(
        page,
        r"500 тыс\.-1 млн ₽ \d,\d\d%\s+1-2 млн ₽ \d,\d\d%\s+2-3 млн ₽ \d,\d\d%\s+3-5 млн ₽ \d,\d\d%\s+свыше 5 млн ₽ \d,\d\d%\s+Данные условия применяются для клиентов, подключивших пакет услуг «Бизнес-Класс» / «Премиум-Класс»\.",
    )
    proof = [
        grid,
        required(
            page,
            r"Для предоставления услуги необходимо заключение Дополнительного соглашения к договору банковского счёта/договору комплексного банковского обслуживания",
        ),
    ]
    percentage = re.compile(r"\d,\d\d")
    rates = percentage.findall(grid["quote"])
    if len(rates) != 5:
        raise ValueError("Сетка неполна")
    ordered = sorted(books, key=lambda x: x.url)
    for m in ordered:
        if m.bank != "ubrr" or m.kind != "book" or m.item["hash"] != UBRR[m.url]:
            raise ValueError("Требуется повторная проверка договора")
        clause = required(
            m,
            r"свыше 500 000 до 1 000 000 включительно \d,\d\d\s+свыше 1 000 000 до 2 000 000 включительно \d,\d\d\s+свыше 2 000 000 до 3 000 000 включительно \d,\d\d\s+свыше 3 000 000 до 5 000 000 включительно \d,\d\d\s+свыше 5 000 000 \d,\d\d",
        )
        if percentage.findall(clause["quote"]) != rates:
            raise ValueError("В соглашении и на странице разные ставки")
        proof.extend(
            (
                clause,
                required(
                    m,
                    r"исходя из остатка денежных средств на начало каждого дня\s+действия Договора\.",
                ),
                required(
                    m,
                    r"Уплата процентов производится на расчетный счет Клиента №\s+ежемесячно в течение пяти банковских\s+дней по\s+истечении расчетного периода",
                ),
            )
        )
    tiers = [
        dict(until=stop, rate=Decimal(rate.replace(",", ".")))
        for stop, rate in zip(
            (1000000, 2000000, 3000000, 5000000, None), rates, strict=True
        )
    ]
    return Offer(
        "ubrr-rko-balance",
        "ubrr",
        "Проценты на расчётный счёт",
        Rules(
            product="savings",
            base=Scale(tiers=tiers, above=500000),
            payment="monthly",
            method="opening",
        ),
        None,
        None,
        tuple(proof),
        "Для пакетов «Бизнес-Класс» и «Премиум-Класс» с дополнительным соглашением. Ставка применяется ко всему остатку на начало дня.",
        (*ordered, page),
        "Отдельный пример начисления на расчётный счёт. Ежемесячная выплата в течение пяти банковских дней после расчётного периода. Для оценки считаем по фактической длине года без капитализации. Даты соглашения определяет договор.",
        variant=dict(packages=["Бизнес-Класс", "Премиум-Класс"]),
    )
