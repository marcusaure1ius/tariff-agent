"""Short official descriptions. Never count them as tariff books or verified rates."""

import re
from datetime import date
from hashlib import sha256
from itertools import chain
from urllib.parse import parse_qsl

from bs4 import BeautifulSoup

HELP = {
    "https://sup.modulbank.ru/tariff_payment": "Комиссия за обслуживание",
    "https://sup.modulbank.ru/tariff_discount": "Как сэкономить на обслуживании",
    "https://sup.modulbank.ru/tariff_change": "Как поменять тариф",
}
PSB = "https://www.psbank.ru/business/cashservice/rates"


def reference_url(url):
    """A section anchor is not a different reference. Preserve business filters."""
    if not isinstance(url, str):
        return ""
    clean = url.split("#", 1)[0]
    path, sep, query = clean.partition("?")
    if sep and any(
        not k.lower().startswith("utm_")
        for k, _ in parse_qsl(query, keep_blank_values=True)
    ):
        return ""
    return path.rstrip("/")


def extract(bank, url, html):
    url = reference_url(url)
    if not ((bank == "psb" and url == PSB) or (bank == "modul" and url in HELP)):
        return None
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("nav,script,style,footer,header"):
        tag.decompose()
    text = " ".join(soup.get_text(" ", strip=True).split())
    if bank == "psb":
        start = text.find("Тариф Зачисление наличных и безналичных")
        end = text.find("Тарифы РКО для любого бизнеса", start)
        if start < 0 or end < 0:
            return None
        rows = text[start:end].split("Открыть счет Подробнее")
        if len(rows) < 6 or not all("₽" in row for row in rows[:5]):
            return None
        text = "\n\n".join(row.strip() for row in rows[:5])
        title = "РКО · краткие условия пяти пакетов"
    else:
        title = HELP[url]
        start = text.find("Дата ")
        if (
            title not in text
            or start < 0
            or "публикации" not in text[start : start + 45]
        ):
            return None
        text = (
            text[start:]
            .split("Читайте также")[0]
            .split("Вам помогла эта статья")[0][:6500]
        )
        # Do not replace the last readable edition with just a heading and a date.
        if not re.search(r"\b20[0-9]{2}\b.*[а-яёa-z]", text, re.I):
            return None
    return dict(
        bank=bank,
        url=url,
        title=title,
        content=text,
        hash=sha256(text.encode()).hexdigest(),
    )


def merge(state, entries, stamp):
    received = _instant(stamp)
    if not received:
        return
    for entry in entries:
        if not entry:
            continue
        refs = state.setdefault("references", [])
        prior = next(
            (x for x in refs if x["url"] == entry["url"] and x["active"]), None
        )
        if prior:
            previous = _instant(prior.get("observed"))
            if previous and previous > received:
                continue
            if prior["hash"] == entry["hash"]:
                prior["observed"] = stamp
                continue
            prior["active"] = False
        refs.append(dict(entry, observed=stamp, active=True))


_MONTHS = {
    name: n
    for n, name in enumerate(
        "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
        1,
    )
}
_DATE = re.compile(
    r"^Дата (?:(обновления) )?публикации\s*:?\s*"
    r"([0-9]{1,2}) ([а-яё]+) (20[0-9]{2})(?![0-9а-яёa-z])",
    re.I,
)


def article_date(item, observed):
    """Never interpret a date in the body, a service date or the retrieval as publication."""
    if item["bank"] != "modul" or item["url"] not in HELP or observed is None:
        return {}
    text = " ".join(item["content"].split())
    match = _DATE.match(text)
    if (
        not match
        or len(re.findall(r"Дата (?:обновления )?публикации\b", text, re.I)) != 1
    ):
        return {}
    try:
        value = date(int(match[4]), _MONTHS[match[3].lower()], int(match[2]))
    except (KeyError, ValueError):
        return {}
    if value > observed.date():
        return {}
    return {"updatedOn" if match[1] else "publishedOn": value.isoformat()}


def _instant(value):
    from . import observations, store

    try:
        stamp = observations.instant(value)
        return stamp.astimezone(store.TZ) if stamp else None
    except (TypeError, ValueError, OverflowError):
        return None


def _recent(state, item, observed, now):
    """A later request for a page need not produce a new readable reference."""
    from . import observations

    bank = item["bank"]
    checks = chain(
        [state.get("checks", {}).get(bank, {})],
        reversed(state.get("check_history", ())),
    )
    best = None
    pending = None
    for check in checks:
        if check.get("key", bank) != bank:
            continue
        at = _instant(check.get("date"))
        if at and (at <= observed or at > now):
            continue
        for visit in check.get("attempts", []):
            status = visit.get("state")
            if (
                status not in ("ok", "error", "parse_error", "deferred")
                or visit.get("channel", "tariffs") != "tariffs"
                or visit.get("kind", "page") not in ("page", "terms")
                or visit.get("region")
                or visit.get("segment")
                or reference_url(visit.get("url", "")) != item["url"]
            ):
                continue
            stamp = _instant(visit.get("at")) or at
            if not stamp or not observed < stamp <= now:
                continue
            if status == "deferred":
                pending = max(pending or stamp, stamp)
                continue
            rank = (stamp, {"ok": 0, "error": 1, "parse_error": 2}[status])
            if not best or rank > best[0]:
                best = rank, visit
    fields = {}
    if pending and (not best or pending > best[0][0]):
        fields["deferredAt"] = pending.isoformat()
    if best:
        (stamp, _), record = best
        code = observations.failure_cause(
            dict(record, reason=record.get("reason") or "")
        )
        fields.update(
            attemptedAt=stamp.isoformat(),
            status=record["state"] if code else "notExtracted",
            note=observations.CAUSES[code][0]
            if code
            else "Страница открылась, но извлечь справку повторно не удалось.",
        )
    elif pending:
        fields.update(
            status="deferred",
            note="Ссылку проверим в следующем обходе. Запрос не отправляли.",
        )
    return fields


def describe(state, item, now):
    from . import observations

    observed = _instant(item.get("observed"))
    info = dict(
        status="read",
        publishedOn=None,
        updatedOn=None,
        attemptedAt=None,
        deferredAt=None,
        note="",
    )
    if observed is None or observed > now:
        info.update(
            status="unknown", note="Не удалось подтвердить время получения текста."
        )
    else:
        info.update(article_date(item, observed))
        info.update(_recent(state, item, observed, now))
        if info["status"] == "read" and observations.age(item["observed"], now):
            info.update(
                status="stale", note="Справку не перечитывали сутки или дольше."
            )
    return info


def active(state):
    from . import store

    now = _instant(store.now())
    return [
        dict(item, reading=describe(state, item, now))
        for item in state.get("references", [])
        if item.get("active")
    ]
