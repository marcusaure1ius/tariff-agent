"""Versioned, single-token labels for the independent, offline RKO labelling pilot."""

import re

READER = "rko-words-v2"
WORDS = {
    "date": ("Unknown", "Start", "End", "Document", "Event"),
    "fee": ("Unknown", "Free", "Fixed", "Percent", "Conditional"),
}
DATE_EXAMPLES = (
    ("Приложение 8. {d}. Договоры", 0),
    ("Настоящие тарифы действуют с {d}.", 1),
    ("Закон от {d} № 31.", 3),
    ("Дата поступления перевода {d}.", 4),
    ("Плата в этом размере установлена до {d}.", 2),
    ("Новые ставки вступают в силу {d}.", 1),
    ("На основании приказа от {d} № 30.", 3),
    ("Расчёт произведён {d}.", 4),
    ("Страница 4 {d}", 0),
    ("Тариф отменяется с {d}.", 2),
)
GUIDE = (
    "Classify the marked date using the surrounding words.\n"
    "Unknown = no information, Start = tariff starts, End = tariff ends, "
    "Document = date of cited document, Event = other event.\n"
)
FEES = """Classify the highlighted bank account maintenance fee in this Russian passage.
Unknown = fee unspecified
Free = free, zero
Fixed = fixed price in rubles
Percent = percentage
Conditional = conditional or several options
"""
FEE_EXAMPLES = """【Плата за ведение счёта】 см. таблицу → Unknown
【Плата за ведение счёта】 480 рублей в месяц → Fixed
【Плата за ведение счёта】 не взимается → Free
【Плата за ведение счёта】 1,5 % от остатка → Percent
【Плата за ведение счёта】 при поступлениях от 30000 руб. бесплатно, иначе 1200 руб. → Conditional
"""

# Never sample away a proposed reference date on classifier confidence alone.
# A nearby validity period, a vague date or just the name of a bank is insufficient.
CITATION = re.compile(
    r"\b(?:закона?|приказа?|договора?|письм[оа]|соглашени[ея]|решени[ея]|"
    r"постановлени[ея]|протокола?|инструкци[яи]|положени[ея]|указани[ея])"
    r"(?: (?:Банка России|Правительства РФ|РФ|ЦБ РФ|тарифного комитета))?"
    r"(?: № *[0-9А-ЯЁA-Z./-]{1,24})? от\s*$",
    re.I,
)


def cited(row):
    return row["kind"] == "date" and bool(CITATION.search(row["left"]))


def question(row, model, examples):
    qwen = model.startswith("Qwen")
    left, mark, right = (
        row[key].translate(str.maketrans("【】<>", "[]‹›"))
        for key in ("left", "mark", "right")
    )
    if row["kind"] == "date":
        # Replacing the literal with a placeholder in one model forces it to
        # use the words around the date. The source and evidence stay intact.
        def marker(value):
            return "【" + (value if qwen else "дата") + "】"

        demos = "\n".join(
            "Текст: "
            + phrase.format(d=marker(f"{n:02d}.07.2024"))
            + "\nОтвет: "
            + WORDS["date"][code]
            for n, (phrase, code) in enumerate(DATE_EXAMPLES, 1)
        )
        return (
            ("" if qwen else GUIDE)
            + demos
            + "\nТекст: "
            + left
            + marker(mark)
            + right
            + "\nОтвет:"
        )

    frag = left + "【" + mark + "】" + right
    if qwen:
        return FEES + "\n" + FEE_EXAMPLES + frag + " →"
    demos = re.sub(
        r"Ответ: ([0-4])",
        lambda m: "Ответ: " + WORDS["fee"][int(m[1])],
        examples["fee"],
    )
    return FEES + demos + "Текст: " + frag + "\nОтвет:"


def options(row):
    # The initial space is part of the token in both pinned vocabularies.
    return [" " + word for word in WORDS[row["kind"]]]
