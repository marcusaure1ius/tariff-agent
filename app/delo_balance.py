"""Business branch only. A handbook's as-of date is not an effective date."""

import hashlib
import re
from datetime import date
from decimal import Decimal
from urllib.parse import unquote

from . import source_map, terms
from .placement_terms import Offer, normalized, required
from .savings import Rules, Scale, Tier

LAYOUT = {
    174: "13ebf5684d9f428803e87c3c1c4e5337326cc481da420cfa98388d941935c8f2",
    187: "fe11b0f4c36142cfb44fd6b0e0654a700a4988c8680618b2957ec7fe6bf39084",
    188: "f629619969da994d7785ddb4a20743fb1a29f834a6a3483a176839262039fd4b",
    271: "960a8511060c3a75ddaf5254b4262969112dee10669822904ae7c1e75a0e6104",
}
RATE = re.compile(r"(\d+,\d)\s*%")
PACKAGES = ("ДелоЛайт", "ДелоПро", "ДелоУльтра")
CEILINGS = ("999999.99", "9999999.99", "49999999.99", None)
LABELS = (
    "до 999 999,99 рублей",
    "от 1 000 000,00 до 9 999 999,99 рублей",
    "от 10 000 000,00 до 49 999 999,99 рублей",
    "свыше 50 000 000,00 рублей",
)


def digest(text):
    return hashlib.sha256(RATE.sub("%", normalized(text)).encode()).hexdigest()


def read(m):
    if (
        m.bank != "delo"
        or m.kind != "book"
        or "savings" not in m.topics
        or unquote(m.url) != unquote(source_map.DELO_REFERENCE)
        or any(
            digest(m.blocks.get(f"Стр. {n}", "")) != expected
            for n, expected in LAYOUT.items()
        )
        or any(v.get("status") == "read" for v in (m.item.get("ocr") or {}).values())
    ):
        raise ValueError("Требуется проверка области действия, таблицы и сносок")
    edition = required(m, r"по состоянию на \d{1,2} [а-я]+ 20\d\d")
    observed = date.fromisoformat(
        terms.parse_day(edition["quote"].removeprefix("по состоянию на "))
    )
    plans = required(m, " ".join(PACKAGES), 271)
    scope = required(
        m,
        r"17\. Тарифный справочник филиала «Дело»[\s\S]{1,440}?09» марта 2026 года \(включительно\)",
        174,
    )
    exception = required(
        m, r"С 04\.09\.2023 для клиентов,[\s\S]{1,500}?Приложению № 9", 174
    )
    section = required(m, r"17\.1\.2\. Тарифные планы .+", 187)
    note = required(
        m,
        r"Начисление процентов по Накопительному счету тарифицируется согласно Приложения №12 .+",
        188,
    )
    close = required(
        m,
        r"1 Проценты начисляются на фактический остаток[\s\S]{1,300}?не выплачиваются\.",
        271,
    )
    contract = required(
        m,
        r"Процентная ставка, начисляемая на остаток денежных средств на счете,[\s\S]{1,640}?месяцем открытия Накопительного счета\.",
        271,
    )
    account = required(
        m, r"Накопительный счет – дополнительный[\s\S]{1,600}?«LAB_Front»", 271
    )
    table = required(
        m,
        r"⎯ до 999 999,99 рублей[\s\S]{1,520}?⎯ свыше 50 000 000,00 рублей [^\n]+",
        271,
    )
    lines = [v for v in table["quote"].splitlines() if v.startswith("⎯")]
    if len(lines) != 4:
        raise ValueError("Неполная тарифная шкала")
    grid = []
    for label, line in zip(LABELS, lines, strict=True):
        if not line.startswith("⎯ " + label + " "):
            raise ValueError("Изменилась граница")
        numbers = tuple(Decimal(x.replace(",", ".")) for x in RATE.findall(line))
        if len(numbers) != 3:
            raise ValueError("Изменилось количество тарифов")
        grid.append(numbers)
    proof = (
        table,
        plans,
        account,
        scope,
        exception,
        section,
        note,
        close,
        contract,
        edition,
    )
    for column, title in enumerate(PACKAGES):
        tiers = tuple(
            Tier(until=cap, rate=values[column])
            for cap, values in zip(CEILINGS, grid, strict=True)
        )
        yield Offer(
            f"delo-balance-{column + 1}",
            "delo",
            f"Накопительный счёт · {title}",
            Rules(
                product="savings",
                base=Scale(tiers=tiers),
                method="opening",
                payment="monthly",
                forfeit_closing_month=True,
                uncertain_bounds=(Decimal("50000000"),),
            ),
            None,
            None,
            proof,
            "Для клиентов филиала «Дело» с договором до 09.03.2026 включительно. Условия партнёрского подключения проверяются отдельно. Ставка зависит от пакета при открытии счёта. При одновременной смене пакета действует новый.",
            (m,),
            "Проценты на входящий остаток, выплата в течение пяти рабочих дней следующего месяца. В конце сценария счёт закрывается. За весь месяц закрытия проценты не начисляются. Оценка без капитализации, 365 или 366 дней в году. Для ровно 50 млн ₽ ставка не определена.",
            conditional=True,
            edition_as_of=observed,
            variant=dict(packages=[title]),
        )
