"""PostgreSQL integration gate with an isolated, per-run schema and real XLSX data."""

import os
import tempfile
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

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

        def local(bank, context, save, *, on_step):
            on_step("page", "HTTP")
            on_step("press", "Chromium")
            observed = desk.activity()["pending"][0]
            assert observed["phase"] == "collecting"
            detail = observed["detail"]
            if detail:
                assert detail["step"] == 2 and detail["transport"] == "Chromium"
                assert detail["kind"] == "press" and detail["seconds"] >= 0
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
        active = desk.activity()["pending"][0]
        assert active["phase"] == "processing" and active["detail"] is None
        with database.connect() as c:
            last = c.execute(
                "SELECT progress FROM capture_attempts WHERE request_id=%s ORDER BY id DESC LIMIT 1",
                (request.id,),
            ).fetchone()[0]
            assert (
                set(last) == {"step", "kind", "transport", "at"} and last["step"] == 2
            )
            assert desk.capture_progress(last, collector.now())["kind"] == "press"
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
    check_profile_archive()
    check_resume_and_digests()
    check_projections()
    check_anonymous_counts()
    check_reference_pack()
    check_dashboard_reads()


def check_legacy_receipt():
    """An exact URL, scope and hash are not enough on the first collector visit."""
    from app import market

    store.initialize()
    text = "Тарифный пакет «Старт»\nДействует с 01.01.2027\nРегион: Россия\nСегмент: ИП\nПереводы физическим лицам 2 %"
    path = "https://www.tbank.ru/business/tariffs/"
    for i in range(3):
        report = dict(
            date=f"2027-01-0{i + 1}T09:00:00+03:00",
            tables=[[path, 0, text]],
            count=0,
            logs=[],
        )
        if i:
            report["captureId"] = f"integration-{i}"
        market.save_check("tbank", report)
        docs = [
            d for d in store.load("docs")["docs"] if d.get("url") == path + "#table-0"
        ]
        assert len(docs) == (2 if i else 1)
        assert not docs[-1].get("capture") and not docs[-1]["rows"][0]["approved"]
        if i:
            assert docs[0]["capture"]["id"] == "integration-1"
            assert docs[0]["rows"][0]["auto"] and docs[0]["previous"] == docs[1]["id"]
            assert docs[0]["active"] and not docs[1]["active"]
    print("First collector receipt with matching legacy bytes and repeated visit OK")


def check_reference_pack():
    """Index a large reference edition once and preserve the failed portion on retry."""

    def packet(entries):
        data = BytesIO()
        with ZipFile(data, "w", compression=ZIP_DEFLATED) as out:
            for name, body in entries.items():
                out.writestr(name, body)
        return data.getvalue()

    doc = packet(
        {
            "word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            + "".join(
                f"<w:p><w:r><w:t>{'период расчёта ' * 15}{idx} {'окончание' if idx == 3999 else ''}</w:t></w:r></w:p>"
                for idx in range(4000)
            )
            + "</w:body></w:document>"
        }
    )
    mixed = packet(
        {
            "internal/test.docx": doc,
            "forms.xlsx": workbook(299),
            "legacy.doc": b"legacy",
        }
    )
    url = "https://www.raiffeisen.ru/static/common/corporate/deposit/docs/Pril_Condition_042026.zip"
    for n in range(2):
        capture = {"observed": store.now(), "id": str(n)}
        result = store.ingest("raif", url, mixed, "Приложения", capture=capture)
        assert result == ("Без изменений" if n else "Загружен сборник")
        assert (
            capture["parseFailure"] == "DocumentBundle"
            and "2 из 3" in capture["bundleNote"]
        )
        assert capture["id"] == str(n)
    rows = store.load("docs")["docs"]
    (stored,) = [row for row in rows if row.get("url") == url]
    assert stored["referenceOnly"] and not stored["rows"]
    assert stored["attachments"]["formats"] == {"DOCX": 1, "XLSX": 1}
    assert len(store.pages(stored)) == 4001
    with database.connect() as c:
        assert c.execute(
            "SELECT count(*) FROM fragments WHERE doc=%s", (stored["id"],)
        ).fetchone() == (4001,)
    ((key, location, _),) = database.search("окончание", [stored["id"]])
    assert key == stored["id"] and location == "Вложение 1 · DOCX · Абзац 4000"


def check_profile_archive():
    """A profile-only transaction cannot publish or erase an index checkpoint."""
    from app import main, rko_history

    archived = {
        rko_history.CALENDAR: {
            "2026-12-03": {"refs": {"ip0": ["old"]}},
            "2026-12-04": {"refs": {"ip0": ["old"]}},
        },
        rko_history.OFFERS: {"old": {"bank": "vtb", "total": "1000"}},
    }
    with store.LOCK:
        store.commit(archived)
    assert store.load(*archived) == archived
    request = main.SavedPortrait(
        name="Проверка индексов", profile=next(profiles.presets())["profile"]
    )
    new = main.save_portrait(request)
    assert new["id"].startswith("user-")
    actual = store.load(*archived, "custom_profiles")
    assert actual.pop("custom_profiles")[-1]["id"] == new["id"]
    assert actual == archived
    print("Portrait saved without replacing the index archive OK")


def check_resume_and_digests():
    """Finish a paused sweep without re-fetching its 23 sources or losing older prices."""
    from unittest.mock import patch

    from app import config, jobs, publications, rko_history

    old = store.load(rko_history.CALENDAR, rko_history.OFFERS)
    marker = store.load("preserve", "audit", "notifications", "check_history")
    latest = jobs.enqueue("all")
    keys = next(j for j in store.load("jobs")["jobs"] if j["id"] == latest)["keys"]
    assert len(keys) >= 23
    jobs.update(latest, status="running", done=keys)
    link = "https://alfabank.ru/press/regression-test"
    stamp = store.now()
    with store.LOCK:
        state = store.load("news")
        state["news"].append(
            dict(
                id="test-item",
                bank="alfa",
                date=stamp,
                undated=True,
                url=link,
                title="Изменения в тарифах для бизнеса",
                topic="tariff",
            )
        )
        store.commit(state)

    def read_news(url, domains):
        assert url == link
        return b"missing", url

    real_load = store.load
    reads = []

    def narrow(*keys):
        assert keys, "A full snapshot in the processor can exhaust the memory limit"
        assert "digests" not in keys, (
            "Publishing must not load the entire digest archive"
        )
        reads.append(keys)
        return real_load(*keys)

    with (
        patch.object(config, "key", return_value=None),
        patch.object(publications, "fetch", side_effect=read_news),
        patch.object(
            publications, "article", return_value=dict(date=stamp, undated=False)
        ),
        patch.object(store, "load", side_effect=narrow),
        patch.object(store.LOCK, "articles", wraps=store.LOCK.articles) as streams,
        patch.object(
            store.LOCK, "edit_articles", wraps=store.LOCK.edit_articles
        ) as edits,
        patch.object(jobs.process_capture, "run", side_effect=AssertionError),
        patch.object(jobs, "run_one", side_effect=AssertionError),
    ):
        jobs.execute(latest)
    after = store.load()
    item = next(n for n in after["news"] if n["url"] == link)
    assert not item["undated"] and item["date"] == stamp
    assert ("sources",) in reads and ("docs", "queue") in reads
    assert all("news" not in keys for keys in reads)
    assert streams.call_count >= 4 and any(
        call.kwargs.get("undated") for call in streams.call_args_list
    )
    assert any(
        call.kwargs.get("reorder") and link in call.kwargs["urls"]
        for call in edits.call_args_list
    )
    assert any(
        not call.kwargs.get("reorder") and link in call.kwargs["urls"]
        for call in edits.call_args_list
    )
    assert any(row["url"] == link for row in after["digests"][0]["news"])
    job = next(j for j in after["jobs"] if j["id"] == latest)
    assert (
        job["datesChecked"]
        and job["classified"]
        and job["extracted"]
        and not job["errors"]
    )
    assert job["finished"] and job["done"] == keys and job["cost"] == 0
    assert after["digests"][0]["day"] == after["digests"][0]["created"][:10]
    assert after["digests"][0]["day"] in after[rko_history.CALENDAR]
    for name, rows in old.items():
        assert all(after[name][key] == value for key, value in rows.items())
    assert store.load(*marker) == marker
    print("Resumed test processor, limited news reads, index history and digest OK")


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


def check_dashboard_reads():
    from unittest.mock import patch

    from app import cadence, inbox, observations

    # A restart may add missing defaults, but it must not fetch or replace
    # any existing document, account or queue.
    with database.connect() as conn:
        conn.execute("DELETE FROM radar WHERE collection = 'events'")
    before = store.load()
    with patch.object(store.LOCK, "read", wraps=store.LOCK.read) as read:
        store.initialize()
    assert all(
        c.args and set(c.args) <= {"schedule", "version", "custom_services"}
        for c in read.call_args_list
    )
    assert store.load() == before
    assert store.LOCK.read("events") == {"events": []}
    today = store.now()
    link = "https://example.org/tariffs"
    doc = dict(bank="alfa", url=link, date=today)
    failed = dict(url=link, state="error", reason="Не загрузился " * 64)
    other = dict(url=link, channel="news", state="ok")
    previous = dict(
        key="alfa",
        date=today,
        attempts=[failed],
        logs=["old"] * 200,
        captureId="old",
        files=[dict(url=link, id="old", revision="a" * 64)],
    )
    recent = dict(
        previous, attempts=[other, dict(other, channel="tariffs", state="deferred")]
    )
    first = dict(
        day=today[:10],
        created=today,
        alerts=["frozen"],
        partial=True,
        history=[],
        news=[],
        future=[],
        attention=["test"],
        revision=2,
    )
    second = dict(first, revision=1, cutoff=True, partial=False)
    with store.LOCK:
        store.commit(
            dict(check_history=[previous, recent], checks={}, digests=[first, second])
        )
    with database.web_connections():
        full = snapshots.dashboard()
        for _ in range(2):
            compact = snapshots.dashboard(queue_counts=True)
            evidence = snapshots.read(*snapshots.TARIFFS, facts=True)
            assert evidence["check_history"] == compact["check_history"]
            assert evidence["check_history"][0]["files"] == previous["files"]
            assert evidence["check_history"][0]["captureId"] == "old"
            assert "logs" not in compact["check_history"][0]
            assert compact["check_history"][0]["attempts"] == [failed]
            assert compact["check_history"][1]["attempts"] == recent["attempts"][1:]
            warning = observations.document_warning(compact, doc)
            assert warning and warning == observations.document_warning(full, doc)
            assert (
                compact["digests"][0] == first and "alerts" not in compact["digests"][1]
            )
            assert (
                cadence.timeline(compact, observations.instant(today))["cutoff"]
                == today
            )
            assert snapshots.dashboard()["check_history"] == [previous, recent]
            assert snapshots.source_history("alfa") == [recent, previous]
            assert snapshots.source_history("other") == []
            assert snapshots.read("digests")["digests"] == [first, second]
            archive = snapshots.read("digests", digest_view="archive")["digests"]
            assert [r["revision"] for r in archive] == [
                2,
                1,
            ] and "alerts" not in archive[0]
            assert inbox.common() == list(inbox.public_changes(full))
        with store.LOCK:
            store.commit(
                dict(
                    check_history=[
                        previous,
                        dict(previous, key="sber"),
                        dict(recent, attempts=[dict(other, channel="tariffs")]),
                    ]
                )
            )
        assert (
            observations.document_warning(snapshots.dashboard(queue_counts=True), doc)
            is None
        )
        assert snapshots.source_history("sber") == [dict(previous, key="sber")]
        assert snapshots.source_history("alfa")[0]["attempts"] == [
            dict(other, channel="tariffs")
        ]
        assert len(snapshots.source_history("alfa")) == 2
    print("Bounded restart, tariff evidence, cutoff, full logs, archive and inbox OK")


def check_edition_notice():
    """The alert and its check must share a transaction, without loading every book."""
    from datetime import datetime

    from app import account_archive, account_editions, inbox, market

    store.initialize()
    first, following = account_editions.PAIRS["psb"]
    at = datetime(2027, 1, 11, 8, tzinfo=store.TZ).isoformat()
    with store.LOCK:
        state = store.load("docs")
        state["docs"] = [
            dict(id="old", bank="psb", url=first, active=True),
            dict(id="prior", bank="psb", url=first, active=False),
            dict(id="other-bank", bank="delo", url=first, active=True),
            dict(
                id="other-url",
                bank="psb",
                url="https://example.invalid/d.docx",
                active=True,
            ),
            dict(id="new", bank="psb", source=following, url=following, active=True),
        ]
        store.commit(state)
        assert {
            r["id"] for r in database.active_publications("psb", (first, following))
        } == {"old", "new"}
    check = dict(
        date=at,
        captureId=uuid4().hex,
        count=0,
        failed=[following],
        files=[],
        logs=[],
        attempts=[
            dict(
                url=following,
                state="error",
                kind="file",
                at=at,
                channel="tariffs",
                reason="Недоступно",
            )
        ],
    )
    for _ in range(2):
        market.save_check("psb", dict(check))
    saved = store.load("notifications", "check_history", "docs")
    assert len(saved["docs"]) == 5 and len(saved["check_history"]) == 1
    with database.connect() as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        report = account_archive.restored(connection, saved)
    assert report == dict(
        alerts=1, documents=0, banks=1, published=0, waiting=1, effective=0
    )
    (note,) = saved["notifications"]
    assert saved["check_history"][0]["captureId"] == note["visit"] == check["captureId"]
    (item,) = inbox.common()
    assert (
        item["kind"] == "document"
        and item["partial"]
        and "groups" not in item["edition"]
    )


def check_partial_pdf():
    """Exercise the SQL match shortcut and page reindex in the same transaction."""
    from unittest.mock import patch

    from PIL import Image

    from app import extraction, ocr

    store.initialize()
    output = BytesIO()
    page = Image.new("RGB", (110, 95), "white")
    page.save(output, "PDF", save_all=True, append_images=[page])
    raw = output.getvalue()
    url = "https://alfabank.ru/sme/sample.pdf"

    def submit(seq):
        receipt = dict(id=f"sample-{seq}", observed=store.now(), revision="one-edition")
        store.ingest("alfa", url, raw, "Тест", capture=receipt)
        with store.LOCK:
            s = store.load("docs", "queue")
            extraction.enqueue(s)
            store.commit(s)
        return receipt, s["docs"][0]

    first = "Проверяем первую страницу сборника с условиями обслуживания клиентов"
    second = "Ведение счёта 800 рублей"
    with (
        patch.dict(os.environ, RADAR_OCR_PAGES="1"),
        patch.object(ocr, "scan", side_effect=[(first, 92), (second, 90)]) as scan,
    ):
        report, before = submit(1)
        assert report["pendingOcr"] == {"deferred": 1}
        assert submit(1)[0]["pendingOcr"] == {"deferred": 1} and scan.call_count == 1
        report, after = submit(2)
        assert "pendingOcr" not in report and scan.call_count == 2
        report, again = submit(3)
        assert "pendingOcr" not in report and again == after and scan.call_count == 2
    assert before["id"] == after["id"] and before["textKey"] != after["textKey"]
    assert store.pages(before)["Стр. 2"] == ""
    assert store.pages(after) == {"Стр. 1": first, "Стр. 2": second}
    with database.connect() as conn:
        assert conn.execute(
            "SELECT loc,content FROM fragments WHERE doc=%s ORDER BY loc",
            (after["id"],),
        ).fetchall() == [("Стр. 1", first), ("Стр. 2", second)]
    assert len(store.load("docs")["docs"]) == 1
    assert all(not r["approved"] for r in after["rows"]) and after["rows"]


def check(case=test_cycle):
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
                case()
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(ident))


if __name__ == "__main__":
    check()
    check(check_legacy_receipt)
    check(check_edition_notice)
    check(check_partial_pdf)
