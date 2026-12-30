"""Repeated RSS windows: compare the public headline and deck, not just the URL."""

import json
import unicodedata
from urllib.parse import urlsplit

from . import collect, market_watch
from .capture_contract import identity


def address(row):
    parts = market_watch.identifier(row)
    return identity("feed-link.v1", json.dumps(parts, ensure_ascii=False))


def field(row, name):
    value = unicodedata.normalize("NFC", row.get(name) or "")
    return " ".join(value.split()).casefold()


def version(row, *, dated=None):
    # Repeated timestamps and moving UTM parameters do not indicate new content.
    # Enrichment from "unknown" to a published date is useful on its own.
    if dated is None:
        dated = not row.get("undated") and bool(row.get("date"))
    return identity(
        "rss.v1",
        row["source"],
        field(row, "title"),
        field(row, "summary"),
        "dated" if dated else "unknown",
    )


def index(source, items):
    return {
        address(row): version(row)
        for row in items
        if row.get("rss") and row.get("source") == source and row.get("url")
    }


def report(source, url, seen, versions, *, classify=False):
    body, _ = collect.fetch(url, [urlsplit(url).hostname])

    def familiar(link):
        return address({"url": link}) in versions

    raw, count, truncated = collect.listing_window(
        source, url, set(), body, familiar=familiar if versions else None
    )
    if not raw:
        raise ValueError("В RSS нет записей с заголовком и ссылкой на сайт источника")
    unique = set()
    entries = []
    changes = dates = unchanged = 0
    ignored = count - len(raw)
    for row in raw:
        key = address(row)
        if key in unique:
            ignored += 1
            continue
        unique.add(key)
        previous = versions.get(key)
        if previous:
            if previous == version(row) or (
                row.get("undated") and previous == version(row, dated=True)
            ):
                unchanged += 1
                continue
            row["rssPrior"] = previous
            if not row.get("undated") and previous == version(row, dated=False):
                dates += 1
                entries.append(row)
                continue
            changes += 1
        elif row["url"] in seen:
            # Prior collector protocol, or another listing already owns this
            # address. Never infer an edit without the previous text fingerprint.
            ignored += 1
            continue
        if classify:
            row["topic"], row["model"] = collect.classify(
                row["title"] + " " + row["summary"]
            )
        entries.append(row)
    fresh = len(entries) - changes - dates
    summary = dict(
        examined=count,
        new=fresh,
        changed=changes,
        dated=dates,
        unchanged=unchanged,
        skipped=ignored,
    )
    note = (
        f"Записей RSS · {count}. Новых · {fresh}. Изменился текст · {changes}. "
        f"Уточнена дата · {dates}. Без изменений · {unchanged}."
    )
    if ignored:
        note += f" Пропущено записей · {ignored}."
    if versions and not unique.intersection(versions):
        summary["noOverlap"] = True
        note += " Совпадений с сохранёнными ссылками нет. Между проверками возможен пропуск."
    if truncated and count == collect.RSS_LIMIT:
        summary["limited"] = True
        note += f" Проверены первые {count} записей из длинной ленты."
    # Older consumers display count as “new records”.
    return dict(
        count=fresh, logs=[[url, note]], press=entries, failed=[], rssWindow=summary
    )


def refresh(current, entry, at):
    """Return a replacement with a stable public identity, or a no-op.

    Only one previous version is needed for display. Original capture reports
    remain with their runs. A delayed result cannot overwrite a different edit.
    """
    if (
        not current.get("rss")
        or not entry.get("rss")
        or not current.get("source")
        or entry.get("source") != current["source"]
        or not entry.get("title")
        or address(current) != address(entry)
        or entry.get("rssPrior") != version(current)
    ):
        return None
    if current.get("undated") and entry.get("date") and not entry.get("undated"):
        current.update(date=entry["date"], undated=False, dateSource="rss")
    if version(current, dated=False) == version(entry, dated=False):
        return None
    before = current.get("rssEdit") or {}
    change = dict(
        at=at,
        number=before.get("number", 0) + 1,
        title=current["title"],
        summary=current.get("summary", ""),
    )
    # Never keep a model verdict, bank label or a duplicate relationship for
    # text it did not classify. Keep the first observation and publication.
    replacement = {
        k: current[k]
        for k in (
            "id",
            "url",
            "source",
            "rss",
            "observed",
            "date",
            "dayOnly",
            "undated",
            "dateSource",
            "dateChecked",
            "discoveredAt",
        )
        if k in current
    }
    replacement.update(
        title=entry["title"], summary=entry.get("summary", ""), rssEdit=change
    )
    for name in ("topic", "model"):
        if name in entry:
            replacement[name] = entry[name]
    return replacement
