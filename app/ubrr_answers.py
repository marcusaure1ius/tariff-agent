"""Display an unpriced УБРиР reference only with a complete amount/term table."""

import re

from . import deposit_grid as grid

PLAN = re.compile(r"\bай[ -]?депозит(?:а|е|у|ом)?\b")
PROMO = re.compile(r"\bсвои в прибыли\b")
PERIOD = (
    "Укажите точный срок айДепозита в днях и сумму, например «750 тыс. ₽ на 30 дней»."
)
EXAMPLE = (
    "Укажите одну сумму в рублях и один срок в днях, например «750 тыс. ₽ на 30 дней»."
)
CAUTION = "Это ориентир с сайта. Доход и дату возврата по нему не рассчитываем. Окончательную ставку уточните в договоре."
OTHER = "Уточните, о каком продукте УБРиР идёт речь. Для «айДепозита» нужны сумма и срок, у акции «Свои в прибыли» отдельные условия."


def subject(q):
    if re.search(r"«[^»]+»|\"[^\"]+\"", q):
        for name in re.findall(r'[«"]([^»"]+)[»"]', q):
            name = name.strip()
            if (
                not PLAN.fullmatch(name)
                and not PROMO.fullmatch(name)
                and name not in ("убрир", "банк убрир")
            ):
                return ""
    if bool(PROMO.search(q)) == bool(PLAN.search(q)):
        return ""
    if re.search(
        r"сравн|лучше|выгодн|альтернатив|классическ|универсальн|плюс\b|облигац|овердрафт|пенсион|розничн|правил.+друг",
        q,
    ):
        return ""
    return "promo" if PROMO.search(q) else "grid"


def campaign(q, notice):
    text = notice.get("campaign")
    if not text:
        return (
            "Не удалось подтвердить действующие условия «Свои в прибыли» по каталогу и правилам УБРиР. Проверьте редакцию и период акции.",
            None,
        )
    if re.search(
        r"\d|%|₽|тыс|млн|млрд|миллион|миллиард|посчита|доход|заработ|получу|рассчит|досрочн|пополн|снят|личн\w+ вклад|физ(?:ическ|лиц)",
        PROMO.sub("", q),
    ):
        return (
            "По правилам акции можно проверить сроки и условия участия. Для конкретной суммы, даты или расчёта нужна проверка банком.",
            None,
        )
    return (
        text + " Участие конкретного клиента банк проверяет отдельно.",
        grid.PROMOTION,
    )


def amount_label(amount):
    integer, fraction = f"{amount:,.2f}".replace(",", " ").split(".")
    return integer + ("," + fraction if fraction != "00" else "") + " ₽"


def line(table, selection):
    index = selection.get("row")
    if index is None:
        return selection["note"]
    r = table["rows"][index]
    band = (
        f"{r['start']}–{r['end']} дн."
        if r["start"] != r["end"]
        else f"{r['start']} дн."
    )

    def rate(col):
        return (
            f"{table['headers'][col].lower()} ₽ — "
            + format(r["values"][col], "f").replace(".", ",")
            + "% годовых"
        )

    if "adjacent" in selection:
        return (
            f"Срок {band} "
            + selection["note"]
            + " "
            + " и ".join(rate(i) for i in selection["adjacent"])
            + "."
        )
    return f"Срок {band} В таблице для суммы {rate(selection['column'])}."


def quoted(notice, days, amount, unit):
    if amount is None or amount > 99_999_999_999_999:
        return EXAMPLE, None
    table = notice.get("grid")
    if not table:
        return (
            "Подробную таблицу «айДепозита» сверить не удалось. Максимальная ставка из каталога не определяет ставку для вашей суммы.",
            None,
        )
    selection = grid.selection(table, amount, days)
    response = f"УБРиР · «айДепозит» · {amount_label(amount)} на {days} {unit}. "
    if "row" not in selection:
        return response + selection["note"], grid.DETAIL
    return response + line(table, selection) + " " + CAUTION, grid.DETAIL


def scenario_proof(notice):
    if not (
        notice.get("bank") == "ubrr" and notice.get("grid") and notice.get("selection")
    ):
        return None
    return next(
        (
            r
            for r in notice["proof"]
            if r.get("url") == grid.DETAIL
            and r.get("bank") == "ubrr"
            and r.get("kind") == "page"
        ),
        None,
    )
