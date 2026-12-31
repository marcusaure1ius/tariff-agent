"""Reviewed price schedules for exact editions. Independent of inferred effective dates."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import observations, sber_limits, store

# A changed book, even at the same URL, requires rechecking columns and footnotes.
EDITIONS = {
    "SP397": "b1be16b19d15478d6903241dd7bcc1bf728411de6b58ed5568ba2a8248ddbb41",
    "all_bank": "8fc0cb656962f5676c71703e67c6bf3ebf43f8c8c8847c3bcf34674dc3d581d5",
    "all_license": "7b50fa3e4b99269b3728df9793f382532a9d092e41a32fa352de8cc68804898b",
    "SP313": "c06a44733f952270c1f7a6332dce0e71b5435c23ef620794259ce689f49f54b6",
    "SP383": "af1455d77434ebd6774c0013004bee43dbdd443eb84be97ca82070825d8fe286",
    "SP377": "ff7609557c0ff69aab1dc948965655f59a693631a6f0c6216850050fefba9de6",
    "SP385": "bd428606fd4d4a437f4668964c59f5800b37d63b9f9ed5085d148dda3ea27864",
    "SP308": "e24a6beca532cd5e9006691e960f6cd7ba651ae7271284747efea3bd4f0027f2",
    "SP188": "e526bf8ec5fd8cfd7614248137b98fd7ea08113e56db9e82dfdec6dc0498e97f",
    "SP384": "8792979f9ad8f113af300b0c3d5d6cfb17f2c72e5b31328ee818070e30ab20a1",
    "wb": "b66f0a45d8ed57b5a382f7248343e4aa325c2e8a1f0f32d62e74fa7b6f57c1d9",
    "vtb": "bd0d30c6b5a1dd1c005ca336aca8f52741a0ad6b60c26ed233be1e093570ba90",
    "tochka": "c2f2303ca713e9a2a59ab5e5845bea80410fc3f0df5451840f7cf835985b4e48",
    "license": "818b1cbfccc7d43f2f28a8872d6338beecda247a52a28eef60b49d27413ad21c",
    "sber": sber_limits.PRIME,
    "raif": "797c81374632751129cb700cedc4db3b83e0439144de0682167bf9051596c823",
    "ozon": "89b5ca95a02276b3a5d2c34be4e33a2edf603b00151bd62c7ec7de09bdd1a549",
    "tbank": "570d582505a5cf47634cff11b7417639c6c1aba8c413faacd73b297de9299fd9",
}

# Plan, regular fee, included transfers (None = unlimited), excess price, pages.
ALFA = {
    "SP384": ("Ноль за обслуживание", 0, 3, 149, 7, 32),
    "SP377": ("Быстрое развитие", 1990, 25, 59, 9, 35),
    "SP397": ("Высокие обороты", 7690, 200, 29, 9, 33),
    "SP383": ("Простой", 0, None, 0, 5, 28),
    "SP313": ("Специальный выбор", 2990, 10, 29, 9, 31),
    "SP385": ("Уверенное начало", 990, 10, 79, 9, 33),
    "SP308": ("Удачный выбор", 3990, 40, 39, 9, 33),
    "SP188": ("Все, что надо", 11990, 500, 19, 9, 33),
}
DEFAULT = ALFA["SP384"][0]
RISK_NOTE = (
    "Цена не включает обязательный при подключении «Индикатор риска». "
    "Плата зависит от даты первого подключения, льготного периода и наличия счёта списания."
)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: str = Field("", max_length=100)
    segment: Literal["ИП", "ЮЛ"] = "ЮЛ"
    region: Literal["Москва", ""] = "Москва"
    income: int = Field(500000, ge=0, le=10**10)
    payments: int = Field(10, ge=0, le=10**6)
    card: int = Field(0, ge=0, le=10**10)
    young_ip: bool = False


ASSUMPTIONS = (
    "Один рублёвый счёт, полный активный месяц после стартовых льгот, без аванса, дополнительных услуг и смены пакета. "
    "Обычные безналичные поступления одинаковы в текущем и прошлом месяце. Платежи в стандартное операционное время по реквизитам юрлицам-резидентам в другие банки через интернет-банк, без СБП, срочных и бюджетных операций. "
    "Сравниваем только плату за пакет, зачисления и эти платежи. Дата получения PDF не подтверждает срок действия или доступность подключения."
)


def reviewed_editions():
    """Index pinned releases by bytes. Several books may share a price schedule."""
    from .ozon_rko import REISSUE

    return {**{v: k for k, v in EDITIONS.items()}, REISSUE: "ozon"}


def charge(amount, rate):
    return (Decimal(amount) * Decimal(rate) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def calculate(s, q, *, all_bases=False, as_of=None, schedule=None, bases_only=False):
    from . import ozon_rko, vtb_portfolio

    today = as_of or store.now()[:10]
    hashes = reviewed_editions()
    ozon_books = [
        d
        for d in s["docs"]
        if d.get("bank") == "ozon"
        and d.get("active")
        and not d.get("duplicateOf")
        and not d.get("detached")
        and (
            d.get("hash") in {EDITIONS["ozon"], ozon_rko.REISSUE}
            or d.get("url") == ozon_rko.OZON_BOOK
        )
    ]
    books = {}
    for d in s["docs"]:
        key = hashes.get(d.get("hash"))
        if (
            not key
            or not d["active"]
            or (d.get("start") or "") > today
            or (d.get("end") or "9999") < today
        ):
            continue
        bank = (
            "alfa"
            if key in ALFA
            else "tochka"
            if key in {"license", "all_license", "all_bank"}
            else key
        )
        if d["bank"] != bank or (
            bank == "tochka"
            and not any(
                not source.get("detached") and "/active/" in source["url"]
                for source in [d, *d.get("origins", [])]
            )
        ):
            continue
        if key == "ozon" and (
            len(ozon_books) != 1
            or ozon_books[0] is not d
            or d.get("referenceOnly")
            or (d["hash"] == ozon_rko.REISSUE and not ozon_rko.available(s, d, today))
        ):
            continue
        if key == "vtb" and not (
            vtb_portfolio.LEGACY_START <= today <= vtb_portfolio.LEGACY_END
            and (d.get("date") or "")[:10] <= today
        ):
            continue
        books[key] = d
    bases = []
    offers = []
    n, income, ip = q.payments, q.income, q.segment == "ИП"

    def add(key, plan, monthly, free, price, pages, note="", credit=Decimal(0)):
        if key not in books:
            return
        d = books[key]
        evidence = []
        for book, page in pages:
            if book not in books:
                return
            doc = books[book]
            loc = f"Стр. {page}"
            for r in doc.get("rows", []):
                if (
                    r.get("loc") == loc
                    and r.get("plan", "").split(" · ")[0] == plan
                    and r.get("service") in ("monthly", "payment")
                    and r.get("status") == "rejected"
                ):
                    return
            evidence.append(
                dict(
                    doc=doc["id"],
                    loc=loc,
                    date=doc["date"][:10],
                    title=doc["title"],
                    url=f"/api/file/{doc['id']}#page={page}",
                )
            )
        transfers = max(0, n - free) * price if free is not None else 0
        total = Decimal(monthly + transfers) + credit
        (bases if key in ALFA else offers).append(
            dict(
                bank=d["bank"],
                plan=plan,
                monthly=monthly,
                free=free,
                price=price,
                transfers=transfers,
                credit=credit,
                total=total,
                **({"missingFee": RISK_NOTE} if key == "SP313" else {}),
                note=note,
                evidence=evidence,
            )
        )

    for key, (plan, monthly, free, price, p1, p2) in ALFA.items():
        note = ""
        credit = Decimal(0)
        pages = [(key, p1), (key, p2)]
        if key == "SP384":
            pages.extend([(key, 4), (key, 31)])
            monthly = 990 if income > 1000000 else 0
            note = "До 1 млн ₽ зачислений включительно обслуживание бесплатно, выше — 990 ₽. Исключения в сноске 6. Для новых клиентов при открытии счёта, годовая выручка до 350 млн ₽, один рублёвый счёт и Альфа-Бизнес Онлайн."
        if key == "SP383":
            credit = (
                charge(min(income, 750000), "1")
                + charge(min(max(income - 750000, 0), 1250000), "2.25")
                + charge(max(income - 2000000, 0), "3.5")
            )
            note = "Зачисления по частям суммы по п. 2.3.1. До 750 тыс. ₽ — 1%, далее до 2 млн ₽ — 2,25%, сверх — 3,5%."
            pages.extend([(key, 29), (key, 30)])
        if key == "SP313":
            note = "Подключение для новых клиентов. " + RISK_NOTE
            pages.extend([(key, 4), (key, 15)])
        if key in ("SP385", "SP308", "SP188"):
            note = "Для действующих клиентов. Новое подключение ограничено."
            pages.append((key, 4))
        add(key, plan, monthly, free, price, pages, note, credit)

    if bases_only:
        return bases, []

    def refs(key, *pages):
        return [(key, page) for page in pages]

    add(
        "sber",
        "Бизнес Прайм",
        490 if income < 50000 else 0,
        sber_limits.FIRST,
        sber_limits.EXCESS,
        refs("sber", 1, 4, 5),
        "Минимальные лимиты, один счёт, с третьего периода. От 50 тыс. ₽ поступлений в прошлом месяце подписка бесплатна.",
    )
    for name, fee, rate, waiver in [
        ("Простой", 490, 49, 150000),
        ("Продвинутый", 1990, 29, 400000),
        ("Профессиональный", 4990, 19, None),
    ]:
        note = ""
        if waiver:
            note = f"Без платы за пакет при покупках по бизнес-карте от {waiver // 1000} тыс. ₽ в прошлом месяце."
            if q.card >= waiver:
                fee = 0
        add("tbank", name, fee, 0, rate, refs("tbank", 3, 4), note)
    for name, fee, free, rate in [
        ("Начало", 950, 30, 75),
        ("Развитие", 4200, 60, 50),
        ("Ноль", 0, 5, 150),
    ]:
        if name == "Ноль" and not (ip and q.young_ip):
            continue
        add(
            "tochka",
            name,
            fee,
            free,
            rate,
            [("license", 2), ("tochka", 2), ("tochka", 8), ("tochka", 9)],
            "Включена лицензия АО «Точка». "
            + (
                "Только для ИП в первые 90 дней с регистрации при подключении."
                if name == "Ноль"
                else ""
            ),
        )
    add(
        "all_bank",
        "Можно всё",
        8000,
        200,
        40,
        [("all_license", 2), ("all_bank", 2)],
        "Включена лицензия АО «Точка».",
    )
    for name, fee, free, rate in [
        ("Начальный", 0, 5, 49),
        ("Основной", 490, 10, 49),
        ("Продвинутый", 1990, 25, 49),
        ("PRO", 19990 if ip else 50000, None, 0),
    ]:
        add("ozon", name, fee, free, rate, refs("ozon", 11, 12))
    for name, fee, free, rate in [
        ("Всё по делу", 680, 8, 83),
        ("Самое важное", 1680, 30, 60),
        ("Все включено", 3000, 60, 55),
        ("Большие обороты", 5500, 120, 50),
    ]:
        add(
            "vtb",
            name,
            fee,
            free,
            rate,
            refs("vtb", 1, 2),
            "По таблице пакетов ВТБ, без дополнительных опций.",
        )
    for name, fee, free, rate in [
        ("Лайт", 0, 5, 75),
        ("Плюс", 1800, 15, 40),
        ("Про", 3800, 100, 35),
        ("Топ", 18990 if ip else 45000, None, 0),
    ]:
        add(
            "wb",
            "Бизнес " + name,
            fee,
            free,
            rate,
            refs("wb", 4, 5, 6, 7, 25, 26, 31),
            "Ежемесячное подключение. Без льгот продавцов Wildberries и владельцев ПВЗ.",
        )
    if q.region == "Москва":
        for name, fee, free, rate in [
            ("Оптимум", 2900, 60, 25),
            ("Максимум", 7500, 300, 25),
            ("Суперноль", 0, None, 0),
        ]:
            percent = name == "Суперноль"
            add(
                "raif",
                name,
                fee,
                free,
                rate,
                refs("raif", 5, 6, 7),
                "Москва, действующий пакет."
                + (" Зачисления облагаются комиссией 0,99%." if percent else ""),
                charge(income, "0.99") if percent else Decimal(0),
            )
    if today > vtb_portfolio.LEGACY_END:
        if q.region == "Москва":
            schedule = schedule or vtb_portfolio.Schedule(s, today)
            if schedule.day != today:
                raise ValueError("Дата проверки не совпадает с датой расчёта")
            offers.extend(schedule.offers(n))
    if all_bases:
        # Internal observations retain the archived amount. Full portraits
        # screen it only after all supporting documents have been attached.
        return bases, offers
    sources = observations.PriceSources(s)
    bases = [r for r in bases if sources.current(r)]
    offers = [r for r in offers if sources.current(r)]
    base = (
        next((r for r in bases if r["plan"] == q.plan), None)
        if q.plan
        else next(iter(bases), None)
    )
    error = ""
    if not base:
        error = "Для выбранного пакета нет сверенной редакции Альфа-Банка. Выберите другой пакет."
    elif not n and not income:
        error = "Введите поступления или платежи. Для неактивного месяца действуют другие правила."
    if error:
        offers = []
        base = None
    sber_limits.annotate(s, offers, n, today)
    for offer in offers:
        offer["delta"] = (
            None if base.get("missingFee") else offer["total"] - base["total"]
        )
    return dict(
        plans=[r["plan"] for r in bases],
        profile=q.model_dump(),
        assumptions=ASSUMPTIONS,
        base=base,
        offers=sorted(offers, key=lambda x: x["total"]),
        excludedSources=sources.summary(),
        error=error,
    )
