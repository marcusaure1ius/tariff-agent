"""Ordered articles. Only changed rows cross the PostgreSQL write boundary."""

import hashlib
import json
from bisect import bisect_left
from collections import defaultdict, deque

# Spare ordinal space on both ends and between rows keeps a daily prepend
# and an insertion among historical stories independent of the archive size.
START = 1 << 62
STEP = 1 << 32
MAX = (1 << 63) - 1

CREATE = f"""
CREATE TABLE radar_news (
    position bigint PRIMARY KEY CHECK(position>0 AND position<{MAX}::bigint),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object')
);
INSERT INTO radar_news(position,payload)
  SELECT {START}::bigint + pos*{STEP}::bigint, article
  FROM radar CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN collection='news' THEN payload ELSE '[]'::jsonb END
  ) WITH ORDINALITY AS entries(article,pos)
  WHERE collection='news';
CREATE INDEX radar_news_source ON radar_news(
    (payload->>'source'), (coalesce(payload#>>'{{rssEdit,at}}',payload->>'observed',payload->>'date','')) DESC, position
) WHERE payload->'rss'='true'::jsonb;
"""


def initialize(conn):
    # The migration and its baseline share the transaction and the lock with
    # the other journals. The original import is kept for rollback rehearsal.
    present = conn.execute(
        "SELECT to_regclass(format('%I.radar_news', current_schema())) IS NOT NULL"
    ).fetchone()[0]
    if not present:
        conn.execute("SELECT pg_advisory_xact_lock(80361855)")
        conn.execute(CREATE)


def articles(conn, *, undated=False):
    """A read-only iterator. Never retain earlier payloads or writable versions."""
    query = "SELECT payload FROM radar_news"
    if undated:
        query += """ WHERE payload->'undated' = 'true'::jsonb"""
    with conn.cursor() as cursor:
        for (row,) in cursor.stream(query + " ORDER BY position"):
            yield row


def recent(conn, source, limit):
    """Fetch only the address and text needed for an RSS window fingerprint."""
    return [
        row[0]
        for row in conn.execute(
            """SELECT jsonb_build_object(
                'source',payload->'source','rss',true,'url',payload->'url',
                'title',payload->'title','summary',payload->'summary',
                'date',payload->'date','undated',payload->'undated'
            ) FROM radar_news
            WHERE payload->'rss'='true'::jsonb AND payload->>'source'=%s
              AND payload->>'url' IS NOT NULL
            ORDER BY coalesce(payload#>>'{rssEdit,at}',payload->>'observed',payload->>'date','') DESC, position
            LIMIT %s""",
            (source, limit),
        )
    ]


def encode(row):
    return json.dumps(
        row, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    )


def signature(row):
    return hashlib.sha256(encode(row).encode()).digest()


def anchors(previous, versions):
    """Retain a longest increasing sequence of identical payloads.

    IDs may be absent or repeated in an import. Each occurrence can anchor
    just one row, including when two complete payloads are identical.
    """
    positions = defaultdict(deque)
    for position, key in previous:
        positions[key].append(position)
    smallest = []
    ends = []
    trace = {}
    for index, key in enumerate(versions):
        candidates = positions.get(key)
        if not candidates:
            continue
        slot = candidates.popleft()
        i = bisect_left(smallest, slot)
        trace[index] = (slot, ends[i - 1] if i else None)
        if i == len(ends):
            ends.append(index)
            smallest.append(slot)
        else:
            ends[i] = index
            smallest[i] = slot
    kept = []
    current = ends[-1] if ends else None
    while current is not None:
        pos, earlier = trace[current]
        kept.append((current, pos))
        current = earlier
    return reversed(kept)


def layout(previous, versions):
    """Return exact order without assigning a new position to every item."""
    kept = list(anchors(previous, versions)) if previous else []
    return spread(len(versions), kept)


def spread(length, kept):
    """Fit unmatched rows in the gaps between increasing retained positions."""
    if not kept:
        return [START + (i + 1) * STEP for i in range(length)]
    positions = []
    left = 0
    for index, right in [*kept, (length, MAX)]:
        count = index - len(positions)
        if count:
            # Only a pathological number of consecutive splits of the same
            # gap needs a resequence. The new rows are still streamed.
            stride = min(STEP, (right - left) // (count + 1))
            if not stride:
                return spread(length, [])
            start = right - stride * (count + 1) if not left else left
            positions.extend(start + i * stride for i in range(1, count + 1))
        if right != MAX:
            positions.append(right)
        left = right
    return positions


def write(conn, rows, previous):
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("Ожидается список новостей")
    versions = [signature(row) for row in rows]
    positions = layout(previous, versions)
    result = tuple(zip(positions, versions, strict=True))
    if previous is None:
        # Explicit imports may replace the entire list without reading it.
        conn.execute("INSERT INTO radar VALUES ('news','[]') ON CONFLICT DO NOTHING")
        conn.execute("DELETE FROM radar_news")
        previous = ()
    old = dict(previous)
    changed = []
    for i, (position, version) in enumerate(result):
        if old.get(position) == version:
            del old[position]
        else:
            changed.append(i)
    if old:
        conn.execute("DELETE FROM radar_news WHERE position=ANY(%s)", (list(old),))
    if changed:
        with (
            conn.cursor() as cursor,
            cursor.copy("COPY radar_news(position,payload) FROM STDIN") as stream,
        ):
            for index in changed:
                stream.write_row((positions[index], encode(rows[index])))
    return result
