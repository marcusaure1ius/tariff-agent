"""Collection service. It never edits the analyst's projections or invokes a model."""

import hashlib
import logging
import os
import signal
import threading
from datetime import UTC, datetime
from pathlib import Path

from . import catalog_scan, collect, crawl, db
from .capture_contract import Check, Material, Request
from .sources import feeds, registry

LOG = logging.getLogger(__name__)


def now():
    return datetime.now(UTC)


def acquire(req: Request, persist, *, on_step=lambda *a: None) -> Check:
    started = now()
    source = req.source
    context = req.context()
    materials = []
    storage_errors = []

    def report_step(kind, transport):
        try:
            on_step(kind, transport)
        except Exception as exc:
            # A database failure is retriable and is not a bank failure.
            storage_errors.append(exc)
            raise

    def save(bank, url, blob, title, *, region="", segment=""):
        if bank != source:
            raise ValueError("Источник не совпал с заданием")
        material = Material(
            url=url,
            title=title[:500],
            digest=hashlib.sha256(blob).hexdigest(),
            size=len(blob),
            observed_at=now(),
            region=region,
            segment=segment,
        )
        try:
            persist(material, blob)
        except Exception as exc:
            storage_errors.append(exc)
            raise
        materials.append(material)
        return "Получен файл"

    channels = feeds(context)
    url = channels.get(source) or registry(context).get(source, ["", [""]])[1][0]
    try:
        if source in channels:
            report_step("rss", "HTTP")
            entries = collect.read_news(source, url, set(req.known_urls))
            report = dict(
                count=len(entries),
                logs=[[url, "Новых записей · " + str(len(entries))]],
                press=entries,
                failed=[],
            )
        else:
            report = crawl.collect(source, context, save, on_step=report_step)
    except Exception as exc:
        report = dict(
            count=len(materials),
            failed=[url or source],
            logs=[[url, collect.error_text(exc)]],
        )
    if storage_errors:
        raise storage_errors[0]
    catalog = None
    if source in catalog_scan.MAPS:
        try:
            catalog = catalog_scan.fetch_catalog(source, on_step=report_step)
        except Exception as exc:
            catalog = dict(
                collector="catalog",
                products=[],
                logs=[[url, collect.error_text(exc)]],
                failed=[url],
                date=now().isoformat(),
            )
    if storage_errors:
        raise storage_errors[0]
    return Check(
        schema_version=1,
        request_id=req.id,
        source=source,
        started_at=started,
        finished_at=now(),
        materials=materials,
        report=report,
        catalog=catalog,
    )


def put_blob(conn, material, blob):
    conn.execute(
        "INSERT INTO capture_blobs(digest,content) VALUES(%s,%s) ON CONFLICT DO NOTHING",
        (material.digest, material.verify(blob)),
    )


def publish(conn, req, check):
    check.matches(req)
    for item in check.unique():
        if not conn.execute(
            "SELECT 1 FROM capture_blobs WHERE digest=%s", (item.digest,)
        ).fetchone():
            raise ValueError("Публикация без файла запрещена")
    conn.execute(
        """INSERT INTO capture_results(request_id,payload) VALUES(%s,%s::jsonb)
                    ON CONFLICT DO NOTHING""",
        (req.id, check.model_dump_json()),
    )


def update_step(conn, attempt):
    """Expose only the current operation of this attempt, never a URL or headers."""
    ordinal = 0

    def start(kind, transport):
        nonlocal ordinal
        ordinal += 1
        conn.execute(
            """UPDATE capture_attempts SET progress=jsonb_build_object(
                 'step',%s::integer, 'kind',%s::text, 'transport',%s::text, 'at',clock_timestamp()
               ) WHERE id=%s AND finished_at IS NULL""",
            (ordinal, kind, transport, attempt),
        )

    return start


def serve_one(conn, fetch=None):
    """Use a session lock so a killed container relinquishes its claim immediately."""
    if not conn.autocommit:
        raise RuntimeError("Ожидается сеанс без длительной транзакции")
    pending = conn.execute("""SELECT q.id,q.payload FROM capture_requests q
        WHERE NOT EXISTS(SELECT 1 FROM capture_results r WHERE q.id=r.request_id)
        AND q.payload->>'schema_version'='1'
        AND NOT EXISTS(SELECT 1 FROM capture_attempts a WHERE a.request_id=q.id
            AND a.error IS NOT NULL AND a.finished_at>now()-interval '30 seconds')
        ORDER BY q.created_at LIMIT 32""").fetchall()
    for key, raw in pending:
        lock = int(key[:15], 16)
        if not conn.execute("SELECT pg_try_advisory_lock(%s)", (lock,)).fetchone()[0]:
            continue
        try:
            if conn.execute(
                "SELECT 1 FROM capture_results WHERE request_id=%s", (key,)
            ).fetchone():
                continue
            conn.execute(
                """UPDATE capture_attempts SET finished_at=now(),error='Interrupted'
                        WHERE request_id=%s AND finished_at IS NULL""",
                (key,),
            )
            attempt = conn.execute(
                "INSERT INTO capture_attempts(request_id) VALUES (%s) RETURNING id",
                (key,),
            ).fetchone()[0]
            try:
                req = Request.model_validate(raw)
                if req.id != key:
                    raise ValueError("Запрос повреждён")

                def persist(item, blob):
                    put_blob(conn, item, blob)

                check = (
                    fetch(req, persist)
                    if fetch is not None
                    else acquire(req, persist, on_step=update_step(conn, attempt))
                )
                with conn.transaction():
                    publish(conn, req, check)
                    conn.execute(
                        "UPDATE capture_attempts SET finished_at=now() WHERE id=%s",
                        (attempt,),
                    )
            except Exception as exc:
                conn.execute(
                    "UPDATE capture_attempts SET finished_at=now(),error=%s WHERE id=%s",
                    (type(exc).__name__, attempt),
                )
                raise
            return True
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (lock,))
    return False


def loop(stop):
    heartbeat = Path(os.getenv("COLLECTOR_HEARTBEAT", "/tmp/collector-ready"))
    with db.dedicated() as conn:
        conn.autocommit = True
        while not stop.is_set():
            heartbeat.touch()
            try:
                if not serve_one(conn):
                    stop.wait(1)
            except Exception as exc:
                LOG.error("Capture error: %s", type(exc).__name__)
                if conn.closed:
                    raise
                stop.wait(2)


if __name__ == "__main__":
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *args: stopped.set())
    loop(stopped)
