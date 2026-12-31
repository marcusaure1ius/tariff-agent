"""Narrow, current questions about the Ozon business rate book."""

import re

from . import ozon_selection
from .source_map import OZON_BOOK

OUTSIDE = re.compile(
    r"акци|промо|нерезидент|повышенн|приветственн|бонус|физлиц|физическ|частн\w* (?:лиц|клиент)|"
    r"личн\w* (?:вклад|счет)|для населения|для граждан|\bb2c\b|индивидуальн\w+ ставк|"
    r"прибыл|заработа|рассчит|рассчита|сколько получ|рейтинг|пополн|снят|частичн|"
    r"капитализац|эффективн|выгод|начисл|доход|запланир|на следующ"
)
LIMIT = "В сборнике есть базовые условия для бизнеса в рублях. Для этого вопроса нужны отдельные правила банка."
TERM = "Укажите один точный срок в днях, например «депозит на 30 дней». Можно добавить сумму в рублях."
CAUTION = "Условия акции могут отличаться. Доход по этой таблице не рассчитываем."


def deposit_request(q):
    return bool(
        re.search(
            r"ставк|процент|годов|минимальн|минимум|досрочн|услови|опци|срок|\d+\s*(?:дн|день|сут)",
            q,
        )
        and not re.search(r"сравн|лучше|следить|кажд|по пятниц|регулярн|напомни", q)
    )


def description(row):
    return (
        f"Срок {row['first']}–{row['last']} дн. "
        f"Без опции досрочного закрытия · {row['standard']}% годовых. "
        f"С опцией · {row['withOption']}% годовых."
    )


def line(notice):
    selection = notice.get("bandSelection", {})
    if "index" not in selection:
        return selection.get("note")
    return description(notice["termBands"][selection["index"]])


def deposit(q, notice, parse):
    if notice.get("program") != "ozon-deposit" or OUTSIDE.search(q):
        return LIMIT, None
    if re.search(
        r"при досрочн|досрочно (?:закро|расторг|верн|сним)|закро\w* досрочно|раньше срока",
        q,
    ):
        if re.search(r"\d|опци|частичн", q):
            return (
                "Уточните, хотите ли вы подключить опцию или уже собираетесь закрыть депозит до конца срока.",
                None,
            )
        return (
            "Озон Банк. При фактическом досрочном закрытии депозита для бизнеса в рублях "
            f"в таблице указано {notice['onClosure']}% годовых. "
            "Для подключения опции есть отдельная шкала по сроку. Проверьте право на возврат по договору.",
            OZON_BOOK,
        )
    if re.search(r"минимальн\w+ сумм|минимум|от какой суммы", q) and not re.search(
        r"\d|ставк|процент|срок", q
    ):
        return (
            "Озон Банк. Минимальная сумма депозита для бизнеса по четырём пакетам · 1 000 ₽.",
            OZON_BOOK,
        )
    days, amount, error = parse(q, TERM)
    if error:
        return error, None
    selected = ozon_selection.band(notice, days, amount)
    if "index" not in selected:
        return selected["note"], OZON_BOOK
    row = notice["termBands"][selected["index"]]
    return (
        "Озон Банк. Депозит для бизнеса от 1 000 ₽. "
        + description(row)
        + " Фактическое досрочное закрытие указано отдельной строкой. "
        + CAUTION,
        OZON_BOOK,
    )


def account(q, notice):
    if (
        notice.get("program") != "ozon-savings"
        or OUTSIDE.search(q)
        or re.search(
            r"поступлен|перевод|лимит|остат\w* на |минимальн|превышен|\d|[€$¥]|дирхам|рупи|белорусск",
            q,
        )
    ):
        return LIMIT, []
    text = (
        notice["summary"]
        + " Ставка в приложении банка может учитывать капитализацию. "
        + CAUTION
    )
    return text, proof(notice, 14)


def proof(notice, page):
    evidence = notice["proof"]
    return sorted(evidence, key=lambda x: x["loc"] != f"Стр. {page}")
