"""User-defined monitoring instructions. Preparing a draft never schedules work."""

import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from . import (
    account_change,
    comparison_groups,
    fee_watch,
    indices,
    news_watch,
    regions,
    research_tools,
    sber_overnight,
    site_query,
    sources,
    task_alerts,
    tax_draft,
)
from .model_gateway import Strict
from .research_plan import Request
from .savings import Amount, Clock, Currency, DayCount, Flow, Rate, Reason, Scenario
from .source_map import TOPIC
from .task_page import Page

Product = Literal["rko", "deposit", "savings", "tax", "overnight"]
Source = Literal[
    "changes", "sites", "news", "coverage", "rates", "documents", "placement"
]
Key = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]
Bank = Annotated[str, Field(pattern=r"^[\w-]{1,60}$")]
Week = Annotated[int, Field(strict=True, ge=0, le=6)]
DAYS = list(range(7))


class Timing(Strict):
    kind: Literal["once", "weekly", "event"] = "once"
    zone: str = Field(default="Europe/Moscow", min_length=1, max_length=64)
    day: date | None = None
    clock: Clock = "09:00"
    days: list[Week] = Field(default_factory=lambda: DAYS.copy(), max_length=7)
    interval: Literal[15, 30, 60, 180, 360, 720, 1440] = 60

    @field_validator("zone")
    @classmethod
    def zone_name(cls, v):
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Выберите часовой пояс из списка") from None
        return v

    @model_validator(mode="after")
    def coherent(self):
        if self.kind == "weekly" and not self.days:
            raise ValueError("Укажите хотя бы один день недели")
        if len(set(self.days)) != len(self.days):
            raise ValueError("Дни недели повторяются")
        if self.day and not 2000 <= self.day.year <= 2095:
            raise ValueError("Проверьте дату запуска")
        return self

    def on(self, day):
        # For repeated wall times use the first occurrence. Never execute a slot twice.
        zone = ZoneInfo(self.zone)
        wall = datetime.combine(day, time.fromisoformat(self.clock))
        instant = int(wall.replace(tzinfo=zone, fold=0).timestamp())
        if datetime.fromtimestamp(instant, zone).replace(tzinfo=None) != wall:
            return None
        return instant

    def next(self, now, *, first=False):
        if self.kind == "once":
            if not first:
                return None
            if not self.day:
                return now
            slot = self.on(self.day)
            if slot is None or slot < now - 59:
                raise ValueError("Выберите будущее время разового запуска")
            return max(now, slot)
        if self.kind == "event":
            return now if first else now + self.interval * 60
        today = datetime.fromtimestamp(now, ZoneInfo(self.zone)).date()
        for offset in range(15):
            day = today + timedelta(days=offset)
            if day.weekday() in self.days:
                slot = self.on(day)
                if slot and slot > now:
                    return slot
        raise ValueError("Проверьте расписание")


class Condition(Strict):
    kind: Literal[
        "changed",
        "news",
        "rank",
        "rank_enter",
        "rate_above",
        "rate_below",
        "rate_at_least",
        "rate_at_most",
        "fee_above",
        "fee_below",
        "page_minimum",
        "page_rate",
    ] = "changed"
    bank: Bank | None = None
    fee: fee_watch.Selection | None = None
    threshold: Decimal = Field(
        default=Decimal(3),
        ge=0,
        lt=1000000,
        max_digits=10,
        decimal_places=4,
        allow_inf_nan=False,
    )

    @model_validator(mode="after")
    def coherent(self):
        if self.kind in fee_watch.KINDS:
            if not self.fee or self.bank or not self.fee.valid(self.threshold):
                raise ValueError(
                    "Укажите услугу РКО и порог в её единицах. Банки выбираются в составе сравнения."
                )
        elif self.fee or self.threshold > 10000:
            raise ValueError("Проверьте вид и порог наблюдения")
        if self.kind in task_alerts.METRICS and not self.bank:
            raise ValueError("Укажите банк для наблюдения")
        if self.kind in task_alerts.RANK_KINDS and not (
            1 <= self.threshold <= 19 and self.threshold == int(self.threshold)
        ):
            raise ValueError("Место в рейтинге должно быть от 1 до 19")
        return self


class TaxMovement(Strict):
    """Each run uses its own scenario dates, including recurring tasks."""

    offset: int = Field(default=0, ge=0, le=730, strict=True)
    kind: Reason
    amount: Amount = Field(gt=0)

    def on(self, start):
        return Flow(
            day=start + timedelta(days=self.offset), kind=self.kind, amount=self.amount
        )


class Terms(Strict):
    amount: Amount = Decimal(1000000)
    tax_flows: tuple[TaxMovement, ...] = Field(default=(), max_length=366)
    days: DayCount = 30
    currency: Currency = "RUB"
    share: Rate = Field(default=Decimal(6), gt=0)
    eligible: Literal["ip", "company"] = "ip"
    start: date | None = None

    @model_validator(mode="after")
    def consistent(self):
        if any(f.offset > self.days for f in self.tax_flows):
            raise ValueError(
                "Проверьте дни операций по копилке. Последняя операция возможна в дату окончания расчёта."
            )
        if not self.amount and not self.tax_flows:
            raise ValueError(
                "Укажите сумму или добавьте поступления в сценарий копилки."
            )
        return self


class Task(Strict):
    title: str = Field(min_length=2, max_length=130)
    goal: str = Field(min_length=2, max_length=2400)
    products: list[Product] = Field(default_factory=list, max_length=5)
    banks: list[Bank] = Field(default_factory=list, max_length=20)
    group: str = Field(default="", max_length=90)
    sources: list[Source] = Field(default_factory=list, max_length=6)
    newsFilter: news_watch.Selection | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    query: str = Field(default="", max_length=150)
    area: str = Field(default="", max_length=90)
    segment: Literal["", "ИП", "ЮЛ"] = ""
    terms: Terms = Field(default_factory=Terms)
    edition: account_change.Selection | None = None
    portfolio: indices.Window | None = None
    format: Literal["brief", "report", "table"] = "report"
    when: Timing = Field(default_factory=Timing)
    condition: Condition | None = None
    page: Page = ""
    notify: Literal["auto", "always", "silent"] = "auto"
    steps: int = Field(default=3, strict=True, ge=1, le=6)
    tokens: int = Field(default=18000, strict=True, ge=1, le=100000)
    browser: bool = Field(default=False, strict=True)
    model: bool = Field(default=False, strict=True)
    connector: Key | None = None
    requireConnector: bool = Field(default=False, strict=True)
    skill: Key | None = None

    @field_validator("title", "goal")
    @classmethod
    def plain(cls, text):
        result = " ".join(text.split())
        if len(result) < 2 or "\0" in result:
            raise ValueError("Заполните название и цель")
        return result

    @model_validator(mode="after")
    def coherent(self):
        if (
            self.newsFilter
            and "news" not in self.sources
            and not (self.condition and self.condition.kind == "news")
        ):
            raise ValueError(
                "Для фильтров ленты добавьте публикации в источники задания"
            )
        if self.edition and (
            self.banks != [self.edition.bank]
            or self.sources != ["placement"]
            or self.products != ["savings"]
            or self.terms != Terms()
            or any(
                (
                    self.group,
                    self.query,
                    self.area,
                    self.segment,
                    self.page,
                    self.portfolio,
                    self.skill,
                    self.connector,
                    self.browser,
                    self.model,
                )
            )
            or self.condition
            and (self.condition.kind != "changed" or self.condition.bank)
        ):
            raise ValueError(
                "Для наблюдения за редакцией выберите только один накопительный счёт, без параметров сценария."
            )
        for items in (self.products, self.banks, self.sources):
            if len(items) != len(set(items)):
                raise ValueError("Выберите каждый вариант только один раз")
        if self.group and (
            not self.banks or not self.group.strip() or not self.group.isprintable()
        ):
            raise ValueError("Выберите банки для группы сравнения")
        if self.portfolio:
            if self.products != ["rko"] or self.portfolio.through:
                raise ValueError("В заданиях выберите РКО и окно на дату запуска")
            if (
                self.area
                and regions.canonical(self.area) != self.portfolio.terms.region
            ):
                raise ValueError("Регион задания расходится с регионом расчёта")
            self.portfolio.query(self.banks, self.group, date.today())
        if self.browser and len(self.banks) != 1:
            raise ValueError("Для поиска в браузере выберите один банк")
        if self.requireConnector and not self.connector:
            raise ValueError("Требуется источник MCP")
        if self.skill and len(self.banks) > 1:
            raise ValueError("Навык привязан к одному банку")
        if (
            "placement" in self.sources
            and not set(self.products) & sources.DIRECTIONS.keys()
        ):
            raise ValueError("Для сравнения накоплений выберите продукт")
        if self.when.kind == "event" and self.notify == "auto" and not self.condition:
            raise ValueError("Задайте событие для наблюдения")
        if self.condition:
            c = self.condition
            if self.when.kind == "once":
                raise ValueError("Для наблюдения нужны повторные проверки")
            if c.kind in {"page_minimum", "page_rate"} and not self.page:
                raise ValueError("Укажите страницу для наблюдения за условием")
            if c.fee and (self.products != ["rko"] or self.portfolio):
                raise ValueError("Для порога комиссии выберите только РКО без индекса")
            if c.bank and self.banks and c.bank not in self.banks:
                raise ValueError("Добавьте отслеживаемый банк в выборку")
            if c.kind in task_alerts.METRICS:
                if not (c.kind in task_alerts.RANK_KINDS and self.portfolio) and (
                    len(self.products) != 1
                    or self.products[0] not in sources.DIRECTIONS
                ):
                    raise ValueError(
                        "Для этого условия выберите один продукт накоплений"
                    )
                if (
                    c.kind in task_alerts.RANK_KINDS
                    and self.banks
                    and len(self.banks) <= c.threshold
                ):
                    raise ValueError(
                        "В сравнении должно быть больше банков, чем мест в группе"
                    )
        if max(len(self.products), 1) * self.tokens > 200000 and self.model:
            raise ValueError("Уменьшите общий бюджет до 200 000 токенов на запуск")
        for product in self.products or [""]:
            self.required(product)
        if self.terms.tax_flows:
            if "tax" not in self.products:
                raise ValueError("Операции относятся только к налоговой копилке.")
            if not self.terms.amount and self.products != ["tax"]:
                raise ValueError(
                    "Для сравнения других продуктов нужна положительная сумма."
                )
            sources_for_tax = self.required("tax")
            if sources_for_tax and "placement" not in sources_for_tax:
                raise ValueError("Для операций по копилке выберите расчёт накоплений.")
        return self

    def required(self, product):
        chosen = list(self.sources)
        if product == "tax" and self.terms.tax_flows and not chosen:
            chosen.append("placement")
        if self.condition:
            if self.condition.fee:
                chosen.insert(0, "rates")
            if not self.portfolio and self.condition.kind in task_alerts.METRICS:
                chosen.insert(0, "placement")
            if self.condition.kind == "news":
                chosen.insert(0, "news")
        local = [
            s
            for s in dict.fromkeys(chosen)
            if (s != "placement" or product in sources.DIRECTIONS)
            and (s not in ("changes", "rates") or product in ("rko", ""))
        ]
        if chosen and not local:
            raise ValueError("Выбранный источник не подходит для продукта")
        if (
            len(local)
            + int(self.portfolio is not None)
            + int(self.browser)
            + int(bool(self.page))
            + int(bool(self.skill))
            + int(bool(self.connector))
            > self.steps
        ):
            raise ValueError("Увеличьте число шагов для выбранных источников")
        return local

    def requests(self, instant):
        start = (
            self.terms.start
            or datetime.fromtimestamp(instant, ZoneInfo(self.when.zone)).date()
        )
        for product in self.products or [""]:
            scenario = None
            readers = self.required(product)
            sources_only = readers in (["sites"], ["news"]) and not (
                self.skill
                or self.browser
                or self.connector
                or self.page
                or self.portfolio
            )
            if product in sources.DIRECTIONS and not self.edition and not sources_only:
                scenario = Scenario(
                    product=product,
                    amount=self.terms.amount,
                    start=start,
                    days=1 if product == "overnight" else self.terms.days,
                    currency=self.terms.currency,
                    eligible=self.terms.eligible,
                    share=self.terms.share if product == "tax" else None,
                    flows=tuple(flow.on(start) for flow in self.terms.tax_flows)
                    if product == "tax"
                    else (),
                )
            yield Request(
                question=self.goal,
                banks=self.banks
                or (
                    [self.condition.bank]
                    if self.condition and self.condition.kind in task_alerts.RATE_KINDS
                    else []
                ),
                product=product,
                query=self.query,
                area=self.area,
                segment=self.segment,
                readers=readers,
                newsFilter=self.newsFilter,
                fee=self.condition.fee if self.condition else None,
                scenario=scenario,
                edition=self.edition,
                group=self.group,
                portfolio=self.portfolio.model_copy(
                    update={
                        "through": datetime.fromtimestamp(
                            instant, ZoneInfo("Europe/Moscow")
                        ).date()
                    }
                )
                if self.portfolio
                else None,
                steps=self.steps,
                tokens=self.tokens,
                browser=self.browser,
                page=self.page,
                model=self.model,
                connector=self.connector or "",
                requireConnector=self.requireConnector,
                skill=self.skill or "",
                independent=True,
                market=bool(
                    self.condition
                    and (
                        self.condition.kind in task_alerts.RANK_KINDS
                        or self.condition.fee
                    )
                    and not self.banks
                ),
            )


class AreaError(ValueError):
    """Safe regional guidance, without the original user text."""


class Prompt(Strict):
    text: str = Field(min_length=2, max_length=2400)


def interpret(text, now):
    """Conservative extraction into an editable draft, never into an executable action."""
    text = " ".join(text.split())
    q = text.casefold().replace("ё", "е").replace("‑", "-").replace("–", "-")
    products = [k for k, v in TOPIC.items() if re.search(v, q)]
    tax_inputs = tax_draft.parse(q) if "tax" in products else None
    if "deposit" not in products and re.search(r"\bай[ -]?депозит", q):
        products.append("deposit")
    if re.search(
        r"\bрко\b|тариф\w* (?:по |на )?(?:сняти|перевод|платеж)|расчетн\w+ счет",
        q if not tax_inputs else q.replace("на расчетном счете", ""),
    ):
        products.insert(0, "rko")
    if tax_inputs and (
        products != ["tax"] or re.search(r"\b(?:доллар|евро|юан)|[$€¥]", q)
    ):
        raise tax_draft.Clarify(
            "Сначала задайте операции налоговой копилки в рублях. Другие продукты можно добавить в редакторе."
        )
    bound = fee_watch.parse(q, text)
    if bound and not products:
        products = ["rko"]
    banks = research_tools.banks_for(q, sources.BANKS)
    group, cohort = comparison_groups.match(q)
    terms = {}
    if m := re.search(
        r"(?<![\d,.])(\d{1,3}(?: \d{3})+|\d+)([.,]\d{1,2})?\s*(млн|миллион\w*|тыс\.?|тысяч\w*|млрд|миллиард\w*)?\s*(?:₽|руб\w*|доллар\w*|евро|юан\w*|cny|rub|usd|eur)(?!\w)",
        q,
    ):
        unit = m[3] or ""
        factor = (
            10**9
            if unit.startswith(("млрд", "миллиард"))
            else 10**6
            if unit.startswith(("млн", "миллион"))
            else 1000
            if unit
            else 1
        )
        terms["amount"] = (
            Decimal(m[1].replace(" ", "") + (m[2] or "").replace(",", ".")) * factor
        )
    elif m := re.search(r"\b(\d+(?:[.,]\d+)?)\s*(?:млн|миллион\w*)\b", q):
        terms["amount"] = Decimal(m[1].replace(",", ".")) * 1000000
    for token, currency in [
        (r"юан|cny", "CNY"),
        (r"доллар|usd", "USD"),
        (r"евро|eur", "EUR"),
    ]:
        if re.search(token, q):
            terms["currency"] = currency
    if m := re.search(r"\b(\d{1,3})\s*(?:дн(?:ей|я|и)?|день|суток)\b", q):
        terms["days"] = int(m[1])
    if re.search(r"\b(?:ооо|юл|юрлиц\w*)\b", q):
        terms["eligible"] = "company"
    if "tax" in products and (
        m := re.search(r"(?:отчисл\w*|резерв\w*)\s*(\d+(?:[.,]\d+)?)\s*%", q)
    ):
        terms["share"] = m[1].replace(",", ".")
    if tax_inputs:
        terms.update(tax_inputs)
    weekdays = []
    for i, day in enumerate(
        ["понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресень"]
    ):
        if re.search(r"\b" + day + r"(?:ам|у|ы|а|е|ям|я|и)?\b", q):
            weekdays.append(i)
    when = {}
    url = re.search(r"https://[^\s<>«»\"]+", text)
    page = url[0].rstrip(").,;!") if url else ""
    if "будн" in q:
        weekdays = list(range(5))
    if weekdays or re.search(
        r"ежеднев|кажд\w+ (?:день|утро|вечер|недел)|по утрам|по вечерам|регулярн", q
    ):
        when.update(
            kind="weekly", days=weekdays or ([0] if "недел" in q else DAYS.copy())
        )
    if m := re.search(r"(?<![\d.])([01]?\d|2[0-3]):([0-5]\d)\b", q):
        when["clock"] = f"{int(m[1]):02d}:{m[2]}"
    elif m := re.search(r"\bв ([01]?\d|2[0-3])\s*час\w*\s+([0-5]?\d)\s*мин\w*\b", q):
        when["clock"] = f"{int(m[1]):02d}:{int(m[2]):02d}"
    elif m := re.search(
        r"\bв ([01]?\d|2[0-3])(?:\s*час\w*|\s+утра|\s+вечера|\s+мск|\s+по москве)(?!\w)",
        q,
    ):
        hour = int(m[1])
        when["clock"] = (
            f"{hour + 12 if hour < 12 and 'вечера' in m[0] else hour:02d}:00"
        )
    elif "вечер" in q:
        when["clock"] = "18:00"
    today = datetime.fromtimestamp(now, ZoneInfo("Europe/Moscow")).date()
    if not when.get("kind"):
        if m := re.search(r"\b(\d{2})\.(\d{2})\.(20\d\d)\b", q):
            when["day"] = date(int(m[3]), int(m[2]), int(m[1]))
        elif "завтра" in q or "сегодня" in q or "clock" in when:
            when["day"] = today + timedelta(days=int("завтра" in q))
    areas = regions.question_areas(text, {"docs": []})
    area = next(iter(areas)) if len(areas) == 1 else ""
    if "rko" in products and len(areas) > 1:
        raise AreaError(
            "Выберите один регион для РКО или создайте отдельное задание для каждого региона"
        )
    portfolio = None
    if products == ["rko"] and re.search(
        r"индекс|стоимость (?:обслуживания|месяца)|место в рейтинг", q
    ):
        if not area and re.search(
            r"\b(?:регион|город|области|крае|округе|республике|регионам|россии)\b", q
        ):
            raise AreaError("Уточните регион индекса в редакторе задания")
        portfolio = indices.Window(
            profile="org0" if terms.get("eligible") == "company" else "ip0",
            terms={
                "region": area or "Москва",
                "customer": "new"
                if re.search(r"\bнов\w+ клиент|при открытии", q)
                else "existing",
            },
            mode="fixed" if "фиксирован" in q else "best",
            days=30,
        )
    condition = None
    if re.search(
        r"(?:сообщ\w*|скажи|предупред\w*|оповест\w*)(?: мне)?,? (?:если|когда|как только|об измен)|уведом\w*|следи\b|отслеживай|при изменени|выйдет из|выпадет из|перестанет входить|(?:войдет|попадет|вернется) в (?:топ|тройк|пятерк|десятк)",
        q,
    ):
        if not when.get("kind"):
            when = {"kind": "event"}
        condition = {"kind": "news" if "новост" in q else "changed"}
        if bound and products == ["rko"] and not portfolio and not page:
            condition = bound
            terms = {}
        elif portfolio or (len(products) == 1 and products[0] in sources.DIRECTIONS):
            metric = task_alerts.parse(
                q,
                banks,
                lambda clause: research_tools.banks_for(clause, sources.BANKS),
                portfolio=bool(portfolio),
            )
            if metric:
                condition = metric
                if metric["kind"] in task_alerts.RANK_KINDS and len(banks) == 1:
                    banks = []
        if page and re.search(
            r"минимальн\w+ (?:сумм|размер|взнос)|сумм\w* размещени", q
        ):
            condition = {"kind": "page_minimum"}
        elif page and re.search(r"ставк|процент", q) and condition["kind"] == "changed":
            condition = {"kind": "page_rate"}
    if cohort:
        if condition and (
            condition.get("bank")
            and condition["bank"] not in cohort
            or condition["kind"] in task_alerts.RANK_KINDS
            and len(cohort) <= condition["threshold"]
        ):
            raise ValueError("Условие не подходит для выбранной группы")
        banks = cohort
    if (
        (bank := research_tools.edition_bank(text))
        and (not products or products == ["savings"])
        and not group
        and not area
        and not page
        and not portfolio
        and not bound
        and not (condition and condition["kind"] != "changed")
    ):
        # A handbook date and the execution clock describe different events.
        # Remove only time expressions already recognized by this draft.
        clean = q
        if when.get("clock"):
            clean = re.sub(
                r"(?<![\d.])(?:[01]?\d|2[0-3]):[0-5]\d\b|\bв (?:[01]?\d|2[0-3])\s*(?:час\w*(?:\s+[0-5]?\d\s*мин\w*)?|утра|вечера|мск|по москве)\b",
                " ",
                clean,
            )
        choice = account_change.select(bank, clean, today)
        draft = choice.draft()
        if when.get("kind") != "event":
            # A date in an edition is never an implicit launch date.
            when.pop("day", None)
            if not when.get("kind") and when.get("clock"):
                raise account_change.Clarify(
                    "Уточните дни проверки или выберите время запуска в редакторе."
                )
            draft.update(when=when, condition=condition)
        return Task(**{**draft, "goal": text})
    quote = re.search(r'[«"]([^»"]{2,150})[»"]', text)
    minimum = (
        banks == ["sber"] and products == ["overnight"] and not area and not cohort
    )
    website = (
        (
            research_tools.wants_sites(q)
            or (
                minimum
                and condition
                and condition["kind"] == "changed"
                and sber_overnight.monitoring(q)
            )
        )
        and not page
        and not portfolio
        and not bound
        and (not condition or condition["kind"] == "changed")
    )
    phrase = quote[1] if quote else ""
    if tax_inputs and (website or page or condition and condition["kind"] != "changed"):
        raise tax_draft.Clarify(
            "Создайте расчёт резерва отдельно от проверки сайта, новостей или порога ставки."
        )
    if website and minimum:
        phrase = sber_overnight.audience(text, phrase)
    if website and banks == ["tochka"] and products == ["deposit"]:
        phrase = site_query.term_filter(text, phrase)
    if website and banks == ["ubrr"] and products == ["deposit"]:
        filter_text = text
        if when.get("clock"):
            filter_text = re.sub(
                r"(?<![\d.])(?:[01]?\d|2[0-3]):[0-5]\d\b|\bв (?:[01]?\d|2[0-3])\s*(?:час\w*(?:\s+[0-5]?\d\s*мин\w*)?|утра|вечера|мск|по москве)\b",
                " ",
                q,
            )
        phrase = site_query.amount_filter(filter_text, phrase)
    return Task(
        title=text[:110],
        goal=text,
        products=products,
        banks=banks,
        group=group,
        sources=["sites"] if website else [],
        portfolio=portfolio,
        terms=terms,
        when=when,
        condition=condition,
        page=page,
        area=area,
        segment="ИП"
        if re.search(r"\bип\b", q)
        else "ЮЛ"
        if terms.get("eligible") == "company"
        else "",
        query=phrase,
        format="table"
        if "таблиц" in q
        else "brief"
        if re.search(r"кратк|коротк", q)
        else "report",
    )
