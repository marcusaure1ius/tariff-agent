"""Bound memory per ASGI worker. Projections in this module are read-only."""

import os

from psycopg.types.json import set_json_loads
from pydantic_core import from_json

from . import db, scenarios, store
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
PROFILES = (
    "docs",
    "custom_profiles",
    "profile_history",
    "profile_days",
    "profile_insights",
    "profile_prices",
)
DASHBOARD = (
    *PRODUCTS,
    *PROFILES[1:],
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


def read(*collections, calculator=False):
    if not collections:
        raise ValueError("Specify the collections needed by this projection")
    if not db.url():
        return store.defaults(store.LOCK.read(*collections))
    # One SQL statement preserves snapshot consistency. Streaming avoids buffering
    # the rest of the result alongside already decoded Python objects.
    statement = "SELECT collection, payload FROM radar WHERE collection = ANY(%s)"
    params = [list(collections)]
    if calculator:
        # Only the currently supported editions and explicit reviewer exclusions
        # can affect these calculators. Keep source order, dates, and all origins.
        statement = """
            SELECT collection, CASE WHEN collection = 'docs' THEN (
              SELECT coalesce(jsonb_agg(
                jsonb_set(d, '{rows}', jsonb_path_query_array(d, '$.rows[*] ? (@.status == "rejected")'))
                ORDER BY pos), '[]'::jsonb)
              FROM jsonb_array_elements(payload) WITH ORDINALITY AS books(d, pos)
              WHERE d->'active'='true'::jsonb AND d->>'hash' = ANY(%s)
            ) ELSE payload END FROM radar WHERE collection = ANY(%s)
        """
        params.insert(
            0, [*scenarios.EDITIONS.values(), *(x[2] for x in SUPPORT.values())]
        )
    with db.connect() as connection, connection.cursor() as cursor:
        set_json_loads(decode, cursor)
        return store.defaults(dict(cursor.stream(statement, params)))


def profiles():
    return read(*PROFILES, calculator=True)


def dashboard():
    return read(*DASHBOARD)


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
