"""Convert explicitly named, one-off rouble cash flows into an editable tax task."""

import re
from decimal import Decimal

from .balance_inputs import SHARE
from .deposit_inputs import RUB, rubles


class Clarify(ValueError):
    """Only operator guidance may cross the API boundary."""


MOVES = {
    "opening": r"(?:(?:начальн\w*|стартов\w*) )?остат(?:ок|ка|ком)(?: на (?:расчетном )?счете)?|на (?:расчетном )?счете",
    "sales": r"выручк(?:а|и|у|е|ой)|(?:оплат\w*|поступлени\w*) от (?:покупател\w*|клиент\w*)",
    "own": r"собственн\w* средств\w*|перевод со своего счета",
    "credit": r"кредит(?:а|ом)?",
    "refund": r"возврат от поставщика",
    "interest": r"процент\w* по вкладу",
    "cash": r"внесение наличных|наличн(?:ые|ых)",
    "expense": r"расход(?:ы|а|ом)?|списание",
    "release": r"возврат из (?:резерва|копилки)",
}
REASON = re.compile(
    r"\b(?:" + "|".join(f"(?P<{k}>{v})" for k, v in MOVES.items()) + r")\b"
)
SCALE = re.compile(
    r"\b(?:дол[яюие]|отчислени[еяй]|отчисля\w*|откладыва\w*|отложи\w*|резервир\w*|резерв)\s*(?:(?:в размере|по)\s+)?(?:[—:=]\s*)?$"
)
INTERVAL = re.compile(
    r"\b(?:на|срок(?:ом)?(?: на)?|период(?:ом)?(?: на)?)\s+([1-9]\d{0,2})\s*(?:д(?:ень|ня|ней)|сут(?:ки|ок))\b"
)
SHIFT = re.compile(r"\bчерез ([1-9]\d{0,2}) (?:день|дня|дней)\s*[,—:]?\s*$")
CLOCK = re.compile(
    r"\bв (?:(?:[01]?\d|2[0-3]):[0-5]\d|(?:[01]?\d|2[0-3]) (?:утра|вечера|часа|часов))\b"
)
AMBIGUOUS = re.compile(
    r"[%₽\d$€¥]|около|примерно|диапазон|евро|юан|доллар|рубл|ставк|годовых|в день\b(?! (?:запуска|расчета))|"
    r"раз в |кажд\w* (?:рабоч\w* )?(?:поступлен|продаж)|\b(?:сначала|затем|потом|кроме|или|либо|минус|плюс|без|не|до|вчера|послезавтра)\b|"
    r"спустя|ранее|недел\w* спустя|месяц|квартал|второй день|следующ\w+ день|ежечасн|дважды|"
    r"налог\w* (?:режим|обязательств)|ндфл|ндс|\bусн\b|посчитай налог\b|сумм\w* налог[аи]\b|платеж\w* налог|сколько налог"
)
GUIDE = "Разделите начальный остаток, поступления и расходы. У каждой операции укажите вид и сумму в рублях. Для будущей операции напишите «через 3 дня расход 5 000 ₽» или заполните редактор."


def parse(q):
    """Keep individual movements distinct from the opening balance."""
    moves = list(REASON.finditer(q))
    if not moves or not any(m.lastgroup != "opening" for m in moves):
        return None
    amounts = list(RUB.finditer(q))
    if not amounts and not re.search(r"\d|₽|%", CLOCK.sub("", q)):
        return None
    if len(moves) != len(amounts) or len(moves) > 367:
        raise Clarify(GUIDE)
    shares = list(SHARE.finditer(q))
    ratio = shares[0] if len(shares) == 1 else None
    if not ratio or not SCALE.search(q[: ratio.start()]):
        raise Clarify(
            "Укажите одну долю отчислений для копилки, например «доля 6%». Ставка дохода и размер налога задаются отдельно."
        )
    share = Decimal(ratio[1] + (ratio[2] or "").replace(",", "."))
    if not 0 < share <= 100:
        raise Clarify(
            "Доля отчислений должна быть больше нуля и не может превышать 100%."
        )
    limits = list(INTERVAL.finditer(q))
    if len(limits) > 1:
        raise Clarify(GUIDE)
    days = int(limits[0][1]) if limits else 30
    opening = None
    flows = []
    spans = [ratio.span(), *(x.span() for x in limits)]
    for token, price in zip(moves, amounts, strict=True):
        gap = q[token.end() : price.start()].strip()
        if token.end() > price.start() or not re.fullmatch(
            r"(?:(?:в размере|на сумму|составит|равна?|составляет|на)\s*)?(?:[:=—])?",
            gap,
        ):
            raise Clarify(GUIDE)
        movement = token.lastgroup
        value = rubles(price)
        shift = SHIFT.search(q[: token.start()])
        offset = int(shift[1]) if shift else 0
        spans.append((shift.start() if shift else token.start(), price.end()))
        if movement == "opening":
            if opening is not None or offset:
                raise Clarify(GUIDE)
            opening = value
        elif not value or offset > days:
            raise Clarify(
                "Укажите положительные суммы и операции в пределах срока расчёта."
            )
        else:
            flows.append(dict(kind=movement, offset=offset, amount=value))
    residue = list(q)
    for lo, hi in spans:
        residue[lo:hi] = [" "] * (hi - lo)
    # Before the first amount a cadence can refer to the recurring job.
    # Immediately after a movement it could mean repeating that movement.
    if re.search(
        r"\bкажд\w* (?:рабоч\w+ )?(?:день|недел|сутк|утро)|в неделю|ежеднев|по будням|еженедел|по выходным|за день|раза\b|повторя",
        q[amounts[0].end() :],
    ):
        raise Clarify(
            "В расчёте нужны отдельные операции. Для регулярного задания укажите время проверки в начале фразы, затем перечислите поступления по дням."
        )
    extra = CLOCK.sub(" ", "".join(residue), count=1)
    if AMBIGUOUS.search(extra) or re.search(
        r"\bчерез\b|завтра|отрицательн|остат(?:ок|ка)|[-~±+<>≤≥]",
        re.sub(r"(?<=[а-я])-(?=[а-я])", " ", extra),
    ):
        raise Clarify(GUIDE)
    return dict(amount=opening or Decimal(0), share=share, days=days, tax_flows=flows)
