"""Cross-check the three marginal scales against the separately verified book text.

The same section numbers appear in different packages. No inference from
nearby prices, synonyms, a similar package, or a portrait's sample total.
"""

import re
from decimal import Decimal

from . import profiles, scenarios
from .alfa_books import passage

SECTIONS = {
    "own": ("2.1.1.2.2.", "на собственный счет", "ИП себе в Альфа-Банке"),
    "person": ("2.1.2.12.", "счета по вкладам физических лиц", "Физлицу в другой банк"),
    "withdraw": ("3.2.6.", "в банкоматах Банка", "Банкоматы Альфа-Банка"),
}

# Locations within the exact edition's text layer. Ranges are zero-based,
# half-open. The first two fields concern different transfer counters.
# ATM rules can begin on the preceding page and span a page break.
CLAUSES = {
    "SP397": ((79, 85), (26, 54), [(44, 3, 11)]),
    "SP384": ((77, 84), (9, 29), [(37, 64, 66)]),
    "SP188": ((85, 87), (33, 58), [(42, 70, 72), (43, 3, 13)]),
    "SP308": ((78, 84), (42, 70), [(43, 5, 13)]),
    "SP385": ((78, 84), (13, 41), [(43, 12, 17)]),
    "SP377": ((78, 84), (28, 54), [(46, 5, 12)]),
    "SP383": ((74, 79), (5, 29), [(32, 58, 63)]),
    "SP313": ((77, 82), (28, 53), [(35, 55, 63)]),
}


def section(pages, page, prefix):
    lines = pages[f"Стр. {page}"].splitlines()
    (first,) = [i for i, line in enumerate(lines) if line.startswith(prefix)]
    last = next(
        (
            i
            for i in range(first + 1, len(lines))
            if re.match(r"^\d\.\d\.\d+\.", lines[i])
        ),
        len(lines),
    )
    return passage(pages, page, first, last)


def validate(text, tiers, fixed, minimum):
    # Match both sides of every boundary. A missing "inclusive" or extra
    # second minimum invalidates the whole scale rather than just one cell.
    caps = [end for end, _ in tiers if end is not None]
    prices = [
        Decimal(x.replace(",", ".")) for x in re.findall(r"(\d+(?:,\d+)?)\s*%", text)
    ]
    limits = [
        int(x.replace(" ", ""))
        for x in re.findall(r"до (\d+(?: \d{3})*) включительно", text)
    ]
    starts = [
        int(x.replace(" ", "")) for x in re.findall(r"свыше (\d+(?: \d{3})*)", text)
    ]
    amounts = [int(x) for x in re.findall(r"(\d+)\s*руб\.", text)]
    charges = [fixed if rate else 0 for _, rate in tiers if not rate or fixed]
    if minimum:
        charges.append(minimum)
    if (
        limits != caps
        or starts != caps
        or amounts != charges
        or prices != [Decimal(str(rate)) for _, rate in tiers if rate]
        or (fixed and len(re.findall(r"\+\s*\d+\s*руб\.", text)) != len(prices))
    ):
        raise ValueError("В сборнике другая шкала комиссии")


def conditions(pages, code, service, page, shared):
    own, personal, atm = CLAUSES[code]
    if service == "own":
        refs = [passage(pages, page - 1, *own)]
        if code == "SP188":
            refs.append(passage(pages, page, 3, 6))
        if "2.1.1.2.2" not in refs[0]["quote"] or "2.1.1.3.2" not in refs[0]["quote"]:
            raise ValueError("Нет совместного объёма переводов ИП")
        return refs
    if service == "person":
        heading = "2.1.2. Внешние переводы в валюте РФ"
        lines = pages[f"Стр. {page - 2}"].splitlines()
        (i,) = [n for n, line in enumerate(lines) if line.startswith(heading)]
        scope = passage(pages, page - 1, *personal)
        text = scope["quote"]
        if "2.1.2.12" not in text or ("3.2.6" in text) != shared:
            raise ValueError("Не подтверждён объём внешних переводов")
        return [passage(pages, page - 2, i, i + 1), scope]
    refs = [passage(pages, *span) for span in atm]
    text = " ".join(ref["quote"] for ref in refs)
    if "3.2.6" not in text or ("2.1.2.12" in text) != shared:
        raise ValueError("Не подтверждены условия снятия")
    return refs


def treatment(code, service, shared):
    if service == "own":
        return (
            "Перевод в рублях со счёта ИП на свой счёт физлица в Альфа-Банке. "
            "Для порога банк суммирует переводы себе за период обслуживания в пределах календарного месяца."
        )
    if service == "withdraw":
        channel = "Снятие рублей в банкомате Альфа-Банка. Подходящие карты перечислены в п. 3.2.6."
        if code == "SP188":
            return (
                channel
                + " Банк суммирует выдачу наличных отдельно от переводов за отчётный период. Его начало зависит от даты подключения пакета."
            )
        if code == "SP384":
            return channel + " На счёте должно хватать денег на комиссию."
    else:
        channel = "Внешний перевод в рублях на текущий счёт или вклад физлица. Исключения перечислены в сборнике."
        if not shared:
            return channel + (
                " В расчёт входят переводы за период обслуживания в пределах месяца."
                if code == "SP188"
                else ""
            )
    return (
        channel
        + " Банк суммирует переводы физлицам и снятия по счёту за календарный месяц."
    )


def read(code, pages, service):
    pages_by_service, own, person, atm, minimum, shared = profiles.ALFA[code]
    page, tiers = {
        "own": (pages_by_service[0], own),
        "person": (pages_by_service[1], person),
        "withdraw": (pages_by_service[2], atm),
    }[service]
    prefix, subject, qualifier = SECTIONS[service]
    main = section(pages, page, prefix)
    text = " ".join(main["quote"].split())
    if subject not in text:
        raise ValueError("Назначение операции отличается от заголовка")
    fixed = (
        0
        if service == "withdraw"
        else 99
        if code == "SP383"
        else scenarios.ALFA[code][3]
    )
    floor = minimum if service == "withdraw" else 0
    validate(text, tiers, fixed, floor)
    refs = conditions(pages, code, service, page, shared)
    bands = []
    lower = 0
    for upper, pct in tiers:
        band = dict(over=lower, through=upper, percent=pct)
        if fixed and pct:
            band["perTransfer"] = fixed
        if floor and not lower:
            band["minimum"] = floor
        bands.append(band)
        lower = upper
    return dict(
        service=service,
        bands=bands,
        counterLoc=refs[1 if service == "person" else 0]["loc"],
        counter=(
            "self"
            if service == "own"
            else "shared"
            if shared
            else "separate"
            if code == "SP188"
            else "single"
        ),
        qualifier=qualifier,
        note=treatment(code, service, shared),
        conditions=refs,
        **main,
    )
