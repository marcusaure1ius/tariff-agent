"""Price a confirmed package for one month. Never apply today's terms to an old observation."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from . import profiles, regions, scenarios
from .model_gateway import Strict

PRO_PAGES = {
    "SP384": [5, 24, 25],
    "SP377": [6, 27, 28],
    "SP397": [25, 26],
    "SP383": [20],
    "SP313": [24],
    "SP385": [26],
    "SP308": [25, 26],
    "SP188": [25],
}
PRO_SITE = "https://alfabank.ru/sme/abp/services/alfa_pro/"
VAT_SITE = "https://www.nalog.gov.ru/rn77/about_fts/about_nalog/16594097/"
WAIVERS = {"SP377": (750000, 50000), "SP397": (1500000, 150000)}
LABELS = {**profiles.LABELS, "subscription": "Пакет переводов", "pro": "Альфа-Про"}


class Terms(Strict):
    """An explicit, identical scenario at every observation, without inferring revenue."""

    region: str = Field(default="Москва", min_length=2, max_length=80)
    customer: Literal["new", "existing"] = "new"
    zeroEligible: bool = Field(default=False, strict=True)
    opened: date | None = None
    transferStart: date | None = None
    balance: int = Field(default=0, ge=0, le=10**12, strict=True)
    pos: int = Field(default=0, ge=0, le=10**12, strict=True)
    pro: Literal["off", "on", "automatic"] = "off"
    proStart: date | None = None
    firstPro: bool = Field(default=False, strict=True)

    @field_validator("region")
    @classmethod
    def place(cls, value):
        place = regions.canonical(value)
        if len(place) < 2 or not place.isprintable():
            raise ValueError("Укажите регион сравнения")
        return place

    @model_validator(mode="after")
    def coherent(self):
        if self.transferStart and not self.opened:
            raise ValueError("Для проверки льготы укажите дату открытия счёта")
        if self.opened and any(
            x and x < self.opened for x in (self.transferStart, self.proStart)
        ):
            raise ValueError("Подключение не может быть раньше открытия счёта")
        if self.pro != "on" and (self.proStart or self.firstPro):
            raise ValueError("Для ручного выбора дат включите Альфа-Про")
        if self.firstPro and not self.proStart:
            raise ValueError("Укажите дату первого подключения Альфа-Про")
        if self.pro == "automatic" and (self.customer != "new" or not self.opened):
            raise ValueError(
                "Автоподключение проверяем для нового клиента с датой открытия"
            )
        return self


def periods(connected, day):
    """The month of activation counts even if the client joined on its last day."""
    return (day.year - connected.year) * 12 + day.month - connected.month + 1


def pro_automatically(code, region):
    return code == "SP377" or code == "SP384" and region == "Москва"


def transfer_waiver(code, terms, day):
    limits = WAIVERS.get(code)
    if limits and terms.balance >= limits[0] and terms.pos >= limits[1]:
        return "Условия по остатку и платежам POS/E-POS за прошлый месяц выполнены"
    if (
        terms.customer == "new"
        and terms.opened
        and terms.opened >= date(2025, 1, 11)
        and terms.transferStart
        and terms.transferStart <= day
        and 0 <= (terms.transferStart - terms.opened).days < 5
        and 1 <= periods(terms.transferStart, day) <= 3
    ):
        return "Льгота при открытии счёта, период %s из 3" % periods(
            terms.transferStart, day
        )
    return ""


def pro_charge(terms, code, day):
    auto = terms.pro == "automatic" and pro_automatically(code, terms.region)
    if not auto and terms.pro != "on":
        return None
    first = auto or terms.firstPro
    start = terms.opened if auto else terms.proStart
    if start and start > day:
        return None
    if day < date(2026, 1, 1):
        raise ValueError("Нет подтверждённой полной стоимости подписки на эту дату")
    grace = first and start and 1 <= periods(start, day) <= 2
    net = Decimal("901.64")
    gross = (net * Decimal("1.22")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return dict(
        title="Альфа-Про",
        automatic=auto,
        regular=str(gross),
        fee="0" if grace else str(gross),
        reason=("Первое подключение, период %s из 2" % periods(start, day))
        if grace
        else "За календарный месяц, включая НДС",
        activation=start.isoformat() if start else None,
        pages=PRO_PAGES[code],
        source=PRO_SITE,
        vatSource=VAT_SITE,
        net=str(net),
        vat="22",
    )


def composition(row, terms, day):
    # Snapshots recorded before the mandatory service was flagged have no marker.
    if row.get("missingFee") or (
        row.get("bank") == "alfa" and row.get("plan") == scenarios.ALFA["SP313"][0]
    ):
        return None, row.get("missingFee") or scenarios.RISK_NOTE
    if row.get("estimate"):
        return None, "По части услуг есть только предварительная оценка"
    if row["access"] not in ("all", terms.customer):
        return None, "Пакет только для действующих клиентов" if row[
            "access"
        ] == "existing" else "Доступно только при открытии счёта"
    if terms.opened and terms.opened > day:
        return None, "Счёт ещё не открыт"
    if row.get("registration") and terms.opened:
        if terms.opened < date(2024, 4, 15):
            return None, "Для ранней даты открытия нужна проверка льготы по карте ВТБ"
        if periods(terms.opened, day) == 1:
            return None, "В первом месяце ВТБ учитывает дату подключения пакета"
    if row["bank"] == "raif" and terms.opened and terms.opened < date(2022, 4, 6):
        return None, "Нужны условия для договора до 6 апреля 2022 года"
    code = next(
        (
            key
            for key, spec in scenarios.ALFA.items()
            if row["bank"] == "alfa" and row["plan"] == spec[0]
        ),
        None,
    )
    if code == "SP384" and not terms.zeroEligible:
        return (
            None,
            "Уточните годовую выручку, число счетов и подключение Альфа-Бизнес Онлайн",
        )
    costs = {k: Decimal(str(v)) for k, v in row["costs"].items()}
    if set(costs) != profiles.LABELS.keys() or sum(costs.values()) != Decimal(
        str(row["total"])
    ):
        return None, "Нет полной разбивки по услугам"
    costs["pro"] = Decimal(0)
    transfer = None
    pro = None
    if row["addon"]:
        if (
            not profiles.compatible(code, row["segment"])
            or row["addon"] != profiles.ADDONS[code][0]
        ):
            return None, "Пакет переводов недоступен этому клиенту"
        if terms.transferStart and terms.transferStart > day:
            return None, "Пакет переводов ещё не подключён"
        waiver = transfer_waiver(code, terms, day)
        regular = costs["subscription"]
        if waiver:
            costs["subscription"] = Decimal(0)
        transfer = dict(
            title=row["addon"],
            regular=str(regular),
            fee=str(costs["subscription"]),
            activation=terms.transferStart.isoformat() if terms.transferStart else None,
            reason=waiver or "Стандартная плата за расчётный период",
            pages=profiles.ADDONS[code][4],
        )
    if code in PRO_PAGES:
        try:
            pro = pro_charge(terms, code, day)
        except ValueError as e:
            return None, str(e)
        if pro:
            costs["pro"] = Decimal(pro["fee"])
    description = (
        row["plan"]
        + (" + " + row["addon"] if transfer else "")
        + (" + Альфа-Про" if pro else "")
    )
    return dict(
        row,
        costLabel=description,
        transfer=transfer,
        pro=pro,
        total=str(sum(costs.values())),
        costs={k: str(v) for k, v in costs.items()},
    ), ""
