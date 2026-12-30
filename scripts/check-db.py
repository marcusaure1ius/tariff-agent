"""Integration test on an isolated ephemeral database. Never uses a dotenv file."""

import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app import db, store


def check_journal(url):
    import json

    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from app import snapshots
    from qa import snapshot_test

    schema = "journal_" + uuid4().hex
    ident = sql.Identifier(schema)
    stamp = "2026-12-23T09:00:00+03:00"
    checks = [
        {
            "key": "sber",
            "date": stamp,
            "captureId": "a",
            "files": ["one"],
            "logs": ["test"],
        },
        {"key": "tbank", "date": stamp, "captureId": "b", "logs": ["other"]},
        {
            "key": "sber",
            "date": stamp,
            "captureId": "c",
            "attempts": [{"channel": "tariffs"}],
        },
    ]
    digests = [
        {"day": "2026-12-23", "revision": 2, "cutoff": "09:00", "extra": "newest"},
        {"day": "2026-12-23", "revision": 1, "extra": "previous"},
        {"day": "2026-12-22", "revision": 1, "cutoff": "09:00", "extra": "earlier"},
    ]
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(ident))
        try:
            os.environ["DATABASE_URL"] = make_conninfo(
                url, options=f"-c search_path={schema},public"
            )
            with db.connect() as c:
                c.execute(
                    "CREATE TABLE radar(collection text PRIMARY KEY,payload jsonb NOT NULL)"
                )
                c.execute(
                    "INSERT INTO radar VALUES ('check_history',%s::jsonb),('digests',%s::jsonb),('docs','[]')",
                    (json.dumps(checks), json.dumps(digests)),
                )
            db.initialize()
            db.initialize()
            query = snapshot_test.HISTORY.replace("public.", schema + ".")

            def evidence():
                with db.connect() as c:
                    return c.execute(query).fetchone()[0]

            before = evidence()
            assert len(before) == 64
            assert db.LOCK.captured("b") == checks[1]
            assert snapshots.source_history("sber") == [checks[2], checks[0]]
            assert store.load("digests")["digests"] == digests
            new = {"key": "sber", "date": stamp, "captureId": "d"}
            try:
                with store.LOCK:
                    store.LOCK.append_check(new)
                    assert store.LOCK.captured("d") == new
                    assert not db.LOCK.captured("absent")
                    raise ValueError("simulate a failed update of the current bank")
            except ValueError as err:
                if "simulate" not in str(err):
                    raise
            assert evidence() == before and not db.LOCK.captured("d")
            with store.LOCK:
                store.LOCK.append_check(new)
            assert evidence() != before
            checks.append(new)
            with store.LOCK:
                batch = store.load("digests")
                update = {
                    "day": "2026-12-24",
                    "revision": 1,
                    "cutoff": "09:00",
                    "extra": "latest",
                }
                batch["digests"].insert(0, update)
                store.commit(batch)
                store.commit(batch)
            digests.insert(0, update)
            db.initialize()
            with db.connect() as c:
                assert (
                    c.execute(
                        "SELECT payload FROM radar WHERE collection='check_history'"
                    ).fetchone()[0]
                    == checks[:-1]
                )
                assert (
                    c.execute(
                        "SELECT payload FROM radar WHERE collection='digests'"
                    ).fetchone()[0]
                    == digests[1:]
                )
                assert c.execute("SELECT count(*) FROM radar_journal").fetchone() == (
                    8,
                )
            with db.web_connections():
                for _ in range(2):
                    combined = snapshots.read("check_history", "docs", "digests")
                    assert (
                        combined["digests"] == digests
                        and combined["check_history"] == checks
                    )
                    projected = snapshots.dashboard(queue_counts=True)
                    assert projected["digests"][0] == update
                    assert (
                        len(projected["digests"]) == 3
                        and "extra" not in projected["digests"][1]
                    )
                    assert "logs" not in projected["check_history"][0]
                    assert projected["check_history"][0]["files"] == ["one"]
                    assert snapshots.source_history("sber") == [
                        new,
                        checks[2],
                        checks[0],
                    ]
            from datetime import datetime
            from unittest.mock import patch

            from app import jobs, journal

            with store.LOCK:
                assert store.LOCK.history_for_publish() == projected["check_history"]
            assert store.load("check_history")["check_history"] == checks
            proof = evidence()
            same_day = {"day": "2026-12-24", "revision": 2, "extra": "newer"}
            next_day = {"day": "2026-12-25", "revision": 1, "extra": "next"}
            assert not store.LOCK.published(next_day["day"])
            try:
                with store.LOCK:
                    store.LOCK.append_digest(next_day)
                    assert store.LOCK.latest_digest(next_day["day"]) == next_day
                    assert store.LOCK.published(
                        next_day["day"]
                    ) and not store.LOCK.published(next_day["day"], cutoff=True)
                    raise ValueError("trial digest")
            except ValueError as exc:
                assert str(exc) == "trial digest"
            assert not store.LOCK.published(next_day["day"]) and evidence() == proof
            with store.LOCK:
                store.LOCK.append_digest(same_day)
                store.LOCK.append_digest(next_day)
                assert store.LOCK.latest_digest(same_day["day"]) == same_day
                assert store.LOCK.published(same_day["day"], cutoff=True)
                assert not store.LOCK.published(next_day["day"], cutoff=True)
            assert store.load("digests")["digests"] == [next_day, same_day, *digests]

            ordinary_read = journal.read

            def bounded(conn, keys):
                assert keys and "digests" not in keys
                return ordinary_read(conn, keys)

            with (
                patch.object(jobs, "enqueue"),
                patch.object(jobs.market, "publish") as publish,
                patch.object(journal, "read", bounded),
            ):
                jobs.tick(datetime(2026, 12, 24, 11, 0, tzinfo=store.TZ))
                publish.assert_not_called()
                jobs.tick(datetime(2026, 12, 25, 11, 0, tzinfo=store.TZ))
                publish.assert_called_once()
                assert publish.call_args.kwargs["cutoff"] == "09:00"
            print(
                "Legacy checks, ordered revisions, rollback, bounded scheduler and cutoff OK"
            )
        finally:
            os.environ["DATABASE_URL"] = url
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


def check():
    url = os.environ["TEST_DATABASE_URL"]
    if not url.split("?")[0].endswith("/radar_ci"):
        raise RuntimeError("Only the radar_ci test database is allowed")
    os.environ["DATABASE_URL"] = url
    with tempfile.TemporaryDirectory() as temp:
        store.ROOT = Path(temp)
        db.initialize()
        doc = str(uuid4())
        with store.LOCK:
            s = store.load()
            s["docs"].append({"id": doc})
            store.commit(s)
        try:
            with store.LOCK:
                s = store.load()
                db.index(doc, {"rolled-back": "Вклад"})
                s["docs"].clear()
                store.commit(s)
                raise ValueError("simulate a worker error")
        except ValueError as err:
            if str(err) != "simulate a worker error":
                raise
        assert any(d["id"] == doc for d in store.load()["docs"])
        assert not db.search("вклад", [doc])
        db.index(doc, {"1": "Ставка вклада"})
        db.index(doc, {"1": "Ставка вклада"})
        assert db.search("вклад", [doc]) == [(doc, "1", "Ставка вклада")]
        with db.connect() as c:
            assert (
                c.execute("SELECT '[1,2]'::vector <-> '[1,2]'::vector").fetchone()[0]
                == 0
            )
    check_journal(url)
    print("PostgreSQL, pgvector, transactions, repeated indexing OK")


if __name__ == "__main__":
    check()
