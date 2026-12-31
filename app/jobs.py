"""One scheduling coordinator with durable checkpoints per source."""

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from apscheduler.schedulers.background import BackgroundScheduler

from . import (
    briefing,
    cadence,
    catalog_scan,
    collect,
    crawl,
    db,
    extraction,
    extraction_stats,
    feed,
    market,
    polza,
    process_capture,
    processor_signal,
    publications,
    roster,
    rss_schedule,
    rss_updates,
    store,
    telemetry,
)
from .capture_contract import identity
from .sources import feeds, registry

logger = logging.getLogger(__name__)


def enqueue(target, scheduled=None, *, planned=None, created=None, rss_at=None):
    with store.LOCK:
        s = store.load(
            "jobs",
            "schedule",
            "sources",
            *(["queue"] if target in ("extract", "drain") else []),
        )
        if rss_at is not None:
            if (
                target != "news"
                or scheduled
                or os.getenv("RADAR_SCHEDULER", "on") != "on"
            ):
                return None
            if not rss_schedule.ready(s["schedule"], s["jobs"], rss_at):
                return None
        elif scheduled:
            previous = next(
                (x for x in s["jobs"] if x.get("scheduled") == scheduled), None
            )
            if previous:
                return previous["id"]
        else:
            previous = next(
                (
                    x
                    for x in s["jobs"]
                    if x["status"] in ("queued", "running")
                    and x["target"] == target
                    and not x.get("rssMinutes")
                ),
                None,
            )
            if previous:
                return previous["id"]
        keys = (
            list(registry(s)) + list(feeds(s))
            if target == "all"
            else list(feeds(s))
            if target == "news"
            else []
            if target in ("extract", "drain", "portraits")
            else [target]
        )
        job = dict(
            id=store.uid(),
            target=target,
            created=created or store.now(),
            planned=planned,
            scheduled=scheduled,
            status="queued",
            stage="В очереди",
            keys=keys,
            done=[],
            errors={},
            cost=0,
            partial=False,
        )
        if target in ("extract", "drain") and not scheduled:
            for t in s["queue"]:
                if t.get("attempts", 0) >= 3:
                    t["attempts"] = 0
        if rss_at is not None:
            job["rssMinutes"] = rss_schedule.interval(s["schedule"])
            job["stage"] = "В очереди · новостные ленты"
        s["jobs"].insert(0, job)
        if scheduled:
            job["scheduleAtCreation"] = {
                k: s["schedule"][k]
                for k in ("days", "time", "times", "publish")
                if k in s["schedule"]
            }
            s["schedule"]["last"] = scheduled
        store.commit(s)
        return job["id"]


def update(jid, **fields):
    with store.LOCK:
        s = store.LOCK.read("jobs")
        job = next(j for j in s["jobs"] if j["id"] == jid)
        job.update(fields, updated=store.now())
        store.commit(s)
        return job


def run_one(key, *, rules_only=False):
    s = store.load("sources", "checks")
    try:
        if key in feeds(s):
            url = feeds(s)[key]
            s["news"] = process_capture.recent(key, s)
            result = rss_updates.report(
                key,
                url,
                {n["url"] for n in s["news"]},
                rss_updates.index(key, s["news"]),
                classify=not rules_only,
            )
        elif rules_only:
            raise ValueError("Новостной ленты больше нет в реестре")
        else:

            def save(bank, url, body, title, **scope):
                return store.ingest(bank, url, body, title, profile=scope)

            result = crawl.collect(key, s, save)
    except Exception as e:
        logger.warning("source=%s error=%s", key, type(e).__name__)
        result = dict(
            count=0,
            failed=[key],
            logs=[
                [
                    feeds(s).get(key, registry(s).get(key, [None, [""]])[1][0]),
                    collect.error_text(e),
                ]
            ],
        )
    market.save_check(key, result)
    failures = len(result.get("failed", []))
    if key in catalog_scan.MAPS:
        try:
            scan = catalog_scan.refresh(key)
            failures += len(scan["failed"])
        except Exception:
            logger.exception("Product catalog check failed for %s", key)
            failures += 1
    return failures


def execute(jid):
    token = polza.run_id.set(jid)
    try:
        return _execute(jid)
    finally:
        polza.run_id.reset(token)


def _execute(jid):
    previous = next(j for j in store.LOCK.read("jobs")["jobs"] if j["id"] == jid)
    if previous.get("rssMinutes"):
        schedule = store.load("schedule")["schedule"]
        if (
            os.getenv("RADAR_SCHEDULER", "on") != "on"
            or rss_schedule.interval(schedule) != previous["rssMinutes"]
            or datetime.fromisoformat(store.now()).astimezone(store.TZ).weekday()
            not in schedule["days"]
        ):
            update(
                jid,
                status="cancelled",
                stage="Проверка лент отменена",
                current=None,
                finished=store.now(),
            )
            return
    job = update(
        jid,
        status="running",
        stage="Проверка новостных лент"
        if previous.get("rssMinutes")
        else "Сбор документов и новостей",
        started=previous.get("started") or store.now(),
    )

    def task(key):
        started = store.now()
        update(
            jid,
            current=key,
            stage="Проверка источников · "
            + registry(store.load("sources")).get(key, [key])[0],
        )
        with telemetry.span("source") as span:
            span.set_attribute("bank", key)
            try:
                polling = bool(job.get("rssMinutes"))
                if os.getenv("RADAR_COLLECTOR") == "external":
                    if polling:
                        n = process_capture.run(jid, key, rss_only=True)
                    else:
                        n = process_capture.run(jid, key)
                elif polling:
                    n = run_one(key, rules_only=True)
                else:
                    n = run_one(key)
                span.set_attribute("failed_sources", n)
                err = f"Ошибок источников · {n}" if n else None
            except Exception as e:
                err = type(e).__name__
                logger.exception("Bank job failed %s", key)
        with store.LOCK:
            state = store.load("checks", "sources", "jobs")
            j = next(j for j in state["jobs"] if j["id"] == jid)
            check = state["checks"].get(key, {})
            if os.getenv("RADAR_COLLECTOR") == "external":
                # A retry can read a receipt from before the restart. Its capture ID
                # identifies this job even through a long interruption.
                if check.get("captureId") != identity("capture.v1", jid, key):
                    check = {}
            elif check.get("date", "") < started:
                check = {}
            j.setdefault("results", {})[key] = dict(
                started=started,
                finished=store.now(),
                captureId=check.get("captureId"),
                files=check.get("count", 0) if key in registry(state) else 0,
                pending=check.get("skipped", 0),
                roster=check.get("roster") or roster.coverage(state, key, check),
                error=err,
                **({"rssWindow": check["rssWindow"]} if check.get("rssWindow") else {}),
            )
            if key not in j["done"]:
                j["done"].append(key)
            if err:
                j["errors"][key] = err
            j["updated"] = store.now()
            store.commit(state)

    with ThreadPoolExecutor(
        max(1, min(4, int(os.getenv("RADAR_PARALLELISM", "3"))))
    ) as pool:
        list(
            pool.map(
                polza.tracked(task), [k for k in job["keys"] if k not in job["done"]]
            )
        )
    if job.get("rssMinutes"):
        # An RSS-only read publishes through the live news/inbox projections.
        # Never rewrite the morning digest or start billable downstream work.
        current = next(j for j in store.LOCK.read("jobs")["jobs"] if j["id"] == jid)
        summary = rss_schedule.summary(current)
        partial = bool(
            current["errors"]
            or summary["gaps"]
            or summary["checked"] != summary["total"]
        )
        update(
            jid,
            current=None,
            stage="Ленты проверены с пробелами"
            if partial
            else "Новостные ленты проверены",
            status="partial" if partial else "done",
            partial=partial,
            finished=store.now(),
        )
        return
    if not job.get("datesChecked") and job["target"] not in (
        "drain",
        "extract",
        "portraits",
    ):
        update(jid, stage="Проверка дат публикаций")
        publications.fill_missing(
            bank=job["target"]
            if job["target"] in registry(store.load("sources"))
            else None
        )
        update(jid, datesChecked=True)
    if job["target"] in ["all", "news", *feeds(store.load("sources"))] and not job.get(
        "classified"
    ):
        update(jid, stage="Классификация новостей")
        feed.enrich(int(os.getenv("NEWS_BATCH", "200")))
        fresh = store.load("sources")
        for key in {
            n.get("bank")
            for n in store.LOCK.articles()
            if n["topic"] == "tariff" and n.get("observed", "") >= job["created"]
        }:
            if (
                key in registry(fresh)
                and key not in job["keys"]
                and key not in job["done"]
            ):
                task(key)
                job["done"].append(key)
        update(jid, classified=True)
    if job["target"] not in ("drain", "extract", "portraits") and not job.get(
        "prioritized"
    ):
        update(jid, stage="Выбор главных событий рынка")
        try:
            briefing.prioritize()
        except polza.BudgetError:
            logger.info("Using local market ranking")
        except Exception as exc:
            logger.warning("Market ranking fallback: %s", type(exc).__name__)
        update(jid, prioritized=True)
    if not job.get("extracted") and (
        job["target"] in {"all", "extract", "drain", "portraits"}
        or any(k in registry(store.load("sources")) for k in job.get("done", []))
    ):
        update(jid, stage="Разбор тарифных условий")
        with store.LOCK:
            s = store.load("docs", "queue")
            extraction.enqueue(s)
            store.commit(s)
            report = extraction_stats.Pass(len(s["queue"]))
        del s
        batch = processor_signal.batch(bool(job["scheduled"]))
        if job["target"] in ("drain", "portraits"):

            def progress(total, reason):
                update(
                    jid,
                    stage="Разбор условий для портретов"
                    if job["target"] == "portraits"
                    else "Обработка всей очереди",
                    processed=total + previous.get("processed", 0),
                    pause=reason,
                    **polza.cost_for(jid),
                )

            count = extraction.process(
                None,
                day=job["created"][:10],
                progress=progress,
                portraits=job["target"] == "portraits",
                report=report,
            ) + previous.get("processed", 0)
        else:
            count = extraction.process(batch, report=report)
        # Keep the final pass separate from the cumulative restart counter.
        details = report.summary(
            store.load("queue")["queue"],
            None if job["target"] in ("drain", "portraits") else batch,
            portraits=job["target"] == "portraits",
        )
        details["at"] = store.now()
        update(jid, extracted=True, processed=count, extractionSummary=details)
    final = update(jid, stage="Формирование обзора", current=None)
    # Even if the split queue is now empty, the last reader may have
    # identified an incomplete clause it could not split again.
    summary = final.get("extractionSummary") or {}
    incomplete = bool(summary.get("incomplete"))
    # For a fresh pass we already read the queue just before publication.
    # On resuming after an interruption we must check the live queue again.
    pending = bool(
        summary["after"]
        if not job.get("extracted") and "after" in summary
        else store.load("queue")["queue"]
    )
    if (
        not job["scheduled"]
        or job["scheduled"][:10] < store.now()[:10]
        or store.now()[11:16] >= store.load("schedule")["schedule"]["publish"]
    ):
        market.publish(partial=bool(final["errors"] or incomplete or pending))
    partial = bool(
        final["errors"]
        or incomplete
        or pending
        or any(r["pending"] for r in final.get("results", {}).values())
    )
    if job["target"] == "portraits":
        partial = bool(final["errors"] or incomplete or final.get("pause"))
    update(
        jid,
        status="partial" if partial else "done",
        partial=partial,
        stage=final.get("pause")
        or ("Завершено с пробелами" if partial else "Завершено"),
        **polza.cost_for(jid),
        finished=store.now(),
    )


def tick(dt):
    dt = dt.astimezone(store.TZ)
    s = store.defaults(store.LOCK.read("jobs", "schedule"))
    schedule = s["schedule"]
    today = dt.date().isoformat()
    if dt.weekday() not in schedule["days"]:
        return
    existing = {j.get("scheduled") for j in s["jobs"]}
    for key, start in cadence.descriptors(schedule, dt):
        if start > dt or key in existing:
            continue
        # After upgrading a scheduler with one date-based run, count that
        # run against the first slot, not against the entire day.
        if today in existing and start.strftime("%H:%M") == schedule["time"]:
            continue
        enqueue(
            "all",
            key,
            planned=start.isoformat(),
            created=dt.isoformat(timespec="seconds"),
        )
    if dt.strftime("%H:%M") >= schedule["publish"] and not store.LOCK.published(
        today, cutoff=True
    ):
        with store.LOCK:
            if store.LOCK.published(today, cutoff=True):
                return
            current = store.load("jobs")
            runs = [
                j
                for j in current["jobs"]
                if (j.get("scheduled") or "")[:10] == today
                and cadence.scheduled_at(j, schedule)
                <= cadence.slot(today, schedule["publish"])
            ]
            pending = list(
                dict.fromkeys(k for j in runs for k in j["keys"] if k not in j["done"])
            )
            market.publish(
                dt,
                partial=not runs or any(j["status"] != "done" for j in runs),
                cutoff=schedule["publish"],
                outstanding=pending,
            )
    # Full runs and the morning cutoff always have precedence. Recheck under
    # the enqueue lock because a concurrent tick may just have started work.
    if rss_schedule.ready(schedule, s["jobs"], dt):
        enqueue("news", created=dt.isoformat(timespec="seconds"), rss_at=dt)


def loop(stop):
    import fcntl

    store.ROOT.mkdir(exist_ok=True, parents=True)
    file = (store.ROOT / ".worker.lock").open("a")
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    connection = None
    if db.url():
        connection = db.dedicated()
        connection.autocommit = True
        if not connection.execute("select pg_try_advisory_lock(80361857)").fetchone()[
            0
        ]:
            connection.close()
            file.close()
            return
    telemetry.configure()
    scheduler = BackgroundScheduler(timezone=store.TZ)

    def clock():
        processor_signal.publish()
        if os.getenv("RADAR_SCHEDULER", "on") == "on":
            tick(datetime.now(store.TZ))

    scheduler.add_job(clock, "interval", seconds=30, max_instances=1)
    scheduler.start()
    try:
        clock()
        while not stop.is_set():
            if connection:
                connection.execute("select 1")
            job = cadence.choose(store.LOCK.read("jobs").get("jobs", []))
            if not job:
                stop.wait(4)
                continue
            try:
                execute(job["id"])
            except Exception as e:
                logger.exception("Job failed")
                update(
                    job["id"],
                    status="failed",
                    finished=store.now(),
                    partial=True,
                    stage="Ошибка · " + type(e).__name__,
                    **polza.cost_for(job["id"]),
                )
    finally:
        scheduler.shutdown(wait=False)
        file.close()
        if connection:
            connection.close()


if __name__ == "__main__":
    from . import config

    config.init()
    store.initialize()
    loop(threading.Event())
