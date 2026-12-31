"""Read confirmed Raiffeisen transfer bands from a specific, recently observed book."""

import re
from datetime import datetime

from . import (
    city_packages,
    fee_watch,
    placement_data,
    progressive_changes,
    regions,
    roster,
    site_answers,
    site_history,
    sources,
    store,
)

BANK = "raif"
URL = sources.DIRECT[BANK]
PRICE = re.compile(
    r"\b(?:комисси|стоимост|тариф|процент|ставк|диапазон|ступен|шкал|лимит|сколько|бер[уе]т|платить|стоит)"
)
SKIP = re.compile(
    r"://|\b(?:сайт|страниц|новост|анонс|пресс|заявк|опубликов|акци[яи]|обзор|рынок|market|истори|архив|динамик|измен|обнов|поменя|подорож|подешев|тренд|произошл|провер|сбо|ошиб|проблем|источник|доступ|работа|загруз|скача|оптимал|портрет|рейтинг|рекоменд|депозит|овернайт|копилк|накопительн|ипотек|кредит|подписк|сравн\w* банк|между банк)"
)
UNSAFE = re.compile(
    r"\b(?:итого|итогов|общую комисси|заплачу|к оплате|потрачу|спишут|обойд[еу]тся|одн\w* платеж|за платеж|за операци|за один|разов|остатк|средн\w+ ставк|эффективн|посчита|рассчита|себе|по зарплат|зарплат|сбп|по карт|вывод|сняти|наличн|внесени|эквайринг|за границ|иностра|самозаня|нерезидент)"
)
DATE = re.compile(
    r"\b(?:20\d\d|вчера|завтра|год[уа]?|раньше|позже|прошл\w*|будущ\w*|январ\w*|феврал\w*|март\w*|апрел\w*|ма[йяе]|ию[нл]\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)\b|\d{1,2}[./-]\d{1,2}(?:[./-]\d{2,4})?\b"
)
INTENT = re.compile(
    r"\b(?:сообщ|следи|уведом|отслеж|скажи,? если|предупред|оповест|монитор|извест|сигнал)"
)
VOLUME = "Уточните диапазон, например «в диапазоне для 800 000 ₽ в месяц». Нужен один месячный объём в целых рублях."
fmt = progressive_changes.format_number


def wants(text, banks):
    q = site_history.normalized(text)
    return bool(
        banks == [BANK]
        and not SKIP.search(q)
        and PRICE.search(q)
        and re.search(fee_watch.PATTERNS["person"], q)
    )


def interval(tier):
    low, high = tier["lower"], tier["upper"]
    if not low:
        return f"до {fmt(high)} ₽"
    if high is None:
        return f"свыше {fmt(low)} ₽"
    return f"свыше {fmt(low)} до {fmt(high)} ₽"


def message(text):
    return dict(transferLookup=True, transferBank=BANK, text=text, refs=[])


def checked_at(index, doc, now):
    """Reject renewed files with other bytes, even when the URL and title match."""
    if (
        not doc
        or doc.get("bank") != BANK
        or doc.get("url") != URL
        or doc.get("kind") != "pdf"
        or doc.get("duplicateOf")
    ):
        return None
    visit = index.get((BANK, roster.key(dict(url=URL))), {})
    book = placement_data.Material(BANK, ("rko",), "book", doc, visit)
    if (
        not doc.get("hash")
        or not isinstance(doc.get("capture"), dict)
        or doc["capture"].get("revision") != book.revision
        or visit.get("_edition") != book.revision
        or not book.current_at(URL, now)
    ):
        return None
    return placement_data.stamp(visit["at"]).astimezone(store.TZ)


def eligible_rows(state, rows, now):
    """A stale or superseded book cannot move an observed monthly threshold."""
    try:
        index = placement_data.attempts(state, {BANK})
        valid = {
            (doc["id"], doc["hash"])
            for doc in state.get("docs", [])
            if doc.get("bank") == BANK and checked_at(index, doc, now)
        }
    except (TypeError, ValueError, KeyError, OverflowError):
        valid = set()
    return [
        row
        if row.get("service") != "person"
        or (row.get("doc"), row.get("digest")) in valid
        else dict(row, warning={"status": "unverified"})
        for row in rows
    ]


def proposal(question, bound, spec, row, area, segment):
    if not bound or not spec.monthly_rub or not INTENT.search(question):
        return None
    if bound["fee"].service != "person" or bound["fee"].monthly_rub != spec.monthly_rub:
        return None
    direction = "выше" if bound["kind"] == "fee_above" else "ниже"
    limit = fmt(bound["threshold"])
    plan = row["plan"]
    return dict(
        title=f"{sources.BANKS[BANK][0]} · {area} · {plan} · ставка {direction} {limit} %",
        goal=f"Сообщи, если в городе {area} по пакету «{plan}» Райффайзенбанка ставка за переводы физлицам в диапазоне для {fmt(spec.monthly_rub)} ₽ в месяц станет {direction} {limit} %.",
        banks=[BANK],
        products=["rko"],
        sources=["rates"],
        area=area,
        segment=segment,
        when=dict(kind="event", interval=60),
        condition=dict(
            kind=bound["kind"],
            threshold=format(bound["threshold"], "f"),
            fee=spec.model_dump(),
        ),
    )


def answer(state, text, banks_for, now=None):
    now = (now or datetime.now(store.TZ)).astimezone(store.TZ)
    q = site_history.normalized(text)
    if not wants(q, banks_for(q, sources.BANKS)):
        return message("Укажите Райффайзенбанк и перевод физическому лицу.")
    if UNSAFE.search(q):
        return message(
            "Можно сверить ставку на часть суммы переводов физлицам. Для расчёта всех расходов нужны состав операций за месяц, условия договора и исключения из оборота."
        )
    places = regions.question_areas(text, state)
    if len(places) != 1 or regions.NATIONAL in places:
        return message(
            "Укажите один город обслуживания, например Казань. Условия зависят от региона."
        )
    area = next(iter(places))
    segment = (
        "ИП"
        if re.search(r"\bип\b", q)
        else "ЮЛ"
        if re.search(r"\b(?:юл|ооо)\b", q)
        else ""
    )
    if segment == "ИП" and re.search(r"\b(?:юл|ооо)\b", q):
        return message("Укажите один сегмент или уберите ограничение по сегменту.")
    try:
        plan = site_answers.filter_plan(q, BANK, banks_for)
    except site_answers.Clarify:
        return message(
            "Укажите один пакет из сборника или уберите название для сравнения. Доступны «Максимум», «Оптимум» и «Суперноль»."
        )
    bound = fee_watch.parse(q, text) if INTENT.search(q) else None
    clean = fee_watch.BOUND.sub(" ", q) if bound else q
    rest = fee_watch.MONTHLY.sub(" ", clean)
    if DATE.search(rest):
        return message(
            "Для проверки шкалы на конкретную дату откройте матрицу. Здесь доступна последняя проверенная редакция на сегодня."
        )
    raw = fee_watch.selection(q, "person", plan)
    if re.search(r"\d|%|миллион|тысяч|\bмлн|\bтыс\b", rest) or (
        not raw and not fee_watch.MONEY.search(q) and "для " in q and "сумм" in q
    ):
        return message(VOLUME)
    if raw is None and fee_watch.MONEY.search(q):
        return message(VOLUME)
    amount = raw.monthly_rub if raw else None
    if INTENT.search(q) and (
        not amount
        or not plan
        or not bound
        or re.search(r"\b(?:кажд|утр|вечер|будн|пятниц|ежеднев)", rest)
    ):
        return message(
            "Для наблюдения за одной ступенью укажите пакет, город, месячный объём и порог в процентах. Расписание можно настроить в личном задании."
        )
    as_of = now.date()
    rows = store.active_rows(state, as_of.isoformat(), region=area, segment=segment)
    groups = {}
    for r in rows:
        if (
            r.get("bank") == BANK
            and r.get("service") == "person"
            and r.get("region") == area
            and (not plan or r.get("plan") == plan)
        ):
            groups.setdefault(r.get("plan"), []).append(r)
    docs = {d["id"]: d for d in state.get("docs", []) if d.get("bank") == BANK}
    try:
        index = placement_data.attempts(state, {BANK})
    except (TypeError, ValueError, KeyError, OverflowError):
        index = {}
    lines, refs, scales = [], [], []
    watch = None
    expected = [plan] if plan else city_packages.LABELS
    for key in expected:
        cases = groups.get(key, [])
        if len(cases) != 1:
            continue
        row = cases[0]
        doc = docs.get(row.get("doc"))
        spec = fee_watch.Selection(service="person", plan=key, monthly_rub=amount or 1)
        band = fee_watch.marginal(row, spec, as_of)
        if band is None or not doc or row["digest"] != doc.get("hash"):
            continue
        try:
            checked = checked_at(index, doc, now)
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        if checked is None:
            continue
        stamp = checked.strftime("%d.%m.%Y %H:%M")
        if not refs:
            day = as_of.strftime("%d.%m.%Y")
            lines.append(
                f"{sources.BANKS[BANK][0]} · {area} · на {day}. Сборник проверен {stamp} МСК."
            )
            refs.append(
                dict(
                    n=1,
                    bank=BANK,
                    title="Тарифный сборник",
                    loc=row["loc"],
                    date=row["start"],
                    url=URL,
                    fragments=[
                        dict(loc=item["loc"], text=item["quote"])
                        for item in (
                            row,
                            *row.get("supplements", []),
                            *row.get("footnotes", []),
                        )
                        if item.get("quote") and item.get("loc")
                    ],
                )
            )
        elif (
            row["loc"] != refs[0]["loc"]
            or row["start"] != refs[0]["date"]
            or not any(row["quote"] == s["text"] for s in refs[0]["fragments"])
        ):
            return message(
                "Не удалось подтвердить пакеты по одному разделу сборника. Укажите точное название пакета."
            )
        if amount:
            lines.append(
                f"«{key}» · {fmt(band['percent'])} % в диапазоне для {fmt(amount)} ₽ в месяц [1]."
            )
            watch = proposal(q, bound, spec, row, area, segment)
        else:
            lines.append(
                f"«{key}» · без комиссии до {fmt(band['upper'])} ₽ включительно за месяц [1]."
            )
        scales.append(
            dict(
                plan=key,
                tiers=row["tiers"],
                monthly=amount,
                clause=row["clause"],
                activeLower=band["lower"] if amount else None,
            )
        )
    if not scales:
        if not groups:
            return message(
                f"В городе {area} нет подтверждённой шкалы для выбранных условий. Проверьте пакет и город обслуживания в матрице."
            )
        return message(
            "Сверить шкалу не удалось. Нужны проверенные диапазоны и успешное получение той же редакции сборника за последние сутки. Откройте источники банка."
        )
    if len(scales) < len(expected):
        lines.append("Подтвердить удалось только часть пакетов.")
    lines.append(
        "Процент действует только на часть суммы в каждой ступени. Учитываются предыдущие переводы за календарный месяц. Общий предел комиссии по этому пункту составляет 3 млн ₽ в месяц [1]."
    )
    lines.append(
        "Условия для ИП и юридических лиц с договором с 06.04.2022, кроме кредитных организаций. Для СБП действуют особые сроки учёта. Зарплатные и некоторые другие выплаты исключены [1]."
    )
    return dict(
        message("\n".join(lines)),
        refs=refs,
        transferScales=scales,
        watch=watch,
        incomplete=len(scales) < len(expected),
    )
