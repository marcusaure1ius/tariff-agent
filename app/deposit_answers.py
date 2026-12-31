"""Answer narrow questions from the same current, public evidence as the desk."""

import re
from datetime import datetime

from . import (
    ozon_answers,
    placement_data,
    placement_terms,
    placements,
    regions,
    store,
    territories,
)
from . import tochka_grid as grid
from . import ubrr_answers as ubrr
from .deposit_grid import PROMOTION as UBRR_PROMO
from .deposit_inputs import DAYS, RUB, rubles
from .raif_register import TIMES

OFFICE = re.compile(
    r"до скольк|до как[ио]|во скольк|когда|час(?:ов|а)?\b|время|при[её]м|срок\w* (?:подачи|приема|заяв)|дедлайн"
)
DEPOSIT = re.compile(r"депозит|вклад|универсальн|свои\s+в\s+прибыли")
EXCLUDE = re.compile(
    r"https?://|новост|market\s*watch|опублик|анонс|пресс[- ]релиз|измен|обнов|поменя|динамик|истори|"
    r"отслеж|следи\b|монитор|уведом|кажд\w+ (?:день|утро|недел)|по будням|"
    r"недоступ|ошибк|сбой|загруз|свежест|почему не|сборник|в документ|по договор|рынк|договорн|в договор|"
    r"расчетн\w+ счет|\bрко\b|копилк|накопительн|овернайт|авторазмещени|на ночь|кредит|подписк"
)
DATED = re.compile(
    r"вчера|завтра|прошл|раньше|будет|следующ|празднич|послезавтра|выходн|на дату|"
    r"\b(?:январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр|"
    r"понедельник|вторник|сред[ауе]|четверг|пятниц|суббот|воскресень)\w*\b"
)
PLAN = re.compile(r"\bуниверсальн(?:ый|ому|ого|ом|ым)(?:\s*(\+|плюс))?(?!\w)")
PERIOD = "Укажите один точный срок в днях, например «Универсальный+ на 30 дней»."
TODAY = "Эта таблица описывает текущие условия. Для другой даты нужна отдельная редакция банка."
ONE_CITY = "Укажите один город подачи заявки, например «в Иркутске». Город может отличаться от региона регистрации компании."


def normal(text):
    return " ".join(
        text.casefold()
        .replace("ё", "е")
        .translate(str.maketrans("–—‑−", "----"))
        .split()
    )


def intent(question, banks):
    """Distinguish a present lookup from alerts, official changes and market news."""
    q = normal(question)
    if len(banks) != 1 or not DEPOSIT.search(q) or EXCLUDE.search(q):
        return ""
    bank = banks[0]
    if bank == "ozon" and ozon_answers.deposit_request(q):
        return bank
    if bank == "ubrr" and (
        ubrr.PROMO.search(q)
        or ubrr.PLAN.search(q)
        or re.search(r"ставк|процент|годовых", q)
    ):
        return bank
    if (
        bank == "raif"
        and OFFICE.search(q)
        and re.search(r"заяв|подать|подат|принима|подач|оформ|размест", q)
    ):
        return bank
    if bank == "tochka" and (
        re.search(r"ставк|процент|универсальн|годовых", q) or DAYS.search(q)
    ):
        return bank
    return ""


def in_scope(state, bank, now):
    # Use the calculator's conflict and freshness rules. Never invent a
    # 30-day, ₽1m scenario when a user asks about a single table entry.
    evidence = placement_data.prepare(state, banks=[bank], product="deposit")
    offers, issues = placements.identify(evidence, now)
    facts = list(placement_terms.current_facts(offers, issues, now))
    data = placement_data.coverage(state, at=now, offers=facts, evidence=evidence)
    return next(
        p for p in data["items"] if p["bank"] == bank and p["product"] == "deposit"
    )


def cities(question, groups):
    found = {normal(x) for x in regions.question_areas(question, {})}
    for group in groups:
        for city in group["cities"]:
            # Exact aliases apply to this table only, not the tariff zone.
            variants = {normal(w) for w in territories.forms(city)}
            if city == "Череповец":
                variants.update(("череповце", "череповца"))
            if any(
                re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", question)
                for w in variants
            ):
                found.add(normal(city))
    return found


def office(q, notice):
    if re.search(r"\d|по москве|\bмск\b|поменять|изменени|отмен|расторг", q):
        return (
            "Уточните только город подачи новой заявки. Таблица показывает местное время банковского дня.",
            None,
        )
    groups = notice.get("submissionTimes")
    if not groups:
        return notice.get(
            "submissionNote"
        ) or "Проверенной таблицы времени подачи заявок пока нет.", None
    found = cities(q, groups)
    if len(found) != 1:
        return ONE_CITY, None
    match = [(city, g) for g in groups for city in g["cities"] if normal(city) in found]
    if len(match) != 1:
        return (
            "В таблице нет отдельного времени для указанного города или региона. Уточните срок в банке.",
            TIMES,
        )
    city, group = match[0]
    return (
        f"Райффайзенбанк · {city}. На бумаге до {group['paper']}, через Банк-Клиент до {group['digital']} по местному времени. "
        "Таблица относится к подаче заявки на депозит для исполнения текущим банковским днём. Уточните график праздничных дней и доступность услуги.",
        TIMES,
    )


def term_line(notice, index, plans, days=None):
    row = notice["termTable"][index]
    lines = []
    for name, key in [("Универсальный", "standard"), ("Универсальный+", "flexible")]:
        if plans and name not in plans:
            continue
        if value := row[key]:
            lines.append(f"«{name}» — {value} годовых")
        else:
            lines.append(f"«{name}» — на этот срок ставка не указана")
    band = "1 день"
    if row["start"] != row["end"]:
        band = f"{row['start']}–{row['end']} {placements.day_label(row['end'])}"
        if days:
            band = f"{days} {placements.day_label(days)} (интервал {band})"
    return f"Точка · {band}. " + ". ".join(lines) + "."


def inputs(q, period_hint):
    q = re.sub(r"\bна сутки\b", "на одни сутки", q)
    if len(matches := list(DAYS.finditer(q))) != 1 or re.search(
        r"недел|месяц|(?:на|за) год\b|(?:от|до|более|больше|меньше|менее|около|примерно|свыше|порядка|почти|между)\s+\d|(?:[<>≤≥~%-]|(?<![а-я])\+)\s*\d",
        q,
    ):
        return None, None, period_hint
    days = int(matches[0][1]) if matches[0][1].isdecimal() else 1
    other = DAYS.sub(" ", q)
    amounts = list(RUB.finditer(other))
    if len(amounts) > 1 or re.search(
        r"\d|минус|миллион|миллиард|тыс|млн|млрд|₽|%|половин|\b(?:полтора|дважды|двое|трое|сутки|суток|день|дня|дней)\b",
        RUB.sub(" ", other),
    ):
        return (
            None,
            None,
            "Укажите один срок в днях и, если нужна проверка суммы, одну сумму в рублях.",
        )
    amount = rubles(amounts[0]) if amounts else None
    return days, amount, None


def terms(q, notice, *, bank="tochka"):
    product = ubrr.subject(q) if bank == "ubrr" else ""
    if bank == "ubrr" and not product:
        return ubrr.OTHER, None
    if re.search(
        r"валют|доллар|евро|юан|тенге|фунт|дирхам|usd|eur|cny|kzt|gbp|aed|chf|inr|byn|cad|jpy|uah|драм|лир[аыу]|франк|рупи|гривн|белорусск|[$€¥£₹₸₺₴]",
        q,
    ):
        return (
            "Ставки в этой таблице относятся к рублям. Для другой валюты их применять нельзя.",
            None,
        )
    if bank == "ozon":
        return ozon_answers.deposit(q, notice, inputs)
    if product == "promo":
        return ubrr.campaign(q, notice)
    if re.search(
        r"досрочн|акци|промо|пополн|частичн|снят|изъят|капитализац|нерезидент|физлиц|физическ|частн\w+ лиц|частн\w+ клиент|личн\w+ вклад|безотзыв|индивидуальн\w+ ставк",
        q,
    ):
        if bank == "ubrr":
            return (
                "Таблица относится к обычному размещению средств бизнеса без пополнения и снятия. Для особых условий уточните ставку в банке.",
                None,
            )
        return (
            "В таблице приведены обычные условия при возврате в срок для ИП и компаний, которые являются резидентами РФ. Для особых условий нужен расчёт банка.",
            None,
        )
    if re.search(
        r"прибыл|доход|заработа|начисл|рассчита|рассчит|сколько получ|выгодн|рейтинг", q
    ):
        return (
            "По этой таблице нельзя подтвердить доход или место в рейтинге. Ставку нужно уточнить в заявке.",
            None,
        )
    days, amount, issue = inputs(q, ubrr.PERIOD if bank == "ubrr" else PERIOD)
    if issue:
        return issue, None
    if bank == "ubrr":
        return ubrr.quoted(notice, days, amount, placements.day_label(days))
    plans = {"Универсальный+" if m[1] else "Универсальный" for m in PLAN.finditer(q)}
    if re.search(r'«[^»]+»|"[^"]+"', q):
        for title in re.findall(r'[«"]([^»"]+)[»"]', q):
            if not PLAN.fullmatch(title.strip()) and not re.fullmatch(
                r"(?:банк )?точк[аеуи]", title.strip()
            ):
                return (
                    "Для этого названия нет проверенной строки. Укажите «Универсальный» или «Универсальный+».",
                    None,
                )
    choice = grid.choose(days, amount=amount)
    if choice["row"] is None:
        return choice["note"] + " " + notice["summary"], grid.URL
    line = term_line(notice, choice["row"], plans, days)
    return (
        line
        + " "
        + notice["summary"]
        + " Точную ставку банк покажет в заявке. В расчёт дохода и рейтинг эти значения не входят.",
        grid.URL,
    )


def answer(state, bank, question, now):
    q = normal(question)
    if bank not in ("raif", "tochka", "ubrr", "ozon") or intent(q, [bank]) != bank:
        return "Уточните банк, продукт и вопрос по условиям.", None
    if DATED.search(q):
        return TODAY, None
    row = in_scope(state, bank, now)
    notice = row.get("notice")
    if not notice:
        name = {
            "tochka": "Точки",
            "raif": "Райффайзенбанка",
            "ubrr": "УБРиР",
            "ozon": "Озон Банка",
        }[bank]
        return f"Сейчас нет проверенной таблицы {name} для этого вопроса. " + row[
            "reason"
        ], None
    text, url = office(q, notice) if bank == "raif" else terms(q, notice, bank=bank)
    if not url:
        return text, None
    proof = next(
        (p for p in notice["proof"] if p["url"] == url and p["bank"] == bank), None
    )
    if not proof:
        return "Не удалось сверить строку с документом банка.", None
    at = datetime.fromisoformat(proof["last"]).astimezone(store.TZ)
    if bank == "ozon":
        from .balance_answers import references

        refs = references(bank, "deposit", ozon_answers.proof(notice, 15), now)
        if len(refs) != 1 or refs[0]["url"] != url:
            return "Не удалось сверить диапазоны по оригиналу сборника.", None
        return text + f" Проверено {at:%d.%m.%Y в %H:%M} МСК.", refs[0]
    title = "Срок подачи заявки" if bank == "raif" else "Ставки по срокам депозита"
    if bank == "ubrr":
        title = (
            "Условия акции «Свои в прибыли»"
            if url == UBRR_PROMO
            else "айДепозит · ставки по суммам и срокам"
        )
    ref = dict(
        n=1,
        bank=bank,
        title=title,
        loc=proof["loc"],
        url=proof["url"],
        date=at.date().isoformat(),
    )
    if proof["kind"] == "page":
        ref["page"] = proof["id"]
    return text + f" Проверено {at:%d.%m.%Y в %H:%M} МСК.", ref


def scenario_line(notice):
    if notice.get("program") == "ozon-deposit":
        return ozon_answers.line(notice)
    if ubrr.scenario_proof(notice):
        return ubrr.line(notice["grid"], notice["selection"])
    if notice.get("program") != "tochka-universal" or not notice.get("termTable"):
        return None
    choice = notice["termSelection"]
    if choice["row"] is None:
        return choice["note"]
    return (
        term_line(notice, choice["row"], set())
        + " Ставку уточните в заявке. В рейтинге не участвует."
    )
