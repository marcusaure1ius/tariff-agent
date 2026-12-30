"""T-Bank RUB contracts. Date codes in footers are never effective dates.

Fingerprint all text except annual rates and the six-digit publication code.
Join the exact plan columns to each term band. A new clause or column order
invalidates the shape, even when the quoted interest rates have not changed.
"""

import hashlib
import re
from decimal import Decimal

from .placement_terms import Offer, normalized, required
from .savings import Rules

CLASSIC = "https://cdn.tbank.ru/static/documents/business-tariff-deposit.pdf"
OVERNIGHT = (
    "https://cdn.tbank.ru/static/documents/business-tariff-deposit-overnight.pdf"
)
SHAPES = {
    CLASSIC: (
        "9195b5121415f173a778deb0542deee2dc14f030087c347a5d6d918e3cba9b84",
        "7cb2a27a7979aa9af17f20191d7ff60d9451104ee17ee9abc3507c58a1a28091",
        "a66fda851b6a2ffb4cb7867ae42302e486a90e9266f97eef56fa8f8f575728dd",
        "1ff75850d7111f55fff1d769e7a6ccd853bd72eeaff0e8bbaf91b6e783aef3d5",
    ),
    OVERNIGHT: ("b1930262d51277ec4f388477b68854b3e8f3d3e842e19dc72f99c4e05a0c9d25",),
}
RATE = re.compile(r"(?<![\d,])\d{1,2},\d\d%")
PLANS = (
    "Простой",
    "Продвинутый",
    "Профессиональный",
    "Профессиональный с пакетом «Премиум»",
)
HEADER = r"Простой\s+Продвинутый\s+Профессиональный\s+Профессиональный\s+с подключенным\s+пакетом «Премиум»"
BANDS = ((2, 6), (7, 30), (31, 90), (91, 180), (181, 365), (366, 730))
LINE = re.compile(
    r"^от (\d+) до (\d+) дней ((?:\d{1,2},\d\d% ){3}\d{1,2},\d\d%)$", re.M | re.I
)


def validate_shape(m):
    expected = SHAPES[m.url]
    if set(m.blocks) != {f"Стр. {i}" for i in range(1, len(expected) + 1)}:
        raise ValueError("Изменилось число страниц")
    for i, signature in enumerate(expected, 1):
        text = normalized(m.blocks[f"Стр. {i}"])
        text = RATE.sub("%", text)
        text = re.sub(r"(ТПД-(?:КЛАССИКА-ALL|ОВЕРНАЙТ)-)\d{6}$", r"\1", text)
        if hashlib.sha256(text.encode()).hexdigest() != signature:
            raise ValueError("Изменились условия или порядок колонок")


def rates(text):
    return tuple(Decimal(x[:-1].replace(",", ".")) for x in RATE.findall(text))


def minimum(m, page):
    part = required(
        m,
        r"Минимальная\s+гарантированная ставка\s+составляет: \d{1,2},\d\d% годовых",
        page,
    )
    (floor,) = rates(part["quote"])
    return floor


def overnight(m):
    header = required(m, HEADER)
    entry = required(
        m, r"1\. Ставка по Вкладу\s+овернайт, годовых: –(?: \d{1,2},\d\d%){3}"
    )
    schedule = required(m, r"2\.\s+Крайний срок для[\s\S]{1,250}размещения средств")
    low = required(m, r"3\. Минимальная сумма\s+Вклада овернайт [^\n]+")
    high = required(m, r"4\. Максимальная сумма\s+Вклада овернайт [^\n]+")
    grid = rates(entry["quote"])
    if len(grid) != 3 or min(grid) < minimum(m, 1):
        raise ValueError("Ставка ниже минимальной или изменилась структура")
    offers = []
    for n, (value, minimum_amount, cutoff) in enumerate(
        zip(grid, (100000, 500000, 500000), (17, 21, 21), strict=True), 1
    ):
        name = PLANS[n]
        auto = " Пакет допускает автоматическое размещение." if n == 3 else ""
        offers.append(
            Offer(
                f"tbank-overnight-{n}",
                m.bank,
                "Овернайт · " + name,
                Rules(
                    product="overnight",
                    minimum=minimum_amount,
                    maximum=500000000,
                    windows=[dict(start="00:00", end=f"{cutoff - 1}:59", rate=value)],
                    require_next_business_day=True,
                ),
                None,
                None,
                (header, entry, schedule, low, high),
                f"РКО · {name}. Пополнение до {cutoff}:00 МСК. От {minimum_amount:,} до 500 000 000 ₽.".replace(
                    ",", " "
                )
                + auto,
                (m,),
                caution="На «Простом» услуга не указана. Расчёт на одну ночь между рабочими днями. Границу приёма считаем строгой. Используем фактическую длину года.",
                variant=dict(
                    packages=[name], deadline=f"{cutoff}:00", automatic=n == 3
                ),
            )
        )
    return offers


def table(text, number):
    start = re.search(rf"^2\.{number}\. Тип Вклада .+$", text, re.M)
    if not start:
        raise ValueError("Не найдена строка варианта")
    block = text[start.start() :]
    matches = list(LINE.finditer(block))[: len(BANDS)]
    if tuple((int(x[1]), int(x[2])) for x in matches) != BANDS:
        raise ValueError("Не удалось связать сроки с колонками")
    grid = tuple(rates(x[3]) for x in matches)
    if any(len(row) != 4 for row in grid):
        raise ValueError("Не установлены колонки ставок")
    return grid, block[: matches[-1].end()]


def classic(m):
    offers = []
    for first, cycle in ((1, "monthly"), (3, "end")):
        header = required(m, HEADER, first)
        small = required(m, r"1\. Минимальная сумма\s+Вклада 100 000 руб\.", first)
        limit = required(m, r"4\. Сумма всех Вкладов [^\n]+", first + 1)
        payout = required(
            m, r"Проценты выплачиваются в (?:дату|день)[^.]+\.", first + 1
        )
        early = required(
            m,
            r"При досрочном и/или частичном[\s\S]{1,230}?на сумму изъятия\.",
            first + 1,
        )
        (early_rate,) = rates(early["quote"])
        floor = minimum(m, first)
        for number in range(1, 5):
            page = f"Стр. {first + (number == 4)}"
            grid, text = table(m.blocks[page], number)
            if min(map(min, grid)) < floor:
                raise ValueError("Ставки ниже объявленного минимума")
            proof = (header, small, m.evidence(page, text), payout, limit)
            can_take = number in {3, 4}
            top_up = number in {2, 4}
            if can_take:
                proof += (
                    early,
                    required(
                        m,
                        r"Минимальная сумма\s+частичного изъятия 15 000 руб\.",
                        first + 1,
                    ),
                )
            kind = (
                "Без пополнения и изъятия",
                "С пополнением без изъятия",
                "С изъятием без пополнения",
                "С пополнением и изъятием",
            )[number - 1]
            cycle_label = (
                "С капитализацией" if cycle == "monthly" else "Выплата в конце срока"
            )
            label = cycle_label + " · " + kind.lower()
            for n, columns in enumerate(((0, 1, 2), (3,))):
                if any(len({row[i] for i in columns}) != 1 for row in grid):
                    raise ValueError(
                        "Базовые тарифы разошлись. Перепроверьте сопоставление"
                    )
                packages = [PLANS[i] for i in columns]
                terms = [
                    dict(from_days=start, days=end, rate=row[columns[0]])
                    for (start, end), row in zip(BANDS, grid, strict=True)
                ]
                rules = Rules(
                    product="deposit",
                    terms=terms,
                    minimum=100000,
                    maximum=30000000000,
                    payment=cycle,
                    compound=cycle == "monthly",
                    payout_anniversary=cycle == "monthly",
                    early_rate=early_rate if can_take else None,
                )
                note = "Лимит 30 млрд ₽ относится ко всем вкладам в банке с учётом процентов. Другие вклады и операции по этому депозиту не учтены. В расчёте используем фактическую длину года."
                if cycle == "monthly":
                    note += " В коротком месяце для расчёта берём последний день, если числа открытия в нём нет."
                offers.append(
                    Offer(
                        f"tbank-classic-{cycle}-{number}-{n}",
                        m.bank,
                        "Классический · "
                        + ("с пакетом «Премиум»" if n else "без «Премиума»"),
                        rules,
                        None,
                        None,
                        proof,
                        label + ". Пакеты РКО — " + ", ".join(packages) + ".",
                        (m,),
                        caution=note,
                        variant=dict(
                            group="Т-Банк · Классический",
                            label=label,
                            packages=packages,
                            withdrawal=can_take,
                            topUp=top_up,
                            payment=cycle,
                        ),
                    )
                )
    return offers


def extract(m):
    validate_shape(m)
    if m.url == OVERNIGHT and "overnight" in m.topics:
        return overnight(m)
    if m.url == CLASSIC and "deposit" in m.topics:
        return classic(m)
    raise ValueError("Не совпадает направление документа")
