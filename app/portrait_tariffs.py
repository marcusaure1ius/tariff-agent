"""Reviewed Moscow RKO schedules for other banks. Called only after edition checks."""

from decimal import Decimal

from . import sber_limits, scenarios
from .sources import SUPPORT

SBER_NOTICE = "https://www.sberbank.ru/ru/s_m_business/bankingservice/rko/news/article?blockID=121002071&lang=ru&newsID=d955dec7-96bb-4ab0-86c7-8a68544b840e&regionID=77&type=NEWS"
FREE = [(None, 0)]
OZON = {
    # Shared volumes for IP and legal entities, including own ATM withdrawals.
    "Начальный": (
        [(150000, 0), (None, 1.95)],
        [(250000, 0.45), (600000, 1.95), (None, 4.95)],
    ),
    "Основной": (
        [(600000, 0), (None, 1.95)],
        [(250000, 0), (600000, 0.45), (2000000, 1.45), (None, 4.95)],
    ),
    "Продвинутый": (
        [(2000000, 0), (None, 1.49)],
        [(600000, 0), (2000000, 0.45), (None, 4.95)],
    ),
    "PRO": (FREE, FREE),
}
RAIF = {
    "Максимум": [(700000, 0), (1500000, 2), (6000000, 4), (None, 10)],
    "Оптимум": [(500000, 0), (1500000, 2.5), (6000000, 4.5), (None, 10)],
    "Суперноль": [(1500000, 0), (3000000, 1.5), (6000000, 2.9), (None, 10)],
}
WB = {
    # Internal own-account transfer with recipient INN, external individual, ATM.
    "Бизнес Лайт": (
        [(350000, 0), (None, 1.4)],
        [(250000, 0), (500000, 0.4), (2000000, 1.4), (None, 5)],
        100000,
        1.5,
    ),
    "Бизнес Плюс": (
        [(1000000, 0), (None, 0.4)],
        [(450000, 0), (2000000, 0.4), (None, 5)],
        150000,
        1.4,
    ),
    "Бизнес Про": (
        [(3000000, 0), (None, 0.4)],
        [(600000, 0), (2000000, 0.4), (None, 5)],
        200000,
        1.3,
    ),
    "Бизнес Топ": (FREE, FREE, 250000, 1.25),
}
VTB = [
    (150000, 0),
    (300000, 1),
    (2000000, 1.7),
    (4000000, 3.5),
    (5000000, 6),
    (None, 10),
]
BANKS = {"wb", "ozon", "vtb", "raif", "sber"}


def attach_support(s, row, today):
    bank = row["bank"]
    if bank not in SUPPORT or row.get("registration"):
        return
    if bank == "vtb":
        from . import vtb_portfolio

        if not vtb_portfolio.LEGACY_START <= today <= vtb_portfolio.LEGACY_END:
            return
    doc = next(
        (
            d
            for d in s["docs"]
            if d["bank"] == bank
            and d["active"]
            and d["hash"] == SUPPORT[bank][2]
            and (bank != "vtb" or (d.get("date") or "")[:10] <= today)
            and (d.get("start") or "") <= today <= (d.get("end") or "9999")
        ),
        None,
    )
    if not doc:
        return
    if bank == "sber":
        refs = [("Стр. " + str(i), f"#page={i}") for i in [1, 2, 3]]
    else:
        section = {
            "Всё по делу": "76–138",
            "Самое важное": "139–206",
            "Все включено": "207–274",
            "Большие обороты": "275–370",
        }[row["plan"]]
        refs = [(f"Лист 1_1, строки 225–244 · 1_17, строки {section}", "")]
    row["support"] = [
        dict(
            doc=doc["id"],
            loc=loc,
            title=doc["title"],
            date=doc["date"][:10],
            url="/api/file/" + doc["id"] + fragment,
        )
        for loc, fragment in refs
    ]


def rule_text(row, describe, rub, segment):
    bank, plan = row["bank"], row["plan"]
    if bank == "ozon":
        ip, org = OZON[plan]

        def tiers(t):
            return describe(t) + (
                " (минимум 1 ₽ за платную операцию)" if t != FREE else ""
            )

        both = (
            tiers(ip)
            if segment == "ИП"
            else tiers(org)
            if segment == "ЮЛ"
            else f"ИП — {tiers(ip)}. ЮЛ — {tiers(org)}"
        )
        shared = " Общий объём переводов физлицам и снятия."
        yield "own", tiers(ip) + shared, [8, 11, 12]
        yield (
            "person",
            both
            + shared
            + " Внешний перевод расходует также лимит платёжных поручений.",
            [8, 11, 12],
        )
        yield "cash", both + shared + " Банкомат Озон Банка.", [8, 13]
    elif bank == "wb":
        own, person, limit, rate = WB[plan]
        yield (
            "own",
            describe(own) + ". Внутри банка по реквизитам с ИНН. Отдельный лимит.",
            [6, 27, 28, 31],
        )
        yield (
            "person",
            describe(person)
            + ". Сверх бесплатной части применяется ставка по объёму после операции.",
            [7, 27, 28, 31, 32],
        )
        yield (
            "cash",
            f"До {rub(limit)} бесплатно. Сверх лимита — {str(rate).replace('.', ',')}% на превышение.",
            [12, 13, 31],
        )
    elif bank == "raif":
        shared = (
            describe(RAIF[plan])
            + ". Общий объём, ставки применяются по частям. Максимум комиссии 3 млн ₽ за месяц."
        )
        yield "own", shared, [5, 6, 7, 8]
        yield (
            "person",
            shared + " Внешнее поручение расходует лимит платежей.",
            [5, 6, 7, 8],
        )
        yield (
            "cash",
            (
                "Бесплатно до 1,5 млн ₽ в месяц."
                if plan == "Суперноль"
                else "1,5% до 400 тыс. ₽ в месяц."
            )
            + " Лимит карты «Мир» 150 тыс. ₽ в день.",
            [37, 38, 39],
        )
    elif bank == "vtb":
        basic = plan == "Всё по делу"
        yield "own", "Без комиссии по реквизитам на свой счёт в ВТБ.", [1]
        yield (
            "person",
            describe([(n, round(rate + int(basic), 2)) for n, rate in VTB])
            + ". Ставка на весь перевод по накопленному объёму. Плюс плата за поручение сверх пакета.",
            [1, 2],
        )
        yield (
            "cash",
            ("До 150 000 ₽ бесплатно, выше — " if plan == "Большие обороты" else "")
            + ("3%" if basic else "2%")
            + " на всю операцию, минимум 500 ₽. Банкомат ВТБ, объём до 600 тыс. ₽.",
            [1, 2],
        )
    elif bank == "sber":
        yield (
            "own",
            "Перевод себе в Сбере. Общий лимит ИП 500 тыс. ₽ без премиального обслуживания. Ставка при превышении — 2,5%.",
            [1, 4],
        )
        yield (
            "person",
            "Перевод физлицу в другой банк. Общий лимит ИП 500 тыс. ₽, ЮЛ 300 тыс. ₽. Ставка при превышении — 3,5%.",
            [1, 2, 4],
        )
        # Cash has a separate public notice. Never publish it as a verified rate.


def running(tiers, used, value, count, *, whole=False, minimum=0):
    """Round per payment. Whole-operation tiers still retain an explicit free allowance."""
    each, extra = divmod(value, count)
    fee = Decimal(0)
    if not value:
        return fee
    for i in range(count):
        amount = each + int(i < extra)
        end = used + amount
        if whole:
            rate = next(r for bound, r in tiers if bound is None or end <= bound)
            free = tiers[0][0] if not tiers[0][1] else 0
            charge = scenarios.charge(max(0, end - max(used, free or 0)), str(rate))
        else:
            charge = Decimal(0)
            for bound, rate in tiers:
                stop = min(end, bound) if bound is not None else end
                if stop > used:
                    charge += scenarios.charge(stop - used, str(rate))
                    used = stop
                if used == end:
                    break
        fee += max(minimum, charge) if charge else 0
        used = end
    return fee


def free_left(tiers, used=0):
    if tiers == FREE:
        return None
    return max(0, tiers[0][0] - used) if not tiers[0][1] else 0


def price(row, p, costs, limits):
    bank, plan = row["bank"], row["plan"]
    note = ""
    if bank in ("ozon", "vtb", "raif") and p.person and row["free"] is not None:
        # Business payments are made first, then external orders to individuals.
        left = max(0, row["free"] - p.payments)
        costs["person"] += max(0, p.person_count - left) * row["price"]
        note = "Сначала платежи ЮЛ, затем внешние поручения физлицам. Плата за поручения ФЛ учтена в переводах физлицам. "
    if bank == "ozon":
        tiers = OZON[plan][int(p.segment == "ЮЛ")]
        before = p.own + (p.cash if p.cash_first else 0)
        atm = p.own + (0 if p.cash_first else p.person)
        limits.update(
            own=free_left(tiers),
            person=free_left(tiers, before),
            cash=free_left(tiers, atm),
        )
        costs["own"] = running(tiers, 0, p.own, p.own_count, minimum=1)
        costs["person"] += running(tiers, before, p.person, p.person_count, minimum=1)
        costs["cash"] = running(tiers, atm, p.cash, 1, minimum=1)
        note += "Сначала ИП переводит себе. Снятие в банкомате банка. Без зарплатных выплат, дивидендов и возврата займа."
    elif bank == "wb":
        own, person, limit, rate = WB[plan]
        limits.update(own=free_left(own), person=free_left(person), cash=limit)
        costs["own"] = running(own, 0, p.own, p.own_count)
        costs["person"] = running(person, 0, p.person, p.person_count, whole=True)
        costs["cash"] = scenarios.charge(max(0, p.cash - limit), str(rate))
        note = "Себе по реквизитам с ИНН внутри банка. Переводы без СБП."
    elif bank == "raif":
        tiers = RAIF[plan]
        cap = Decimal(3000000)
        limits.update(
            own=free_left(tiers),
            person=free_left(tiers, p.own),
            cash=1500000 if plan == "Суперноль" else 0,
        )
        costs["own"] = min(cap, running(tiers, 0, p.own, p.own_count))
        costs["person"] += min(
            cap - costs["own"], running(tiers, p.own, p.person, p.person_count)
        )
        costs["cash"] = 0 if plan == "Суперноль" else scenarios.charge(p.cash, "1.5")
        note += "Раздел I.1, договор с 06.04.2022. Поступления извне без эквайринга и СБП. Снятие по физической карте «Мир»."
        if p.cash > 150000:
            note += " Объём разбит на два дня из-за суточного лимита карты."
    elif bank == "vtb":
        basic = plan == "Всё по делу"
        tiers = [(n, round(rate + int(basic), 2)) for n, rate in VTB]
        limit = 150000 if plan == "Большие обороты" else 0
        limits.update(own=None, person=free_left(tiers), cash=limit)
        costs["person"] += running(tiers, 0, p.person, p.person_count, whole=True)
        costs["cash"] = (
            max(500, scenarios.charge(p.cash, "3" if basic else "2"))
            if p.cash > limit
            else 0
        )
        note += "Обычный перевод физлицу, без зарплаты и дивидендов. Для ИП совпадают реквизиты владельца."
    elif bank == "sber":
        free = sber_limits.allowance(p.segment)
        limits.update(own=free, person=max(0, free - p.own), cash=0)
        costs["own"] = running([(free, 0), (None, 2.5)], 0, p.own, p.own_count)
        costs["person"] = running(
            [(free, 0), (None, 3.5)], p.own, p.person, p.person_count
        )
        costs["cash"] = max(400, scenarios.charge(p.cash, "2")) if p.cash else 0
        note = "Переводы физлицам расходуют общий лимит." + (
            " Сначала ИП переводит себе." if p.own else ""
        )
        if p.cash:
            note += " Предварительно. Снятие рассчитано по уведомлению банка от 15.10.2025. Требуется сверка с действующим тарифным альбомом."
    return note
