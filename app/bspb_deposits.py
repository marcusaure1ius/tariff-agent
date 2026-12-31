"""Scope of the bank's deposit rules. No rate without a contract.

Both records must come from the same live collection. The listing date is
not the effective date of any terms or rates. Appendix 9 takes precedence
over the general clauses only for the automated overnight product.
"""

import hashlib
from datetime import date

from . import bspb_rules as rules
from . import observations, store
from .placement_original import original

DOCUMENT = (
    "f78c1e1e554bd6ae789de699ded93d22b8273b7d37dce4e49f30fe18536cfeaa",
    "8fdf72e2ea4a8512d70508a75c9b432047c3abf6cb4d7aceffff2fa8b03179d2",
)
EFFECTIVE = date(2026, 7, 7)
START = f"Действуют с {EFFECTIVE:%d.%m.%Y}"
# Page, first line, exclusive end. Only used after byte, text and manifest checks.
SHARED = ((1, 0, 1), (1, 4, 9))
TERM = ((2, 4, 11), (3, 13, 19), (6, 14, 28), (6, 53, 57), (8, 33, 39))
AUTO = (
    (20, 6, 15),
    (20, 15, 27),
    (20, 27, 32),
    (20, 50, 60),
    (21, 1, 6),
    (21, 6, 18),
    (21, 18, 24),
    (21, 35, 41),
    (21, 41, 48),
)


def _verified_page(page, check):
    if (
        not page
        or page.kind != "page"
        or page.bank != "bspb"
        or page.item.get("clipped")
        or page.item.get("bank") != page.bank
        or page.url != rules.REGISTER
        or check.get("key") != page.bank
        or not check.get("captureId")
        or page.item.get("latestCheck") != check["captureId"]
        or not page.item.get("id")
        or check.get("pageIds", []).count(page.item["id"]) != 1
    ):
        return False
    (visit,) = (
        item
        for item in check.get("attempts", ())
        if item["url"] == page.url and item.get("channel") == "tariffs"
    )
    if visit.get("state") != "ok" or visit.get("region") or visit.get("segment"):
        return False
    text = page.blocks.get(rules.PANEL, "")
    lines = text.splitlines()
    return (
        hashlib.sha256(text.encode()).hexdigest() == page.item.get("hash")
        and lines.count(rules.DEPOSIT_ROW) == 1
        and (lines[0] == rules.DEPOSIT_ROW or lines[:2] == list(rules.KNOWN))
    )


def _details(product):
    if product == "deposit":
        return dict(
            title="Депозиты по договору",
            summary=(
                "Банк указывает сумму, валюту, срок и ставку в условиях конкретного депозита. "
                "Начисление идёт со следующего дня после зачисления по день возврата включительно."
            ),
            conditions=[
                dict(
                    heading="Для кого",
                    text="ИП, юридические лица, кроме кредитных организаций, и лица, ведущие частную практику.",
                ),
                dict(
                    heading="Выплата процентов",
                    text="В конце срока или по графику договора. Учитывают 365 или 366 дней в году. При продлении новый период начинается на следующий день после окончания предыдущего срока.",
                ),
                dict(
                    heading="Выходной",
                    text="Возврат и выплату переносят на следующий рабочий день. Проценты продолжают начислять до возврата включительно.",
                ),
                dict(
                    heading="Пополнение и снятие",
                    text="Возможность дополнительных взносов и частичного снятия зависит от договора. Если он разрешает досрочный возврат всей суммы, действует оговорённая для этого ставка.",
                ),
            ],
            action="Для сравнения нужна ставка конкретного депозита. Проверьте условия заявки в интернет-банке.",
        )
    return dict(
        title="Автоовернайт на один день",
        summary=(
            "По рабочим дням банк определяет сумму в 18:00 МСК, для клиентов филиала «Невский» в 14:00 МСК. "
            "Ставка равна ключевой ставке Банка России на дату начисления за вычетом постоянной части из соглашения."
        ),
        conditions=[
            dict(
                heading="Соглашение",
                text="Для каждого расчётного счёта нужно отдельное соглашение. Есть ограничения для банкротов, клиентов в ликвидации, валютных и специальных счетов, овердрафтов и счетов с оплатой остатка.",
            ),
            dict(
                heading="Сумма",
                text="Банк берёт согласованную долю доступного остатка и округляет сумму вниз до ближайшего числа, кратного 100 000 ₽. Ниже минимума размещения нет. Выше максимума банк размещает максимум по соглашению.",
            ),
            dict(
                heading="Начало работы",
                text="По заявлению после 15:00 МСК банк может начать переводы со следующего рабочего дня после указанной даты. В дату окончания соглашения перевода нет.",
            ),
            dict(
                heading="Ставка",
                text="Если разность отрицательна, применяется 0,00000001% годовых. Если решение об изменении ключевой ставки принято и опубликовано в день начисления и выплаты, банк вправе пересчитать проценты.",
            ),
            dict(
                heading="Возврат",
                text="Если возврат приходится на нерабочий день, деньги и проценты поступают в следующий рабочий день. Проценты начисляют по день возврата включительно.",
            ),
        ],
        action="Для расчёта нужны доля остатка, минимум, максимум и постоянная часть ставки из соглашения. В приложении 9 указана формула.",
    )


def notice(product, page, book, check, now):
    if product not in ("deposit", "overnight") or not now or not book:
        return None
    try:
        if (
            now.astimezone(store.TZ).date() < EFFECTIVE
            or not _verified_page(page, check)
            or not original(book, "bspb", rules.DEPOSITS, check, DOCUMENT)
            or book.blocks["Стр. 1"].splitlines()[0] != START
        ):
            return None
        proof = [page.evidence(rules.PANEL, rules.DEPOSIT_ROW)]
        for index, a, b in SHARED + (AUTO if product == "overnight" else TERM):
            loc = f"Стр. {index}"
            lines = book.blocks[loc].splitlines()[a:b]
            if len(lines) != b - a:
                return None
            proof.append(book.evidence(loc, "\n".join(lines)))
        return dict(
            program="bspb-" + product,
            **_details(product),
            editionNote=f"В реестре стоит дата {rules.DEPOSIT_LISTED:%d.%m.%Y}. В самом PDF указано, что правила действуют с {EFFECTIVE:%d.%m.%Y}.",
            proof=proof,
            observed=min((page.last, book.last), key=observations.instant),
        )
    except (KeyError, ValueError, IndexError, TypeError, AttributeError, OSError):
        return None
