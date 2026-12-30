"""Watch a quoted RKO fee in its original unit. Never infer a client's total cost."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field, field_validator

from . import fingerprints, resolution, terms
from .model_gateway import Strict

KINDS = {"fee_above", "fee_below"}
LIMIT = 300
Service = Literal[
    "person",
    "own",
    "cash",
    "withdraw",
    "payment",
    "monthly",
    "opening",
    "notifications",
    "sbp",
    "acquiring",
    "online",
]


class Selection(Strict):
    service: Service
    plan: str = Field(default="", max_length=150)

    @field_validator("plan")
    @classmethod
    def clean(cls, value):
        if not value.isprintable() and value:
            raise ValueError("Укажите название пакета без управляющих символов")
        return " ".join(value.split())

    @property
    def unit(self):
        return terms.SERVICES[self.service][1]

    def valid(self, threshold):
        if self.unit == "%":
            return threshold <= 100
        return threshold == threshold.quantize(Decimal("0.01"))


# A price and a single unambiguous service are both required. The visual
# editor remains available for combinations, unclear units and multiple limits.
PATTERNS = {
    "person": r"\bперевод\w*.{0,45}\bфиз(?:ич\w*\s+лиц\w*|[. ]*лиц\w*|ик\w*)\b",
    "own": r"\bперевод\w*.{0,32}\b(?:себе|на (?:свой|собственный|личный) сч[её]т)",
    "cash": r"\b(?:внесени\w*|прием\w*) наличн",
    "withdraw": r"\b(?:сняти\w*|выдач\w*) наличн",
    "payment": r"\b(?:платеж\w*|перевод\w*) (?:в другой банк|юрлиц\w*|юридическ\w+ лиц\w*) (?:сверх|после) (?:бесплатн\w+ )?лимит",
    "opening": r"\bоткрыти\w+ (?:расчетного )?счета\b",
    "monthly": r"\b(?:ведени\w+ (?:расчетного )?счета|абонентск\w+ плат\w+ за рко|обслуживани\w+ расчетного счета)\b",
    "notifications": r"\b(?:смс[- ]|sms[- ])?(?:оповещени|уведомлени)\w* (?:по счету|об операциях)\b",
    "sbp": r"\bсбп\b",
    "acquiring": r"\bторгов\w+ эквайринг",
    "online": r"\bинтернет[- ]эквайринг",
}
BOUND = re.compile(
    r"\b(выше|ниже|превысит|превысят|превысила|превышает|меньше|больше|дороже|дешевле)\s+"
    r"(\d{1,3}(?: \d{3})+|\d+)(?:[.,](\d{1,4}))?\s*"
    r"(%|процент(?:ов|а)?\b|₽|руб(?:лей|ля|ль)?\b)"
)


def parse(q, original=None):
    bounds = list(BOUND.finditer(q))
    if len(bounds) != 1 or re.search(r"\b(?:не|или равно)\s*$", q[: bounds[0].start()]):
        return None
    services = [k for k, pattern in PATTERNS.items() if re.search(pattern, q)]
    if len(services) != 1:
        return None
    match = bounds[0]
    if re.search(
        r"\b(?:до|от|или|либо|включительно|и (?:более|менее))\b",
        q[match.end() :].lstrip()[:22],
    ) or re.search(
        r"\b(?:лимит(?:ы)?|(?:оборот|остаток|сумм|объем)\w*)\s*$", q[: match.start()]
    ):
        return None
    plan = re.search(r'(?:пакет|тариф)(?:а|е|у|ом)?\s+[«"]([^»"]{1,150})[»"]', q)
    name = plan[1] if plan else ""
    if original and name and len(q) == len(original):
        name = original[plan.start(1) : plan.end(1)]
    fee = Selection(service=services[0], plan=name)
    if (fee.unit == "%") != match[4].startswith(("%", "процент")):
        return None
    threshold = Decimal(match[2].replace(" ", "") + "." + (match[3] or "0"))
    if not fee.valid(threshold) or threshold >= 1000000:
        return None
    return dict(
        kind="fee_below" if match[1] in ("ниже", "меньше", "дешевле") else "fee_above",
        fee=fee,
        threshold=threshold,
    )


# Validated package adapters publish a base price and a separate description of
# discounts and conditions. Only this quoted price can be compared over time.
BASIS = {
    "monthly": {"base", "calendar", "registration", "branch"},
    "payment": {"overage", "registration", "branch"},
    "notifications": {"sms", "branch"},
    "opening": {"once", "branch"},
}


def value(row, spec, day):
    package = row.get("packagePrice")
    if package is not None:
        if (
            not isinstance(package, dict)
            or package.get("kind") not in BASIS.get(spec.service, ())
            or not package.get("caption")
            or (package.get("kind") != "sms" and not row.get("exception"))
        ):
            return None
    elif row.get("exception"):
        return None
    if (
        not row.get("approved")
        or row.get("warning")
        or row.get("sourceType") not in ("book", "page")
        or row.get("product") not in (None, "", "rko")
        or row.get("unit") != spec.unit
        or row.get("currency") != "RUB"
        or not row.get("plan")
        or not row.get("start")
        or not row.get("quote")
        or not (row.get("cell") or row.get("loc"))
        or not all(row.get(k) for k in terms.PROFILE)
        or any(
            row.get(k)
            for k in (
                "individual",
                "tiers",
                "fixed",
                "percent",
            )
        )
    ):
        return None
    try:
        if date.fromisoformat(row["start"]) > day or (
            row.get("end") and date.fromisoformat(row["end"]) < day
        ):
            return None
        amount = Decimal(str(row["amount"]))
        if amount.is_finite() and 0 <= amount < 1000000 and spec.valid(amount):
            return format(amount, "f")
    except (InvalidOperation, ValueError, TypeError, KeyError):
        return None
    return None


def basis(row):
    # Compare the same unit, free allowance, discount conditions and notes.
    # The file's location and publication date can change across editions.
    return fingerprints.digest(
        fingerprints.normalized(
            {
                k: row.get(k)
                for k in (
                    *terms.RULES,
                    "note",
                    "limitUnit",
                    "packagePrice",
                    "regionSource",
                )
            }
        )
    )


def read(spec, selected, rows, banks, day, cite):
    label = terms.SERVICES[spec.service][0]
    observed = []
    skipped = 0
    for row in rows:
        bank = row.get("bank")
        if (
            bank not in selected
            or row.get("service") != spec.service
            or (
                spec.plan
                and resolution.label(spec.plan) != resolution.label(row.get("plan"))
            )
        ):
            continue
        amount = value(row, spec, day)
        if amount is None:
            skipped += 1
            continue
        title = " · ".join(
            [
                banks[bank][0],
                label,
                row["plan"],
                row["segment"],
                row["region"],
                row["variant"],
            ]
        )
        caption = (row.get("packagePrice") or {}).get("caption")
        qualifier = f"{caption} · " if caption else ""
        reading = cite(
            bank,
            title,
            f"{amount.replace('.', ',')} {spec.unit} · {qualifier}{row['quote']}",
            row.get("source") or "",
            "rate",
            row["start"],
            row.get("cell") or row.get("loc"),
            series=fingerprints.digest(["fee-v1", resolution.scope(bank, row)]),
            basis=basis(row),
            amount=amount,
            unit=spec.unit,
        )
        if not reading["url"].startswith("https://"):
            skipped += 1
            continue
        observed.append(reading)
    duplicates = Counter(v["series"] for v in observed)
    active = [v for v in observed if duplicates[v["series"]] == 1]
    skipped += len(observed) - len(active)
    too_many = len(active) > LIMIT
    if too_many:
        active = []
    missing = sorted(set(selected) - {v["bank"] for v in active})
    summary = f"{label}. Подходящих условий · {len(active)}."
    if too_many:
        summary = "Слишком много условий. Уточните банк, пакет или регион."
    else:
        if skipped:
            summary += f" Пропущено неподходящих или спорных условий · {skipped}."
        if missing:
            summary += f" Банков без сопоставимых данных · {len(missing)}."
    return dict(
        summary=summary,
        count=len(active),
        items=active[:12],
        feeMore=active[12:],
        fee=spec.model_dump(),
        missingBanks=missing,
        gaps=bool(missing or skipped or too_many),
    )


def observe(condition, old, steps):
    step = next(
        (
            s
            for s in steps
            if s.get("tool") == "rates"
            and not s.get("unavailable")
            and s.get("fee") == condition.fee.model_dump()
        ),
        None,
    )
    entries = step["items"] + step["feeMore"] if step else []
    if not entries:
        return (
            old,
            False,
            "Нет сопоставимых комиссий. Проверьте услугу, банк и пакет.",
            True,
        )
    previous = (old or {}).get("fees", {})
    current = {}
    changes = []
    restarted = 0
    below = condition.kind == "fee_below"

    def crossed(n):
        return (n < condition.threshold) if below else (n > condition.threshold)

    unit = condition.fee.unit
    for item in entries:
        key = item["series"]
        before = previous.get(key)
        amount = item["amount"]
        current[key] = dict(amount=amount, basis=item["basis"])
        if before and before["basis"] != item["basis"]:
            restarted += 1
            continue
        old_value = before["amount"] if before else None
        if (
            old_value is not None
            and crossed(Decimal(amount))
            and not crossed(Decimal(old_value))
        ):
            changes.append(
                f"{item['title']} · {old_value.replace('.', ',')} → {amount.replace('.', ',')} {unit}"
            )
    # Retain missing series for a later good reading. Never treat them as zero.
    spare = [(k, v) for k, v in previous.items() if k not in current][
        : 2 * LIMIT - len(current)
    ]
    stamp = dict(fees={**current, **dict(spare)})
    partial = bool(step.get("gaps"))
    if changes:
        bound = format(condition.threshold, "f").replace(".", ",")
        direction = "ниже" if below else "выше"
        message = f"Комиссия стала {direction} {bound} {unit}. " + changes[0]
        if len(changes) > 1:
            message += f". Ещё пересечений · {len(changes) - 1}."
    elif not previous:
        message = f"Первое наблюдение. Сохранено комиссий · {len(current)}."
    else:
        message = f"Пересечений порога нет. Проверено комиссий · {len(current)}."
    if restarted:
        message += f" Поменялись условия расчёта. Новых точек отсчёта · {restarted}."
    if partial:
        message += " Есть пробелы в данных."
    return stamp, bool(changes), message, partial
