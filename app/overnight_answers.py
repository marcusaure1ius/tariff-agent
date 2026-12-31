"""Read the actual conditions for a one-bank overnight question.

A placement limit is distinct from a guaranteed return. Even if a number is
within a published band, neither account eligibility nor income follows.
"""

import re

from .balance_inputs import amount_label, numbers
from .deposit_inputs import DAYS
from .source_map import PLACEMENTS, TOCHKA_AUTO_RULES

TERM = re.compile(r"\b(?:авто[- ]?)?овернайт\w*\b|\bovernight\b")
INSTEAD = re.compile(
    r"://|www\.|сравн|сопостав|бенчмарк|разниц|конкурент|рынк|выгоднее|лучше|новост|market\s*watch|анонс|запустил|"
    r"опубликов|пресс-релиз|акци[ияю]|измен|поменя|истори|динамик|обнов|упал|вырос|"
    r"отслед|следи\b|монитор|уведом|предупре|сообщи|ежедневно|запланир|"
    r"кажд\w+ (?:день|утро|недел)|по будням|переведи|размести\b|оформи\b|открой\b|"
    r"\bрко\b|накопительн|копилк|кредит|срочн\w+ (?:вклад|депозит)|источник|"
    r"ошибк|почему не|недоступ|загруз|сбой|поиск|в документ|покажи (?:фрагмент|сборник)"
)
OTHER_DATE = re.compile(
    r"\b(?:будущ|следующ\w+ (?:недел|месяц|год)|послезавтра|позавчера|в понедельник|"
    r"во вторник|в среду|в четверг|в пятницу|в субботу|в воскресенье)\w*"
)
BAD_AMOUNT = "Укажите одну точную сумму в рублях. Срок можно задать в днях. Для сравнения нескольких вариантов откройте «Накопления»."
UNVERIFIED = "Сейчас недостаточно подтверждений для ответа об овернайте. Проверьте последнюю загрузку в разделе «Источники»."
MANUAL = re.compile(r"вручную|ручн\w+|без авто|неавтомат")
AUTO = re.compile(r"\bавто(?:[- ]?овернайт\w*|мат\w*|размещ\w*)?\b")


def matches(bank, q):
    return (
        bank in ("sber", "tochka", "bspb") and TERM.search(q) and not INSTEAD.search(q)
    )


def reference(bank, url):
    if bank == "bspb":
        from .bspb_rules import REGISTER

        return (
            "Реестр правил банка"
            if url == REGISTER
            else "Правила депозитных операций, приложение 9"
        )
    if bank == "sber":
        return "Срок и минимум для овернайта"
    if url == TOCHKA_AUTO_RULES:
        return "Правила авторазмещения, пункт 1.9"
    if url == PLACEMENTS["tochka"]["deposit"]:
        return "Вручную и автоматически"
    return "Условия автоовернайта"


def sber(notice, amount, days):
    parts = []
    if days is not None and days > 6:
        parts.append("Запрошенный срок выходит за пределы опубликованного диапазона.")
    lower = notice["minimumPrime"]
    upper = notice["minimumOther"]
    if amount is not None:
        if amount < lower:
            result = "меньше обоих минимумов"
        elif amount < upper:
            result = "достигает минимума только для платной подписки СберБизнес Прайм"
        elif amount > upper:
            result = "выше обоих минимумов"
        else:
            result = "точно на границе для клиентов без платной подписки. Уточните доступность у банка"
        parts.append(f"{amount_label(amount)} — {result}.")
    parts.append(notice["summary"])
    parts.append(
        notice["action"] if amount != upper else "Проверьте ставку на нужный срок."
    )
    return " ".join(parts), notice["proof"]


def tochka(q, notice, amount):
    proofs = notice["proof"]
    catalog = PLACEMENTS["tochka"]["deposit"]
    manual = [p for p in proofs if p["url"] == catalog and "вручную" in p["quote"]]
    if MANUAL.search(q) and AUTO.search(MANUAL.sub("", q)):
        return (
            "Уточните способ размещения в Точке. Вручную и автоматически действуют разные условия.",
            [],
        )
    if MANUAL.search(q):
        if len(manual) != 1:
            return (
                "Сейчас не удалось подтвердить условия ручного размещения в каталоге.",
                [],
            )
        detail = ""
        if amount is not None:
            detail = f" {amount_label(amount)} " + (
                "ниже минимума." if amount < 100_000 else "достигает минимума."
            )
        # In particular, never attach a page or quote with the automatic rate.
        return (
            "Для размещения вручную через интернет-банк минимум 100 000 ₽."
            + detail
            + " Ставку нужно проверить отдельно. Условия авторазмещения здесь не применяются.",
            manual,
        )
    if notice.get("discrepancy"):
        return notice["summary"] + " Уточните ставку в банке.", [
            p for p in proofs if p["kind"] == "page"
        ]
    if (
        not notice.get("originalChecked")
        or len(manual) != 1
        or {p["url"] for p in proofs}
        != {catalog, PLACEMENTS["tochka"]["overnight"], TOCHKA_AUTO_RULES}
        or not any(p.get("heading") == "Авторазмещение" for p in proofs)
    ):
        return (
            "Для автоовернайта нужны согласованные данные каталога, страницы продукта и правил авторазмещения.",
            [],
        )
    amount_text = ""
    if amount is not None:
        scope = (
            "ниже минимума"
            if amount < 3_000_000
            else "выше максимума"
            if amount > 1_000_000_000
            else "в пределах опубликованного диапазона"
        )
        amount_text = f" Для авторазмещения {amount_label(amount)} — {scope}. Сверьте свободный остаток."
    return (
        "Автоовернайт. "
        + notice["summary"]
        + amount_text
        + " Для юрлиц и ИП на тарифах «Развитие», «Корпоративный», «Селлер Про» или архивном «Всё и сразу». "
        + notice["action"],
        proofs,
    )


def bspb(q, notice):
    if MANUAL.search(q):
        return (
            "Приложение 9 описывает автоматическое размещение. Для ручного нужна отдельная проверка.",
            [],
        )
    if notice.get("program") != "bspb-overnight":
        return UNVERIFIED, []
    relevant = {
        "Соглашение": r"соглашен|кто|кого|доступ|огранич|подключ|счет",
        "Сумма": r"сумм|кратн|округл|остат|дол[яию]|сколько|лимит|миним|максим|₽|руб|млн",
        "Начало работы": r"подключ|заяв|когда|начал|запуск",
        "Ставка": r"процент|ставк|отрицат|доход|расчет",
        "Возврат": r"верн|возвр|выходн|праздни|выплат|нерабоч|срок",
    }
    lines = [
        c["text"] for c in notice["conditions"] if re.search(relevant[c["heading"]], q)
    ]
    return " ".join(
        ["Автоовернайт на один день.", notice["summary"], *lines, notice["action"]]
    ), notice["proof"]


def answer(q, bank, row):
    if OTHER_DATE.search(q):
        return (
            "Можно проверить текущие правила. Для другой даты нужна отдельная редакция.",
            [],
        )
    periods = list(DAYS.finditer(q))
    try:
        if len(periods) > 1 or re.search(
            r"\b(?:месяц|недел|часа?\b|лет\b)|\d+\s*[-–]\s*\d+", q
        ):
            return BAD_AMOUNT, []
        amount, share = numbers(DAYS.sub(" ", q).replace("b2b", " "))
        days = None
        if periods:
            value = periods[0][1]
            days = int(value) if value.isdigit() else 1
        if share is not None or days == 0:
            return BAD_AMOUNT, []
    except ValueError:
        return BAD_AMOUNT, []
    notice = row.get("notice")
    if not notice or not notice.get("proof"):
        if bank == "sber" and row.get("status") == "review":
            from .sber_overnight import PENDING

            return PENDING + " Откройте раздел с условиями банка.", []
        return UNVERIFIED, []
    if bank == "sber":
        if AUTO.search(q):
            return (
                "В источнике описан овернайт. Условия автоматического размещения требуют отдельной проверки.",
                [],
            )
        return sber(notice, amount, days)
    if days and days != 1:
        return "Здесь проверяются условия на один день. Уточните срок у банка.", []
    if bank == "bspb":
        return bspb(q, notice)
    return tochka(q, notice, amount)
