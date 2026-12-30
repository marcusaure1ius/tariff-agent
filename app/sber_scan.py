"""Values from one visually reviewed, image-only edition, outside dated comparisons."""

import hashlib
from typing import NamedTuple

from . import store, terms
from .catalog import category
from .documents import MAX_BYTES

DIGEST = "8dae09d58348de07fbbbd3cfdeeaa771e456540c9ad0bfe58412ec69fc5f1a9b"
LINK = "https://www.sberbank.ru/common/img/uploaded/mmb/tariffs/package.pdf"
PRINTED = "2026-11-14"


class Rate(NamedTuple):
    plan: str
    monthly: int
    free: int
    payment: int


PACKAGES = (
    Rate("Лёгкий старт", 490, 5, 199),
    Rate("Только для ИП", 1190, 10, 129),
    Rate("Набирая обороты · Стандартный", 1890, 20, 129),
    Rate("Набирая обороты · Двойной", 2790, 40, 129),
    Rate("Полным ходом · Стандартный", 5290, 75, 129),
    Rate("Полным ходом · Двойной", 9190, 150, 129),
)


def intact(doc, day):
    if (
        doc["hash"] != DIGEST
        or doc["url"] != LINK
        or not doc.get("date")
        or doc["date"][:10] > day
        or day < PRINTED
        or doc.get("referenceOnly")
    ):
        return False
    # Check the served original, not the OCR text. The digest also binds all
    # footnotes and the other five pages, including the eligibility exception.
    path = store.ROOT / "files" / (DIGEST + ".pdf")
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return False
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == DIGEST
    except OSError:
        return False


def summary(doc, observed, package, column, service):
    monthly = service == "monthly"
    light = column == 1
    ip = column == 2
    double = column in (4, 6)
    amount = package.monthly if monthly else package.payment
    values = dict(
        kind="scan",
        service=service,
        plan=package.plan,
        segment="ИП" if ip else "",
        region="",
        start="",
        comparable=False,
        observed=observed,
        printedOn=PRINTED,
        doc=doc["id"],
        digest=DIGEST,
        source=LINK,
        column=column,
        loc="Стр. 1",
        amount=amount,
        unit="₽/мес." if monthly else "₽/платёж",
        rule="Стр. 6" if monthly else "Стр. 5",
    )
    if monthly:
        note = (
            "При поступлениях за месяц от 50 000 ₽ обслуживание бесплатно. При меньших поступлениях банк берёт 490 ₽."
            if light
            else "Цена при ежемесячной оплате. Льгота за первый месяц на двойную версию не распространяется."
            if double
            else "Цена при ежемесячной оплате. За первый месяц возможна льгота по сноске 13."
        )
        values.update(
            note=note,
            quote=f"Колонка {column}. {package.plan}. "
            + ("0 или 490 ₽ в месяц." if light else f"{amount} ₽ в месяц."),
            exclusions=dict(
                loc="Стр. 6",
                quote=(
                    "Сноска 15. Для клиентов, подключивших пакет до октября 2026 года, действуют переходные условия. Для Сибирского банка предусмотрены отдельные сроки. Проверьте дату подключения и период учёта поступлений."
                    if light
                    else "Сноска 13. Для первого счёта и счёта после перерыва от шести месяцев действует особый порядок списания. Проверьте месяц активации и условия подключения."
                ),
            ),
        )
        if light:
            values.update(
                waiver=dict(
                    atLeast=50000, amount=0, metric="monthlyIncoming", loc="Стр. 6"
                ),
                allowance=dict(
                    loc="Стр. 5",
                    quote="Сноска 1. При оформлении учитывают число рублёвых расчётных счетов в одном территориальном банке. Открытие второго счёта меняет условия.",
                ),
            )
    else:
        values.update(
            note="Для платежей юрлицам через интернет-банк. Внутренние и внешние платежи расходуют общий лимит. После его исчерпания указана цена платежа в другой банк.",
            quote=f"Колонка {column}. {package.plan}. Включено платежей за период обслуживания — {package.free}. Сверх лимита в другой банк — {amount} ₽.",
            limit=package.free,
            exclusions=dict(
                loc="Стр. 5",
                quote="Сноски 2 и 3. Налоги и бумажные поручения не расходуют этот лимит. Период считают от начала обслуживания пакета. Он может не совпадать с календарным месяцем.",
            ),
        )
    return values


def add(out, doc, observed, day, q):
    if q.segment not in ("", "ИП", "ЮЛ") or not intact(doc, day):
        return
    for service in ("monthly", "payment"):
        if q.service and q.service != service:
            continue
        if q.category and q.category != category(terms.SERVICES[service][0]):
            continue
        for column, package in enumerate(PACKAGES, 1):
            if column == 2 and q.segment == "ЮЛ":
                continue
            out.setdefault("sber", {}).setdefault(service, []).append(
                summary(doc, observed, package, column, service)
            )
