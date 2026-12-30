"""Current Alfa book excerpts. These are never dated tariffs or calculation inputs."""

import re

from . import alfa_bands, alfa_books, fingerprints, scenarios, sources, store, terms
from .alfa_books import passage
from .catalog import category

# Exact extracted text of each reviewed PDF, including headings, exceptions and
# footnotes. The original file has an independent byte check in alfa_books.
LAYERS = {
    "SP397": "508c5ec245ed9ebf68e9819b01e3a5df2b5f85bc435ce9a57795f40f5d346717",
    "SP384": "68d55fbf8385dca057e28e522b80186f93808cc10d4c4f6dfec19ff1489b253a",
    "SP188": "7714450fc4ab165f00a1f21192970d49a3dbe427549c755f9716c71d261acfd9",
    "SP308": "80e95d92c74a7e2b63b29055ced924f55207f3f9a46edeb5cb272096636ccf42",
    "SP385": "0c82f56ce77c5b3bed9df15e19da376b1becaef8ada1c8bb964446b4fc7a1a2f",
    "SP377": "61dfd6b0dc05eb77f3981aff280cbb7118638f94e11ad3c63fccd8c940161617",
    "SP383": "e3b245a704ebaa7cf1c225bdbaa89fe32221215ff19943365d4836549decd5a2",
    "SP313": "13332d9090b333fb7d80d4d161ee255fb8aa544e15a16ae06a0494d241fc6b5f",
}
# Page, first line (zero-based), exclusive end, and restrictions on joining.
SCOPE = {
    "SP384": (
        4,
        32,
        40,
        "Новым клиентам при открытии счёта. Выручка клиента или группы до 350 млн ₽ в год, один рублёвый счёт и «Альфа-Бизнес Онлайн».",
    ),
    "SP377": (4, 48, 54, "Нужны рублёвый счёт и «Альфа-Бизнес Онлайн»."),
    "SP397": (4, 49, 52, "Нужны рублёвый счёт и «Альфа-Бизнес Онлайн»."),
    "SP383": (
        3,
        32,
        43,
        "Для новых клиентов без открытых расчётных и специальных счетов. Действующим клиентам доступны отдельные условия подключения.",
    ),
    "SP313": (
        4,
        25,
        37,
        "Для новых клиентов без открытых расчётных счетов в банке. Обязательны «Альфа-Бизнес Онлайн» и «Индикатор риска».",
    ),
    "SP385": (4, 4, 6, "С 15.07.2024 подключение только по решению банка."),
    "SP308": (4, 4, 6, "С 20.09.2022 подключение только по решению банка."),
    "SP188": (4, 4, 6, "С 20.09.2022 подключение только по решению банка."),
}
# The clause defining the actual counter (including other counted operations)
# is just before the price table. SP188 shows a count but no confirmed period.
COUNTERS = {
    "SP384": (29, 32),
    "SP377": (58, 62),
    "SP397": (64, 69),
    "SP313": (65, 70),
    "SP385": (41, 46),
    "SP308": (80, 84),
}


def single(text, pattern):
    (found,) = list(re.finditer(pattern, text, re.M))
    return found


def monthly(code, pages):
    _, amount, _, _, page, _ = scenarios.ALFA[code]
    loc = f"Стр. {page}"
    text = pages[loc]
    options = {}
    proof = []
    if code == "SP384":
        price = single(
            text,
            r"^1\.3\.19\.1\.\s*Ежемесячное обслуживание \(при неавансовой форме оплаты\)\s+до 1 000 000 включительно 0 руб\.\s+свыше 1 000 000 (990) руб\.",
        )
        options["waiver"] = dict(
            metric="monthlyIncomingAtMost", atMost=1000000, amount=0
        )
        note = "При зачислениях до 1 млн ₽ включительно обслуживание бесплатно. Если за месяц поступило больше, плата составит 990 ₽. В сноске 6 указано, какие поступления учитывает банк."
        proof.extend([passage(pages, 7, 34, 40), passage(pages, 7, 60, 80)])
    elif code == "SP383":
        price = single(
            text,
            r"^1\.3\.19\.1\.\s*Ежемесячное обслуживание \(при неавансовой форме\s+оплаты\)\s+(0) руб\.",
        )
        note = "За обслуживание счёта плата не взимается. Зачисления оплачиваются отдельно по шкале из п. 2.3.1 с учётом исключений."
        proof.extend([passage(pages, 30, 3, 8), passage(pages, 30, 31, 47)])
        options["qualifier"] = "Отдельная комиссия за зачисления"
    else:
        price = single(
            text,
            r"^1\.3\.19\.2\.\s*Ежемесячное обслуживание \(при авансовой форме\s+оплаты\)\s+(\d+)\s+руб\. За счет",
        )
        note = "Стоимость обслуживания рублёвого счёта за месяц при авансовой оплате."
        options["qualifier"] = "При оплате авансом"
        if code == "SP313":
            note += " " + scenarios.RISK_NOTE
            proof.extend([passage(pages, 15, 36, 42), passage(pages, 15, 54, 63)])
        if int(price[1]) != amount:
            raise ValueError("Цена расходится с проверенной редакцией")
        options["prepaid"] = []
        for n, count in (
            [(3, 3), (4, 6), (5, 12)] if code in ("SP188", "SP397") else [(5, 12)]
        ):
            prepaid = single(
                text,
                rf"^1\.3\.19\.{n}\.\s*\w+ обслуживание \({count} месяц\w+\)\s+(\d+)\s+руб\. За счет",
            )
            proof.append(dict(loc=loc, quote=prepaid[0]))
            options["prepaid"].append(
                dict(loc=loc, months=count, amount=int(prepaid[1]))
            )
    return dict(
        service="monthly",
        amount=int(price[1]),
        unit="₽/мес.",
        loc=loc,
        quote=price[0],
        note=note,
        conditions=proof,
        **options,
    )


def payment(code, pages):
    _, _, limit, amount, _, page = scenarios.ALFA[code]
    loc = f"Стр. {page}"
    text = pages[loc]
    header = r"^2\.1\.2\.3\.\s*Переводы по распоряжениям Клиентов, полученным\s+по Системе / ИС «Одно окно» в период, указанный в\s+строке 4 Приложения №2 к\s+настоящим Тарифам\s+"
    proof = []
    note = "Электронные переводы по п. 2.1.2.3 в часы из строки 4 приложения № 2. Для срочных переводов и переводов физлицам действуют отдельные условия."
    if limit is None:
        match = single(text, header + r"(0) руб\.")
    else:
        match = single(
            text,
            header
            + rf"- с 1 по {limit} перевод \(включительно\) 0 руб\.\s+- с {limit + 1} перевода (\d+) руб\. За каждый перевод",
        )
        if code in COUNTERS:
            proof.append(passage(pages, page - 1, *COUNTERS[code]))
            note += (
                " При подсчёте лимита банк учитывает и другие операции из условий ниже."
            )
        else:
            note += (
                " В таблице указано число переводов. Период подсчёта требует уточнения."
            )
    if int(match[1]) != amount:
        raise ValueError("Цена перевода расходится с проверенной редакцией")
    return dict(
        service="payment",
        amount=amount,
        unit="₽/платёж",
        limit=limit,
        counterUnclear=code == "SP188",
        loc=loc,
        quote=match[0],
        note=note,
        conditions=proof,
    )


def read(doc, url, check, code, day):
    issue = alfa_books.issue(code)
    if (
        issue.isoformat() > day
        or not doc.get("date")
        or doc["date"][:10] > day
        or not alfa_books.intact(doc, url, check, code)
    ):
        return []
    pages = store.pages(doc)
    if not isinstance(pages, dict) or fingerprints.digest(pages) != LAYERS[code]:
        return []
    page, lo, hi, scope = SCOPE[code]
    requirement = passage(pages, page, lo, hi)
    rows = [monthly(code, pages), payment(code, pages)]
    for service in alfa_bands.SECTIONS:
        try:
            rows.append(alfa_bands.read(code, pages, service))
        except (KeyError, IndexError, TypeError, ValueError):
            # Each scale needs its own checked section and counter.
            continue
    for row in rows:
        row["conditions"].append(requirement)
        row.update(
            kind="alfaBook",
            serviceScope=scope,
            rule=requirement["loc"],
            restricted=code in ("SP188", "SP308", "SP385"),
            plan=scenarios.ALFA[code][0],
            doc=doc["id"],
            digest=doc["hash"],
            source=url,
            edition=issue.isoformat(),
            observed=check["date"],
            region="",
            segment="ИП" if row["service"] == "own" else "ИП и ЮЛ",
            comparable=False,
        )
    return rows


def add_offers(out, state, day, q):
    check = state.get("checks", {}).get("alfa", {})
    services = {
        key
        for key in ("monthly", "payment", *alfa_bands.SECTIONS)
        if (key != "own" or q.segment != "ЮЛ")
        and (not q.service or q.service == key)
        and (not q.category or category(terms.SERVICES[key][0]) == q.category)
    }
    if (
        not services
        or q.segment not in ("", "ИП", "ЮЛ")
        or day != store.now()[:10]
        or not check.get("captureId")
        or check.get("date", "")[:10] != day
    ):
        return
    listed = {
        s["url"]
        for s in sources.inventory(state, "alfa")
        if s["kind"] == "file" and not s.get("region") and not s.get("segment")
    }
    for url, code in alfa_books.book_urls().items():
        if url not in listed:
            continue
        docs = [
            d
            for d in state["docs"]
            if d.get("active")
            and d.get("bank") == "alfa"
            and d.get("url") == url
            and not d.get("duplicateOf")
        ]
        if len(docs) != 1:
            continue
        try:
            rows = read(docs[0], url, check, code, day)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
        for row in rows:
            if row["service"] not in services:
                continue
            items = out.setdefault("alfa", {}).setdefault(row["service"], [])
            items.append(row)
