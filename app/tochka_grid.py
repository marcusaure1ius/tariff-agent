"""Read the public Tochka term table without mixing hidden tabs or the calculator.

Match the declared product rows in both page components against the rendered
table. Do not execute JavaScript, store application state, or infer a missing
term. Rates are observations only, never a payable offer.
"""

import hashlib
import json
import re
from decimal import Decimal

from . import site_packages
from .source_map import PLACEMENTS

URL = PLACEMENTS["tochka"]["deposit"]
LOC = "На сайте банка"
BANDS = ((1, 1), (2, 13), (14, 44), (45, 89), (90, 179), (180, 365))
TABS = (
    ("UNIVERSAL", "Универсальный", BANDS),
    ("UNIVERSAL_PLUS", "Универсальный+", BANDS[1:]),
    ("AUTOOVERNIGHT", "Авторазмещение", BANDS[:1]),
)
MARK = "Вкладка Точки · "
HEAD = "Срок депозита в днях"
COLUMN = "Процентная ставка за год"
INTRO = "Открывайте депозит на 1 ночь"
NEXT = "Храните деньги в безопасности"
CONTEXT = "e9aff4c07e2dd15d9d18eebf2c1614b413161254b951fe4cd181b15e8673ce73"
MONEY = re.compile(r"(?:0|[1-9][0-9]?)(?:\.[0-9]{2})")
PERCENT = re.compile(r"(?:0|[1-9][0-9]?)(?:,[0-9]{1,2})?%")
SLOT = re.compile(r'"(products|rates)"\s*:\s*(?=\[\s*\{\s*"productType")')
UNSAFE = re.compile(
    r"для (?:физических лиц|физлиц|нерезидентов)|архивн\w+ (?:депозит|услови|тариф)|рекламн\w+ пример|промоставк|условия акции",
    re.I,
)


def term(pair):
    start, stop = pair
    return str(start) if start == stop else f"{start}–{stop}"


def distinct(items):
    values = dict(items)
    if len(values) != len(items):
        raise ValueError("Duplicate public field")
    return values


def declared(items):
    if not isinstance(items, list) or len(items) != len(TABS):
        return None
    rates = []
    for row, (code, title, bands) in zip(items, TABS, strict=True):
        if (
            not isinstance(row, dict)
            or set(row) != {"productType", "name", "rates"}
            or (row["productType"], row["name"]) != (code, title)
        ):
            return None
        if not isinstance(row["rates"], list) or len(row["rates"]) != len(bands):
            return None
        for data, pair in zip(row["rates"], bands, strict=True):
            if not isinstance(data, dict) or set(data) != {"rate", "dayFrom", "dayTo"}:
                return None
            value = data["rate"]
            if (
                not isinstance(value, str)
                or not MONEY.fullmatch(value)
                or Decimal(value) <= 0
                or type(data["dayFrom"]) is not int
                or type(data["dayTo"]) is not int
                or (data["dayFrom"], data["dayTo"]) != pair
            ):
                return None
            rates.append(Decimal(value))
    return rates


def page_rows(doc):
    """Parse only the two small public rate arrays inside data frames."""
    fragments = []
    prefix = "self.__next_f.push("
    for script in doc.find_all("script"):
        body = (script.string or "").strip().removesuffix(";")
        if not body.startswith(prefix + "[1,") or not body.endswith(")"):
            continue
        if len(body) > 2_000_000:
            return None
        frame = json.loads(body[len(prefix) : -1])
        if len(frame) != 2 or not isinstance(frame[1], str):
            return None
        fragments.append(frame[1])
    text = "".join(fragments)
    if text.count('"productType"') != 2 * len(TABS):
        return None
    result = {}
    parse = json.JSONDecoder(object_pairs_hook=distinct)
    for match in SLOT.finditer(text):
        if match[1] in result:
            return None
        rows, _ = parse.raw_decode(text[match.end() : match.end() + 4096])
        result[match[1]] = declared(rows)
    if result.get("products") and result["products"] == result.get("rates"):
        return result["rates"]
    return None


def clean(tag):
    return " ".join(tag.get_text(" ", strip=True).split())


def shown(text):
    if not PERCENT.fullmatch(text):
        return None
    value = Decimal(text[:-1].replace(",", "."))
    return value if value > 0 else None


def table(doc):
    try:
        (block,) = doc.select('[data-at="rates"]')
        (strip,) = block.select('[data-at="rate-tabs"]')
        tabs = strip.select('[data-at="tab"][role="tab"]')
        (grid,) = block.select('[data-at="rate-content"] [data-at="rates-table"]')
        (header,) = grid.select('[data-at="rates-table-header"]')
        (body,) = grid.select('[data-at="rates-table-body"]')
        if [clean(n) for n in header.find_all(recursive=False)] != [HEAD, COLUMN]:
            return None
        if [
            any(c.endswith("_active") for c in tab.get("class", [])) for tab in tabs
        ] != [True, False, False]:
            return None
        if [clean(node) for node in tabs] != [name for _, name, _ in TABS]:
            return None
        cells = body.find_all(recursive=False)
        rates = page_rows(doc)
        if not rates or len(cells) != len(rates) * 2:
            return None
        lines = []
        for i, pair in enumerate(pair for _, _, bands in TABS for pair in bands):
            day, price = cells[2 * i : 2 * i + 2]
            if any(
                n.name != "p"
                or n.find(True)
                or any(c.endswith("_hideRateItem") for c in n.get("class", []))
                != (i >= len(BANDS))
                or any(n.has_attr(key) for key in ("style", "hidden", "aria-hidden"))
                for n in (day, price)
            ):
                return None
            if clean(day) != term(pair) or shown(clean(price)) != rates[i]:
                return None
            lines.extend([clean(day), clean(price)])
        return lines
    except (ValueError, TypeError, AttributeError, RecursionError, IndexError):
        return None


def annotate(lines, verified):
    # Normal HTML cannot declare its own group boundaries. Never copy data
    # from another visit into an otherwise identical page.
    if any(s.startswith(MARK) for s in lines):
        return [s for s in lines if not s.startswith(MARK)]
    if not verified or lines.count(HEAD) != 1:
        return lines
    start = lines.index(HEAD) + 2
    if lines[start - 1 : start + len(verified) + 1] != [COLUMN, *verified, NEXT]:
        return lines
    result = lines[:start]
    index = start
    for _, name, bands in TABS:
        result.append(MARK + name)
        result.extend(lines[index : index + len(bands) * 2])
        index += len(bands) * 2
    return result + lines[index:]


def context(lines):
    """Validate audience, amount, maturity, early exit, publication caveat and labels."""
    keys = (
        "Депозиты и овернайты для бизнеса",
        "Расчёт предварительный.",
        "В Точка Банке есть два вида депозитов.",
        "Срок депозита для бизнеса",
        "Размещать деньги на депозитах для бизнеса",
        "В обоих случаях открыть вклад",
        "Депозиты для бизнеса похожи",
        "В Точка Банке депозиты можно открыть",
    )
    parts = []
    for prefix in keys:
        hits = [x for x in lines if x.startswith(prefix)]
        if len(hits) != 1:
            return None
        parts.extend(hits)
    if lines.count(INTRO) != 1 or lines.count(COLUMN) != 1 or lines.count(NEXT) != 1:
        return None
    pos = lines.index(INTRO)
    block = lines[pos : lines.index(COLUMN) + 1]
    body = "\n".join([*parts[:2], *block, NEXT, *parts[2:]])
    if hashlib.sha256(body.encode()).hexdigest() != CONTEXT:
        return None
    return dict(
        disclaimer=parts[1],
        early=parts[2],
        limits=parts[3],
        audience=parts[4],
        currency=parts[7],
        manual="\n".join(block[2:8]),
        terms="\n".join(block[12:18]),
    )


def read(text):
    if not text:
        return None
    audience = text.replace("предназначены не для физлиц, а для ИП и компаний.", "", 1)
    if UNSAFE.search(audience) or site_packages.OUTSIDE.search(audience):
        return None
    lines = text.splitlines()
    if (
        lines.count(HEAD) != 1
        or sum(s.startswith(MARK) for s in lines) != len(TABS)
        or not (proof := context(lines))
    ):
        return None
    start = lines.index(HEAD) + 2
    if lines[start - 1 : start] != [COLUMN]:
        return None
    index = start
    tabs = []
    for _, name, bands in TABS:
        if lines[index : index + 1] != [MARK + name]:
            return None
        index += 1
        rows = []
        for pair in bands:
            if (
                index + 1 >= len(lines)
                or lines[index] != term(pair)
                or not shown(lines[index + 1])
            ):
                return None
            rows.append(lines[index + 1])
            index += 2
        tabs.append(rows)
        proof[name] = "\n".join(lines[index - len(rows) * 2 : index])
    if lines[index : index + 1] != [NEXT]:
        return None
    proof["header"] = "\n".join([HEAD, COLUMN])
    return tabs, proof


def catalog(page):
    if (
        not page
        or page.bank != "tochka"
        or page.kind != "page"
        or page.item.get("clipped")
        or page.item.get("url") != URL
        or page.item.get("source") != URL
    ):
        return None
    text = page.blocks.get(LOC, "")
    if hashlib.sha256(text.encode()).hexdigest() != page.item.get("hash"):
        return None
    return read(text)


def notice(page):
    parsed = catalog(page)
    if not parsed:
        return None
    (standard, flexible, _), parts = parsed
    keys = (
        "header",
        "Универсальный",
        "Универсальный+",
        "terms",
        "early",
        "limits",
        "currency",
        "audience",
        "disclaimer",
    )
    return dict(
        program="tochka-universal",
        title="Депозиты «Универсальный» и «Универсальный+»",
        summary=(
            "От 100 тыс. до 1 млрд ₽ на срок до 365 дней. Для ИП и компаний, которые являются резидентами РФ. "
            "Заявки и переводы банк обрабатывает в рабочие дни."
        ),
        action=(
            "Досрочный возврат доступен только для «Универсального+». В этом случае ставка снизится до 0,01%. "
            "Точные условия банк покажет при подаче заявки в интернет-банке."
        ),
        proof=[
            dict(
                page.evidence(LOC, parts[k]),
                heading=k if k in ("Универсальный", "Универсальный+") else "",
            )
            for k in keys
        ],
        observed=page.last,
        termTable=[
            dict(
                start=start,
                end=end,
                standard=standard[i],
                flexible=flexible[i - 1] if i else None,
            )
            for i, (start, end) in enumerate(BANDS)
        ],
    )


def selection(scenario):
    return choose(
        scenario.days,
        amount=scenario.amount,
        currency=scenario.currency,
        promo=scenario.promo,
        early=scenario.early,
    )


def choose(days, *, amount=None, currency="RUB", promo=False, early=False):
    reasons = []
    if currency != "RUB":
        reasons.append("Банк принимает только рубли.")
    elif amount is not None and not 100_000 <= amount <= 1_000_000_000:
        reasons.append("Сумма выходит за пределы опубликованного диапазона.")
    if promo:
        reasons.append("Для акции нет подтверждённой ставки.")
    if early:
        reasons.append("Таблица показывает ставки при возврате в срок.")
    index = next((i for i, (a, b) in enumerate(BANDS) if a <= days <= b), None)
    if index is None:
        reasons.append("Банк не указал ставку для этого срока.")
    if reasons:
        return dict(row=None, note=" ".join(reasons))
    return dict(
        row=index,
        note="На один день указана ставка только для «Универсального»."
        if index == 0
        else "",
    )


def cross_check(notice, page, raw):
    parsed = catalog(page)
    if not parsed:
        return notice
    tabs, parts = parsed
    notice["proof"].extend(
        [
            page.evidence(LOC, parts["manual"]),
            dict(page.evidence(LOC, parts["Авторазмещение"]), heading="Авторазмещение"),
        ]
    )
    if shown(tabs[2][0]) != Decimal(raw.replace(",", ".")):
        notice["title"] = "У Точки расходятся ставки автоовернайта"
        notice["summary"] = (
            "В каталоге и на странице автоовернайта разные ставки. Радар не выбрал ни одну из них."
        )
        notice["discrepancy"] = True
    else:
        notice["summary"] += (
            " Вручную можно разместить от 100 тыс. ₽. Для этого варианта ставку нужно проверять отдельно."
        )
    return notice


def edits(older, newer, *, complete):
    """Only term-deposit rows. The automatic overnight has its own source."""
    if not complete:
        return []
    left, right = read(older), read(newer)
    if not left or not right:
        return []
    result = []
    for i, (_, name, bands) in enumerate(TABS[:2]):
        for j, (start, end) in enumerate(bands):
            before, after = left[0][i][j], right[0][i][j]
            if shown(before) != shown(after):
                result.append(
                    dict(plan=name, start=start, end=end, before=before, after=after)
                )
    return result


def validated(changes):
    """Whitelist only observed deposit terms for search and personal tasks."""
    allowed = {(name, a, b) for _, name, bands in TABS[:2] for a, b in bands}
    if not isinstance(changes, list) or not 0 < len(changes) <= len(allowed):
        return []
    result = []
    for row in changes:
        if not isinstance(row, dict):
            return []
        key = row.get("plan"), row.get("start"), row.get("end")
        if (
            not isinstance(key[0], str)
            or type(key[1]) is not int
            or type(key[2]) is not int
            or key not in allowed
            or not all(
                isinstance(row.get(k), str) and shown(row[k])
                for k in ("before", "after")
            )
            or shown(row["before"]) == shown(row["after"])
        ):
            return []
        allowed.remove(key)
        result.append({k: row[k] for k in ("plan", "start", "end", "before", "after")})
    return result


def summary(changes):
    first = changes[0]
    days = term((first["start"], first["end"]))
    end = first["end"]
    unit = "дней"
    if end % 100 not in range(11, 15):
        if end % 10 == 1:
            unit = "день"
        elif end % 10 in (2, 3, 4):
            unit = "дня"
    label = f"{days} {unit}"
    other = len(changes) - 1
    noun = "изменение" if other == 1 else ("изменения" if other < 5 else "изменений")
    tail = f". Ещё {other} {noun}." if other else ""
    return (
        f"Депозит «{first['plan']}» · {label}",
        f"{first['before']} → {first['after']} годовых{tail}",
    )
