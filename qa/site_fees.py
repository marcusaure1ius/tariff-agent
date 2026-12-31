"""Classify each observed amount without turning a threshold into a tariff.

Use only the complete sections shown in the archive. Keep the whole published
condition with each value, even when it spans several lines.
"""

from decimal import Decimal

from app import official_pages, site_packages, sources

from .quality import Fact

MONTHLY = ("monthly", "₽/мес.", "Плата в месяц")
PAYMENT = ("payment", "₽/платёж", "Плата за платёж")
FREE = ("limit", "шт.", "Число бесплатных платежей")
RAIF = {
    "Обслуживание": (MONTHLY,),
    "Рублёвые платежи": (FREE, PAYMENT),
    "Переводы физлицам без комиссии, включая СБП": (
        ("person", "₽", "Лимит без комиссии"),
    ),
    "Снятие наличных по карте": (
        ("withdraw", "%", "Комиссия"),
        ("withdraw", "₽", "Верхняя граница"),
    ),
    "Выпуск карты": (("issue", "₽", "Выпуск"),),
    "Пополнение наличными": (
        ("cash", "%", "Комиссия"),
        ("cash", "₽", "Минимальная комиссия"),
    ),
}


def steps(code):
    return (
        (code, "₽", "Бесплатно в месяц до"),
        (code, "₽", "Плата сверх лимита"),
        (code, "₽", "Шаг списания"),
    )


TOCHKA = {
    "Переводы физлицам": steps("person"),
    "Платежи ИП и юрлицам": (("limit", "шт./мес.", FREE[2]), PAYMENT),
    "Снятие наличных": steps("withdraw"),
    "Пополнение наличными или с карты другого банка": steps("cash"),
}

# The public section for card-number transfers and withdrawals shows one
# joint ladder. Do not turn it into two separate prices.
JOINT = tuple(
    ("other", unit, f"Ступень {i} · {role}")
    for i, bound in enumerate(("до", "до", "от"), 1)
    for unit, role in (
        ("%", "доля"),
        ("₽", "фиксированная часть"),
        ("₽", "порог " + bound),
    )
)
TBANK = {
    "ИП себе на дебетовую карту Т-Банка": (("own", "₽", "Верхняя граница"),),
    "ИП себе на кредитную карту Т-Банка": (("own", "₽", "Верхняя граница"),),
    "Переводы физлицам по номеру карты и снятие наличных": JOINT,
    "Платежи ИП и юрлицам в другие банки по номеру счёта": (PAYMENT,),
}
SCHEMAS = {"raif": RAIF, "tochka": TOCHKA, "tbank": TBANK}


def amounts(row):
    for i, line in enumerate(row["lines"], row["line"]):
        for j, token in enumerate(site_packages.NUM.findall(line), 1):
            yield i, j, Decimal(token.replace(" ", "").replace(",", "."))


def panel_facts(bank, rows):
    if bank not in SCHEMAS:
        return []
    found = []
    for row in rows:
        roles = SCHEMAS[bank].get(row["service"])
        values = list(amounts(row))
        if not roles or len(values) != len(roles):
            return []
        for (line, slot, number), (service, unit, label) in zip(
            values, roles, strict=True
        ):
            if service == "limit" and number != number.to_integral_value():
                return []
            found.append(
                Fact(
                    anchor=f"На сайте банка · строка {line} · число {slot}",
                    service=service,
                    unit=unit,
                    number=number,
                    plan=row["plan"],
                    segment="ИП" if service == "own" else "",
                    region="",
                    condition=" · ".join((row["service"], label, *row["lines"])),
                    start=None,
                    end=None,
                    auto=False,
                )
            )
    return found


def read(bank, ref, raw):
    if ref.format != "html" or (bank, ref.url) not in site_packages.PANELS:
        return []
    profiles = [
        p
        for p in sources.inventory({}, bank)
        if p["kind"] in {"terms", "page"}
        and p["url"] == ref.url
        and not p.get("segment")
        and not p.get("region")
    ]
    if len(profiles) != 1:
        return []
    page = official_pages.sample(raw.decode("utf-8", "strict"), profiles[0], ref.url)
    if not page:
        return []
    return panel_facts(bank, site_packages.published(bank, page, page["text"]))
