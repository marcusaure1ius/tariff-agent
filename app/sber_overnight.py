"""Two sections of one public business catalogue. Only the overnight FAQ
states the minimum for the overnight. We can compare successive publications
when the short-term description corroborates the numbers, not eligibility.
"""

import re
from dataclasses import dataclass

from . import site_packages
from .source_map import PLACEMENTS

URL = PLACEMENTS["sber"]["overnight"]
TITLE = "Овернайт · минимум для размещения"
AMOUNT = r"((?:[1-9]\d{0,2}(?: \d{3}){1,3}|[1-9]\d{0,9}|[1-9]\d{0,3} (?:тыс\.|млн))) ₽"
FAQ = re.compile(
    r"^Открыть овернайт можно на срок от 1 до 6 дней\. Минимальная сумма:\n"
    + AMOUNT
    + r" — для клиентов СберБизнеса с любой платной подпиской СберБизнес Прайм,\n"
    + AMOUNT
    + r" — для всех остальных\.$",
    re.M | re.ASCII,
)
SHORT = re.compile(
    r"^1\. Без пополнения и досрочного отзыва\n"
    r"На срок от 7 до 1096 дней — без ограничения по сумме\.\n"
    r"На срок от 1 до 6 дней — на сумму от "
    + AMOUNT
    + " до "
    + AMOUNT
    + r" — с платной подпиской Бизнес Прайм; более "
    + AMOUNT
    + r" — с любым тарифом на обслуживание счёта\.$",
    re.M | re.ASCII,
)
HEADER = "Как открыть овернайт?\n"
TERM = "Овернайт — размещение денежных средств на срок от 1 до 6 дней или до следующего рабочего дня."
BASE = (500_000, 10_000_000)


def target(row):
    return (
        row.get("bank") == "sber"
        and row.get("url") == URL
        and not row.get("region")
        and not row.get("segment")
    )


def rubles(token):
    for end, scale in ((" млн", 1_000_000), (" тыс.", 1_000)):
        if token.endswith(end):
            return int(token.removesuffix(end)) * scale
    return int(token.replace(" ", ""))


def price(n):
    for scale, suffix in ((1_000_000, " млн"), (1_000, " тыс.")):
        if n % scale == 0:
            return f"{n // scale}{suffix} ₽"
    return f"{n:,} ₽".replace(",", " ")


@dataclass(frozen=True)
class Limits:
    prime: int
    other: int
    quotes: tuple[str, ...]

    @property
    def joint(self):
        return len(self.quotes) == 2

    def notice(self, page, site):
        summary = (
            f"От {price(self.prime)} с платной подпиской СберБизнес Прайм. "
            f"Для остальных клиентов от {price(self.other)}. Срок от 1 до 6 дней."
        )
        action = "Проверьте ставку на нужный срок и стоимость подписки."
        if self.joint:
            summary += (
                " В разделе о депозите без пополнения и досрочного отзыва "
                f"для любого тарифа указано «более {price(self.other)}»."
            )
            action = (
                f"Для суммы ровно {price(self.other)} без платной подписки уточните доступность у банка. "
                + action
            )
        return dict(
            title="Минимум зависит от подписки",
            summary=summary,
            action=action,
            proof=[page.evidence(site, q) for q in self.quotes],
            observed=page.last,
            checkThreshold=self.joint,
            minimumPrime=self.prime,
            minimumOther=self.other,
        )


def sections(text):
    if not isinstance(text, str) or not text or site_packages.OUTSIDE.search(text):
        return None, False
    faq = FAQ.search(text)
    if (
        not faq
        or text.count("Открыть овернайт можно") != 1
        or text.count("СберБизнес Прайм,") != 1
        or text.count("для всех остальных.") != 1
    ):
        return None, False
    values = tuple(map(rubles, faq.groups()))
    if not 0 < values[0] < values[1] <= 1_000_000_000:
        return None, False
    # Previously archived isolated FAQ excerpts support the known snapshot
    # only. A different pair must always be checked against the second section.
    if not any(
        key in text
        for key in (
            "Без пополнения и досрочного отзыва",
            "На срок от 1 до 6 дней — на сумму",
            "Бизнес Прайм;",
        )
    ):
        isolated = not any(
            v in text
            for v in (
                "Как открыть овернайт?",
                "Овернайт —",
                "Без пополнения",
                "с любым тарифом на обслуживание счёта",
            )
        )
        return (
            Limits(*values, (faq[0],)) if values == BASE and isolated else None
        ), False
    other = SHORT.search(text)
    if (
        not other
        or text.count("Без пополнения и досрочного отзыва") != 1
        or text.count("Бизнес Прайм;") != 1
        or text.count("Как открыть овернайт?") != 1
        or HEADER + faq[0] not in text
        or text.count(TERM) != 1
        or text.count("Овернайт —") != 1
        or other.end() > faq.start()
    ):
        return None, False
    short = tuple(map(rubles, other.groups()))
    if short != (*values, values[1]):
        # Only intact clauses with changing amounts may bridge a gap.
        return None, 0 < short[0] < min(short[1:]) and max(short[1:]) <= 1_000_000_000
    return Limits(*values, (faq[0], other[0])), False


def parse(text):
    return sections(text)[0]


def pair(text):
    result = parse(text)
    if result and result.joint:
        return [result.prime, result.other]
    return None


WITH = "СберБизнес Прайм"
WITHOUT = "Без платной подписки"
WITH_WORDS = re.compile(
    r"\b(?:(?:с|по) (?:любой )?(?:платн\w* )?подписк\w*|платн\w+ подписк\w*|(?:сбербизнес[а]?\s+)?прайм\w*)\b"
)
WITHOUT_WORDS = re.compile(
    r"\b(?:(?:без|нет|не име\w+|не подключ\w+) (?:платн\w* )?(?:подписк\w*(?: (?:сбербизнес\w* )?прайм\w*)?|(?:сбербизнес\w* )?прайм\w*)|"
    r"для (?:всех )?остальных(?: клиентов)?|бесплатн\w+ подписк\w*)\b"
)
BOTH = re.compile(
    r"\b(?:оба минимум\w*|обе сумм\w*|с (?:платн\w+ )?подписк\w* и без|с (?:ней|ним) и без|с и без|без подписк\w* и с ней)\b"
)


def clean(text):
    return " ".join(re.sub('[«»„”“"]', " ", text.casefold().replace("ё", "е")).split())


def audience(question, phrase=""):
    """The words 'without Prime' must not also select 'with Prime'."""
    q = clean(question)
    quoted = clean(phrase)
    if quoted and not (WITH_WORDS.fullmatch(quoted) or WITHOUT_WORDS.fullmatch(quoted)):
        return phrase
    if BOTH.search(q):
        return ""
    without = bool(WITHOUT_WORDS.search(q))
    paid = bool(WITH_WORDS.search(WITHOUT_WORDS.sub(" ", q)))
    if without and paid:
        return ""
    if without:
        return WITHOUT
    if paid:
        return WITH
    return phrase


def monitoring(question):
    """A request to follow the minimum is not a rate trigger or a transfer."""
    return re.search(
        r"\b(?:минимум\w*|минимальн\w+ (?:сумм|взнос|размер)\w*|порог\w*)\b", question
    ) and not re.search(
        r"новост|ставк|процент|доход|документ|сборник|сравн|опублик|рынк|акци[июя]|ссылк|:[/]|₽|руб|млн|тыс|евро|доллар|юан|платеж|издани|рейтинг|%|выше|ниже|больше|меньше",
        question,
    )


def describe(values, phrase=""):
    if not isinstance(values, dict) or set(values) != {"before", "after"}:
        return None
    for entries in values.values():
        if (
            not isinstance(entries, list)
            or len(entries) != 2
            or not all(type(v) is int for v in entries)
            or not 0 < entries[0] < entries[1] <= 1_000_000_000
        ):
            return None
    lines = []
    selected = clean(phrase)
    if WITHOUT_WORDS.fullmatch(selected):
        phrase = "для остальных клиентов"
    elif WITH_WORDS.fullmatch(selected):
        phrase = "сбербизнес прайм"
    for label, a, b in zip(
        ("С платной подпиской СберБизнес Прайм", "Для остальных клиентов"),
        values["before"],
        values["after"],
        strict=True,
    ):
        if a == b:
            continue
        body = f"{label} · {price(a)} → {price(b)}"
        if phrase and phrase not in (TITLE + " " + body).casefold().replace("ё", "е"):
            continue
        lines.append(body)
    return (TITLE, ". ".join(lines)) if lines else None


PREFIX = "site:overnight:"
PENDING = "Пока не удалось сверить оба описания минимальной суммы овернайта Сбера."


def registered(record):
    return (
        target(record)
        and record.get("source") == URL
        and record.get("siteReceipt")
        and isinstance(record.get("title"), str)
        and not site_packages.OUTSIDE.search(record["title"])
    )


def comparison(current, versions, read):
    """Skip a partially updated FAQ, never a break in source or eligibility.

    Snapshot the source identifiers in the event so the editor can show
    the exact comparison even when the preceding capture was incomplete.
    """
    if not registered(current):
        return None
    try:
        latest = read(current)
        after = pair(latest)
        if not after:
            return None
        cursor = current
        # A chain with no consistent publication is a gap, not a baseline.
        for _ in range(64):
            previous = versions.get(cursor.get("previous"))
            if (
                not previous
                or not target(previous)
                or not site_packages.same_scope(previous, cursor)
            ):
                return None
            text = read(previous)
            result, partial = sections(text)
            if result and result.joint:
                before = [result.prime, result.other]
                change = dict(before=before, after=after)
                if before == after or not site_packages.same_scope(previous, current):
                    return None
                return previous, change
            if not partial:
                return None
            cursor = previous
    except (KeyError, TypeError, ValueError, OSError):
        return None
    return None


def event(page, versions, read):
    result = comparison(page, versions, read)
    if not result:
        return None
    old, change = result
    title, body = describe(change)
    return dict(
        id=PREFIX + page["id"],
        event=page["id"],
        previous=old["id"],
        scope="system",
        date=page["last"],
        bank="sber",
        url=URL,
        title=title,
        body=body,
        region="",
        segment="",
        kind="site.revised",
        overnightLimits=change,
    )


def valid(note):
    if not target(note) or note.get("id") != PREFIX + str(note.get("event")):
        return False
    fields = describe(note.get("overnightLimits"))
    return bool(fields and fields == (note.get("title"), note.get("body")))


def panel(page, versions, current, read):
    if not registered(page):
        return None
    limits = parse(current)
    if not limits or not limits.joint:
        return dict(pending=True, summary=PENDING)
    prior = comparison(page, {v["id"]: v for v in versions}, read)
    old = prior[0] if prior else None
    prices = [limits.prime, limits.other]
    before = prior[1]["before"] if prior else None
    return dict(
        pending=False,
        summary="Срок от 1 до 6 дней. Если нет платной подписки, уточните у банка доступность для суммы ровно "
        + price(limits.other)
        + ".",
        quotes=list(limits.quotes),
        previous=old["id"] if old else None,
        previousAt=old["last"] if old else None,
        skipped=bool(old and old["id"] != page["previous"]),
        rows=[
            dict(
                label=label,
                amount=price(value),
                previous=price(before[i]) if before and before[i] != value else None,
            )
            for i, (label, value) in enumerate(
                zip(
                    ("С платной подпиской СберБизнес Прайм", "Для остальных клиентов"),
                    prices,
                    strict=True,
                )
            )
        ],
    )
