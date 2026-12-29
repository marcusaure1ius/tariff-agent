"""Integration test on an isolated ephemeral database. Never uses a dotenv file."""

import os
import tempfile
from pathlib import Path
from uuid import uuid4

from app import db, store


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
    print("PostgreSQL, pgvector, transactions, repeated indexing OK")


if __name__ == "__main__":
    check()
