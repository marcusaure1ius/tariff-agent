"""Compare matching cash bands and intersecting term ranges in observed УБРиР tables.

A grid is anchored to the catalogue from the same successful visit. Other
content, e.g. a promotion after the table, is never sufficient evidence.
"""

import re
from datetime import datetime

from . import deposit_grid as grid
from .deposit_inputs import DAYS, RUB, rubles
from .source_map import PLACEMENTS

CATALOG = PLACEMENTS["ubrr"]["deposit"]
DETAIL = grid.DETAIL
PLAN = "айДепозит"
MAX_EDITS = (2 * 64 - 1) * len(grid.BOUNDS)


def target(item):
    return (item.get("bank"), item.get("url")) == ("ubrr", DETAIL)


def unscoped(item, url):
    return (
        item.get("bank") == "ubrr"
        and item.get("source") == item.get("url") == url
        and not item.get("region")
        and not item.get("segment")
    )


def read(catalog_text, detail_text):
    found = grid.catalogue(catalog_text)
    if not found:
        return None
    parsed = grid.parse_table(detail_text, grid.rate(found[1]))
    return parsed[0] if parsed else None


def pair(item, check, versions, observed, read_text):
    """Missing catalogue? A retry may still certify this very edition once."""
    if not unscoped(item, DETAIL) or not item.get("active"):
        return False
    for url in (CATALOG, DETAIL):
        hits = [
            a
            for a in check.get("attempts", [])
            if a.get("url") == url and not a.get("region") and not a.get("segment")
        ]
        if len(hits) != 1:
            return False
        hit = hits[0]
        try:
            when = datetime.fromisoformat(hit.get("at", check["date"]))
            lag = (datetime.fromisoformat(check["date"]) - when).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return False
        if (
            hit.get("channel", "tariffs") != "tariffs"
            or hit.get("kind") != "page"
            or hit.get("state") != "ok"
            or hit.get("deferredAt")
            or not when.tzinfo
            or not 0 <= lag < 86400
        ):
            return False
    peers = [p for p in versions.values() if p.get("active") and unscoped(p, CATALOG)]
    if len(peers) != 1:
        return False
    catalog = peers[0]
    if not all(
        p["id"] in check["pageIds"] and observed(p, check) for p in (item, catalog)
    ):
        return False
    try:
        if not read(read_text(catalog), read_text(item)):
            return False
    except (ValueError, OSError):
        return False
    item["gridChecked"] = check["captureId"]
    if item.get("gridReceipt"):
        return False
    item["gridReceipt"] = dict(
        catalog=catalog["id"], capture=check["captureId"], at=check["date"]
    )
    return True


def linked(item, versions):
    """The programme and the matching catalogue must both cover the observation."""
    proof = item.get("gridReceipt")
    if not isinstance(proof, dict) or set(proof) != {"catalog", "capture", "at"}:
        return None
    if not all(isinstance(v, str) and v for v in proof.values()):
        return None
    catalog = versions.get(proof["catalog"])
    if not catalog or not unscoped(catalog, CATALOG) or not unscoped(item, DETAIL):
        return None
    try:
        at = datetime.fromisoformat(proof["at"])
        if at.tzinfo and all(
            datetime.fromisoformat(p["first"])
            <= at
            <= datetime.fromisoformat(p["last"])
            for p in (catalog, item)
        ):
            return catalog
    except (ValueError, TypeError, KeyError, OverflowError):
        pass
    return None


def edits(older, newer, versions, left, right, read_text):
    old_catalog = linked(older, versions)
    new_catalog = linked(newer, versions)
    if not old_catalog or not new_catalog:
        return []
    a, b = older["gridReceipt"], newer["gridReceipt"]
    if a["capture"] == b["capture"] or datetime.fromisoformat(
        a["at"]
    ) >= datetime.fromisoformat(b["at"]):
        return []
    try:
        earlier = read(read_text(old_catalog), left)
        later = read(read_text(new_catalog), right)
    except (ValueError, OSError):
        return []
    return compare(earlier, later) if earlier and later else []


def rate_text(v):
    return format(v, "f").replace(".", ",") + "%"


def cell(start, end, band, old, new):
    return dict(
        plan=PLAN,
        start=start,
        end=end,
        band=band,
        minimum=grid.BOUNDS[band],
        maximum=grid.BOUNDS[band + 1] if band + 1 < len(grid.BOUNDS) else None,
        amountRange=grid.HEADERS[band] + " ₽",
        before=rate_text(old),
        after=rate_text(new),
    )


def compare(left, right):
    """A split in the list of periods must not move the following rows."""
    edits = []
    for x in left["rows"]:
        for y in right["rows"]:
            start = max(x["start"], y["start"])
            end = min(x["end"], y["end"])
            if start > end:
                continue
            for col, (old, new) in enumerate(
                zip(x["values"], y["values"], strict=True)
            ):
                if old != new:
                    edits.append(cell(start, end, col, old, new))
    return edits


def validated(rows):
    """Rebuild only public fields. Reject overlapping rows and forged bounds."""
    if not isinstance(rows, list) or not 0 < len(rows) <= MAX_EDITS:
        return []
    clean = []
    previous = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("plan") != PLAN:
            return []
        a, b, col = (row.get(k) for k in ("start", "end", "band"))
        if (
            not all(type(x) is int for x in (a, b, col))
            or not 1 <= a <= b <= 180
            or not 0 <= col < len(grid.BOUNDS)
            or a <= previous.get(col, 0)
        ):
            return []
        raw = [row.get(k) for k in ("before", "after")]
        if not all(
            isinstance(v, str) and re.fullmatch(grid.RATE + "%", v) for v in raw
        ):
            return []
        old, new = map(grid.rate, raw)
        if min(old, new) <= 0 or old == new:
            return []
        canonical = cell(a, b, col, old, new)
        if any(
            type(row.get(k)) is not type(v) or row.get(k) != v or k not in row
            for k, v in canonical.items()
        ):
            return []
        previous[col] = b
        clean.append(canonical)
    return clean


def summary(rows):
    first = rows[0]
    lo, hi = first["start"], first["end"]
    period = f"{lo}–{hi}" if lo != hi else str(lo)
    count = len(rows) - 1
    tail = f". Других изменений в таблице · {count}." if count else ""
    return (
        f"«{PLAN}» · {period} дн. · {first['amountRange']}",
        f"{first['before']} → {first['after']} годовых{tail}",
    )


def dimensions(text):
    """Extract at most one amount and one term. Never round across a boundary."""
    q = " ".join(
        text.casefold().replace("ё", "е").replace("–", "-").replace("—", "-").split()
    )
    q = re.sub(r"\bна сутки\b", "на одни сутки", q)
    periods = list(DAYS.finditer(q))
    amounts = list(RUB.finditer(q))
    if (
        len(periods) > 1
        or len(amounts) > 1
        or re.search(
            r"(?:от|до|свыше|более|меньше|около|примерно|минус|больше|менее|между)\s+\d|[<>~≥≤+−-]\s*\d",
            q,
        )
    ):
        raise ValueError
    residual = RUB.sub(" ", DAYS.sub(" ", q))
    if re.search(
        r"\d|₽|тыс|млн|млрд|тысяч|миллион|миллиард|недел|месяц|евро|доллар|юан|рубл|валют|usd|eur|cny|chf|[$€¥£]",
        residual,
    ):
        raise ValueError
    days = None
    if periods:
        days = int(periods[0][1]) if periods[0][1].isdecimal() else 1
        if not 1 <= days <= 180:
            raise ValueError
    amount = rubles(amounts[0]) if amounts else None
    if amount is not None and not grid.BOUNDS[0] <= amount <= 99_999_999_999_999:
        raise ValueError
    return days, amount, residual


def matching(rows, phrase):
    if not rows:
        return []
    try:
        days, amount, rest = dimensions(phrase)
    except ValueError:
        # A printed percentage or literal column caption can still be looked up.
        query = phrase.casefold().replace(".", ",").replace("–", "-")
        if query.endswith("%"):
            return [r for r in rows if query in (r["before"], r["after"])]
        return [
            r
            for r in rows
            if query == r["amountRange"].casefold().replace(".", ",").replace("–", "-")
        ]
    rest = re.sub(r'["«»]', " ", rest)
    rest = re.sub(
        r"\b(?:ай[ -]?депозит(?:у|е|а|ом)?|депозит|сумм[ауые]|срок(?:ом)?|на|для|по|в|и)\b",
        " ",
        rest,
    ).strip()
    if rest:
        return [r for r in rows if phrase in " ".join(summary([r])).casefold()]
    return [
        r
        for r in rows
        if (days is None or r["start"] <= days <= r["end"])
        and (
            amount is None
            or r["minimum"] <= amount
            and (r["maximum"] is None or amount <= r["maximum"])
        )
    ]
