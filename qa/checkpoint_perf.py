"""Reproducible repeat-capture probe in a private schema on local radar_ci only."""

import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import process_capture, store


def median_ms(task, n=7):
    task()
    samples = []
    for _ in range(n):
        at = time.perf_counter()
        task()
        samples.append((time.perf_counter() - at) * 1000)
    return round(statistics.median(samples), 1)


def probe():
    store.initialize()
    url = "https://example.org/fee.pdf"
    data = b"test"
    store.ingest("alfa", url, data, "sample", text={"p": "Условия для бизнеса"})
    with store.LOCK:
        s = store.load()
        # Cardinality and uncompressed sizes approximate the second measured day.
        for i in range(212):
            s["docs"].append(
                dict(
                    id=str(i),
                    bank="alfa",
                    key=f"key-{i}",
                    url="",
                    active=True,
                    hash=str(i),
                    profile={},
                    plan="",
                    rows=[dict(id=str(k), quote="А" * 365) for k in range(30)],
                )
            )
        s["queue"] = [
            dict(id=str(i), doc="fixture", loc="x" * 94) for i in range(33721)
        ]
        s["checks"]["b"] = dict(logs=[["u", "a" * 512] for _ in range(2000)])
        s["check_history"] = [
            dict(captureId=str(j), logs=[["x", "x" * 360] for _ in range(100)])
            for j in range(48)
        ]
        s["news"] = [
            dict(url="https://example.org/news/" + str(i), summary="b" * 790)
            for i in range(500)
        ]
        s["products"] = [dict(title="p" * 480) for i in range(1000)]
        store.commit(s)

    def repeat():
        assert (
            store.ingest("alfa", url, data, "sample", text={"p": "Условия для бизнеса"})
            == "Без изменений"
        )

    def checkpoint():
        hit = process_capture.project(
            type("Check", (), dict(source="b", request_id="47"))(), lambda _: None
        )
        assert hit == 0

    print(
        json.dumps(dict(repeat_ms=median_ms(repeat), receipt_ms=median_ms(checkpoint)))
    )
    result = store.load()
    for key in ("queue", "docs", "checks", "check_history", "news", "products"):
        assert result[key] == s[key], key


def main():
    url = os.environ["TEST_DATABASE_URL"]
    cfg = conninfo_to_dict(url)
    if cfg.get("dbname") != "radar_ci" or cfg.get("host") not in (
        "127.0.0.1",
        "localhost",
    ):
        raise RuntimeError("Use local radar_ci only")
    name = "perf_" + uuid4().hex
    ident = sql.Identifier(name)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(
                url, options=f"-c search_path={name},public"
            )
            with tempfile.TemporaryDirectory() as root:
                store.ROOT = Path(root)
                probe()
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


if __name__ == "__main__":
    main()
