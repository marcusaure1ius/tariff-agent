"""Reproducible implications of an official tariff transition, shared by desk and agent."""

import re
from decimal import Decimal, InvalidOperation

from . import observations, progressive_changes, resolution, terms, ural_packages


def display(number):
    integer, _, fraction = format(number, ",f").partition(".")
    fraction = fraction.rstrip("0")
    return integer.replace(",", " ") + ("," + fraction if fraction else "")


def evidence(doc, row_id, loc):
    if not doc or not row_id or resolution.source_type(doc) not in {"book", "page"}:
        return None
    if not re.fullmatch("[a-f0-9]{32}", doc.get("id", "")):
        return None
    found = next(
        (
            r
            for r in doc.get("rows", [])
            if r.get("id") == row_id
            and r.get("approved")
            and r.get("status") not in {"rejected", "superseded"}
        ),
        None,
    )
    if not found:
        return None
    return dict(
        doc=doc["id"],
        loc=loc or found.get("loc", ""),
        cell=found.get("cell", ""),
        start=found.get("start", ""),
        amount=found.get("amount"),
        unit=found.get("unit", ""),
    )


def implication(event):
    """Only give a RUB illustration for one flat unqualified published operation."""
    unit = event.get("unit") or ""
    try:
        delta = Decimal(str(event.get("amount"))) - Decimal(str(event.get("before")))
    except (ValueError, InvalidOperation):
        delta = None
    defaults = "Сверьте условия обеих редакций, включая сноски и доступность пакета."
    if delta is None or not delta.is_finite() or not delta or not unit:
        if event.get("kind") == "Лимит":
            return (
                "Изменился лимит. Расходы зависят от объёма операций сверх него.",
                "Найдите клиентов, чьи операции попадают между старым и новым лимитами.",
            )
        return "Изменились условия применения тарифа.", defaults
    if unit.startswith("%"):
        label = "Ставка"
        suffix = "п. п."
    else:
        label = "Значение"
        suffix = unit
    how = "выше" if delta > 0 else "ниже"
    text = f"{label} на {display(abs(delta))} {suffix} {how}."
    price = event.get("packagePrice") or {}
    if price.get("kind") == "calendar":
        return (
            f"Плата за полный месяц с движением по счёту на {display(abs(delta))} {suffix} {how}.",
            "Сверьте город и дату договора, операции по счетам и месяц открытия или закрытия.",
        )
    if price.get("kind") == "overage":
        return (
            text,
            "Проверьте число внешних платежей и лимит своего пакета в этом городе.",
        )
    if price.get("kind") == "base":
        impact = f"Базовая плата на {display(abs(delta))} {suffix} {how}."
        if price.get("preferential"):
            return (
                impact + " По льготным условиям плата за месяц может составить 1 ₽.",
                "Сопоставьте остатки, покупки по корпоративной карте и зарплатные переводы за прошлый месяц с порогами пакета.",
            )
        return impact, defaults
    if not isinstance(event.get("beforeRules"), dict):
        return text, defaults
    old = dict(event, amount=event["before"], **event["beforeRules"])
    if (
        not event.get("service")
        or event.get("beforeVariant") != event.get("variant")
        or not terms.comparable(event, old)
    ):
        return text, defaults
    service = event.get("service")
    if service == "person":
        volume = Decimal(100000)
        prefix = "При одном переводе на 100 000 ₽ по этой ставке"
        action = "Проверьте объём таких переводов у клиентов с этим пакетом и сопоставьте комиссию с вашим тарифом."
    elif service == "payment":
        volume = Decimal(100)
        prefix = "За 100 платежей сверх лимита"
        action = (
            "Проверьте, сколько платежей остаётся у клиента после бесплатного лимита."
        )
    else:
        return text, defaults
    a, b = terms.charge_for(old, volume), terms.charge_for(event, volume)
    if a is not None and b is not None:
        effect = Decimal(b) - Decimal(a)
        if effect:
            text += f" {prefix} комиссия на {display(abs(effect))} ₽ {how}."
    return text, action


def payment_amendment(old, new, event):
    """Compare the actual two footnotes. Never infer a new price or a waiver."""
    if (
        event.get("bank") != "uralsib"
        or event.get("service") != "payment"
        or event.get("before") != event.get("amount")
        or event.get("kind") != "Условия"
    ):
        return None

    def footnote(source, row_id):
        row = next(
            (r for r in source["rows"] if r.get("id") == row_id and r.get("approved")),
            None,
        )
        if (
            not row
            or row.get("readerRule") != ural_packages.METHOD
            or "workbook_cell" not in (row.get("proof") or {}).get("checked", [])
            or row.get("service") != "payment"
            or row.get("plan") != event.get("plan")
            or row.get("limit") != event.get("limit")
        ):
            return None
        notes = [
            n.get("quote")
            for n in row.get("footnotes", ())
            if n.get("loc") == ural_packages.loc(84)
        ]
        return notes[0] if len(notes) == 1 else None

    prior = footnote(old, event.get("previousRow"))
    current = footnote(new, event.get("id"))
    addition = 'Исключение: переводы, сформированные в сервисе "Цифровая зарплата".'
    if not prior or current != prior + " " + addition:
        return None
    return (
        "Цена платежа сверх лимита прежняя. В примечание 6 добавили исключение для переводов через «Цифровую зарплату».",
        "Сверьте порядок оплаты зарплатных переводов с договором на сервис. По этой сноске нельзя определить их стоимость.",
        dict(loc=ural_packages.loc(84), quote=addition),
    )


def explain(state, docs, event):
    if not event.get("approved") or not event.get("eventKey") or not event.get("start"):
        return None
    old, new = docs.get(event.get("previous")), docs.get(event.get("doc"))
    if (
        not old
        or not new
        or old.get("bank") != new.get("bank")
        or new.get("bank") != event.get("bank")
    ):
        return None
    prior = evidence(old, event.get("previousRow"), event.get("beforeLoc"))
    next_ = evidence(new, event.get("id"), event.get("loc"))
    if (
        not prior
        or not next_
        or prior["amount"] != event.get("before")
        or next_["amount"] != event.get("amount")
        or prior["unit"] != next_["unit"]
        or next_["unit"] != event.get("unit")
    ):
        return None
    warning = bool(observations.document_warning(state, new))
    impact, action = implication(event)
    extra = {}
    if event.get("bandChanges"):
        edits = progressive_changes.analysis(docs, event)
        if not edits:
            return None
        extra = dict(bandChanges=edits, bandSummary=progressive_changes.describe(edits))
        impact = "Новые ставки применяются только к части суммы в каждом изменившемся диапазоне."
        action = "Сверьте город обслуживания и сумму переводов с начала месяца. Отдельно проверьте исключения для зарплатных выплат."
    amendment = payment_amendment(old, new, event)
    if amendment:
        impact, action, next_["amendment"] = amendment
    if warning:
        action = "Проверить новую редакцию повторно не удалось. Перед решением откройте сборник на сайте банка."
    return dict(
        before=prior,
        after=next_,
        scope=" · ".join(
            i
            for i in (
                event.get("segment"),
                event.get("variant") if event.get("variant") != "Стандарт" else "",
            )
            if i
        ),
        impact=impact,
        action=action,
        warning=warning,
        **extra,
    )


def annotate(state, grouped):
    docs = {d["id"]: d for d in state["docs"] if d.get("id")}
    return [
        dict(item, analysis=note) if (note := explain(state, docs, item)) else item
        for item in grouped
    ]
