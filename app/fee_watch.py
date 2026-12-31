"""Watch a quoted RKO fee in its original unit. Never infer a client's total cost."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field, field_validator, model_validator

from . import fingerprints, progressive_changes, resolution, terms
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
    monthly_rub: int | None = Field(
        default=None, strict=True, gt=0, le=999999999999, exclude_if=lambda x: x is None
    )

    @model_validator(mode="after")
    def marginal_fee(self):
        if self.monthly_rub is not None and self.service != "person":
            raise ValueError(
                "Сумма для диапазона доступна только для переводов физическим лицам."
            )
        return self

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


# A monthly volume only selects the marginal rate. It never determines
# the entire commission. Ambiguous requests stay editable without an alarm.
MONEY = re.compile(
    r"₽|\$|€|(?<![а-яa-z])(?:руб(?:лей|ля|ль|лях|ли)?|rub|usd|eur|евро|доллар\w*|юан\w*|cny)\b"
)
MONTHLY = re.compile(
    r"\b(?:в диапазоне|для диапазона|на ступени|для ступени|в ступени)\s+(?:для|при)\s+(?:сумме\s+|объеме\s+)?"
    r"([1-9]\d{0,2}(?: \d{3}){1,3}|[1-9]\d{0,11})\s*(?:₽|руб(?:\.|лей|ля|ль)?)\s+(?:в|за)\s+месяц\b"
)


def selection(q, service, plan):
    if service != "person":
        return Selection(service=service, plan=plan)
    mentions = list(MONEY.finditer(q))
    ranges = list(MONTHLY.finditer(q))
    if not ranges:
        if mentions or re.search(
            r"\b(?:диапазон|ступен|шкал|оборот\w* за месяц|сумм\w* за месяц|прогрессивн)",
            q,
        ):
            return None
        return Selection(service=service, plan=plan)
    if len(ranges) != 1 or len(mentions) != 1:
        return None
    match = ranges[0]
    text = q[: match.start()] + " " + q[match.end() :]
    if re.search(
        r"\b(?:или|либо|кроме|не для|включительно|миллион\w*|млн\b|тысяч\w*|тыс\b|диапазон\w*|ступен\w*)",
        text,
    ):
        return None
    return Selection(
        service=service, plan=plan, monthly_rub=int(match[1].replace(" ", ""))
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
    fee = selection(q, services[0], name)
    if not fee:
        return None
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
    if spec.monthly_rub is not None:
        return None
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


def marginal(row, spec, day):
    if (
        not progressive_changes.checked(row)
        or row.get("warning")
        or not row.get("quote")
        or not row.get("loc")
        or not all(row.get(k) for k in terms.PROFILE)
        or row.get("product") not in (None, "", "rko")
        or not row.get("exception")
        or any(
            row.get(k) not in (None, "", False)
            for k in ("minimum", "maximum", "fixed", "percent", "limit", "individual")
        )
    ):
        return None
    try:
        if date.fromisoformat(row["start"]) > day or (
            row.get("end") and date.fromisoformat(row["end"]) < day
        ):
            return None
    except (ValueError, TypeError, KeyError):
        return None
    for band in row["tiers"]:
        if spec.monthly_rub > band["lower"] and (
            band["upper"] is None or spec.monthly_rub <= band["upper"]
        ):
            return band
    return None


def quote(row, spec, day):
    if spec.monthly_rub is None:
        amount = value(row, spec, day)
        if amount is None:
            return None
        caption = (row.get("packagePrice") or {}).get("caption")
        qualifier = f"{caption} · " if caption else ""
        return (
            amount,
            qualifier,
            "",
            ["fee-v1", resolution.scope(row["bank"], row)],
            basis(row),
        )
    band = marginal(row, spec, day)
    if band is None:
        return None
    formatted = progressive_changes.format_number
    amount = format(Decimal(str(band["percent"])), "f")
    mark = f"для {formatted(spec.monthly_rub)} ₽ в месяц"
    low = band["lower"]
    high = band["upper"]
    bounds = f"свыше {formatted(low)} ₽" if low else ""
    if high is not None:
        bounds += (" " if bounds else "") + f"до {formatted(high)} ₽ включительно"
    cap = formatted(row["packagePrice"]["capRub"])
    qualifier = (
        f"Только на часть суммы {bounds}. Учитываются предыдущие переводы за календарный месяц. "
        f"Предел комиссии по пункту {row['clause']} составляет {cap} ₽ в месяц. "
        "Это ставка в диапазоне. Итоговая комиссия зависит от операций. "
    )
    # A price revision in any band leaves eligibility intact. Moving a
    # boundary or a footnote would start a new comparison series.
    same_terms = dict(
        row, tiers=[dict(lower=t["lower"], upper=t["upper"]) for t in row["tiers"]]
    )
    series = ["fee-band-v1", resolution.scope(row["bank"], row), spec.monthly_rub]
    return amount, qualifier, " · " + mark, series, basis(same_terms)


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
        quoted = quote(row, spec, day)
        if quoted is None:
            skipped += 1
            continue
        amount, qualifier, mark, series, anchor = quoted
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
        reading = cite(
            bank,
            title + mark,
            f"{amount.replace('.', ',')} {spec.unit} · {qualifier}{row['quote']}",
            row.get("source") or "",
            "rate",
            row["start"],
            row.get("cell") or row.get("loc"),
            series=fingerprints.digest(series),
            basis=anchor,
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
    if spec.monthly_rub is not None:
        label += f". Ставка в диапазоне для {progressive_changes.format_number(spec.monthly_rub)} ₽ в месяц"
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
        subject = (
            "Ставка в диапазоне"
            if condition.fee.monthly_rub is not None
            else "Комиссия"
        )
        message = f"{subject} стала {direction} {bound} {unit}. " + changes[0]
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
