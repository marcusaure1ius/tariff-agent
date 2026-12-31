"""Read the applicable sections of one shared Ozon business book.

Rates here describe a published schedule. The tariff does not specify enough
of the agreement to predict cash flows or rank a return for an actual client.
"""

import re
from datetime import date

from . import observations, store
from .placement_original import original
from .source_map import OZON_BOOK

DOCUMENT = (
    "90b3c22e21c54f2a51eec229103e057f9aece6ff21c7db2e13e64f2cc5a76312",
    "6b98bbbb6739c62ddd721a55cb8359b75502bf193a98542b9b7a97f97d7e2ffa",
)
PUBLISHED = date(2026, 12, 29)
DEPOSIT = date(2026, 8, 5)
SAVINGS = date(2026, 7, 31)
PLANS = ("Начальный", "Основной", "Продвинутый", "PRO")
TERMS = (3, 31, 61, 91, 121, 151, 181, 211, 241, 271, 301, 331, 365)
RATE = r"(?:[1-9][0-9]?|0)(?:,[0-9]{1,2})?"
ROW = re.compile(r"([1-9]\d{0,2}) – ([1-9]\d{0,2}) дней – (" + RATE + r")%")
SNIPPETS = {
    "deposit": ((10, 13, 26), (14, 42, 59), (15, 1, 7), (15, 25, 44), (15, 80, 88)),
    "savings": ((10, 1, 10), (14, 5, 22), (14, 77, 79)),
}


def uniform(text):
    parts = text.split(" % годовых")
    if len(parts) != 5 or parts[-1]:
        raise ValueError("Нужны четыре ставки по пакетам")
    values = {s.strip() for s in parts[:-1]}
    if len(values) != 1 or not re.fullmatch(RATE, parts[0]):
        raise ValueError("Ставки различаются или указаны в других единицах")
    return parts[0]


def matrix(lines, first, n):
    if len(lines) != n * len(PLANS):
        raise ValueError("Неполная таблица ставок")
    rates = []
    for i in range(n):
        values = set(lines[i::n])
        match = ROW.fullmatch(lines[i])
        index = first + i
        if (
            len(values) != 1
            or not match
            or int(match[1]) != TERMS[index]
            or int(match[2]) != TERMS[index + 1] - 1
        ):
            raise ValueError("Не удалось сверить границы и ставки четырёх пакетов")
        rates.append(match[3])
    return rates


def deposit(p14, p15):
    continuation = "с учётом капитализации процентов "
    if not (
        p14[42:44] == ["Депозит", "в рублях РФ"]
        and p14[52] == p15[31] == f"применяется с {DEPOSIT:%d.%m.%Y}"
        and p15[1].startswith(continuation)
        and p15[28:30] == ["Опции (функционала)", "досрочного закрытия"]
        and p15[80:82]
        == ["Размер процентной ставки при", "досрочном закрытии Депозита"]
        and p15[85:87] == ["Минимальная", "сумма Депозита"]
        and p15[87] == " ".join(["1 000 ₽"] * len(PLANS))
    ):
        raise ValueError("Нужно проверить структуру таблицы")
    standard = matrix(p14[53:77], 0, 6) + matrix(
        [p15[1].removeprefix(continuation), *p15[2:25]], 6, 6
    )
    option = matrix(p15[32:80], 0, 12)
    early = uniform(p15[82])
    return dict(
        title="Срочный депозит в рублях",
        summary="От 1 000 ₽ на 3–364 дня. Банк приводит две шкалы годовых ставок. Выбор зависит от срока и подключения опции досрочного закрытия.",
        termBands=[
            dict(first=a, last=b - 1, standard=r, withOption=o)
            for a, b, r, o in zip(TERMS[:-1], TERMS[1:], standard, option, strict=True)
        ],
        minimumRub=1000,
        onClosure=early,
        appliesFrom=DEPOSIT.isoformat(),
        conditions=[
            dict(
                heading="При фактическом досрочном закрытии",
                text=f"{early}% годовых. Для подключения опции банк приводит отдельную шкалу ставок по сроку.",
            ),
            dict(
                heading="За что банк не берёт плату",
                text="Открытие и обслуживание депозита.",
            ),
        ],
        action="Для расчёта дохода нужны правила начисления, даты и условия договора. Доступность опции уточните в банке.",
    )


def savings(p14):
    if (
        p14[5:7] != ["Накопительный счёт", "в рублях РФ"]
        or p14[15] != f"применяется с {SAVINGS:%d.%m.%Y}"
        or p14[22:24] != ["Счёт «Доход от", "поступлений»"]
    ):
        raise ValueError("Не удалось отделить накопительный счёт от соседнего продукта")
    rate = uniform(p14[16])
    return dict(
        title="Накопительный счёт в рублях",
        summary=f"Базовая ставка по четырём пакетам · {rate}% годовых с {SAVINGS:%d.%m.%Y}. Открытие и обслуживание бесплатны.",
        appliesFrom=SAVINGS.isoformat(),
        nominal=rate,
        conditions=[
            dict(
                heading="Пополнение и переводы",
                text="Пополнение и перевод на счёт бесплатны. За другие переводы возможна комиссия по пакету.",
            ),
            dict(
                heading="Отдельный счёт",
                text="Продукт «Доход от поступлений» указан в соседней строке. Его ставка к накопительному счёту не применяется.",
            ),
        ],
        action="Уточните базу и порядок начисления процентов в условиях счёта. Доход и место в рейтинге не рассчитаны.",
    )


def notice(product, book, check, now):
    if product not in SNIPPETS or not book:
        return None
    try:
        if (
            now.astimezone(store.TZ).date() < PUBLISHED
            or check.get("key") != "ozon"
            or observations.instant(book.last).astimezone(store.TZ).date() < PUBLISHED
            or not book.current_at(OZON_BOOK, now)
            or not original(book, "ozon", OZON_BOOK, check, DOCUMENT)
        ):
            return None
        pages = {i: book.blocks[f"Стр. {i}"].splitlines() for i in (1, 10, 11, 14, 15)}
        if pages[11][2].split() != list(PLANS):
            return None
        details = (
            deposit(pages[14], pages[15])
            if product == "deposit"
            else savings(pages[14])
        )
        proof = []
        for page, a, b in ((1, 0, 2), (11, 1, 3), *SNIPPETS[product]):
            lines = pages[page][a:b]
            if len(lines) != b - a:
                return None
            proof.append(book.evidence(f"Стр. {page}", "\n".join(lines)))
        return dict(
            program="ozon-" + product,
            **details,
            bankPlans=list(PLANS),
            editionNote=f"Сборник для бизнеса опубликован {PUBLISHED:%d.%m.%Y}. Для акции возможна другая ставка. В приложении банка доходность может учитывать ежедневную капитализацию.",
            proof=proof,
            observed=book.last,
        )
    except (
        KeyError,
        ValueError,
        AttributeError,
        IndexError,
        OverflowError,
        TypeError,
        OSError,
    ):
        return None
