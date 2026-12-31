"""Read published account conditions without treating them as earned income."""

import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from . import delo_balance, psb_balance
from .balance_inputs import amount_label, numbers, percent
from .source_map import TOPIC

NEED_BALANCE = "Укажите один точный остаток в рублях. Для движений по счёту и расчёта дохода за период откройте сценарий в «Накоплениях»."
NO_TERMS = "Для ответа нужно сверить редакцию и область действия условий."
OTHER_BASIS = re.compile(
    r"расход|потра|сняти|пополн|выручк|перевод|зачисл|оборот|поступлен|минимальн\w* остат|"
    r"средн\w* остат|конец дня|закрыти\w* дня|за месяц|за год|за квартал|руб\w* в месяц|вкладчик|"
    r"накопить|заработа|прибыл|сколько получ|доход за"
)


def matches(bank, q):
    if re.search(TOPIC["savings"], q):
        return True
    if bank == "ubrr" and "остат" in q and re.search(r"процент|начисл|ставк", q):
        return bool(re.search(r"расчетн\w* счет|р/с|на остат\w* на счет", q))
    if bank == "psb" and "деньги в деле" in q:
        return True
    if bank == "vtb" and "копилка для бизнеса" in q:
        return True
    return False


def single_band(scale, amount):
    """Only a whole-balance scale with an established lower bound."""
    if (
        not scale
        or scale.progressive
        or (scale.above is not None and amount <= scale.above)
    ):
        return None
    return next(t.rate for t in scale.tiers if t.until is None or amount <= t.until)


def sber(offer):
    rate = offer.rules.base.tiers[0].rate
    text = (
        f"По условиям вклада до востребования «Копилка» с {offer.start:%d.%m.%Y} ставка составляет {percent(rate)} годовых. "
        "Проценты начисляются на ежедневный входящий остаток и ежемесячно зачисляются на тот же счёт с капитализацией."
    )
    if offer.balance_difference:
        text += " На странице банка указан минимум за день. Основание для ответа — тарифный сборник. Расхождение требует сверки."
    return text, offer.proof + offer.balance_difference


def ubrr(amount, offer):
    base = offer.rules.base
    if amount is None:
        rates = []
        low = base.above
        for t in base.tiers:
            label = "свыше " + amount_label(low)
            if t.until is not None:
                label += " до " + amount_label(t.until) + " включительно"
            rates.append(f"{label} — {percent(t.rate)}")
            low = t.until
        text = "Годовые ставки по двум формам соглашения — " + ", ".join(rates) + "."
    else:
        value = single_band(base, amount)
        if value is None:
            text = f"Для {amount_label(amount)} ставка не указана. Шкала начинается строго выше {amount_label(base.above)}."
        else:
            text = f"При входящем остатке {amount_label(amount)} в обеих формах соглашения указано {percent(value)} годовых."
    return " ".join(
        (
            text,
            offer.description,
            "Выплата ежемесячно в течение пяти банковских дней после расчётного периода.",
            "Это проценты на расчётный счёт. Дату начала действия нужно проверить в подписанном соглашении.",
        )
    ), offer.proof


def delo(q, amount, offers):
    # These are three columns from one handbook, not three competing editions.
    by_plan = {o.variant["packages"][0]: o for o in offers}
    if (
        len(offers) != len(delo_balance.PACKAGES)
        or set(by_plan) != set(delo_balance.PACKAGES)
        or any(
            (o.proof, o.edition_as_of, o.start)
            != (offers[0].proof, offers[0].edition_as_of, offers[0].start)
            for o in offers
        )
    ):
        return NO_TERMS, None
    offer = offers[0]
    named = [
        name
        for name in delo_balance.PACKAGES
        if re.search(r"\bдело[- ]?" + name.casefold()[4:] + r"\b", q)
    ]
    if re.search(
        r"\bдело[- ]?(?:лайт|про|ультра)(?:(?: |-)?(?:плюс|премиум|plus)\b|\+)", q
    ) or any(
        token.replace(" ", "").replace("-", "") not in {p.casefold() for p in named}
        for token in re.findall(r'[«"](дело[^»"]+)[»"]', q)
        if not re.fullmatch(r"дело[- ]?банк", token)
    ):
        return (
            "В справочнике нет подтверждённой ставки для такого названия пакета.",
            None,
        )
    scope = offer.description + " За месяц закрытия счёта проценты не начисляются."
    if offer.start:
        edition = f"Редакция с {offer.start:%d.%m.%Y} подтверждена ссылкой в предыдущем справочнике."
    else:
        edition = f"Справочник по состоянию на {offer.edition_as_of:%d.%m.%Y}. Начало действия ставок не указано."
    if amount is None:
        text = "Шкала зависит от остатка на начало дня. Укажите один остаток в рублях для пакетов «ДелоЛайт», «ДелоПро» и «ДелоУльтра»."
    elif amount in offer.rules.uncertain_bounds:
        text = f"Ровно {amount_label(amount)} лежит между диапазонами. Нужно уточнить ставку у банка."
    elif len(named) > 1:
        return "Назовите один пакет или запросите все три ставки по остатку.", None
    elif not named and re.search(
        r"\b(?:на пакете|по пакету|с пакетом|на тарифе|по тарифу|с тарифом)\b", q
    ):
        return (
            "Уточните пакет при открытии счёта. В справочнике есть «ДелоЛайт», «ДелоПро» и «ДелоУльтра».",
            None,
        )
    else:
        columns = []
        for name in named or delo_balance.PACKAGES:
            rate = single_band(by_plan[name].rules.base, amount)
            if rate is None:
                return NO_TERMS, None
            columns.append(f"«{name}» — {percent(rate)}")
        text = (
            f"При входящем остатке {amount_label(amount)} годовая ставка зависит от пакета. "
            + ", ".join(columns)
            + "."
        )
    return " ".join((text, scope, edition)), offer.proof


def term(q, offers):
    try:
        amount, share = numbers(q)
    except ValueError:
        return NEED_BALANCE, None
    if share is not None or amount is not None and OTHER_BASIS.search(q):
        return NEED_BALANCE, None
    offer = offers[0]
    if offer.bank == "delo" and all(o.code.startswith("delo-balance-") for o in offers):
        return delo(q, amount, offers)
    if len(offers) != 1:
        return NO_TERMS, None
    if offer.code == "sber-demand" and offer.start:
        return sber(offer)
    if offer.code == "ubrr-rko-balance":
        package = re.search(r"\b(?:пакет\w*|тариф\w*)\s+[«\"]?([\w-]+(?: класс)?)", q)
        if package and package[1].replace(" ", "-") not in {
            "бизнес-класс",
            "премиум-класс",
        }:
            return (
                "Шкала подтверждена для пакетов «Бизнес-Класс» и «Премиум-Класс». Уточните пакет.",
                None,
            )
        return ubrr(amount, offer)
    if offer.code == "vtb-illustration" and offer.example:
        return (
            "На странице «Копилка для бизнеса» показан пример с разными процентами на части остатка. "
            "Актуальная шкала и применимые условия не подтверждены. Для расчёта нужен действующий тариф.",
            offer.proof,
        )
    return NO_TERMS, None


def psb(q, notice, today):
    sheet = notice["balanceSheets"][0]
    effective = date.fromisoformat(sheet["effective"])
    urls = [
        url
        for url, version in psb_balance.EDITIONS.items()
        if version.effective == effective
    ]
    if len(urls) != 1 or effective > today:
        return NO_TERMS, None
    proof = [p for p in notice["proof"] if p["url"] == urls[0]]
    try:
        amount, share = numbers(q)
    except ValueError:
        return NEED_BALANCE, None
    if share is not None or amount is not None and OTHER_BASIS.search(q):
        return NEED_BALANCE, None
    if re.search(r"промо|акци|надбав|приветств|вэд|нов\w+ клиент", q):
        text = "Для акций и надбавок нужно проверить право на участие."
    elif (
        amount is None
        or re.search(r"\bне\b|уже открыт|ранее|действующ\w+ счет", q)
        or not re.search(
            r"откры(?:ть|ваю|ваем|вается|ти[ияе]) (?:счет )?сегодня|сегодня (?:открыть|открываю|открою)",
            q,
        )
    ):
        text = "Для выбора базовой ставки укажите остаток и уточните, открываете ли вы счёт сегодня."
    else:
        pick = psb_balance.select(sheet, SimpleNamespace(amount=amount, promo=False))
        if "note" in pick:
            text = pick["note"]
        else:

            def annual(raw):
                return (
                    "проценты не начисляются"
                    if raw is None
                    else percent(Decimal(raw)) + " годовых"
                )

            text = (
                f"При открытии сегодня с остатком {amount_label(amount)} базовая ставка в первые 60 дней — {annual(pick['opening'])}, "
                f"с 61-го дня — {annual(pick['later'])}. Это условия одной редакции. До конца периода они могут измениться."
            )
    extra = notice["summary"] if "60 дней" not in text else ""
    return (
        " ".join(
            filter(
                None,
                [
                    f"«Деньги в деле», редакция с {effective:%d.%m.%Y}.",
                    text,
                    extra,
                    notice["action"],
                ],
            )
        ),
        proof,
    )
