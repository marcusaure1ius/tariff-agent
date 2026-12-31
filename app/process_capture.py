"""Processor side of the capture protocol. Safe to retry after a stopped worker."""

import copy
import os
import time

from psycopg import Error as DatabaseError

from . import (
    catalog_scan,
    collect,
    db,
    market,
    news_storage,
    observations,
    ocr,
    rss_updates,
    store,
    word,
)
from .capture_contract import Check, Request
from .sources import feeds


def recent(key, state):
    # Keep two complete windows, including undated articles and recent
    # revisions. No unrelated publisher's URL enters a capture request.
    if key not in feeds(state):
        return []
    limit = 2 * collect.RSS_LIMIT
    if "news" not in state and db.url():
        with db.connect() as conn:
            return news_storage.recent(conn, key, limit)
    rows = state["news"] if "news" in state else store.load("news")["news"]
    return sorted(
        [n for n in rows if n.get("rss") and n.get("source") == key and n.get("url")],
        key=lambda n: (
            (n.get("rssEdit") or {}).get("at")
            or n.get("observed")
            or n.get("date")
            or ""
        ),
        reverse=True,
    )[:limit]


def request_for(job, key, state):
    items = recent(key, state)
    return Request(
        schema_version=1,
        job=job,
        source=key,
        requested_at=store.now(),
        sources=[
            s
            for s in state["sources"]
            if s.get("bank") == key or (s.get("kind") == "rss" and s.get("name") == key)
        ],
        pending=state["checks"].get(key, {}).get("pending", []),
        regional_links=state["checks"].get(key, {}).get("regionalLinks", {}),
        known_urls=[i["url"] for i in items],
        known_rss=rss_updates.index(key, items),
    )


def submit(conn, req):
    conn.execute(
        """INSERT INTO capture_requests(id,payload) VALUES(%s,%s::jsonb)
                    ON CONFLICT DO NOTHING""",
        (req.id, req.model_dump_json()),
    )
    return req.id


def project(check, read):
    key = check.source
    # save_check is the final projection checkpoint, independent of the receipt.
    previous = (
        store.LOCK.captured(check.request_id)
        if db.url()
        else next(
            (
                r
                for r in reversed(store.load("check_history")["check_history"])
                if r.get("captureId") == check.request_id
            ),
            None,
        )
    )
    if previous:
        return (
            len(previous.get("failed", []))
            + previous.get("catalogFailures", 0)
            + len(previous.get("processingErrors", []))
        )
    result = copy.deepcopy(check.report)
    result.update(
        captureId=check.request_id,
        date=check.finished_at.astimezone(store.TZ).isoformat(timespec="seconds"),
        started=check.started_at.astimezone(store.TZ).isoformat(timespec="seconds"),
    )
    result["files"] = []
    for item in check.unique():
        blob = item.verify(read(item.digest))
        scope = {
            k: v for k, v in dict(region=item.region, segment=item.segment).items() if v
        }
        evidence = dict(
            id=check.request_id,
            revision=item.revision(key),
            observed=item.observed_at.astimezone(store.TZ).isoformat(
                timespec="seconds"
            ),
        )
        if parent := result.get("fileOrigins", {}).get(item.url):
            evidence["parent"] = parent
        scope_proof = next(
            (
                v
                for v in result.get("regionalLinks", {}).get(item.url, [])
                if v.get("region") == item.region
                and v.get("segment", "") == item.segment
            ),
            None,
        )
        if scope_proof:
            evidence["areaEvidence"] = scope_proof
        try:
            message = store.ingest(
                key, item.url, blob, item.title, profile=scope, capture=evidence
            )
        except (OSError, MemoryError, DatabaseError):
            raise
        except Exception as exc:
            # Keep the artifact and distinguish a parsing problem from a download failure.
            code = (
                exc.code if isinstance(exc, ocr.UnreadablePDF) else type(exc).__name__
            )
            result.setdefault("processingErrors", []).append([item.url, code])
            evidence["parseFailure"] = code
            if isinstance(exc, word.DocumentBundle) and exc.summary:
                message = evidence["bundleNote"] = exc.summary
            else:
                message = observations.parse_reason(code)
        else:
            if pending := evidence.get("pendingOcr"):
                message = ocr.pending_message(pending)
                evidence["parseFailure"] = "PdfOcrPartial"
                result.setdefault("processingErrors", []).append(
                    [item.url, "PdfOcrPartial"]
                )
            elif evidence.get("bundleNote"):
                message = evidence["bundleNote"]
                if failure := evidence.get("parseFailure"):
                    result.setdefault("processingErrors", []).append(
                        [item.url, failure]
                    )
        result["files"].append(dict(url=item.url, **scope, **evidence))
        result["logs"].append([item.url, message])
    if check.catalog:
        scan = catalog_scan.save_catalog(
            key, dict(copy.deepcopy(check.catalog), captureId=check.request_id)
        )
        result["catalogFailures"] = len(scan.get("failed", []))
    failures = (
        len(result["failed"])
        + result.get("catalogFailures", 0)
        + len(result.get("processingErrors", []))
    )
    market.save_check(key, result)
    return failures


def process_ready(conn, req):
    receipt = conn.execute(
        "SELECT failures FROM capture_receipts WHERE request_id=%s", (req.id,)
    ).fetchone()
    if receipt:
        return receipt[0]
    row = conn.execute(
        "SELECT payload FROM capture_results WHERE request_id=%s", (req.id,)
    ).fetchone()
    if not row:
        return None
    check = Check.model_validate(row[0]).matches(req)

    def read(digest):
        file = conn.execute(
            "SELECT content FROM capture_blobs WHERE digest=%s", (digest,)
        ).fetchone()
        if not file:
            raise ValueError("Нет материала для обработки")
        return bytes(file[0])

    failures = project(check, read)
    conn.execute(
        """INSERT INTO capture_receipts(request_id,failures) VALUES(%s,%s)
                 ON CONFLICT DO NOTHING""",
        (req.id, failures),
    )
    return failures


def run(job, key, *, rss_only=False):
    state = store.load("sources", "checks")
    if rss_only and key not in feeds(state):
        raise ValueError("Новостной ленты больше нет в реестре")
    req = request_for(job, key, state)
    del state
    until = time.monotonic() + float(os.getenv("CAPTURE_TIMEOUT_SECONDS", "3600"))
    with db.dedicated() as conn:
        conn.autocommit = True
        submit(conn, req)
        while time.monotonic() < until:
            failures = process_ready(conn, req)
            if failures is not None:
                return failures
            time.sleep(1)
    raise TimeoutError("Сборщик не ответил за отведённое время")
