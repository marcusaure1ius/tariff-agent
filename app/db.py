"""Transactional collection store. Local fallback uses the same snapshot format."""

import fcntl
import hashlib
import json
import os
import threading
from contextlib import ExitStack, contextmanager, nullcontext

import psycopg
from psycopg.rows import tuple_row
from psycopg_pool import ConnectionPool

from . import journal, news_storage
from .read_cache import SharedReads

SQL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS radar(collection text PRIMARY KEY, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS fragments(
 doc text, loc text, content text NOT NULL,
 terms tsvector GENERATED ALWAYS AS (to_tsvector('russian',left(content,50000))) STORED,
 embedding vector, PRIMARY KEY(doc,loc));
CREATE INDEX IF NOT EXISTS fragment_terms ON fragments USING gin(terms);
CREATE TABLE IF NOT EXISTS spend(
 id text PRIMARY KEY, day date NOT NULL, model text NOT NULL, reserved numeric NOT NULL,
 actual numeric, status text NOT NULL, purpose text, at timestamptz DEFAULT now());
CREATE INDEX IF NOT EXISTS spend_days ON spend(day);
CREATE TABLE IF NOT EXISTS concepts(label text PRIMARY KEY, embedding vector NOT NULL);
CREATE TABLE IF NOT EXISTS capture_requests (
    id text PRIMARY KEY, created_at timestamptz DEFAULT now() NOT NULL, payload jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS capture_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id text NOT NULL REFERENCES capture_requests(id), started_at timestamptz DEFAULT now(),
    finished_at timestamptz, error text);
ALTER TABLE capture_attempts ADD COLUMN IF NOT EXISTS progress jsonb;
CREATE INDEX IF NOT EXISTS capture_attempts_request ON capture_attempts(request_id);
CREATE TABLE IF NOT EXISTS capture_blobs (
    digest text PRIMARY KEY, content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 25000000),
    saved_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS capture_results (
    request_id text PRIMARY KEY REFERENCES capture_requests(id), payload jsonb NOT NULL,
    received_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS capture_receipts (
    request_id text PRIMARY KEY REFERENCES capture_results(request_id),
    failures integer NOT NULL, processed_at timestamptz DEFAULT now());
"""


def url():
    return os.getenv("DATABASE_URL")


_pool = None


def dedicated():
    """Session locks and long-running workers must not use the HTTP pool."""
    return psycopg.connect(url(), connect_timeout=8)


def reset_client(conn):
    # Personal reads use dict_row and SET LOCAL search_path. PostgreSQL restores
    # the latter at transaction end. No client-specific state on the next lease.
    conn.row_factory = tuple_row
    conn.autocommit = False


shared_reads = None


@contextmanager
def web_connections():
    """One bounded pool for the entire web worker, including session checks."""
    global _pool, shared_reads
    if not url():
        yield None
        return
    limit = int(os.getenv("RADAR_DB_POOL_SIZE", "8"))
    if not 2 <= limit <= 16:
        raise ValueError("RADAR_DB_POOL_SIZE must be between 2 and 16")
    if _pool is not None:
        raise RuntimeError("HTTP connection pool already started")
    pool = ConnectionPool(
        url(),
        name="radar-web",
        min_size=2,
        max_size=limit,
        max_waiting=64,
        kwargs={
            "connect_timeout": 8,
            "application_name": "radar-web",
            "prepare_threshold": None,
        },
        open=False,
        timeout=8,
        max_idle=90,
        max_lifetime=900,
        reset=reset_client,
        check=ConnectionPool.check_connection,
    )
    try:
        pool.open(wait=True, timeout=12)
        _pool = pool
        if os.getenv("RADAR_SNAPSHOT_CACHE", "on") == "on":
            shared_reads = SharedReads()
        yield pool
    finally:
        shared_reads = None
        _pool = None
        pool.close()


def connect():
    pool = _pool
    return pool.connection() if pool is not None else dedicated()


def initialize():
    if url():
        with connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(80361854)")
            db.execute(SQL)
            journal.initialize(db)


def local_read(root):
    path = root / "state.json"
    return json.loads(path.read_text()) if path.exists() else {}


def path():
    from . import store

    return store.ROOT


def _snapshot_id(text):
    # Keep equality checks for nested transactions without retaining a
    # second Python string for every decoded multi-megabyte collection.
    return hashlib.sha256(text.encode("utf-8")).digest()


class Transaction:
    def __init__(self):
        self._local = threading.local()
        self._mutex = threading.RLock()

    def __enter__(self):
        local = self._local
        if getattr(local, "depth", 0):
            local.depth += 1
            return
        self._mutex.acquire()
        stack = ExitStack()
        try:
            if url():
                local.conn = stack.enter_context(connect())
                local.conn.execute("SELECT pg_advisory_xact_lock(80361855)")
            else:
                path().mkdir(parents=True, exist_ok=True)
                local.file = stack.enter_context((path() / ".lock").open("a"))
                fcntl.flock(local.file, fcntl.LOCK_EX)
            local.depth = 1
            local.appended = set()
            local.before = {}
            local.stack = stack
        except BaseException as exc:
            try:
                stack.__exit__(type(exc), exc, exc.__traceback__)
            finally:
                self._mutex.release()
            raise

    def __exit__(self, *args):
        local = self._local
        local.depth -= 1
        if not local.depth:
            try:
                local.stack.__exit__(*args)
            finally:
                local.conn = None
                local.before = {}
                self._mutex.release()

    def collections(self):
        """Read only key names while holding the PostgreSQL writer lock."""
        if not url() or not getattr(self._local, "depth", 0):
            raise RuntimeError("Collection discovery needs a database transaction")
        return {
            row[0] for row in self._local.conn.execute("SELECT collection FROM radar")
        }

    def read(self, *collections):
        if not url():
            return local_read(path())
        local = self._local
        if not getattr(local, "depth", 0):
            with connect() as c:
                return journal.read(c, collections)
        if not collections or "news" in collections:
            data = journal.read(local.conn, collections, track_news=local.before)
        else:
            data = journal.read(local.conn, collections)
        local.before.update(
            {
                k: journal.versions(k, v)
                if k in journal.NAMES
                else _snapshot_id(json.dumps(v, ensure_ascii=False))
                for k, v in data.items()
                if k != "news"
            }
        )
        return data

    def articles(self, *, undated=False):
        """Read progressively, using the held snapshot during publication."""
        if not url():
            yield from self.read("news").get("news", [])
            return
        held = getattr(self._local, "conn", None)
        with nullcontext(held) if held is not None else connect() as conn:
            yield from news_storage.articles(conn, undated=undated)

    def edit_articles(self, change, *, urls, merge=False, reorder=False):
        """Keep a targeted change atomic with its check and other collections."""
        from . import news_changes

        local = self._local
        if not url() or not getattr(local, "depth", 0):
            raise RuntimeError("Article edit outside transaction")
        if "news" in local.before:
            raise RuntimeError("Cannot mix targeted edits with a loaded archive")
        local.appended.add("news")
        return news_changes.edit(local.conn, change, urls, merge=merge, reorder=reorder)

    def captured(self, request):
        if not url():
            raise RuntimeError("PostgreSQL required")
        local = self._local
        if getattr(local, "depth", 0):
            return journal.captured(local.conn, request)
        with connect() as c:
            return journal.captured(c, request)

    def published(self, day, *, cutoff=False):
        if not url():
            return any(
                row["day"] == day and (not cutoff or row.get("cutoff"))
                for row in self.read("digests").get("digests", [])
            )
        local = self._local
        if getattr(local, "depth", 0):
            return journal.published(local.conn, day, cutoff)
        with connect() as c:
            return journal.published(c, day, cutoff)

    def history_for_publish(self):
        """Read the same edition warnings as the dashboard under the writer lock."""
        local = self._local
        if not url() or not getattr(local, "depth", 0):
            raise RuntimeError("Digest preparation outside transaction")
        with local.conn.cursor() as cur:
            rows = cur.stream(
                f"SELECT {journal.HISTORY} FROM radar_journal WHERE collection='check_history' ORDER BY position"
            )
            return [row for (row,) in rows]

    def latest_digest(self, day):
        local = self._local
        if not url() or not getattr(local, "depth", 0):
            raise RuntimeError("Digest version lookup outside transaction")
        return journal.latest_digest(local.conn, day)

    def append_check(self, entry):
        self._append("check_history", entry)

    def append_digest(self, entry):
        self._append("digests", entry)

    def _append(self, name, entry):
        local = self._local
        if not url() or not getattr(local, "depth", 0):
            raise RuntimeError("Journal append outside transaction")
        # A held full snapshot must not silently erase a concurrent append
        # from a nested write. All normal captures use this path exclusively.
        if name in local.before:
            raise RuntimeError("Write the already loaded journal instead")
        journal.append(local.conn, name, entry)
        local.appended.add(name)

    def write(self, data):
        local = self._local
        if not getattr(local, "depth", 0):
            raise RuntimeError("Write outside transaction")
        if url():
            for k, v in data.items():
                if k == "news":
                    if k in local.appended:
                        raise RuntimeError(
                            "Cannot replace the archive after targeted edits"
                        )
                    local.before[k] = news_storage.write(
                        local.conn, v, local.before.get(k)
                    )
                    continue
                if k in journal.LOGS:
                    if k in local.appended:
                        raise RuntimeError("Cannot replace journal after an append")
                    local.before[k] = journal.write(
                        local.conn, k, v, local.before.get(k)
                    )
                    continue
                value = json.dumps(v, ensure_ascii=False, allow_nan=False)
                fingerprint = _snapshot_id(value)
                if self._local.before.get(k) != fingerprint:
                    self._local.conn.execute(
                        "insert into radar values(%s,%s::jsonb) on conflict(collection) do update set payload=excluded.payload",
                        (k, value),
                    )
                    self._local.before[k] = fingerprint
                del value
        else:
            tmp = path() / "state.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
            tmp.replace(path() / "state.json")


LOCK = Transaction()


def active_publications(bank, urls):
    """Read both active editions inside the same transaction as the check."""
    local = LOCK._local
    if not url() or not getattr(local, "depth", 0):
        raise RuntimeError("Publication lookup requires an active transaction")
    rows = local.conn.execute(
        """SELECT d
           FROM jsonb_array_elements((SELECT payload FROM radar WHERE collection='docs')) AS doc(d)
           WHERE d->>'bank'=%s AND d->'active'='true'::jsonb
             AND (d->>'url'=ANY(%s) OR d->>'source'=ANY(%s))""",
        (bank, list(urls), list(urls)),
    )
    return [row[0] for row in rows]


def edition_headers(bank, series):
    """Read just the fields needed for a fast positive match under the write lock."""
    local = LOCK._local
    if not url() or not getattr(local, "depth", 0):
        raise RuntimeError("Header lookup requires an active transaction")
    return local.conn.execute(
        """SELECT d->>'hash',d->>'url',d->>'plan',d->'profile',
                  jsonb_typeof(d->'capture') = 'object' AND d->'capture' <> '{}'::jsonb,
                  d->'ocr'
           FROM jsonb_array_elements((SELECT payload FROM radar WHERE collection='docs')) WITH ORDINALITY AS doc(d,pos)
           WHERE d->>'bank'=%s AND d->>'key'=%s AND d->'active'='true'::jsonb
           ORDER BY pos""",
        (bank, series),
    ).fetchall()


def index(doc, pages):
    if not url():
        return
    local = LOCK._local
    # Store fragments and the document pointer together, without leaking an
    # index on a rejected write. Idempotent for a repeated migration.
    with nullcontext(local.conn) if getattr(local, "depth", 0) else connect() as c:
        keys = list(pages)
        for i in range(0, len(keys), 300):
            group = keys[i : i + 300]
            c.execute(
                """INSERT INTO fragments(doc,loc,content)
                   SELECT %s,loc,content FROM unnest(%s::text[], %s::text[]) AS rows(loc,content)
                   ON CONFLICT DO NOTHING""",
                (doc, group, [pages[k].replace("\0", "") for k in group]),
            )


def replace_fragments(doc, pages):
    """Inside the same transaction as the OCR text pointer, discard stale embeddings."""
    if not url():
        return
    local = LOCK._local
    if not getattr(local, "depth", 0):
        raise RuntimeError("Index update outside transaction")
    with local.conn.cursor() as c:
        c.executemany(
            "insert into fragments(doc,loc,content) values(%s,%s,%s) on conflict(doc,loc) do update set content=excluded.content,embedding=null",
            [(doc, k, v.replace("\0", "")) for k, v in pages.items()],
        )


def search(text, ids, limit=8):
    if not ids:
        return []
    with connect() as c:
        return c.execute(
            """select doc,loc,ts_headline('russian',content,q,'StartSel="", StopSel="", MaxWords=55,MinWords=15') from fragments,plainto_tsquery('russian',%s) q where terms @@ q and doc=ANY(%s) order by ts_rank(terms,q) desc, doc, loc limit %s""",
            (text, ids, limit),
        ).fetchall()


@contextmanager
def ledger():
    if url():
        with connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(80361856)")
            yield lambda sql, args=(): c.execute(sql.replace("?", "%s"), args)
    else:
        import sqlite3

        path().mkdir(exist_ok=True, parents=True)
        c = sqlite3.connect(path() / "spend.db", timeout=10)
        try:
            with c:
                c.execute(
                    "create table if not exists spend(id text primary key, day text,model text,reserved real,actual real,status text,purpose text,at text default CURRENT_TIMESTAMP)"
                )
                c.execute("begin immediate")
                yield c.execute
        finally:
            c.close()
