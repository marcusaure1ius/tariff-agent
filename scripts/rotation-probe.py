"""Independent deployment probe. A real public archive never enters the live matrix."""

import json
import os
import sys
import time
from pathlib import Path

from app import db, process_capture, store
from app.capture_contract import Check, Request

URL = "https://wb-bank.ru/documents/product-percent-rates-for-business-deposits-do-2026-04-26.pdf"
SOURCE = "qa-wb-archive"
TITLE = "Контрольное получение архивного документа"
TESTDIR = Path("/data/qa-rotation")


def request(run):
    return Request(
        schema_version=1,
        job="qa-rotation-" + run,
        source=SOURCE,
        requested_at=store.now(),
        sources=[dict(bank=SOURCE, kind="file", name=TITLE, url=URL)],
    )


def probe(run):
    assert os.getenv("RADAR_ENV") == "test"
    assert db.url().endswith("/radar_test")
    req = request(run)
    with db.connect() as conn:
        conn.autocommit = True
        process_capture.submit(conn, req)
        until = time.monotonic() + 140
        while time.monotonic() < until:
            row = conn.execute(
                "SELECT payload FROM capture_results WHERE request_id=%s", (req.id,)
            ).fetchone()
            if row:
                break
            time.sleep(0.7)
        if not row:
            raise RuntimeError("Проверка не пришла в очередь")
        check = Check.model_validate(row[0]).matches(req)
        if len(check.materials) != 1:
            raise RuntimeError(
                "Ответ без файла " + str(check.report.get("logs", [])[:2])
            )
        item = check.materials[0]
        assert item.url == URL
        data = item.verify(
            bytes(
                conn.execute(
                    "select content from capture_blobs where digest=%s", (item.digest,)
                ).fetchone()[0]
            )
        )
        assert data.startswith(b"%PDF")
        if os.getenv("DEFER_RECEIPT") == "1":
            print("Durable", run, item.digest, item.size)
            return
        # Only the acceptance projection uses a separate test-only directory.
        # The real collector and PostgreSQL queue are still in use.
        store.ROOT = TESTDIR
        os.environ.pop("DATABASE_URL")
        store.initialize()
        errors = process_capture.process_ready(conn, req)
        assert errors == 0, errors
        assert process_capture.process_ready(conn, req) == 0
        s = store.load()
        print(
            json.dumps(
                dict(
                    run=run,
                    raw=item.digest,
                    size=item.size,
                    date=check.finished_at.isoformat(),
                    docs=len(s["docs"]),
                    checks=len(s["check_history"]),
                    events=len(s.get("document_events", [])),
                    notifications=len(s.get("notifications", [])),
                )
            )
        )
        assert len(s["docs"]) == 1 and len(s["check_history"]) >= 1


if __name__ == "__main__":
    probe(sys.argv[1])
