"""Transactional collection store. Local fallback uses the same snapshot format."""

import fcntl
import json
import os
import threading
from contextlib import contextmanager, nullcontext

import psycopg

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


def connect():
    return psycopg.connect(url(), connect_timeout=8)


def initialize():
    if url():
        with connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(80361854)")
            db.execute(SQL)


def local_read(root):
    path = root / "state.json"
    return json.loads(path.read_text()) if path.exists() else {}


def path():
    from . import store

    return store.ROOT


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
        try:
            if url():
                local.conn = connect()
                local.conn.execute("SELECT pg_advisory_xact_lock(80361855)")
            else:
                path().mkdir(parents=True, exist_ok=True)
                local.file = (path() / ".lock").open("a")
                fcntl.flock(local.file, fcntl.LOCK_EX)
            local.depth = 1
            local.before = {}
        except BaseException:
            self._mutex.release()
            raise

    def __exit__(self, *args):
        local = self._local
        local.depth -= 1
        if not local.depth:
            try:
                if url():
                    local.conn.__exit__(*args)
                else:
                    local.file.close()
            finally:
                self._mutex.release()

    def read(self, *collections):
        if not url():
            return local_read(path())
        local = self._local
        query = "SELECT collection,payload FROM radar"
        params = ()
        if collections:
            query += " WHERE collection = ANY(%s)"
            params = (list(collections),)
        if not getattr(local, "depth", 0):
            with connect() as c:
                return dict(c.execute(query, params).fetchall())
        data = dict(local.conn.execute(query, params).fetchall())
        local.before.update(
            {k: json.dumps(v, ensure_ascii=False) for k, v in data.items()}
        )
        return data

    def write(self, data):
        if not getattr(self._local, "depth", 0):
            raise RuntimeError("Write outside transaction")
        if url():
            for k, v in data.items():
                value = json.dumps(v, ensure_ascii=False, allow_nan=False)
                if self._local.before.get(k) != value:
                    self._local.conn.execute(
                        "insert into radar values(%s,%s::jsonb) on conflict(collection) do update set payload=excluded.payload",
                        (k, value),
                    )
                    self._local.before[k] = value
        else:
            tmp = path() / "state.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False))
            tmp.replace(path() / "state.json")


LOCK = Transaction()


def edition_headers(bank, series):
    """Read just the fields needed for a fast positive match under the write lock."""
    local = LOCK._local
    if not url() or not getattr(local, "depth", 0):
        raise RuntimeError("Header lookup requires an active transaction")
    return local.conn.execute(
        """SELECT d->>'hash',d->>'url',d->>'plan',d->'profile'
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
