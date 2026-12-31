"""Exact rouble amounts and percentages for current account questions."""

import re
from decimal import Decimal

from .deposit_inputs import RUB, rubles

SHARE = re.compile(r"(?<![\d.,-])\b(0|[1-9]\d{0,2})(?:([,.]\d{1,6}))?\s*%(?!\w)")
APPROXIMATE = re.compile(
    r"(?:\b(?:от|до|больше|меньше|свыше|более|менее|порядка|минус|около|примерно|между|почти|максимум|минимум)\s+|[~<>≤≥+-]\s*)\d"
)


def amount_label(amount):
    return (
        f"{amount:,.2f}".replace(",", " ").removesuffix(".00").replace(".", ",") + " ₽"
    )


def percent(rate):
    return format(rate.normalize(), "f").replace(".", ",") + "%"


def numbers(q):
    amounts = list(RUB.finditer(q))
    shares = list(SHARE.finditer(q))
    residue = SHARE.sub(" ", RUB.sub(" ", q))
    # In «6% от 100 тыс. ₽» the preposition introduces the basis, not a range.
    exact = q
    if (
        len(amounts) == len(shares) == 1
        and q[shares[0].end() : amounts[0].start()].strip() == "от"
    ):
        exact = q[: shares[0].end()] + " " + q[amounts[0].start() :]
    if (
        len(amounts) > 1
        or len(shares) > 1
        or APPROXIMATE.search(exact)
        or re.search(r"\d|%|₽|млн|тыс|млрд|миллион|миллиард|тысяч", residue)
    ):
        raise ValueError
    amount = rubles(amounts[0]) if amounts else None
    if amount is not None and not 0 < amount <= Decimal("99999999999999.99"):
        raise ValueError
    share = None
    if shares:
        m = shares[0]
        share = Decimal(m[1] + (m[2] or "").replace(",", "."))
        if not 0 < share <= 100:
            raise ValueError
    return amount, share
