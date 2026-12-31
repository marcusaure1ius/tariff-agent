"""Interpret a question about observed website edits, not tariff validity."""

import re
from datetime import date, datetime, time, timedelta

from . import regions, sources, store, terms, ubrr_history
from .deposit_inputs import RUB

DATE = (
    r"(?:20\d\d-\d\d-\d\d|\d{1,2}\.\d{1,2}\.20\d\d|\d{1,2}\s+(?:"
    + "|".join(terms.MONTHS)
    + r")\s+20\d\d)"
)
DAY = re.compile(r"(?<![\d.])" + DATE + r"(?!\d)")
RANGE = re.compile(
    r"(?<![\d.])(" + DATE + r")\s*(?:по|до|[–—-])\s*(" + DATE + r")(?!\d)"
)
HINT = "Уточните дату наблюдения или укажите период, например «с 01.12.2026 по 15.12.2026»."
QUOTED = re.compile(r'[«"„“]([^»"”\n]{2,150})[»"”]')


class Clarify(ValueError):
    pass


def interval(text, now, *, cash=False):
    """Return half-open instants in Moscow time, and spell out the selection."""
    q = " ".join(QUOTED.sub(" ", text.casefold().replace("ё", "е")).split())
    if cash:
        q = RUB.sub(" ", q)
    today = now.astimezone(store.TZ).date()
    days = list(DAY.finditer(q))
    relative = list(
        re.finditer(
            r"\b(позавчера|вчера|сегодня|за (?:последн\w+ )?(?:неделю|сутки|\d{1,4} (?:день|дня|дней|суток)))\b",
            q,
        )
    )
    if len(relative) > 1 or (relative and days):
        raise Clarify(HINT)
    if relative:
        term = relative[0].group()
        if term in ("позавчера", "вчера", "сегодня"):
            start = end = today - timedelta(
                days={"позавчера": 2, "вчера": 1, "сегодня": 0}[term]
            )
            if re.search(r"\b(?:со|с) $", q[: relative[0].start()]):
                end = today
        elif term.endswith("сутки"):
            return (
                int(now.timestamp()) - 86400,
                int(now.timestamp()) + 1,
                "За последние 24 часа.",
            )
        else:
            days_back = (
                7 if term.endswith("неделю") else int(re.search(r"\d+", term)[0])
            )
            if not 1 <= days_back <= 3660:
                raise Clarify(HINT)
            end = today
            start = today - timedelta(days=days_back - 1)
    elif days:
        try:
            start = date.fromisoformat(terms.parse_day(days[0][0]))
            if len(days) == 2 and RANGE.search(q):
                end = date.fromisoformat(terms.parse_day(days[1][0]))
            elif len(days) == 1:
                prefix = q[: days[0].start()]
                if re.search(r"\b(?:по|до|после|между) $", prefix):
                    raise Clarify(HINT)
                end = today if re.search(r"\b(?:с|со|начиная с) $", prefix) else start
            else:
                raise Clarify(HINT)
        except (ValueError, IndexError):
            raise Clarify(HINT) from None
    elif re.search(
        r"\b(?:(?:в|за|с) (?:январ|феврал|март|апрел|ма[ейя]|июн|июл|август|сентябр|октябр|ноябр|декабр)|"
        r"за (?:прошл\w+ |последн\w+ )?(?:месяц|год|квартал|день|недел\w*|\d+ дн\w*)|"
        r"\d{1,2} (?:январ|феврал|март|апрел|мая|июн|июл|август|сентябр|октябр|ноябр|декабр)|"
        r"20\d\d\b|\d{1,2}\.\d{1,2}(?![\d%]))",
        q,
    ):
        raise Clarify(HINT)
    else:
        return None, None, ""
    if end < start or end > today:
        raise Clarify(HINT)

    def midnight(value):
        return int(datetime.combine(value, time.min, store.TZ).timestamp())

    period = (
        f"{start:%d.%m.%Y}" if start == end else f"{start:%d.%m.%Y} — {end:%d.%m.%Y}"
    )
    return (
        midnight(start),
        midnight(end + timedelta(days=1)),
        f"Наблюдения за {period} по Москве.",
    )


def term_filter(question, phrase):
    """Keep the requested deposit duration distinct from the observation period."""
    if phrase and phrase.casefold() not in ("универсальный", "универсальный+"):
        return phrase
    found = re.findall(
        r"\b(?:на(?: срок)?|сроком|срок)\s+(\d+)\s*(?:день|дня|дней|дн|суток)\b",
        QUOTED.sub(" ", question),
        re.I,
    )
    names = set(re.findall(r"\bуниверсальный\+?(?![\w+])", question.casefold()))
    if len(names) > 1 or len(found) > 1:
        raise Clarify("Укажите один депозит и один срок в днях.")
    plan = phrase or next(iter(names), "").capitalize()
    if not found:
        return plan
    if len(found[0]) > 3 or not 1 <= int(found[0]) <= 365:
        raise Clarify("В таблице Точки нужен срок от 1 до 365 дней.")
    days = int(found[0])
    return f"{plan} на {days} дн.".strip()


def amount_filter(question, phrase):
    """The observation window is never a deposit duration or a rouble amount."""
    if phrase and not re.fullmatch(r"ай[ -]?депозит(?:е|у|а|ом)?", phrase.casefold()):
        return phrase
    text = " ".join(question.casefold().replace("ё", "е").split())
    text = DAY.sub(" ", text)
    text = re.sub(
        r"\bза (?:последн\w+ )?(?:неделю|сутки|\d{1,4} (?:день|дня|дней|суток))\b",
        " ",
        text,
    )
    try:
        days, amount, _ = ubrr_history.dimensions(text)
    except ValueError:
        raise Clarify(
            "Для айДепозита укажите один срок от 1 до 180 дней и одну сумму от 100 тыс. ₽. Любое из двух полей можно опустить."
        ) from None
    if not amount and not days:
        return ubrr_history.PLAN if phrase or re.search(r"ай[ -]?депозит", text) else ""
    terms = [ubrr_history.PLAN]
    if amount:
        terms.append(
            f"{amount:,.2f}".replace(",", " ").removesuffix(".00").replace(".", ",")
            + " ₽"
        )
    if days:
        terms.append(f"на {days} дн.")
    return " ".join(terms)


def criteria(request, banks_for, banks):
    if request.independent:
        # A saved task's editor fields remain authoritative after a user edit.
        return request.area, request.segment, request.query
    areas = regions.question_areas(request.question, {})
    if not request.area and len(areas) > 1:
        raise Clarify("Уточните один регион для сравнения версий страниц.")
    matches = set(
        "ИП" if x.casefold() == "ип" else "ЮЛ"
        for x in re.findall(r"\b(?:ип|юл|ооо|юрлиц\w*)\b", request.question, re.I)
    )
    if not request.segment and len(matches) > 1:
        raise Clarify(
            "Уточните сегмент для сравнения страниц. Можно выбрать ИП или ЮЛ."
        )
    quotes = [
        phrase
        for phrase in QUOTED.findall(request.question)
        if not banks_for(phrase, banks)
    ]
    if not request.query and len(quotes) > 1:
        raise Clarify("Укажите одну фразу или название пакета для поиска на страницах.")
    return (
        request.area or next(iter(areas), ""),
        request.segment or next(iter(matches), ""),
        request.query or next(iter(quotes), ""),
    )


def watch(banks, product, area, segment, phrase):
    """Propose only a local, read-only task. A date in the question is historical."""
    if len(banks) > 20 or not set(banks) <= sources.BANKS.keys():
        return None
    if not banks or len(phrase) > 150 or len(area) > 90 or "\0" in phrase:
        return None
    description = (
        "Все банки"
        if len(banks) == len(sources.BANKS)
        else ", ".join(sources.BANKS[k][0] for k in banks)
    )
    scope = " · ".join(
        filter(
            None,
            [
                description,
                "РКО" if product == "rko" else sources.DIRECTIONS.get(product),
                area,
                segment,
            ],
        )
    )
    title = f"Изменения на сайтах · {scope}"
    if phrase:
        title += f" · «{phrase}»"
    return dict(
        title=title[:130],
        goal=f"Следи за изменениями на сайтах банков. {scope}.",
        sources=["sites"],
        banks=list(banks),
        products=[product] if product else [],
        query=phrase,
        area=area,
        segment=segment,
        when=dict(kind="event", interval=60),
        condition=dict(kind="changed"),
    )
