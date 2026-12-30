"""Ordered PostgreSQL journals, one captured check or digest per row.

The store's list contract also applies to file imports. In PostgreSQL the
original arrays remain untouched as a pre-migration baseline. The new rows
are authoritative as soon as the migration transaction commits. Writers hold
the same transaction lock as the rest of the collection store.
"""

import hashlib
import json

from . import news_storage

LOGS = ("check_history", "digests")
NAMES = (*LOGS, "news")
CREATE = """
CREATE TABLE radar_journal (
    collection text NOT NULL CHECK (collection IN ('check_history','digests')),
    position bigint NOT NULL CHECK (position > 0),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    PRIMARY KEY (collection,position)
);
CREATE INDEX radar_check_bank ON radar_journal
    ((payload->>'key'),position DESC) WHERE collection='check_history';
CREATE INDEX radar_check_capture ON radar_journal
    ((payload->>'captureId')) WHERE collection='check_history';

CREATE INDEX radar_digest_day ON radar_journal
    ((payload->>'day'),position DESC) WHERE collection='digests';

-- Position always increases. The previous digest array was newest first.
INSERT INTO radar_journal(collection,position,payload)
 SELECT collection, CASE WHEN collection='digests'
             THEN count(*) OVER (PARTITION BY collection)-pos+1 ELSE pos END, item
 FROM radar CROSS JOIN LATERAL jsonb_array_elements(
    CASE WHEN collection IN ('check_history','digests') THEN payload ELSE '[]'::jsonb END
 ) WITH ORDINALITY AS entries(item,pos)
 WHERE collection IN ('check_history','digests');
"""


# A later press release cannot repair a missing tariff file. Preserve even
# checks with no matching attempts because warnings stop at the edition date.
HISTORY = """
  jsonb_strip_nulls(jsonb_build_object('key', payload->'key', 'date', payload->'date'))
  || jsonb_build_object('attempts', jsonb_path_query_array(
       payload, '$.attempts[*] ? (!(exists (@.channel)) || (@.channel != "news" && @.channel != "catalog"))'
     ))
  || CASE WHEN payload ? 'captureId' THEN jsonb_build_object('captureId', payload->'captureId') ELSE '{}'::jsonb END
  || CASE WHEN payload ? 'pageIds' THEN jsonb_build_object('pageIds', payload->'pageIds') ELSE '{}'::jsonb END
  || CASE WHEN payload ? 'files' THEN jsonb_build_object('files', payload->'files') ELSE '{}'::jsonb END
"""


def initialize(conn):
    """Provision once, in the caller's schema migration transaction."""
    exists = conn.execute(
        "SELECT to_regclass(format('%I.radar_journal', current_schema())) IS NOT NULL"
    ).fetchone()[0]
    if not exists:
        conn.execute("SELECT pg_advisory_xact_lock(80361855)")
        conn.execute(CREATE)
    news_storage.initialize(conn)


def ordered(name, rows):
    return reversed(rows) if name == "digests" else iter(rows)


def encode(row):
    return json.dumps(row, ensure_ascii=False, allow_nan=False)


def key(value):
    return hashlib.sha256(value.encode()).digest()


def versions(name, rows):
    return tuple(key(encode(v)) for v in ordered(name, rows))


def write(conn, name, rows, previous):
    """Only changed positions cross the wire, including prepended digests."""
    if name not in LOGS or not isinstance(rows, list):
        raise ValueError("Ожидается упорядоченный журнал")
    if previous is None:
        conn.execute(
            "INSERT INTO radar VALUES (%s,'[]') ON CONFLICT DO NOTHING", (name,)
        )
    result = []
    for position, row in enumerate(ordered(name, rows), 1):
        raw = encode(row)
        version = key(raw)
        if (
            not previous
            or position > len(previous)
            or previous[position - 1] != version
        ):
            conn.execute(
                """INSERT INTO radar_journal VALUES (%s,%s,%s::jsonb)
                   ON CONFLICT (collection,position) DO UPDATE SET payload=excluded.payload
                   WHERE radar_journal.payload IS DISTINCT FROM excluded.payload""",
                (name, position, raw),
            )
        result.append(version)
    if previous is None or len(previous) > len(rows):
        # Explicit whole-collection replacement (imports and integration tests).
        # Ordinary captures always append under the writer lock.
        conn.execute(
            "DELETE FROM radar_journal WHERE collection=%s AND position>%s",
            (name, len(rows)),
        )
    return tuple(result)


def captured(conn, request):
    row = conn.execute(
        """SELECT payload FROM radar_journal WHERE collection='check_history'
           AND payload->>'captureId'=%s ORDER BY position DESC LIMIT 1""",
        (request,),
    ).fetchone()
    return row[0] if row else None


def latest_digest(conn, day):
    row = conn.execute(
        """SELECT payload FROM radar_journal WHERE collection='digests'
           AND payload->>'day'=%s ORDER BY position DESC LIMIT 1""",
        (day,),
    ).fetchone()
    return row[0] if row else None


def published(conn, day, cutoff):
    # There may be newer versions after the frozen morning edition.
    return conn.execute(
        """SELECT EXISTS(SELECT FROM radar_journal WHERE collection='digests'
            AND payload->>'day'=%s AND (NOT %s OR nullif(payload->>'cutoff','') IS NOT NULL))""",
        (day, cutoff),
    ).fetchone()[0]


def append(conn, name, entry):
    """Atomic with the rest of the write, under the collection transaction lock."""
    if name not in LOGS:
        raise ValueError("Неизвестный журнал")
    conn.execute(
        """INSERT INTO radar_journal (collection,position,payload)
           SELECT %s::text,coalesce(max(position),0)+1,%s::jsonb
           FROM radar_journal WHERE collection=%s""",
        (name, encode(entry), name),
    )


class Rows:
    """Merge streamed rows from a single database snapshot, independent of query order."""

    def __init__(self):
        self.entries = {}

    def add(self, name, position, payload):
        self.entries.setdefault(name, []).append((int(position), payload))

    def finish(self, data, track_news=None):
        for name, values in self.entries.items():
            values.sort(key=lambda pair: pair[0], reverse=name == "digests")
            data[name] = [v for _, v in values]
            if name == "news" and track_news is not None:
                track_news["news"] = tuple(
                    (pos, news_storage.signature(v)) for pos, v in values
                )
        return data


def read(conn, collections, *, track_news=None):
    query = """SELECT collection, 0::bigint,
      CASE WHEN collection IN ('check_history','digests','news') THEN '[]'::jsonb ELSE payload END
      FROM radar"""
    params = []
    if collections:
        query += " WHERE collection = ANY(%s)"
        params.append(list(collections))
    names = set(LOGS).intersection(collections) if collections else set(LOGS)
    if not collections or "news" in collections:
        query += " UNION ALL SELECT 'news', position, payload FROM radar_news"
    if names:
        query += " UNION ALL SELECT collection, position, payload FROM radar_journal WHERE collection = ANY(%s)"
        params.append(sorted(names))
    data, rows = {}, Rows()
    with conn.cursor() as cursor:
        for name, position, value in cursor.stream(query, params):
            if position:
                rows.add(name, position, value)
            else:
                data[name] = value
    if track_news is not None and "news" in data:
        track_news["news"] = ()
    return rows.finish(data, track_news)
