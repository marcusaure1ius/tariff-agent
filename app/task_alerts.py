"""Explicit single-bank conditions. Ambiguous instructions stay editable."""

import operator
import re

RANK_KINDS = {"rank", "rank_enter"}
RATE_KINDS = {"rate_above", "rate_below", "rate_at_least", "rate_at_most"}
METRICS = RANK_KINDS | RATE_KINDS
CROSSED = {
    "rank": operator.gt,
    "rank_enter": operator.le,
    "rate_above": operator.gt,
    "rate_below": operator.lt,
    "rate_at_least": operator.ge,
    "rate_at_most": operator.le,
}

# The bank before "если" can be the benchmark, and a second bank in the
# condition can make the request plural. Neither list order nor a default
# bank is evidence for which one the user wants to watch.
START = re.compile(
    r"\b(?:если|когда|как только|уведом\w*|сообщ\w*|следи|отслеживай)\b|(?<!\d)[.!?;]"
)
END = re.compile(r"[!?;]|\.(?!\d)")
TOP = re.compile(r"\b(?:топ[ -]?(\d{1,2})|тройк[иуе]|пятерк[иуе]|десятк[иуе])\b")
EXIT = re.compile(
    r"\b(?:выйдет из|выпадет из|покинет|перестанет входить в)(?: перв\w+)?\s*$"
)
ENTER = re.compile(r"\b(?:войдет|попадет|вернется|поднимется) в(?: перв\w+)?\s*$")
RATE = re.compile(
    r"\b(не )?(выше|ниже|превысит|превысят|превышает|меньше|больше|менее|более)"
    r"\s*(\d{1,5}(?:[.,]\d{1,4})?)\s*(?:%|процент(?:а|ов)?\b)"
)
OTHER_LIMIT = re.compile(r"\d\s*(?:%|процент(?:а|ов)?\b)")
NEGATIVE = re.compile(r"\b(?:не|ни|перестанет)\s+(?:\w+\s+){0,2}$")


def subject(text, match, banks, recognize):
    """Extract an unambiguous subject without collapsing the comparison set."""
    starts = list(START.finditer(text, 0, match.start()))
    left = starts[-1].end() if starts else 0
    end = END.search(text, match.end())
    clause = text[left : end.start() if end else len(text)]
    named = recognize(clause)
    if len(named) == 1:
        return named[0]
    if not named and len(banks) == 1:
        return banks[0]
    return None


def parse(text, banks, recognize, *, portfolio=False):
    ranks = list(TOP.finditer(text))
    rates = list(RATE.finditer(text))
    if len(ranks) + len(rates) != 1:
        return None
    match = (ranks or rates)[0]
    before = text[: match.start()]
    after = text[match.end() :]
    bank = subject(text, match, banks, recognize)
    if not bank or re.match(r"\s*(?:или|либо|включительно|и (?:более|менее))\b", after):
        return None
    if ranks:
        exiting = EXIT.search(before)
        action = exiting or ENTER.search(before)
        if not action or NEGATIVE.search(before[: action.start()]):
            return None
        threshold = (
            int(match[1])
            if match[1]
            else (
                5
                if match[0].startswith("пятерк")
                else 10
                if match[0].startswith("десятк")
                else 3
            )
        )
        # A single named target can be ranked against the market. Never
        # silently widen a specific list that cannot show the crossing.
        if not 1 <= threshold <= 19 or 1 < len(banks) <= threshold:
            return None
        return dict(
            kind="rank" if exiting else "rank_enter", bank=bank, threshold=threshold
        )
    if (
        portfolio
        or NEGATIVE.search(before)
        or OTHER_LIMIT.search(before)
        or OTHER_LIMIT.search(after)
    ):
        return None
    if re.search(r"\b(?:комисси\w*|плат\w*|дол[яи]|отчислени\w*)\s*$", before):
        return None
    below = match[2] in ("ниже", "меньше", "менее")
    if match[1]:
        kind = "rate_at_least" if below else "rate_at_most"
    else:
        kind = "rate_below" if below else "rate_above"
    return dict(kind=kind, threshold=match[3].replace(",", "."), bank=bank)
