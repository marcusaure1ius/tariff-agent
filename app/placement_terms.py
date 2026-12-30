"""Evidence-backed business offers. An illustration never becomes a current quote."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from . import bspb_rules, observations, store
from .operating_days import DAY
from .savings import Rules, Scale, Tier, flat

# Reviewed editions of the contract clauses. New clauses require revalidation;
# interest-only publications with the same strict WB table structure parse independently.
SBER = "36d2fccf489655a5ef297ec1f526cb5618e53a2ff206f7fb5ff29736e4867f0d"
BSPB = "22be90d32d86892b4202526516b65d973d767cc8349ab16d500354b1bd8a70f0"
OVERNIGHT = "ca0d1ed39be0d66ca0ecb48b163c0e2459cf0ada65eb55d3cdb088fa2a3691a6"
CLASSIC = "e1a317d7ed92cf5cc5a81baa53ede35530f4535a51327e22d93b2b179b610d9e"
WB_RATE = re.compile(
    r"Процентные ставки по депозитам юридических лиц и индивидуальных предпринимателей "
    r"в ООО «ВБ Банк» (?:на период )?с (?P<start>\d\d\.\d\d\.20\d\d)"
    r"(?: по (?P<end>\d\d\.\d\d\.20\d\d) \(вкл\.\))? "
    r"1 Для расчета ставок на промежуточные срочности \(явно не указанные в таблице\) используется метод линейной интерполяции\. "
    r"Валюта Сумма депозита, руб\. Срок размещения/проценты годовых1 Периодичность выплаты процентов "
    r"Овернайт 1 день \(до 17:00\) Овернайт 1 день \(с 17:00 до 19:00\) "
    r"7 дней 30 дней 60 дней 90 дней 180 дней Рубли РФ свыше 50 000(?:, ?00)? до 5 млрд вкл\. "
    r"(?P<rates>(?:\d{1,2}(?:,\d{1,4})?% ){7})В конце срока"
)


def local_date(value):
    return datetime.strptime(value, "%d.%m.%Y").date()


def normalized(text):
    return " ".join(text.split())


def required(m, pattern, page=1):
    label = "Стр. " + str(page) if m.kind == "book" else "На сайте банка"
    hit = re.search(pattern, m.blocks.get(label, ""), re.I)
    if not hit:
        raise ValueError("В редакции нет необходимого фрагмента")
    return m.evidence(label, hit[0])


@dataclass(frozen=True)
class Offer:
    code: str
    bank: str
    title: str
    rules: Rules
    start: date | None
    end: date | None
    proof: tuple
    description: str
    sources: tuple
    caution: str = ""
    example: bool = False
    conditional: bool = False
    variant: dict | None = None
    edition_as_of: date | None = None
    # Some scenarios combine a dated rate with a service whose start is unknown.
    # Restrict the calculation window without backdating the undated service.
    rate_from: date | None = None
    balance_difference: tuple = ()
    # The transfer procedure can be dated even when the bank publishes
    # the rate grid separately, with no effective date for interest.
    transfer_from: date | None = None
    rate_seen: date | None = None
    # Internal lower bound for an undated estimate. It is never an effective
    # date, a change point or evidence that the contract was in force.
    estimate_from: date | None = None
    # When a later source extends a previously usable scenario, retain
    # the version supported before that extra condition was observed.
    earlier: "Offer | None" = None

    def for_day(self, day):
        if self.applies(day):
            return self
        if self.earlier and self.estimate_from and day < self.estimate_from:
            return self.earlier if self.earlier.applies(day) else None
        return None

    def observed_window(self, now):
        """Bound undated assumptions by the day their supporting set was complete."""
        if self.start or self.edition_as_of or self.transfer_from:
            return self
        days = []
        for material in self.sources:
            # The book separately certifies the effective date of the interest
            # rate. Only the undated transfer service needs an observation.
            if self.rate_from and material.kind == "book":
                continue
            first = observations.instant(material.first)
            if first is None or (now is not None and first > now):
                raise ValueError("Нет подтверждённой даты первого наблюдения")
            days.append(first.astimezone(store.TZ).date())
        if self.estimate_from:
            days.append(self.estimate_from)
        if not days:
            raise ValueError("Нет даты наблюдения для предварительной оценки")
        first_day = max(days)
        earlier = self.earlier.observed_window(now) if self.earlier else None
        if earlier and earlier.estimate_from == first_day:
            earlier = None
        return replace(self, estimate_from=first_day, earlier=earlier)

    @property
    def product(self):
        return self.rules.product

    @property
    def key(self):
        return self.code + "-" + "-".join(m.item["hash"][:12] for m in self.sources)

    def applies(self, dt):
        return (
            (not self.start or self.start <= dt)
            and (not self.end or dt <= self.end)
            and (not self.edition_as_of or self.edition_as_of <= dt)
            and (not self.rate_from or self.rate_from <= dt)
            and (not self.transfer_from or self.transfer_from <= dt)
            and (not self.rate_seen or self.rate_seen <= dt)
            and (not self.estimate_from or self.estimate_from <= dt)
        )

    def quality(self, now):
        states = {m.reading_status(now) for m in self.sources}
        if "archive" in states:
            return (
                "archive",
                "Сохранённая редакция. Для текущего сравнения нужна действующая версия.",
            )
        if "failed" in states:
            return (
                "failed",
                "При последней проверке источник не удалось прочитать. Сохранён предыдущий документ.",
            )
        if any(m.receipt_missing for m in self.sources):
            return (
                "waiting",
                "Адрес открылся, но получение этой редакции файла не подтверждено. Сохранена предыдущая версия.",
            )
        if "waiting" in states:
            return (
                "waiting",
                "Проверка источника не завершена или время получения не подтверждено.",
            )
        if "stale" in states:
            return "stale", "Источник не перечитывали сутки или дольше."
        if self.example:
            return (
                "example",
                "Пример из описания продукта. Актуальная тарифная шкала не подтверждена.",
            )
        if self.rate_from and not self.start:
            return (
                "undated",
                f"Ставка действует с {self.rate_from:%d.%m.%Y}. Банк не указал, с какой даты доступны эти условия автопополнения.",
            )
        if (
            not self.start
            and not self.edition_as_of
            and not (self.transfer_from or self.rate_seen)
        ):
            return (
                "undated",
                "В документе нет даты начала действия. Нужна сверка редакции.",
            )
        if self.transfer_from or self.rate_seen:
            procedure = (
                f"Порядок отчислений действует с {self.transfer_from:%d.%m.%Y}."
                if self.transfer_from
                else "Начало действия порядка отчислений не установлено."
            )
            grid = (
                f"Шкалу впервые увидели {self.rate_seen:%d.%m.%Y}. Банк не указал дату начала действия ставок. Доход дан для оценки."
                if self.rate_seen
                else "На выбранную дату нет подтверждённой шкалы. Можно рассчитать сумму резерва."
            )
            return "undated", f"{procedure} {grid}"
        if not self.start and self.edition_as_of:
            return (
                "estimate",
                f"Справочник по состоянию на {self.edition_as_of:%d.%m.%Y}. Дата вступления в силу не указана. Доход рассчитан для действующего договора.",
            )
        if self.conditional:
            return (
                "estimate",
                "Для точного расчёта нужна дополнительная проверка условий выплаты.",
            )
        return "verified", "Расчёт опирается на проверенные редакции документов."

    def as_dict(self, now):
        state, reason = self.quality(now)
        return dict(
            id=self.key,
            code=self.code,
            bank=self.bank,
            title=self.title,
            product=self.product,
            validFrom=self.start,
            editionAsOf=self.edition_as_of,
            validTo=self.end,
            proof=self.proof,
            description=self.description,
            caution=self.caution,
            balanceDifference=self.balance_difference,
            rateFrom=self.rate_from,
            estimateFrom=self.estimate_from,
            transferFrom=self.transfer_from,
            rateSeen=self.rate_seen,
            status=state,
            reason=reason,
            rules=self.rules.model_dump(mode="json"),
            variant=self.variant,
            example=self.example,
            verified=state == "verified",
            comparable=state == "verified",
        )


def wb_rate_sheet(m):
    if m.bank != "wb" or m.kind != "book" or len(m.blocks) != 1:
        return None
    if not PurePosixPath(urlsplit(m.url).path).name.startswith(
        "product-percent-rates-for-business-deposits"
    ):
        return None
    match = WB_RATE.fullmatch(normalized(m.blocks.get("Стр. 1", "")))
    if not match:
        return None
    start = local_date(match["start"])
    end = local_date(match["end"]) if match["end"] else None
    if end and end < start:
        return None
    rates = tuple(Decimal(x[:-1].replace(",", ".")) for x in match["rates"].split())
    return (
        start,
        end,
        rates,
        (
            required(m, r"в ООО «ВБ Банк» [^\n]+"),
            required(m, r"Рубли РФ\s+свыше\s+50\s+000[\s\S]{1,220}?В конце срока"),
            required(m, r"7 дней\s+30 дней\s+60 дней\s+90 дней\s+180 дней"),
        ),
    )


def wb_offer(m, sheet):
    rates_doc, valid = sheet
    start, end, values, evidence = valid
    fixed = required(m, r"Действует с \d\d\.\d\d\.20\d\d года")
    begin = max(start, local_date(fixed["quote"].split()[2]))
    if end and end < begin:
        return None
    overnight = m.item["hash"] == OVERNIGHT
    name = "Овернайт" if overnight else "Классический"
    info = (
        required(m, r"Наименование продукта Депозит «" + name + "»"),
        fixed,
        required(m, r"фактическое количество календарных дней в году \(365 или\s+366"),
        required(
            m, r"окончания\s+срока депозита считается ближайший за ним рабочий день\."
        ),
    )
    common = dict(
        currency="RUB",
        minimum=50000,
        exclusive=True,
        maximum=5000000000,
        payment="end",
        placement_workday=True,
        shift=True,
    )
    if overnight:
        params = Rules(
            product="overnight",
            windows=[
                dict(start="09:00", end="16:59", rate=values[0]),
                dict(start="17:00", end="19:00", rate=values[1]),
            ],
            **common,
        )
        info += (
            required(
                m, r"рабочие дни с 09:00 до 16:59 вкл\.[\s\S]{1,92}?до 19:00 вкл\.", 2
            ),
        )
        desc = "Приём по времени регистрации в ДБО. Деньги возвращаются в ближайший рабочий день. Доход начисляется за все календарные дни."
        note = "Вне интервала ставка станет известна при регистрации в следующий рабочий день."
    else:
        exit_proof = required(m, r"ставке 0,01% годовых\.")
        info += (
            required(m, r"при условии согласия Банка\."),
            exit_proof,
            required(m, r"с 9:00 до 21:00", 2),
            required(rates_doc, r"используется метод линейной\s+интерполяции\."),
        )
        params = Rules(
            product="deposit",
            terms=[
                dict(days=d, rate=v)
                for d, v in zip([7, 30, 60, 90, 180], values[2:], strict=True)
            ],
            interpolate=True,
            opening="09:00",
            closing="21:00",
            early_rate="0.01",
            consent=True,
            **common,
        )
        desc = "Фиксированный срок. Ставка для промежуточного срока рассчитана линейно. В конце срока банк выплачивает доход за фактические дни."
        note = "Открытие в ДБО. Доступный срок уточняется при заключении договора. Для досрочного возврата нужно согласие банка."
    return Offer(
        "wb-" + params.product,
        "wb",
        f"Депозит «{name}»",
        params,
        begin,
        end,
        (*evidence, *info),
        desc,
        (rates_doc, m),
        note,
    )


def sber(m):
    proof = (
        required(m, r"Действуют с \d\d\.\d\d\.20\d\d"),
        required(m, r"Процентная ставка \d{1,2} \([а-яё]+\) % годовых"),
        required(m, r"ежедневный\s+входящий остаток на счете по вкладу"),
        required(
            m,
            r"выплачиваются ежемесячно путем\s+зачисления на Счет \(капитализируются\)",
        ),
        required(
            m,
            r"фактическое количество календарных\s+дней\s+в году \(365 или 366 дней\)",
        ),
    )
    begin = local_date(proof[0]["quote"].split()[-1])
    apr = proof[1]["quote"].split()[2]
    return Offer(
        "sber-demand",
        "sber",
        "«Копилка» до востребования",
        Rules(product="savings", base=flat(apr), compound=True, payment="monthly"),
        begin,
        None,
        proof,
        "Входящий остаток со следующего дня. Ежемесячная капитализация и выплата при закрытии.",
        (m,),
        "Юридическая форма — депозит до востребования. Сценарий предполагает выплату в конце месяца и закрытие в последний день периода. Не для кредитных организаций.",
    )


def bspb(m):
    # Losing the dated register must not let this reviewed appendix start
    # earlier than when it was known to apply, or before we first saw it.
    first = observations.instant(m.item.get("first") or m.item.get("date"))
    if first is None:
        raise ValueError("Нет времени получения приложения")
    proof = (
        required(m, r"ежедневно по рабочим дням \(в\s*9:00 местного времени [^\n]+", 2),
        required(m, r"за предыдущий рабочий\s+день, за исключением", 2),
        required(
            m,
            r"2\.4\.2\. При недостаточности на начало Операционного дня[\s\S]+?не осуществляется\.",
            2,
        ),
        required(
            m,
            r"перечисление денежных средств в валюте Российской Федерации на Счета Клиента,\s+открытые в Банке",
            2,
        ),
        required(m, r"по ставке, размещенной на Сайте Банка", 3),
    )
    return Offer(
        "bspb-tax",
        "bspb",
        "Налоговая копилка",
        Rules(
            product="tax",
            transfer="next_workday",
            transfer_at="09:00",
            exclude=("interest", "own", "refund", "credit", "cash"),
            method="minimum",
        ),
        None,
        None,
        proof,
        "В 09:00 по местному времени в рабочий день банк резервирует долю допустимых поступлений предыдущего рабочего дня. При нехватке средств на начало дня перевод пропускается.",
        (m,),
        "Сумму можно вернуть на свой счёт в банке. Исключены собственные переводы, возвраты, наличные, кредитные средства и проценты. Для дохода на минимальный остаток нужна отдельная ставка.",
        estimate_from=max(bspb_rules.EFFECTIVE, first.astimezone(store.TZ).date()),
    )


def bspb_grid(page):
    row = required(
        page,
        r"Процентные ставки на минимальный остаток по счету\s+до 100 000 ₽\s+Не начисляется\s+100 000 [–—-] 500 000 ₽\s+\d{1,2}(?:,\d{1,2})?% годовых\s+500 000 [–—-] 2 000 000 ₽\s+\d{1,2}(?:,\d{1,2})?% годовых\s+от 2 000 000 ₽\s+Не начисляется",
    )
    if (
        page.blocks["На сайте банка"].count(
            "Процентные ставки на минимальный остаток по счету"
        )
        != 1
    ):
        raise ValueError("Неоднозначная таблица ставок")
    low, high = re.findall(r"(\d{1,2}(?:,\d{1,2})?)% годовых", row["quote"])
    scale = Scale(
        tiers=tuple(
            Tier(until=u, rate=v)
            for u, v in (
                (100000, 0),
                (500000, low.replace(",", ".")),
                (2000000, high.replace(",", ".")),
                (None, 0),
            )
        )
    )
    return row, scale


def with_bspb_grid(offer, page, now):
    """Join a separately observed rate only to the exact, recently read appendix."""
    if (
        page.bank != "bspb"
        or not page.current_at(bspb_rules.SERVICE, now)
        or not offer.sources[0].current_at(bspb_rules.APPENDIX, now)
    ):
        return offer
    row, scale = bspb_grid(page)
    m = offer.sources[0]
    observed = observations.instant(page.first)
    if not observed:
        raise ValueError("Нет даты наблюдения шкалы")
    proof = (
        row,
        required(m, r"фактический минимальный входящий\s+ежедневный остаток", 2),
        required(
            m,
            r"не позднее третьего рабочего дня после окончания Расчетного\s+периода",
            3,
        ),
        required(
            m,
            r"проценты за неполный календарный месяц не начисляются и не выплачиваются",
            3,
        ),
    )
    rules = Rules(
        **(
            offer.rules.model_dump()
            | dict(
                base=scale,
                compound=True,
                uncertain_bounds=(100000, 500000, 2000000),
                include_opening=True,
                forfeit_partial=True,
                delay_business_days=3,
            )
        )
    )
    return replace(
        offer,
        rules=rules,
        sources=offer.sources + (page,),
        rate_seen=observed.astimezone(store.TZ).date(),
        proof=offer.proof + proof,
        caution=offer.caution.split(" Для дохода")[0]
        + " По минимальному входящему остатку за месяц применяем шкалу сайта. Для сценария считаем выплату на третий рабочий день, а окончание периода — закрытием счёта. За неполный последний месяц при закрытии дохода нет.",
    )


def vtb_example(m):
    # This is a worked example, not a tariff schedule. In particular, never
    # reclassify the rate as a verified offer after a successful download.
    proof = (
        required(
            m,
            r"сумму ежедневного входящего остатка денежных средств на счете исходя из прогрессивной шкалы",
        ),
        required(
            m,
            r"Рассмотрим пример с остатком 1 млн ₽[\s\S]{1,420}свыше 1 млн ₽ — проценты не начисляются",
        ),
    )
    line = normalized(proof[1]["quote"])
    for clause in (
        "первые 50 тыс. ₽ — проценты не начисляются",
        "от 50 тыс. до 100 тыс.) по ставке 0,5%",
        "от 100 тыс. до 500 тыс.) по ставке 1,5%",
        "от 500 тыс. до 1 млн) по ставке 2,5%",
    ):
        if clause not in line:
            raise ValueError("Изменились условия иллюстрации")
    bands = Scale(
        progressive=True,
        tiers=tuple(
            Tier(until=limit, rate=interest)
            for limit, interest in [
                (50000, 0),
                (100000, "0.5"),
                (500000, "1.5"),
                (1000000, "2.5"),
                (None, 0),
            ]
        ),
    )
    return Offer(
        "vtb-illustration",
        "vtb",
        "«Копилка для бизнеса»",
        Rules(product="savings", base=bands, payment="end", basis=365),
        None,
        None,
        proof,
        "Пример со страницы банка. Каждая часть входящего остатка приносит свой процент. Сверх 1 млн ₽ доход в примере не начисляется.",
        (m,),
        "Для иллюстрации используем базу 365 дней, один платёж в конце периода и обычные условия без промо.",
        example=True,
    )


# A help page has no valid-from date. It is a useful scenario, never a dated quote.
MODUL_NUMBER = r"\d{1,2}(?:[,.]\d{1,4})?"
MODUL_ROW = rf"(\d{{1,3}}) дней [—–-] ({MODUL_NUMBER}) *%"
MODUL_GRID = re.compile(
    rf"В рублях:\s*3 дня \(OverWeekend\) [—–-] {MODUL_NUMBER} *% "
    r"\(Доступно клиентам с премиальным пакетом Modulblack\.\)\s*"
    rf"(?P<rub>(?:{MODUL_ROW}\s+){{4}})В юанях *:\s*"
    rf"(?P<cny>{MODUL_ROW}\s+{MODUL_ROW})\.?\s*Какую сумму можно внести\?",
    re.I,
)


def modul(m):
    label = "На сайте банка"
    (grid,) = MODUL_GRID.finditer(m.blocks.get(label, ""))
    proof = (
        m.evidence(label, grid[0]),
        required(
            m,
            r"На срок от 7 до 90 дней:\s*Минимальная сумма — 50 000 рублей\.\s*Максимальная сумма — без ограничений\.",
        ),
        required(
            m,
            r"Для депозитов в юанях:\s*Минимальная сумма — без ограничений\.\s*Максимальная сумма — без ограничений\.",
        ),
        required(m, r"Открывайте депозит в любой день"),
        required(
            m,
            r"В день закрытия депозита\. Праздники и выходные на закрытие депозита не влияют\.",
        ),
        required(
            m,
            r"Можно досрочно закрыть депозит\?\s*Можно\. Но тогда потеряете проценты\. Ставка по депозиту станет 0,1%",
        ),
    )
    records = []
    for currency, name, days, minimum in [
        ("RUB", "рублях", [7, 14, 30, 90], 50000),
        ("CNY", "юанях", [14, 30], 0),
    ]:
        rows = re.findall(MODUL_ROW, grid[currency.lower()], re.I)
        if [int(n) for n, _ in rows] != days:
            raise ValueError("Изменились сроки депозита")
        rules = Rules(
            product="deposit",
            currency=currency,
            minimum=minimum,
            payment="end",
            early_rate=Decimal("0.1"),
            terms=tuple(
                dict(days=int(n), rate=Decimal(v.replace(",", "."))) for n, v in rows
            ),
        )
        records.append(
            Offer(
                "modul-" + currency.lower(),
                m.bank,
                "Депозит в " + name,
                rules,
                None,
                None,
                proof,
                "Выплата в конце срока без переноса на рабочий день. Досрочный возврат под 0,1% годовых.",
                (m,),
                caution="По справочному центру банка. Предложение OverWeekend для премиального пакета исключено. Для расчёта принята фактическая длина года.",
            )
        )
    return records


def extract(materials, *, now=None):
    """An unrecognized or partially readable edition leaves this product incomplete."""
    from . import business_balances, business_deposits, delo_balance

    offers = []
    delo_books = []
    schedules = []
    pages = []
    wb_docs = []
    tax_pages = []
    tax_registers = []
    tax_collections = []
    moneyboxes = []
    contracts = []
    wb_rates = []
    issues = []
    for m in materials:
        key = m.item["hash"]
        try:
            if (
                m.bank == "sber"
                and m.kind == "page"
                and m.url.rstrip("/") == business_balances.MONEYBOX
                and m.item["active"]
            ):
                moneyboxes.append(m)
                continue
            if m.bank == "tbank" and m.url == business_deposits.BUSINESS:
                if m.item["active"]:
                    contracts.append(m)
                continue
            if m.bank == "delo" and m.kind == "book" and "savings" in m.topics:
                delo_books.append(m)
                continue
            if m.bank == "ubrr" and m.item.get("active") and "savings" in m.topics:
                if m.kind == "book" and m.url in business_balances.UBRR:
                    schedules.append(m)
                elif (
                    m.kind == "page"
                    and m.url.rstrip("/") == business_balances.UBRR_SOURCE
                ):
                    pages.append(m)
                continue
            if (
                m.kind == "page"
                and m.bank in business_balances.PAGES
                and m.url.rstrip("/") == business_balances.PAGES[m.bank]
            ):
                offers.append(business_balances.reserve(m))
                continue
            if (
                m.kind == "book"
                and m.bank == "tbank"
                and m.url in business_deposits.SHAPES
            ):
                offers.extend(business_deposits.extract(m))
            elif m.kind == "book" and m.bank == "wb":
                if key in {OVERNIGHT, CLASSIC}:
                    wb_docs.append(m)
                elif data := wb_rate_sheet(m):
                    wb_rates.append((m, data))
                elif "product-percent-rates-for-business-deposits" in m.url:
                    issues.append(m)
            elif m.kind == "book" and m.bank == "sber" and key == SBER:
                offers.append(sber(m))
            elif m.kind == "book" and m.bank == "bspb" and key == BSPB:
                offers.append(bspb(m))
            elif m.bank == "bspb" and "tax" in m.topics and m.item["active"]:
                if m.kind == "page" and m.url == bspb_rules.REGISTER:
                    tax_registers.append(m)
                elif m.kind == "book" and m.url == bspb_rules.RULES:
                    tax_collections.append(m)
                elif m.kind == "page" and m.url == bspb_rules.SERVICE:
                    tax_pages.append(m)
            elif (
                m.kind == "page"
                and m.bank == "modul"
                and m.url.rstrip("/") == "https://sup.modulbank.ru/deposit"
                and "deposit" in m.topics
            ):
                offers.extend(modul(m))
            elif m.kind == "page" and m.bank == "vtb" and "savings" in m.topics:
                offers.append(vtb_example(m))
        except (ValueError, KeyError, ArithmeticError):
            issues.append(m)
    if delo_books:
        scoped, problems = delo_balance.series(delo_books)
        offers.extend(scoped)
        issues.extend(problems)
    if len(contracts) > 1:
        issues.extend(contracts)
    if len(contracts) == 1:
        agreement = contracts[0]
        for i, offer in enumerate(offers):
            if offer.bank != "tbank" or offer.product != "overnight":
                continue
            if not all(
                src.reading_status(now) == "read" for src in (*offer.sources, agreement)
            ):
                continue
            try:
                offers[i] = business_deposits.add_business_day(offer, agreement)
            except (ValueError, KeyError, ArithmeticError):
                issues.append(agreement)
                break
    if schedules:
        try:
            offers.append(business_balances.ubrr(pages, schedules))
        except (ValueError, KeyError, ArithmeticError):
            issues.extend(schedules)
    for doc in wb_docs:
        for rate in wb_rates:
            try:
                if offer := wb_offer(doc, rate):
                    offers.append(offer)
            except (ValueError, KeyError, ArithmeticError):
                issues.append(doc)
    if len(moneyboxes) == 1:
        page = moneyboxes[0]
        current = [
            i
            for i, o in enumerate(offers)
            if o.code == "sber-demand" and o.sources[0].item["active"]
        ]
        if len(current) == 1:
            i = current[0]
            book = offers[i]
            if business_balances.current_pair(book, page, now):
                difference = business_balances.balance_difference(book, page)
                if difference:
                    offers[i] = replace(book, balance_difference=difference)
                if "tax" in page.topics and "tax" in book.sources[0].topics:
                    try:
                        offers.append(business_balances.sber_reserve(offers[i], page))
                    except (ValueError, KeyError, ArithmeticError):
                        issues.append(page)
    for i, o in enumerate(tuple(offers)):
        if o.code != "bspb-tax" or not o.sources[0].item["active"]:
            continue
        procedure = bspb_rules.attach(o, tax_registers, tax_collections, now)
        offers[i] = procedure
        if len(tax_pages) == 1:
            try:
                joined = with_bspb_grid(procedure, tax_pages[0], now)
                if joined.rate_seen:
                    offers.append(joined)
            except (ValueError, KeyError, ArithmeticError):
                issues.append(tax_pages[0])
    bounded = []
    for o in offers:
        try:
            bounded.append(o.observed_window(now))
        except (KeyError, TypeError, ValueError, OverflowError):
            for material in o.sources:
                if not any(material is item for item in issues):
                    issues.append(material)
    return bounded, issues


def edition_count(offers):
    identities = set()
    for offer in offers:
        sources = offer.sources
        if (
            offer.code == "bspb-tax"
            and offer.rate_seen
            and sources[-1].url == bspb_rules.SERVICE
        ):
            sources = sources[:-1]
        identities.add((offer.code, tuple(m.item["hash"] for m in sources)))
    return len(identities)


def group_offers(offers):
    grouped = defaultdict(list)
    for offer in offers:
        grouped[offer.code].append(offer)
    return grouped


def choose(versions, dt):
    # A special rate publication overrides a general table only inside its window.
    pool = [choice for o in versions if (choice := o.for_day(dt))]
    if not pool:
        return None, False
    # A grid first observed later must never leak into a historical
    # projection. When present, it extends the same appendix, not a
    # competing contract. Keep genuinely competing appendices visible.
    extended = {o.sources[0].item["id"] for o in pool if o.rate_seen}
    if extended:
        pool = [
            o for o in pool if o.rate_seen or o.sources[0].item["id"] not in extended
        ]
    current = [o for o in pool if all(m.item["active"] for m in o.sources)]
    pool = current or pool
    priority = max((bool(o.end), o.start or date.min) for o in pool)
    matches = {o.key: o for o in pool if (bool(o.end), o.start or date.min) == priority}
    return next(iter(matches.values())), len(matches) > 1


def points(versions):
    dates = {v.start for v in versions if v.start}
    dates.update(v.end + DAY for v in versions if v.end)
    for dt in sorted(dates):
        val, conflict = choose(versions, dt)
        if val:
            yield dt, val, conflict


def conflicts(offer, issues):
    return any(
        m.bank == offer.bank
        and m.kind == "book"
        and m.item["active"]
        and offer.product in m.topics
        for m in issues
    )


def current_facts(offers, issues, now):
    for versions in group_offers(offers).values():
        offer, conflict = choose(versions, now.date())
        if not offer or conflict or conflicts(offer, issues):
            continue
        if offer.quality(now)[0] == "verified":
            yield dict(
                bank=offer.bank,
                product=offer.product,
                verified=True,
                comparable=True,
                title=offer.title,
                proof=offer.proof,
            )
