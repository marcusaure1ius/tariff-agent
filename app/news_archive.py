"""Market Watch read model. The start page and feed share the same evidence."""

import re
import unicodedata
from collections import Counter, deque
from datetime import timedelta
from hashlib import sha256
from heapq import nlargest

from pydantic_core import from_json, to_json

from . import briefing, db, feed, market_watch, publications, snapshots, store
from .collect import SIGNAL_TOPICS
from .sources import registry

PREVIEW = 120
EVENTS = ("innovation", "partnership", "promo")


def decode(raw):
    return from_json(raw, cache_strings="keys") if isinstance(raw, bytes) else raw


def reviewed(items, banks, *, skip_duplicates=True):
    """Apply current heuristics once per article version and source registry."""
    cache = db.shared_reads.rule_labels if db.shared_reads else None
    context = (
        sha256(to_json([market_watch.REVISION, banks])).digest() if cache else None
    )
    seen = set()
    for raw in items:
        item = decode(raw)
        if skip_duplicates:
            # Mirror the UI key for imported stories. Two visible rows with
            # the same key would pin the next-page cursor to the first one.
            key = item.get("id") or item.get("url")
            if item.get("duplicate") or (key and key in seen):
                continue
            if key:
                seen.add(key)
        if cache and isinstance(raw, bytes) and feed.stale_rule(item):
            key = sha256(raw).digest()
            patch = cache.get(context, key)
            if patch is None:
                label = feed.annotation(item, banks)
                cache.save(context, key, to_json(label))
            else:
                label = decode(patch)
            yield {**item, **label}
        else:
            yield from feed.current_context((item,), banks)


def ranked(rows, limit, key):
    """Count the whole result and keep only its leading window, stable on ties."""
    total = 0

    def counted():
        nonlocal total
        for item in rows:
            total += 1
            yield item

    items = nlargest(limit, counted(), key=key)
    return items, total


def fragments(rows, *, fields=None):
    """Stream the two legacy JSON contracts from an immutable snapshot.

    Never hold a DB connection across a slow client. Keep every occurrence
    in the legacy list, even when the new feed groups duplicates.
    """
    if fields is None:
        yield b"["
    else:
        if "news" in fields:
            raise ValueError("Повторное поле новостей")
        yield to_json(fields)[:-1] + (b"," if fields else b"") + b'"news":['
    block = bytearray()
    for i, row in enumerate(rows):
        if i:
            block.append(44)
        block.extend(to_json(row))
        if len(block) >= 65536:
            yield bytes(block)
            block.clear()
    block.extend(b"]" if fields is None else b"]}")
    yield bytes(block)


def preview(state, *, retain=False):
    """Retain only the preview, analytical horizon and exact 24-hour count.

    DB rows arrive as UTF-8, in their original order, in the same snapshot
    as the source list. Unrelated archive text is released after decoding.
    """
    now = publications.wall_time(store.now())
    yesterday = now - timedelta(days=1)
    month = now.date() - timedelta(days=29)
    launches = now.date() - timedelta(days=89)
    total = recent = signals = 0
    selected = []
    context = []
    items = state.pop("news", [])
    if retain:
        state["_archive"] = items
    rows = reviewed(items, registry(state))
    for n in rows:
        total += 1
        published = publications.wall_time(n.get("date"))
        recent += int(bool(published and yesterday < published <= now))
        signal = n.get("topic") in SIGNAL_TOPICS
        signals += int(signal)
        show = total <= PREVIEW or (signal and signals <= 3)
        if show:
            selected.append(n)
        # The brief spans 30 days and the product catalogue 90 days.
        # An older correction can still reach today's digest.
        if show or (
            signal
            and (
                (published and month <= published.date() <= now.date())
                or (
                    published
                    and n.get("topic") == "product"
                    and not n.get("rss")
                    and launches <= published.date() <= now.date()
                )
                or (
                    (released := publications.release_time(n))
                    and yesterday < released <= now
                )
            )
        ):
            context.append(n)
    state.update(
        news=context, _newsPreview=selected, _newsTotal=total, _newsLastDay=recent
    )
    return state


def token(n):
    return sha256(str(n.get("id") or n["url"]).encode()).hexdigest()


def normalize(text):
    """Literal phrase, written in different case, spacing or dash styles."""
    if not isinstance(text, str):
        return ""
    folded = unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")
    return " ".join(re.sub(r'[«»“”„"‐‑‒–—−-]+', " ", folded).split())


def search_field(row, phrase):
    return next(
        (
            key
            for key in ("title", "summary", "meaning", "source")
            if phrase in normalize(row.get(key))
        ),
        None,
    )


def excluded(n, topic, banks, product, start, end):
    """Report the first excluding filter. Counts are disjoint even with many filters."""
    if banks and n.get("bank") not in banks:
        return "bank"
    if product not in ("", "any") and product not in (n.get("directions") or []):
        return "product"
    if topic in EVENTS:
        if n.get("event") != topic:
            return "topic"
    elif topic == "main":
        if n.get("topic") not in SIGNAL_TOPICS:
            return "topic"
    elif topic not in ("", "all") and topic != n.get("topic"):
        return "topic"
    if not start and not end:
        return None
    published = publications.wall_time(n.get("date"))
    if n.get("undated") or not published:
        return "undated"
    if (start and published.date() < start) or (end and published.date() > end):
        return "period"
    return None


def matches(n, topic, banks, product, start, end):
    return not excluded(n, topic, banks, product, start, end)


def select(
    rows,
    *,
    size,
    topic="main",
    bank="",
    product="any",
    start=None,
    end=None,
    story="",
    after="",
    context=None,
    q="",
):
    phrase = normalize(q)
    searching = bool(q.strip())
    reasons = Counter()
    banks = {b for b in bank.split(",") if b}
    items = []
    found = 0
    remaining = 0
    waiting = bool(after)
    if story:
        picked = next((n for n in rows if n.get("id") == story), None)
        return dict(
            items=[picked] if picked else [],
            total=int(bool(picked)),
            more=None,
            reset=False,
        )

    def matching():
        nonlocal found, waiting, remaining
        for n in rows:
            if searching:
                field = search_field(n, phrase) if phrase else None
                if not field:
                    continue
            reason = excluded(n, topic, banks, product, start, end)
            if reason:
                if searching:
                    reasons[reason] += 1
                continue
            found += 1
            if waiting:
                waiting = token(n) != after
                continue
            remaining += 1
            if len(items) < size:
                items.append(dict(n, matchedField=field) if searching else n)
            yield n

    extra = {}
    if context is not None and not after:
        extra["highlights"] = briefing.top_stories(context, matching())
    else:
        deque(matching(), maxlen=0)
    if searching:
        extra["search"] = dict(
            beforeFilters=found + sum(reasons.values()), excluded=dict(reasons)
        )
    return dict(
        items=items,
        total=found,
        more=token(items[-1]) if items and remaining > len(items) else None,
        reset=waiting,
        **extra,
    )


def page(**filters):
    """Apply filters before pagination. A new top story does not shift a cursor."""

    def render(state):
        return select(
            reviewed(state.pop("news"), registry(state)), context=state, **filters
        )

    return snapshots.news_projection(render, "sources", "news", "briefing")
