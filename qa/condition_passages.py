"""Locate candidate clauses on one page of an independent business deposit PDF.

Offsets are in the normalized full-page text. Exact duplicate questions share
a vote, never a location or a decision. Retain unsupported and blank pages.
"""

import re

from qa import book_passages
from qa.labels import condition_label as label
from qa.news_pool import digest

ANCHORS = {
    "validity": r"(?:действу(?:ет|ют)|вступа(?:ет|ют) в силу|введен[ыо] в действие) (?:с|по|до)(?= \d)",
    "plan": r"наименование продукта",
    "boundary": r"(?:минимальная|максимальная) сумма (?:депозита|вклада)",
    "maturity": r"срок (?:размещения (?:денежных средств|депозита)|депозита|вклада)",
    "option": r"(?:(?:пополнение|пролонгация) (?:вклада|депозита)|расходные операции)",
    "early": r"досрочное расторжение (?:депозитного договора|договора|депозита)",
}
MANUAL = {
    "payment": r"порядок выплаты процентов",
    "clock": r"(?:время (?:заключения|регистрации)|временные интервалы)",
    "other": r"(?:капитализация|порядок возврата суммы|неснижаемого остатка|валюта депозита|день возврата)",
}
STOP = re.compile(
    r" (?:№ |(?:[1-9]\d?(?:[.][1-9]\d?)*\.? )?(?:"
    r"вкладчик|валюта депозита|размер неснижаемого остатка|порядок (?:выплаты|возврата|начисления)|"
    r"канал продаж|дополнительные условия|наименование статьи|условия банковских депозитов|"
    r"требования к счету|наименование продукта|процентная ставка|"
    r"(?:минимальная|максимальная) сумма депозита|срок депозита|"
    r"пополнение депозита|пролонгация депозита|расходные операции|досрочное расторжение)\b)",
    re.I,
)
PATTERNS = {
    kind: re.compile(r"\b(?:" + pattern + r")\b", re.I)
    for kind, pattern in {**ANCHORS, **MANUAL}.items()
}
MAX_CANDIDATES = 12000
MAX_PER_PAGE = 120
MAX_PAGES = 1500


def locate(text, questions):
    hits = sorted(
        (hit.start(), hit.end(), kind)
        for kind, pattern in PATTERNS.items()
        for hit in pattern.finditer(text)
    )
    if len(hits) > MAX_PER_PAGE:
        return [], "many"
    result = []
    captured = {}
    for start, end, kind in hits:
        clause_end = STOP.search(text, end)
        right = clause_end.start() if clause_end else len(text)
        excerpt = text[start:right].rstrip()
        key = None
        # Never truncate away an exception to fit the classifier.
        if kind not in ANCHORS:
            reason = "manual"
        elif start < captured.get(kind, 0):
            reason = "nested"
        elif right <= end or not excerpt[end - start :].strip(" .:-–—"):
            reason = "heading"
        elif len(excerpt) > label.packet.max_chars or not excerpt.isprintable():
            reason = "context"
        else:
            question = dict(kind=kind, text=excerpt)
            key = label.packet.identity(question)
            if questions.setdefault(key, question) != question:
                raise ValueError("Не удалось разделить фрагменты")
            captured[kind] = right
            reason = "question"
        result.append(
            dict(
                kind=kind,
                offset=start,
                mark=text[start:end],
                size=len(excerpt),
                question=key,
                reason=reason,
            )
        )
    return result, "read" if result else ("blank" if not text else "no-anchor")


def document(blob, questions):
    pages = []
    for n, page in enumerate(book_passages.pages(blob), 1):
        text = book_passages.normalized(page)
        items, status = locate(text, questions)
        pages.append(
            dict(
                number=n,
                sha256=digest(text.encode()),
                status=status,
                items=items,
            )
        )
    return pages
