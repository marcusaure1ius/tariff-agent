"""Market Watch read model. The start page and feed share the same evidence."""

from collections import deque
from contextlib import closing
from datetime import timedelta
from hashlib import sha256

from psycopg.types.json import set_json_loads
from pydantic_core import from_json, to_json

from . import db, feed, market_watch, publications, store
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
    for raw in items:
        item = decode(raw)
        if skip_duplicates and item.get("duplicate"):
            continue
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
    items = deque(state.pop("news", []))
    if retain:
        state["_archive"] = items
    rows = reviewed(
        items if retain else (items.popleft() for _ in range(len(items))),
        registry(state),
    )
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


def matches(n, topic, banks, product, start, end):
    if topic in EVENTS:
        if n.get("event") != topic:
            return False
    elif topic == "main":
        if n.get("topic") not in SIGNAL_TOPICS:
            return False
    elif topic not in ("", "all") and topic != n.get("topic"):
        return False
    if product not in ("", "any") and product not in (n.get("directions") or []):
        return False
    if banks and n.get("bank") not in banks:
        return False
    if not start and not end:
        return True
    published = publications.wall_time(n.get("date"))
    return bool(
        not n.get("undated")
        and published
        and (not start or start <= published.date())
        and (not end or published.date() <= end)
    )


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
):
    banks = {b for b in bank.split(",") if b}
    items = []
    found = 0
    remaining = 0
    waiting = bool(after)
    for n in rows:
        if story:
            if n.get("id") != story:
                continue
            return dict(items=[n], total=1, more=None, reset=False)
        if not matches(n, topic, banks, product, start, end):
            continue
        found += 1
        if waiting:
            waiting = token(n) != after
            continue
        remaining += 1
        if len(items) < size:
            items.append(n)
    return dict(
        items=items,
        total=found,
        more=token(items[-1]) if items and remaining > len(items) else None,
        reset=waiting,
    )


def page(**filters):
    """Apply filters before pagination. A new top story does not shift a cursor."""
    if not db.url():
        s = store.load("sources", "news")
        return select(reviewed(s["news"], registry(s)), **filters)
    with db.connect() as conn, conn.cursor() as cursor:
        # Source mapping and publications are a single consistent read.
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        row = cursor.execute(
            "SELECT payload FROM radar WHERE collection='sources'"
        ).fetchone()
        banks = registry({"sources": row[0] if row else []})
        set_json_loads(bytes, cursor)
        with closing(
            cursor.stream("SELECT payload FROM radar_news ORDER BY position")
        ) as articles:
            return select(reviewed((r[0] for r in articles), banks), **filters)
