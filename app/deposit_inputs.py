"""Exact amount and maturity tokens shared by public lookups and watches."""

import re
from decimal import Decimal

DAYS = re.compile(
    r"(?<![\d,.-])\b(\d{1,3}|один|одни)\s*(?:день|дня|дней|дн\.?|суток|сутки)(?!\w)"
)
RUB = re.compile(
    r"(?<![\d,.-])\b(\d{1,3}(?: \d{3})+|\d{1,12})([.,]\d{1,2})?\s*"
    r"(?:(млн|миллион(?:а|ов)?|тыс\.?|тысяч(?:а|и)?|млрд|миллиард(?:а|ов)?)"
    r"\s*(?:₽|руб(?:\.|лей|ля|ль)?|rub)?|₽|руб(?:\.|лей|ля|ль)?|rub)(?!\w)"
)


def rubles(match):
    value, tail, unit = match.groups()
    unit = unit or ""
    scale = (
        10**9
        if unit.startswith(("млрд", "миллиард"))
        else 10**6
        if unit.startswith(("млн", "миллион"))
        else 1000
        if unit
        else 1
    )
    return Decimal(value.replace(" ", "") + (tail or "").replace(",", ".")) * scale
