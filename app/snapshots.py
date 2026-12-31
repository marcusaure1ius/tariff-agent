"""Bound memory per ASGI worker. Projections in this module are read-only."""

import json
import os
from contextlib import closing, nullcontext

from psycopg.types.json import set_json_loads
from pydantic_core import from_json

from . import (
    db,
    desk_sql,
    journal,
    queue_metrics,
    read_cache,
    sber_limits,
    scenarios,
    store,
)
from .loop_lock import LoopLock
from .sources import SUPPORT

TARIFFS = ("docs", "checks", "check_history", "rulings", "sources", "aliases")
COVERAGE = (*TARIFFS, "jobs", "products")
PRODUCTS = (
    *COVERAGE,
    "catalog_scans",
    "news",
    "events",
    "references",
    "history",
    "briefing",
)
CALCULATOR = ("docs", "checks", "official_pages", "sources")
PROFILE_FIELDS = (
    "custom_profiles",
    "profile_history",
    "profile_days",
    "profile_insights",
    "profile_prices",
)
PROFILES = (*CALCULATOR, *PROFILE_FIELDS)
DASHBOARD = (
    *PRODUCTS,
    *PROFILE_FIELDS,
    "official_pages",
    "digests",
    "queue",
    "preferences",
    "audit",
    "custom_services",
    "schedule",
    "notifications",
    "document_events",
    "watch",
    "service_review",
)
FAST = frozenset(
    {
        "/api/health",
        "/api/build",
        "/api/overview/activity",
        "/api/login",
        "/api/logout",
        "/api/audio/transcriptions",
        "/api/research",
        "/api/watch",
        "/api/schedule",
        "/api/suggest",
        "/api/sources",
        "/api/changes",
    }
)


class Capacity:
    """Hold one slot until the final compressed response chunk or an error."""

    def __init__(self, app):
        self.app = app
        self.slot = LoopLock()

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "").rstrip("/")
        if (
            scope["type"] == "http"
            and (
                path.startswith(("/api/", "/v1/"))
                or path
                in (
                    "/internal/v1/ask",
                    "/internal/v1/lookup",
                    "/internal/v1/research",
                    "/internal/v1/skill",
                )
            )
            and path not in FAST
            and not path.startswith(("/api/jobs/", "/api/access/", "/api/research/"))
            and not (path == "/api/ask" and os.getenv("RADAR_AGENT_URL"))
        ):
            async with self.slot.current():
                return await self.app(scope, receive, send)
        return await self.app(scope, receive, send)


def decode(value):
    # Read UTF-8 directly. The normal stdlib loader first builds a full UTF-16/32
    # string for a large mixed-language collection. Keep write transactions intact.
    return from_json(bytes(value), cache_strings="keys")


def read(
    *collections,
    calculator=False,
    queue_counts=False,
    digest_view=None,
    facts=False,
    news_bytes=False,
    _connection=None,
):
    if sum((calculator, queue_counts, digest_view is not None, facts)) > 1:
        raise ValueError("Choose one snapshot projection")
    if not collections:
        raise ValueError("Specify the collections needed by this projection")
    if not db.url():
        return store.defaults(store.LOCK.read(*collections))
    # One SQL statement preserves snapshot consistency. Streaming avoids buffering
    # the rest of the result alongside already decoded Python objects.
    tail = desk_sql.journal_queries(
        collections,
        queue_counts=queue_counts,
        facts=facts or calculator,
        digest_view=digest_view,
    )
    projection = "payload"
    params = [[key for key in collections if key not in journal.NAMES]]
    if calculator:
        # The VTB calculator must see newly published workbooks, approved
        # cells and conflicting rows even if a new digest is not supported.
        # Keep the same ordering, dates and origins as the index.
        projection = """
            CASE WHEN collection = 'docs' THEN (
              SELECT coalesce(jsonb_agg(
                jsonb_set(d, '{rows}', CASE WHEN d->>'bank'='vtb'
                  THEN jsonb_path_query_array(d, '$.rows[*] ? (@.approved == true || @.status == "rejected")')
                  ELSE jsonb_path_query_array(d, '$.rows[*] ? (@.status == "rejected")')
                END)
                ORDER BY pos), '[]'::jsonb)
              FROM jsonb_array_elements(payload) WITH ORDINALITY AS books(d, pos)
              WHERE d->'active'='true'::jsonb AND (
                d->>'bank' IN ('vtb', 'ozon') OR d->>'hash' = ANY(%s)
                OR (d->>'bank'='sber' AND d->>'url' = ANY(%s))
              )
            ) ELSE payload END
        """
        editions = [*scenarios.reviewed_editions(), *(x[2] for x in SUPPORT.values())]
        # Also retain competing active editions of the same two Prime files.
        params[:0] = [editions, [sber_limits.BOOK, SUPPORT["sber"][0]]]
        if "docs" in collections and "check_history" not in collections:
            tail += " UNION ALL " + desk_sql.PRICE_HISTORY
            params.append(editions)
    cache = db.shared_reads
    rest = " FROM radar WHERE collection = ANY(%s)"
    conn = db.connect() if _connection is None else nullcontext(_connection)
    cached = cache is not None and not read_cache.PUBLIC.isdisjoint(collections)
    known = (
        cache.known(collections, calculator, desk=queue_counts or facts)
        if cached
        else {}
    )
    books = None
    if "docs" in collections and not calculator:
        # libpq retains its largest input buffer per connection. Return one book
        # per wire row, in the same snapshot as every other collection.
        books = read_cache.Books(cache, known, decode)
        params[0] = [k for k in params[0] if k != "docs"]
        tail = " UNION ALL " + desk_sql.BOOKS + tail
        params.append(known.get("docs", (None,))[0])
    with conn as connection, connection.cursor() as cursor:
        entries = journal.Rows()
        result = {}
        if (
            cached
            and queue_counts
            and "queue" in collections
            and (counts := cache.known_metrics())
        ):
            known["queue"] = counts
        params.insert(0, json.dumps({k: v[0] for k, v in known.items()}))
        version = read_cache.VERSION
        statement = (
            f"SELECT collection, {version}, CASE WHEN (%s::jsonb ->> collection) = {version} "
            f"THEN NULL ELSE {projection} END" + rest
        )
        set_json_loads(bytes, cursor)
        for name, revision, data in cursor.stream(statement + tail, params):
            if name == "docs" and books is not None:
                books.add(revision, data)
                del data
                continue
            if name in journal.NAMES:
                entries.add(
                    name,
                    revision,
                    data if news_bytes and name == "news" else decode(data),
                )
                del data
                continue
            if cached and queue_counts and name == "queue":
                if data is not None:
                    metrics = queue_metrics.summarize(decode(data))
                    cache.remember_metrics(revision, metrics)
                else:
                    saved = known.get(name)
                    if not saved or saved[0] != revision:
                        raise RuntimeError("Нет сводки для текущей очереди")
                    metrics = saved[1]
                result[name] = metrics
                del data
                continue
            raw = (
                cache.resolve(
                    known, calculator, name, revision, data, desk=queue_counts or facts
                )
                if cached
                else data
            )
            result[name] = decode(raw)
            del raw, data
        if books is not None:
            result["docs"] = books.finish()
        return store.defaults(entries.finish(result))


def news_projection(render, *collections, **options):
    """Stream the archive and registry from one consistent read.

    The callback must finish consuming articles before returning. The connection
    is released before the HTTP layer serializes or sends a response.
    """
    if not {"sources", "news"}.issubset(collections):
        raise ValueError("A feed projection needs sources and news")
    if not db.url():
        return render(read(*collections, **options))
    with db.connect() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        state = read(
            *(key for key in collections if key != "news"),
            _connection=connection,
            **options,
        )
        set_json_loads(bytes, cursor)
        with closing(
            cursor.stream("SELECT payload FROM radar_news ORDER BY position")
        ) as records:
            state["news"] = (row[0] for row in records)
            return render(state)


def profiles():
    return read(*PROFILES, calculator=True)


def dashboard(*, queue_counts=False, news_preview=False, retain_news=False):
    """Only the morning views need a count. Agent and worker keep the entire queue."""
    if news_preview:
        from . import news_archive

    if news_preview and not retain_news:
        state = news_projection(
            news_archive.preview, *DASHBOARD, queue_counts=queue_counts
        )
    else:
        state = read(*DASHBOARD, queue_counts=queue_counts, news_bytes=news_preview)
        if news_preview:
            news_archive.preview(state, retain=True)
    if queue_counts:
        state["queue"] = queue_metrics.summarize(state["queue"])
    return state


def source_history(key):
    """Return complete checks for this bank in reverse capture order, including ties."""
    if not db.url():
        return [
            c
            for c in reversed(read("check_history")["check_history"])
            if c["key"] == key
        ]
    with db.connect() as connection, connection.cursor() as cursor:
        set_json_loads(decode, cursor)
        rows = cursor.stream(
            """SELECT payload FROM radar_journal
            WHERE collection='check_history' AND payload->>'key'=%s
            ORDER BY position DESC""",
            (key,),
        )
        return [r[0] for r in rows]


def book_index(bank):
    """Scan metadata for one bank only. The reader loads saved text by content hash."""
    if not db.url():
        return read("docs")
    with db.connect() as connection, connection.cursor() as cursor:
        set_json_loads(decode, cursor)
        rows = cursor.stream(
            """SELECT d - 'rows' - 'changed'
            FROM radar r CROSS JOIN LATERAL jsonb_array_elements(r.payload) d
            WHERE collection = 'docs' AND d->>'bank'=%s""",
            (bank,),
        )
        return {"docs": [r[0] for r in rows]}


def document(doc_id, *, compare=False, file_only=False):
    """Read a single edition and, on request, its predecessors in one snapshot.

    The full set of extracted rows can exceed the web worker's memory limit.
    Keep the archive in PostgreSQL. Bind the id as a value, not a JSON path.
    Preserve duplicate predecessors so that book_changes can reject ambiguity.
    """
    if file_only and compare:
        raise ValueError("A file lookup cannot compare editions")
    if not doc_id or "\x00" in doc_id:
        return None, []
    if not db.url():
        docs = read("docs")["docs"]
        doc = next((d for d in docs if d["id"] == doc_id), None)
        if not doc:
            return None, []
        if file_only:
            return {"hash": doc["hash"], "kind": doc["kind"]}, []
        return doc, (
            [d for d in docs if d["id"] == doc.get("previous")] if compare else []
        )
    # Never return all rows of even the selected book when serving its PDF.
    # MATERIALIZED also prevents repeated scans of the toasted JSONB value.
    with db.connect() as connection, connection.cursor() as cursor:
        set_json_loads(decode, cursor)
        cursor.execute(
            """
            WITH selected AS MATERIALIZED (
                SELECT jsonb_path_query_first(
                    payload, 'strict $[*] ? (@.id == $wanted)',
                    jsonb_build_object('wanted', %s::text)
                ) AS doc FROM radar WHERE collection='docs'
            )
            SELECT
                CASE WHEN %s THEN jsonb_build_object(
                    'hash', doc->'hash', 'kind', doc->'kind'
                ) ELSE doc END,
                CASE WHEN %s AND doc->>'previous' <> '' THEN (
                    SELECT jsonb_path_query_array(
                        payload, 'strict $[*] ? (@.id == $wanted)',
                        jsonb_build_object('wanted', doc->'previous')
                    ) FROM radar WHERE collection='docs'
                ) ELSE '[]'::jsonb END
            FROM selected WHERE doc IS NOT NULL
            """,
            (doc_id, file_only, compare),
        )
        row = cursor.fetchone()
        return (row[0], row[1]) if row else (None, [])
