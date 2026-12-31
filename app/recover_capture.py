"""Replay an interrupted processor checkpoint in an idle test environment only."""

import argparse
import json
import os
from collections import Counter

from psycopg.conninfo import conninfo_to_dict

from . import db, documents, process_capture, store, word
from .capture_contract import Check, Request, identity
from .observations import instant


def validate(state, request, check):
    check.matches(request)
    if any(j["status"] in ("running", "queued") for j in state["jobs"]):
        raise ValueError("Сначала дождитесь завершения всех проверок")
    job = next((j for j in state["jobs"] if j["id"] == request.job), None)
    bank = request.source
    if not job or bank not in job["keys"] or bank not in job.get("results", {}):
        raise ValueError("Не найден отчёт этого задания")
    item = job["results"][bank]
    if item.get("captureId") and item["captureId"] != request.id:
        raise ValueError("Отчёт уже связан с другой загрузкой")
    if not item.get("error") and not item.get("recovered"):
        raise ValueError("Нет признака прерывания")
    current = state["checks"].get(bank, {})
    if (
        current.get("date")
        and current.get("captureId") != request.id
        and instant(current["date"]) >= check.started_at
    ):
        raise ValueError("Есть более свежие данные. Перезапись запрещена")
    return job


def record(state, request, check, failures, at):
    job = validate(state, request, check)
    bank = request.source
    item = job["results"][bank]
    if item.get("recovered"):
        return
    result = state["checks"][bank]
    if result.get("captureId") != request.id:
        raise ValueError("Полученные данные не связаны с ожидаемой загрузкой")
    item.update(
        recovered=at,
        originalError=item["error"],
        captureId=request.id,
        files=result.get("count", 0),
        pending=result.get("skipped", 0),
        roster=result.get("roster"),
        error=f"Ошибок источников · {failures}" if failures else None,
    )
    if failures:
        job["errors"][bank] = item["error"]
    else:
        job["errors"].pop(bank, None)
    # Preserve the failed job's status and original completion timestamp for audit.
    state["audit"].append(
        dict(
            action="capture_recovery",
            capture=request.id,
            source=bank,
            job=job["id"],
            date=at,
            original=item["originalError"],
            errors=failures,
        )
    )


def replay(conn, jid, bank, apply=False):
    if (
        os.getenv("RADAR_ENV") != "test"
        or not db.url()
        or conninfo_to_dict(db.url()).get("dbname") not in ("radar_test", "radar_ci")
    ):
        raise RuntimeError("Восстановление доступно только на тесте")
    token = identity("capture.v1", jid, bank)
    pair = conn.execute(
        """SELECT q.payload,r.payload FROM capture_requests q JOIN capture_results r
        ON q.id=r.request_id WHERE q.id=%s""",
        (token,),
    ).fetchone()
    if not pair:
        raise ValueError("Загрузка не найдена")
    req = Request.model_validate(pair[0])
    check = Check.model_validate(pair[1])
    if req.id != token:
        raise ValueError("Неверный идентификатор загрузки")
    job = validate(store.load(), req, check)
    if job["results"][bank].get("recovered"):
        return dict(bank=bank, mode="unchanged")
    kinds = Counter()
    for item in check.unique():
        source = conn.execute(
            "SELECT content FROM capture_blobs WHERE digest=%s", (item.digest,)
        ).fetchone()
        if not source:
            raise ValueError("Не найден исходный файл")
        data = item.verify(bytes(source[0]))
        try:
            kind, _pages = documents.read_file(data)
        except (word.DocumentBundle, word.LegacyWord) as e:
            kind = type(e).__name__
        kinds[kind] += 1
    report = dict(bank=bank, mode="apply" if apply else "preview", materials=kinds)
    if apply:
        failures = process_capture.process_ready(conn, req)
        if failures is None:
            raise RuntimeError("Обработка не завершена")
        with store.LOCK:
            s = store.load()
            record(s, req, check, failures, store.now())
            store.commit(s)
            report.update(
                failures=failures,
                unread=len(s["checks"][bank].get("processingErrors", [])),
            )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job")
    parser.add_argument("banks", nargs="+")
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    with db.dedicated() as conn:
        conn.autocommit = True
        for bank in options.banks:
            print(json.dumps(replay(conn, options.job, bank, options.apply)))
