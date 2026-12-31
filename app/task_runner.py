"""Durable work for confirmed assignments. No process-local queue or browser session."""

import json
import logging

from . import identity, research, task_signals
from . import identity_db as repo
from .task_spec import Task

logger = logging.getLogger(__name__)
DUE = """SELECT * FROM assignments a WHERE status='active' AND next_at<=?
 AND NOT EXISTS (SELECT 1 FROM assignment_runs x WHERE x.task=a.id AND x.status='running')
 ORDER BY next_at,a.id LIMIT 1"""
FINISHED = """SELECT * FROM assignment_runs x WHERE x.status='running'
 AND NOT EXISTS (SELECT 1 FROM assignment_steps s JOIN research r ON r.id=s.study
 WHERE s.run=x.id AND r.status IN ('queued','running')) ORDER BY x.started,x.id LIMIT 1"""


def dispatch():
    now = identity.now()
    with repo.connect() as c:
        if not c.one(DUE, (now,)):
            return False
    with repo.connect(write=True) as c:
        row = c.one(DUE, (now,))
        if not row:
            return False
        spec = Task.model_validate_json(row["spec"])
        task = row["id"]
        team = row["team"]
        owner = row["creator"]
        run = identity.uid()
        due = row["next_at"]
        # A failed product must not leave the other half of the run in the research queue.
        c.run("SAVEPOINT task_items")
        try:
            requests = list(spec.requests(now))
            research.check_capacity(c, owner, team, len(requests))
            c.run(
                """INSERT INTO assignment_runs(id,task,version,planned,started,status)
                   VALUES(?,?,?,?,?,'running')""",
                (run, task, row["version"], due, now),
            )
            for req in requests:
                study = research.enqueue(
                    c,
                    req,
                    owner,
                    origin=f"assignment:{run}:{req.product}",
                    team=team,
                    allow_missing=True,
                )
                c.run(
                    "INSERT INTO assignment_steps(run,study,product) VALUES(?,?,?)",
                    (run, study["id"], req.product),
                )
            c.run("RELEASE SAVEPOINT task_items")
        except (identity.AccessError, ValueError) as error:
            c.run("ROLLBACK TO SAVEPOINT task_items")
            c.run("RELEASE SAVEPOINT task_items")
            if isinstance(error, identity.AccessError) and error.status == 429:
                # Do not starve other teams when one workspace reaches its limit.
                c.run(
                    "UPDATE assignments SET next_at=?,problem=? WHERE id=?",
                    (
                        now + 30,
                        "В очереди уже есть исследования. Повтор через 30 секунд.",
                        task,
                    ),
                )
                return False
            reason = (
                error.detail
                if isinstance(error, identity.AccessError)
                else "Проверьте параметры запуска и дату."
            )
            c.run(
                """INSERT INTO assignment_runs(id,task,version,planned,started,finished,status,message,alert)
                 VALUES(?,?,?,?,?,?,'blocked',?,?)""",
                (
                    run,
                    task,
                    row["version"],
                    due,
                    now,
                    now,
                    reason,
                    int(spec.notify != "silent"),
                ),
            )
            c.run(
                "UPDATE assignments SET next_at=NULL, status='blocked',problem=?,updated=? WHERE id=?",
                (reason, now, task),
            )
            return True
        slot = spec.when.next(now)
        c.run(
            """UPDATE assignments SET next_at=?,problem='',updated=?,status=? WHERE id=?""",
            (slot, now, "active" if slot else "running", task),
        )
        return True


def evaluate(c, row, current, reports, spec):
    if not reports or any(r["status"] != "done" for r in reports):
        if any(r["status"] == "cancelled" for r in reports):
            return (
                "cancelled",
                "Исследование остановлено. Проверьте доступ к инструментам и источникам.",
                False,
                None,
            )
        return (
            "failed",
            "Не удалось завершить все шаги. Откройте журнал исследования.",
            True,
            None,
        )
    partial = any(r["partial"] for r in reports)
    if not spec.condition:
        return (
            "partial" if partial else "done",
            "Отчёт готов с пробелами. Проверьте указанные источники."
            if partial
            else "Отчёт готов.",
            True,
            None,
        )
    if current["version"] != row["version"]:
        return (
            "done",
            "Условия задания изменились во время работы. Наблюдение сохранено отдельно.",
            False,
            None,
        )
    baseline = json.loads(current["baseline"]) if current["baseline"] else None
    steps = [o for r in reports for o in r["outputs"]]
    if spec.edition:
        stamp, alert, message, gap = task_signals.edition_update(
            spec.condition, baseline, steps, spec.edition
        )
    else:
        stamp, alert, message, gap = task_signals.evaluate(
            spec.condition, baseline, steps
        )
    return "partial" if partial or gap else "done", message, alert, stamp


def outcome(c, row, current, reports):
    version = c.one(
        "SELECT spec FROM assignment_versions WHERE task=? AND version=?",
        (row["task"], row["version"]),
    )
    spec = Task.model_validate_json(version["spec"])
    status, message, alert, stamp = evaluate(c, row, current, reports, spec)
    if spec.notify == "silent":
        alert = False
    elif spec.notify == "always" and status in ("partial", "done"):
        alert = True
    return status, message, alert, stamp


def reconcile():
    with repo.connect() as c:
        if not c.one(FINISHED):
            return False
    with repo.connect(write=True) as c:
        row = c.one(FINISHED)
        if not row:
            return False
        current = c.one("SELECT * FROM assignments WHERE id=?", (row["task"],))
        steps = c.all(
            "SELECT r.* FROM assignment_steps s JOIN research r ON s.study=r.id WHERE s.run=? ORDER BY s.product",
            (row["id"],),
        )
        try:
            reports = [research.present(s, c, monitor=True) for s in steps]
            status, message, alert, stamp = outcome(c, row, current, reports)
        except identity.AccessError:
            status, message, alert, stamp = (
                "blocked",
                "Доступ к результату отозван.",
                False,
                None,
            )
        now = identity.now()
        observation = research.encode(stamp) if stamp is not None else None
        recorded = observation
        if stamp and (
            any(
                k in stamp
                for k in ("newsSeen", "placementSeen", "rkoEvents", "rateSeen")
            )
        ):
            # Keep the full cursor once. The individual additions are already
            # recorded in the immutable research output of each run.
            history = dict(stamp)
            if "rkoEvents" in history:
                history["rkoEventTotal"] = len(history.pop("rkoEvents"))
            if "rateSeen" in history:
                history["rateTotal"] = len(history.pop("rateSeen"))
            if "newsSeen" in history:
                history["newsTotal"] = len(history.pop("newsSeen"))
            if "placementSeen" in history:
                history["placementTotals"] = {
                    k: len(v) for k, v in history.pop("placementSeen").items()
                }
            recorded = research.encode(history)
        c.run(
            """UPDATE assignment_runs SET status=?,finished=?,message=?,alert=?,observation=? WHERE id=?""",
            (status, now, message, int(alert), recorded, row["id"]),
        )
        if current["version"] == row["version"]:
            state = "completed" if current["status"] == "running" else current["status"]
            if status in ("blocked", "cancelled") and current["status"] == "running":
                state = "blocked"
            problem = message if status not in ("done", "partial") else ""
            c.run(
                """UPDATE assignments SET status=?,updated=?,problem=?,baseline=coalesce(?,baseline) WHERE id=?""",
                (state, now, problem, observation, row["task"]),
            )
        return True


def tick():
    ended = reconcile()
    return dispatch() or ended


def loop(stop):
    while not stop.is_set():
        try:
            delay = 0.35 if tick() else 3
        except Exception as exc:
            logger.error("Assignment queue unavailable (%s)", type(exc).__name__)
            delay = 8
        stop.wait(delay)
