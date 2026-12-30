"""Bridge reviewed calculator editions to otherwise blank cells, outside dated comparisons."""

import re
from collections import defaultdict

from . import observations, published_packages, reference_fees, scenarios, store


def quote(bank, plan, service, row, pages, segment):
    """Match the reviewed amount AND the context of its column or clause. Fail closed."""
    free = row["free"]
    value = row["price"] if service == "payment" else row["monthly"]
    if not value or value != int(value):
        return None
    money = f"{int(value):,}".replace(",", r"\s*")
    if bank == "alfa" and service == "payment" and free:
        pattern = rf"с\s+1\s+по\s+{free}\s+перевод\s+\(включительно\)\s+0\s+руб\.\s+-\s+с\s+{free + 1}\s+перевода\s+{money}\s+руб\.\s+За\s+каждый\s+перевод"
    elif bank == "alfa" and service == "monthly":
        pattern = rf"Ежемесячное обслуживание \(при неавансовой форме\s+оплаты\)\s+{money}\s+руб\."
    elif bank == "vtb" and service == "payment" and free:
        pattern = rf"{free} платежей;\s+с {free + 1}-го платежа –\s+{money} ₽"
    elif bank == "vtb" and service == "monthly":
        pattern = r"Стоимость пакета:[^\n]{1,180}"
    elif bank == "tbank":
        pattern = (
            r"ИП и юр\. лицам в другие банки по номеру счета\s+или через Систему Быстрых Платежей \(СБП\) \d+ ₽ \d+ ₽ \d+ ₽"
            if service == "payment"
            else r"Обслуживание Месяц [\s\S]{1,560}?(?=\nГод )"
        )
    elif bank == "tochka" and service == "payment" and free:
        part = r"(?:шт\. бесплатно,\s+свыше -|штук – входит в Тарифный пакет, свыше -)"
        pattern = rf"(?<!\d){free}\s+{part}\s+{money}\s+рублей\s+за\s+каждый\s+платеж"
    elif bank == "wb" and service == "payment" and free:
        pattern = rf"Свыше\s+{free}\s+переводов\s+-\s+{money}\s+руб.\s+за\s+каждый"
    elif bank == "wb" and service == "monthly":
        pattern = rf"1\.2\.[12]\. Для Клиента - {segment}\s+[^\n]+"
    elif bank == "raif" and service == "monthly":
        pattern = r"1\.1\.1\. Ежемесячная плата за обслуживание по Пакету[^\n]+"
    elif bank == "raif" and service == "payment" and free:
        pattern = rf"при превышении лимита по количеству включенных платежей в Пакет\s+{money} руб."
    else:
        return None
    for loc, page in pages:
        if bank == "wb" and service == "payment":
            page = page.partition("4.3.2.2.")[0]
        if bank == "tbank" and plan not in page:
            continue
        match = re.search(pattern, page, re.I)
        if match and re.search(rf"(?<!\d){money}\s*(?:руб|₽)", match[0], re.I):
            return loc, match[0]


def offers(state, day, q):
    result = calculator(state, day, q)
    published_packages.add_offers(result, state, day, q)
    reference_fees.add_offers(result, state, day, q)
    return result


def calculator(state, day, q):
    """Moscow case study only. No fallback to an unverified source, other geography or date."""
    if (
        q.region != "Москва"
        or q.category
        or q.service not in ("", "payment", "monthly")
        or day > store.now()[:10]
    ):
        return {}
    if not any(d.get("hash") in scenarios.EDITIONS.values() for d in state["docs"]):
        return {}
    segment = q.segment or "ЮЛ"
    if segment not in ("ИП", "ЮЛ"):
        return {}
    sample = scenarios.Scenario(region="Москва", segment=segment)
    bases, others = scenarios.calculate(state, sample, all_bases=True)
    docs = {d["id"]: d for d in state["docs"]}
    sources = defaultdict(dict)
    originals = {}
    for row in bases + others:
        if not row["evidence"]:
            continue
        doc = docs[row["evidence"][0]["doc"]]
        if not doc.get("url", "").startswith("https://") or not doc.get("capture"):
            continue
        # No historical retrofilling from an undated fee sheet.
        if any(
            (
                d.get("start")
                or (d["date"][:10] if day == store.now()[:10] else "9999-12-31")
            )
            > day
            or (d.get("end") or "9999-12-31") < day
            or not d.get("capture")
            for d in [docs[r["doc"]] for r in row["evidence"]]
        ):
            continue
        if doc["id"] not in originals:
            try:
                originals[doc["id"]] = store.pages(doc)
            except (OSError, ValueError):
                originals[doc["id"]] = {}
        pages = [
            (r["loc"], originals[doc["id"]].get(r["loc"], ""))
            for r in row["evidence"]
            if r["doc"] == doc["id"]
        ]
        for service in ("payment", "monthly"):
            if q.service and q.service != service:
                continue
            found = quote(doc["bank"], row["plan"], service, row, pages, segment)
            if not found:
                continue
            loc, text = found
            sources[doc["bank"]].setdefault(service, []).append(
                dict(
                    plan=row["plan"],
                    amount=row["price"] if service == "payment" else row["monthly"],
                    unit="₽/платёж" if service == "payment" else "₽/мес.",
                    limit=row["free"] if service == "payment" else None,
                    segment=segment,
                    region=sample.region,
                    note=row["note"],
                    start=doc.get("start"),
                    doc=doc["id"],
                    digest=doc["hash"],
                    source=doc["url"],
                    loc=loc,
                    quote=text,
                    warning=observations.document_warning(state, doc),
                )
            )
    return dict(sources)
