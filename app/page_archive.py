"""Read-only integrity check for the restored archive of official site editions."""

import re
from datetime import datetime

from . import fingerprints, official_pages, sber_overnight, sources, ubrr_history

REF = re.compile(r"[a-f0-9]{32}")


def require(condition):
    if not condition:
        raise ValueError("Не удалось сверить историю страниц банков")


def interval(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.tzinfo is not None)
    return stamp


def check_chains(versions):
    # merge() inserts the newest edition at position zero. Replaying from the
    # tail also detects a second root, a fork, or a skipped intermediate link.
    heads = {}
    by_id = {}
    seen = set()
    for row in reversed(versions):
        require(isinstance(row, dict))
        ref = row["id"]
        require(isinstance(ref, str) and REF.fullmatch(ref) and ref not in by_id)
        for name in ("bank", "region", "segment", "source", "url", "hash", "title"):
            require(isinstance(row[name], str))
        require(type(row["active"]) is bool and type(row["clipped"]) is bool)
        key = (sources.canonical(row["source"]), row["region"], row["segment"])
        series = fingerprints.digest([row["bank"], key])
        require(series == row["series"])
        start, end = interval(row["first"]), interval(row["last"])
        require(start <= end)
        old = heads.get(series)
        if old is not None:
            require(not old["active"] and row["previous"] == old["id"])
            require(interval(old["last"]) <= start)
        else:
            require(row["previous"] is None)
        if row["hash"] not in seen:
            official_pages.read_text(row)
            seen.add(row["hash"])
        heads[series] = row
        by_id[ref] = row
    require(all(h["active"] for h in heads.values()))
    for page in versions:
        if "gridReceipt" in page:
            catalog = ubrr_history.linked(page, by_id)
            require(page.get("siteReceipt") and catalog and catalog.get("siteReceipt"))
    return by_id, len(seen), len(heads)


def check_alerts(notes, by_id):
    """Check provenance only. Later changes to a parser must not rewrite history."""
    events = set()
    for note in notes:
        if not isinstance(note, dict) or note.get("kind") != "site.revised":
            continue
        ref = note["event"]
        now, old = by_id[ref], by_id[note["previous"]]
        require(note["scope"] == "system" and note["id"] not in events)
        if "overnightLimits" in note:
            require(sber_overnight.valid(note))
            pair = sber_overnight.comparison(now, by_id, official_pages.read_text)
            require(
                pair
                and pair[0]["id"] == old["id"]
                and pair[1] == note["overnightLimits"]
            )
        else:
            require(note["id"] == "site:" + ref and now["previous"] == old["id"])
        require(now["hash"] != old["hash"])
        require(
            all(
                note[k] == now[k] == old[k]
                for k in ("bank", "url", "segment", "region")
            )
        )
        require(old["url"] == old["source"] and now["url"] == now["source"])
        require(
            now["siteReceipt"]
            and old["siteReceipt"]
            and now["siteReceipt"] != old["siteReceipt"]
        )
        at = interval(note["date"])
        require(
            interval(old["last"]) < at
            and interval(now["first"]) <= at <= interval(now["last"])
        )
        if ubrr_history.target(now):
            require(now["gridReceipt"]["at"] == note["date"] and old.get("gridReceipt"))
            require(now["gridReceipt"]["capture"] != old["gridReceipt"]["capture"])
        events.add(note["id"])
    return len(events)


def verify(state):
    """Return counts only. Never print URLs, tariff text, or notifications."""
    try:
        pages = state.get("official_pages", [])
        notes = state.get("notifications", [])
        require(isinstance(pages, list) and isinstance(notes, list))
        by_id, texts, series = check_chains(pages)
        alerts = check_alerts(notes, by_id)
        return dict(editions=len(by_id), texts=texts, series=series, alerts=alerts)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
        raise ValueError("Не удалось сверить историю страниц банков") from None
