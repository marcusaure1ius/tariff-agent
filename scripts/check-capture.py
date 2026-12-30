"""PostgreSQL integration gate with an isolated, per-run schema and real XLSX data."""

import os
import tempfile
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import openpyxl
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app import (
    collector,
    desk,
    process_capture,
    profiles,
    recover_capture,
    scenarios,
    snapshots,
    store,
)
from app import db as database


def workbook(amount):
    file = BytesIO()
    book = openpyxl.Workbook()
    book.active.append([f"Ведение счёта {amount} руб."])
    book.save(file)
    return file.getvalue()


def test_cycle():
    store.initialize()
    first, second = workbook(100), workbook(195)
    for i, blob in enumerate([first, first, second, second]):

        def local(bank, context, save):
            save(bank, "https://alfabank.ru/sme/sample.xlsx", blob, "Тестовый сборник")
            return dict(count=1, logs=[], failed=[])

        collector.crawl.collect = local
        collector.catalog_scan.MAPS = {}
        request = process_capture.request_for(str(i), "alfa", store.load())
        with database.connect() as processor:
            process_capture.submit(processor, request)
            process_capture.submit(processor, request)
            assert process_capture.process_ready(processor, request) is None
        with store.LOCK:
            state = store.load()
            state["jobs"] = [
                dict(
                    id=str(i),
                    stage="Проверяю",
                    status="running",
                    done=[],
                    keys=["alfa"],
                )
            ]
            store.commit(state)
        assert desk.activity()["pending"][0]["phase"] == "waiting"
        with database.connect() as worker:
            worker.autocommit = True
            if i == 0:

                def crash(req, persist):
                    collector.acquire(req, persist)
                    raise RuntimeError("simulate interruption")

                try:
                    collector.serve_one(worker, crash)
                except RuntimeError as err:
                    assert str(err) == "simulate interruption"
                assert (
                    worker.execute("SELECT count(*) FROM capture_blobs").fetchone()[0]
                    == 1
                )
                assert (
                    worker.execute("SELECT count(*) FROM capture_results").fetchone()[0]
                    == 0
                )
                worker.execute(
                    "UPDATE capture_attempts SET finished_at=now()-interval '1 minute'"
                )
        with database.connect() as restarted:
            restarted.autocommit = True
            assert collector.serve_one(restarted)
            assert not collector.serve_one(restarted)
        assert desk.activity()["pending"][0]["phase"] == "processing"
        with database.connect() as processor:
            processor.autocommit = True
            if i == 3:
                os.environ["RADAR_ENV"] = "test"
                with store.LOCK:
                    state = store.load()
                    job = state["jobs"][0]
                    job.update(
                        status="partial",
                        done=["alfa"],
                        errors={"alfa": "OSError"},
                        results={"alfa": dict(error="OSError")},
                    )
                    store.commit(state)
                assert recover_capture.replay(processor, str(i), "alfa")[
                    "materials"
                ] == {"xlsx": 1}
                assert (
                    recover_capture.replay(processor, str(i), "alfa", True)["unread"]
                    == 0
                )
                assert (
                    recover_capture.replay(processor, str(i), "alfa", True)["mode"]
                    == "unchanged"
                )
                assert (
                    store.load()["jobs"][0]["results"]["alfa"]["captureId"]
                    == request.id
                )
            assert process_capture.process_ready(processor, request) == 0
            assert process_capture.process_ready(processor, request) == 0
        assert not desk.activity()["pending"]
    from app import jobs, recheck

    os.environ["RADAR_ENV"] = "test"
    jobs.update(str(i), status="done")
    with store.LOCK:
        state = store.load()
        for d in state["docs"]:
            d.pop("reader")
        store.commit(state)
    assert set(store.LOCK.read("jobs")) == {"jobs"}
    assert recheck.run()["checked"] == 2
    report = recheck.run(apply=True)
    assert not report["errors"] and report["kept"] >= 2, report
    assert not recheck.run(apply=True).get("checked")
    state = store.load()
    assert len(state["docs"]) == 2
    assert len(state["check_history"]) == 4
    assert len(state["notifications"]) == len(state["document_events"]) == 1
    assert state["docs"][0]["rows"][0]["amount"] == 195
    with database.connect() as c:
        assert c.execute("SELECT count(*) FROM capture_blobs").fetchone() == (2,)
        assert c.execute("SELECT count(*) FROM capture_receipts").fetchone() == (4,)
        assert c.execute(
            "SELECT count(*) FROM capture_attempts WHERE error IS NOT NULL"
        ).fetchone() == (1,)
    # A partial write must not erase the queue, credentials, audit or old events.
    with store.LOCK:
        s = store.load()
        s["preserve"] = {"marker": "external"}
        s["queue"] = [dict(doc="ignored", attempts=3)]
        store.commit(s)
    assert set(store.load("jobs")) == {"jobs"}
    jid = jobs.enqueue("all")
    assert jobs.enqueue("all") == jid
    jobs.update(jid, status="done")
    assert store.load()["queue"] == [dict(doc="ignored", attempts=3)]
    assert jobs.enqueue("extract")
    assert store.load()["queue"] == [dict(doc="ignored", attempts=0)]
    assert store.load()["preserve"] == {"marker": "external"}
    # The fast path distinguishes equal bytes with different regional scope.
    path = "https://example.org/rates/table.xlsx"
    assert (
        store.ingest("alfa", path, second, "sample", profile={"region": "Москва"})
        == "Загружен сборник"
    )
    assert (
        store.ingest("alfa", path, second, "sample", profile={"region": "Москва"})
        == "Без изменений"
    )
    assert (
        store.ingest("alfa", path, second, "sample", profile={"region": "Казань"})
        == "Загружен сборник"
    )
    assert store.load()["preserve"] == {"marker": "external"}
    check_projections()
    check_anonymous_counts()


def check_projections():
    # The fast calculator may drop unconfirmed rows, never an explicit rejection.
    base = dict(
        id="book",
        active=True,
        hash=scenarios.EDITIONS["SP384"],
        bank="alfa",
        title="Версия 📝",
        date="2025-01-01",
        url="https://example.org/book",
        rows=[
            dict(status="candidate"),
            dict(
                status="rejected",
                loc="Стр. 7",
                plan=scenarios.DEFAULT,
                service="monthly",
            ),
        ],
    )
    with store.LOCK:
        s = store.load()
        s["docs"].extend([base, dict(base, id="old", active=False)])
        s["profile_days"] = {"test": [False, None, 1.5, "Казань"]}
        s["check_history"].append({"key": "alfa", "attempts": [{"region": "Москва"}]})
        store.commit(s)
    full = store.load()
    cal = snapshots.profiles()
    assert cal["docs"] == [dict(base, rows=base["rows"][1:])]
    assert cal["profile_days"] == full["profile_days"]
    assert cal["queue"] == [] and full["queue"]
    assert profiles.rejected_terms(cal) == profiles.rejected_terms(full)
    q = scenarios.Scenario()
    assert scenarios.calculate(cal, q, all_bases=True) == scenarios.calculate(
        full, q, all_bases=True
    )
    assert snapshots.dashboard()["check_history"] == full["check_history"]
    assert snapshots.read(*snapshots.TARIFFS)["docs"] == full["docs"]
    assert store.load() == full
    print(
        "4 jobs, 2 editions, 1 retry after crash, 1 revision event and 1 notification OK"
    )


def check_anonymous_counts():
    # Same length, different coverage and cost. A count-only key must not pass.
    from app.queue_metrics import summarize

    def put(image):
        job = dict(doc="internal", image=image, index=7, attempts=3 if image else 0)
        with store.LOCK:
            data = store.load("queue")
            data["queue"] = [job]
            store.commit(data)
        return [job]

    with database.web_connections():
        for image in (True, False, True):
            raw = put(image)
            first = snapshots.dashboard(queue_counts=True)["queue"]
            second = snapshots.dashboard(queue_counts=True)["queue"]
            assert first == second == summarize(raw)
            if database.shared_reads is not None:
                assert second is first
                assert not database.shared_reads.known(["queue"], False)
            assert snapshots.dashboard()["queue"] == raw
            assert store.load("queue")["queue"] == raw


def check():
    url = os.environ["TEST_DATABASE_URL"]
    params = conninfo_to_dict(url)
    if params.get("dbname") != "radar_ci" or params.get("host") not in (
        "localhost",
        "127.0.0.1",
    ):
        raise RuntimeError("Only the local radar_ci test database is allowed")
    schema = "gate_" + uuid4().hex
    ident = sql.Identifier(schema)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(
                url, options=f"-c search_path={schema},public"
            )
            with tempfile.TemporaryDirectory() as root:
                store.ROOT = Path(root)
                test_cycle()
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


if __name__ == "__main__":
    check()
