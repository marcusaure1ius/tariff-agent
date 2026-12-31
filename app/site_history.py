"""Public revisions shared by the desk, inbox and read-only agent tools."""

import heapq
import re
from datetime import datetime
from functools import lru_cache

from . import (
    official_pages,
    page_alerts,
    regions,
    sber_overnight,
    site_packages,
    sources,
    store,
    tochka_grid,
    ubrr_history,
)
from .fingerprints import digest

LIMIT = 100


def moment(source):
    try:
        d = datetime.fromisoformat(str(source))
        return int((d if d.tzinfo else d.replace(tzinfo=store.TZ)).timestamp())
    except (ValueError, OverflowError, OSError):
        return 0


def item(kind, ref, at, title, text, **detail):
    return dict(
        id=digest([kind, ref]), kind=kind, at=at, title=title, body=text, **detail
    )


@lru_cache(maxsize=32)
def registered_sites(bank):
    return frozenset(
        source["url"]
        for source in sources.inventory({}, bank)
        if source["kind"] in {"page", "terms"}
    )


def normalized(text):
    return " ".join(text.casefold().replace("ё", "е").split())


def selected_text(note, phrase):
    """Search all changed packages. Old records only carry the first summary."""
    title, body = note["title"], note["body"]
    if not phrase:
        return title, body
    edits = note.get("packageChanges")
    panel = site_packages.PANELS.get((note["bank"], note["url"]))
    if edits and panel and isinstance(edits, list):
        slots = {(plan, service) for plan, service, _, _ in panel.cells}
        found = []
        for row in edits[: len(panel.cells)]:
            if not isinstance(row, dict):
                continue
            plan, service = row.get("plan"), row.get("service")
            if (
                not isinstance(plan, str)
                or not isinstance(service, str)
                or (plan, service) not in slots
            ):
                continue
            if not all(
                isinstance(row.get(k), list)
                and 0 < len(row[k]) <= 3
                and all(
                    isinstance(line, str) and 0 < len(line) <= 320 for line in row[k]
                )
                for k in ("before", "after")
            ):
                continue
            if phrase in normalized(" ".join(site_packages.summary([row]))):
                found.append(row)
        return site_packages.summary(found) if found else None
    if phrase in normalized(title + " " + body):
        return title, body
    return None


def deposit_match(row, phrase):
    """Do not subscribe an «Универсальный» watcher to the plus variant."""
    if phrase in ("универсальный", "универсальный+"):
        return row["plan"].casefold() == phrase
    days = re.fullmatch(
        r"(?:(универсальный\+?) )?(?:на )?(\d{1,3}) (?:день|дня|дней|дн\.?)",
        phrase.strip("«»").replace("»", "").replace("«", ""),
    )
    if days:
        return (not days[1] or days[1] == row["plan"].casefold()) and row[
            "start"
        ] <= int(days[2]) <= row["end"]
    text = normalized(" ".join(tochka_grid.summary([row])))
    return phrase.replace("–", "-").replace(".", ",") in text.replace("–", "-")


def site_text(note, phrase):
    if "overnightLimits" in note:
        matched = sber_overnight.describe(note["overnightLimits"], phrase)
        return (*matched, None) if matched else None
    if ubrr_history.target(note):
        rows = ubrr_history.validated(note.get("termChanges"))
        if phrase:
            rows = ubrr_history.matching(rows, phrase)
        if not rows:
            return None
        return *ubrr_history.summary(rows), rows
    if (note["bank"], note["url"]) == ("tochka", tochka_grid.URL):
        rows = tochka_grid.validated(note.get("termChanges"))
        if phrase:
            rows = [r for r in rows if deposit_match(r, phrase)]
        if not rows:
            return None
        title, body = tochka_grid.summary(rows)
        return title, body, rows
    match = selected_text(note, phrase)
    return (*match, None) if match else None


def site_changes(
    s,
    *,
    preview=False,
    limit=LIMIT,
    banks=None,
    product="",
    area="",
    segment="",
    query="",
    since=None,
    until=None,
):
    """Filter BEFORE ranking so an older bank or package is never crowded out."""
    reviewed = set()
    newest = []
    size = 3 if preview else limit
    phrase = normalized(query)
    region = regions.canonical(area)
    for note in s.get("notifications", ()):
        if (
            not isinstance(note, dict)
            or note.get("kind") != "site.revised"
            or note.get("scope") != "system"
        ):
            continue
        page, previous = note.get("event"), note.get("previous")
        bank, url = note.get("bank"), note.get("url")
        overnight = "overnightLimits" in note
        if overnight and not sber_overnight.valid(note):
            continue
        if (
            not isinstance(bank, str)
            or bank not in sources.BANKS
            or (banks is not None and bank not in banks)
            or not isinstance(url, str)
            or not url.startswith("https://")
            or url not in registered_sites(bank)
            or not all(
                isinstance(k, str) and re.fullmatch(r"[0-9a-f]{32}", k)
                for k in (page, previous)
            )
            or page == previous
            or note.get("id")
            != (sber_overnight.PREFIX if overnight else "site:") + page
            or note["id"] in reviewed
            or not all(
                isinstance(note.get(k), str) and note[k].strip()
                for k in ("title", "body")
            )
            or not all(
                isinstance(note.get(k) or "", str) for k in ("region", "segment")
            )
            or (
                product
                and ("overnight" if overnight else page_alerts.product(bank, url))
                != product
            )
            or (area and (not region or not note.get("region")))
            or not regions.same_area(note, region, segment)
            or not (at := moment(note.get("date")))
            or (since is not None and at < since)
            or (until is not None and at >= until)
            or not (match := site_text(note, phrase))
        ):
            continue
        entry = item(
            "site",
            note["id"],
            at,
            *match[:2],
            bank=bank,
            url=url,
            page=page,
            previous=previous,
            scope=" · ".join(filter(None, [note.get("region"), note.get("segment")])),
        )
        if match[2]:
            entry["termChanges"] = match[2]
        if overnight:
            entry["overnightLimits"] = note["overnightLimits"]
        reviewed.add(note["id"])
        ranked = (at, entry["id"], entry)
        if len(newest) == size:
            heapq.heappushpop(newest, ranked)
        else:
            heapq.heappush(newest, ranked)
    return dict(
        siteChanges=[record for _, _, record in sorted(newest, reverse=True)],
        siteTotal=len(reviewed),
    )


def freshness(state, banks, product, area, segment, now):
    """Measure page captures, not parsing success or tariff coverage."""
    region = regions.canonical(area)
    selected = set(banks)
    pages = {}
    for bank in selected & sources.BANKS.keys():
        for profile in sources.inventory(state, bank):
            url = profile["url"]
            if profile["kind"] not in {"page", "terms"} or url not in registered_sites(
                bank
            ):
                continue
            topic = page_alerts.product(bank, url)
            if product == "overnight" and sber_overnight.target(
                dict(profile, bank=bank)
            ):
                topic = product
            if not topic or product and topic != product:
                continue
            if area and not (region and profile["region"]):
                continue
            if regions.same_area(profile, region, segment):
                pages[bank, url, profile["region"], profile["segment"]] = False
    grid_pending = any(k[0] == "ubrr" and k[1] == ubrr_history.DETAIL for k in pages)
    overnight_pending = product == "overnight" and any(
        k[:2] == ("sber", sber_overnight.URL) for k in pages
    )
    for p in state.get("official_pages", ()):
        if not p.get("active") or not p.get("siteReceipt"):
            continue
        key = p["bank"], p["url"], p.get("region", ""), p.get("segment", "")
        if key not in pages:
            continue
        check = state.get("checks", {}).get(p["bank"], {})
        if (
            p["id"] in check.get("pageIds", ())
            and now - 86400 < moment(p["last"]) <= now
            and page_alerts.observed(p, check)
        ):
            pages[key] = True
            if overnight_pending and sber_overnight.registered(p):
                try:
                    overnight_pending = not sber_overnight.pair(
                        official_pages.read_text(p)
                    )
                except (ValueError, OSError):
                    pass
            if ubrr_history.target(p) and p.get("gridChecked") == check.get(
                "captureId"
            ):
                grid_pending = False
    absent = sorted(selected - {k[0] for k in pages})
    fresh = sum(pages.values())
    if pages:
        caption = f"Свежие копии страниц за сутки · {fresh} из {len(pages)}."
        if absent:
            caption += f" Банков без подходящих страниц · {len(absent)}."
    else:
        caption = "Для этой выборки пока нет страниц с поддержкой сравнения. Можно указать прямую ссылку в задании."
    if overnight_pending:
        caption += " " + sber_overnight.PENDING
    if grid_pending:
        caption += " Не подтверждена совместная сверка каталога и таблицы айДепозита УБРиР за последний обход."
    return dict(
        total=len(pages),
        fresh=fresh,
        absent=absent,
        caption=caption,
        gaps=bool(
            absent
            or not pages
            or fresh != len(pages)
            or grid_pending
            or overnight_pending
        ),
    )
