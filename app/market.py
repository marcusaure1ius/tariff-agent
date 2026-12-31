import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from . import (
    account_editions,
    db,
    extraction,
    feed,
    knowledge,
    observations,
    official_pages,
    page_alerts,
    publications,
    roster,
    store,
    supplement,
    terms,
    verification,
)
from .catalog import CATEGORIES, listing, listings
from .collect import SIGNAL_TOPICS
from .sources import BANKS, CATALOGS, PRESS, feeds, registry


def product_ok(p):
    if not listing(p):
        return False
    u = urlsplit(p["url"]).path.lower()
    titles = p["title"]
    prefixes = {
        "tbank": "/business/",
        "sber": "/ru/s_m_business",
        "vtb": "/malyj-biznes/",
        "psb": "/business/",
        "ozon": "/business/",
        "raif": "/business/",
        "alfa": "/sme/",
        "wb": "/business/",
    }
    if p["bank"] in prefixes and not u.startswith(prefixes[p["bank"]]):
        return False
    return (
        not re.search(
            "для частных|детск|ипотек|/help/|/articles/|/blog/|/news|/cashservice/business|архив|показать|как |узнать|согласи|подробнее|^бизнес$|^малому бизнесу$|для физических лиц",
            titles + " " + u,
            re.I,
        )
        and len(titles) < 110
    )


def save_check(key, result):
    stamp = result.setdefault("date", store.now())
    items = result.pop("products", [])
    press = result.pop("press", [])
    tables = result.pop("tables", [])
    unique_tables = list(
        dict.fromkeys(
            [(*x, "", "") for x in tables]
            + [tuple(x) for x in result.pop("scopedTables", [])]
        )
    )
    for u, i, t, region, segment in unique_tables:
        store.ingest(
            key,
            u + "#table-" + str(i),
            t.encode(),
            "Открытая таблица условий",
            text={"Таблица " + str(i + 1): t},
            profile={
                k: v for k, v in dict(region=region, segment=segment).items() if v
            },
            capture=dict(
                id=result["captureId"],
                revision=hashlib.sha256(t.encode()).hexdigest(),
                observed=stamp,
            )
            if result.get("captureId")
            else None,
        )
    verify_index = (
        key in verification.WORKBOOKS
        and result.get("captureId")
        and any(
            verification.WORKBOOKS[key].BOOK.fullmatch(f["url"])
            for f in result.get("files", [])
            if isinstance(f, dict) and f.get("url")
        )
    )
    with store.LOCK:
        s = store.load(
            *(
                ("docs", "aliases", "audit", "notifications", "history", "rulings")
                if verify_index
                else ()
            ),
            "sources",
            "products",
            "events",
            "checks",
            "references",
            "official_pages",
        )
        capture = result.get("captureId")
        if capture and (
            store.LOCK.captured(capture)
            if db.url()
            else any(row.get("captureId") == capture for row in s["check_history"])
        ):
            return
        supplement.merge(s, result.pop("references", []), stamp)
        result["pageIds"] = official_pages.merge(
            s, key, result.pop("officialPages", []), stamp, capture
        )
        previous = s["checks"].get(key, {})
        result["discovered"] = len(items)
        result["pressCount"] = len(press)
        observations.update(
            result, previous, is_feed=key in feeds(s), tables=len(unique_tables)
        )
        account_editions.collect(s, key, result)
        alerts = list(page_alerts.revisions(s, result))
        if alerts:
            if db.url() and "notifications" not in s:
                s.update(store.load("notifications"))
            s.setdefault("notifications", [])[:0] = alerts
        result.update(roster.breakdown(s, key, result))
        s["checks"][key] = result
        if verify_index:
            verification.reconcile(s, key)
        entry = dict(result, key=key)
        if db.url():
            store.LOCK.append_check(entry)
        else:
            s["check_history"].append(entry)
        if press:
            if db.url():
                store.LOCK.edit_articles(
                    lambda batch: feed.merge(dict(s, news=batch), press, at=stamp),
                    urls=[n["url"] for n in press],
                    merge=True,
                )
            else:
                feed.merge(s, press, at=stamp)
        merge_products(s, key, result, items, announce=bool(previous.get("discovered")))
        store.commit(s)


def merge_products(s, key, result, items, *, announce):
    stamp = result["date"]
    existing = {p["url"]: p for p in s["products"] if p["bank"] == key}
    for p in items:
        if not product_ok(p):
            continue
        p["url"] = p["url"].split("?utm_")[0]
        if p["url"] in existing:
            x = existing[p["url"]]
            if x.get("collector") == "catalog" and not p.get("collector"):
                continue
            if p.get("collector") and not x.get("collector"):
                x.update(collector=p["collector"], title=p["title"])
            if (
                x["title"] != p["title"]
                and x.get("source") == p["source"]
                and not x.get("changed") == stamp
            ):
                x.update(previous=x["title"], title=p["title"], changed=stamp)
                s["events"].insert(
                    0,
                    dict(
                        x,
                        date=stamp,
                        kind="Изменилось описание · проверить",
                        status="discovered",
                    ),
                )
            x.update(
                seen=stamp,
                misses=0,
                archived=False,
                category=p["category"],
                source=p["source"],
            )
            continue
        p.update(id=store.uid(), first=stamp, seen=stamp, misses=0, archived=False)
        s["products"].append(p)
        existing[p["url"]] = p
        if announce:
            s["events"].insert(
                0,
                dict(p, date=stamp, kind="Новое предложение", status="discovered"),
            )
    for p in existing.values():
        if not listing(p):
            continue
        if p.get("collector") != result.get("collector"):
            continue
        if p["seen"] == stamp or p["source"] in result.get("failed", []) or not items:
            continue
        if p["source"] not in {log[0] for log in result["logs"]}:
            continue
        p["misses"] += 1
        if p["misses"] == 2:
            s["events"].insert(
                0,
                dict(
                    p,
                    date=stamp,
                    kind="Пропало с сайта · проверить",
                    status="discovered",
                ),
            )


def import_spool():
    for key in BANKS:
        file = store.ROOT / "acquisition" / (key + ".json")
        if not file.exists():
            continue
        r = json.loads(file.read_text())
        if any(
            c["key"] == key and c["date"] == r["date"]
            for c in store.load()["check_history"]
        ):
            continue
        ok = []
        for url, sha, title in r.pop("manifest"):
            try:
                store.ingest(key, url, (file.parent / sha).read_bytes(), title)
                ok.append(url)
            except Exception as e:
                r["failed"].append(url)
                r["logs"].append([url, "Ошибка разбора · " + type(e).__name__])
        r.update(count=len(ok), downloaded=ok)
        save_check(key, r)
        print(key, len(ok), flush=True)
    with store.LOCK:
        s = store.load()
        extraction.enqueue(s)
        store.commit(s)


def coverage(s, *, listed=None):
    out = []
    sizes = Counter(
        (p["bank"], p["category"]) for p in listings(s, listed) if not p.get("archived")
    )
    for bank, (name, urls) in registry(s).items():
        c = s["checks"].get(bank, {})
        docs = [d for d in s["docs"] if d["bank"] == bank and d["active"]]
        categories = {k: sizes[bank, k] for k in CATEGORIES}
        failed = c.get("failed", [])
        status = (
            "unavailable"
            if not docs
            else "partial"
            if failed or c.get("skipped") or not sum(categories.values())
            else "discovered"
        )
        out.append(
            dict(
                bank=bank,
                name=name,
                documents=len(docs),
                categories=categories,
                status=status,
                count=c.get("count", 0),
                lastSuccess=c.get("lastSuccess")
                or (
                    c.get("date")
                    if c.get("count") and not c.get("processingErrors")
                    else None
                ),
                freshness=c.get("freshness", {}),
                reasons=observations.explain(c),
                **roster.summary(c),
                tableCount=c.get("tableCount", 0),
                parseErrors=len(c.get("processingErrors", [])),
                lastVerified=observations.latest(
                    *(
                        r.get("verified")
                        for d in docs
                        for r in d["rows"]
                        if r["approved"]
                    )
                ),
                date=c.get("date"),
                errors=len(failed),
                pending=c.get("skipped", 0),
                catalog=CATALOGS.get(bank),
                press=PRESS.get(bank),
                reviews=sum(
                    not r["approved"] and r.get("status") != "rejected"
                    for d in docs
                    for r in d["rows"]
                ),
            )
        )
    return out


def live_coverage(s, *, rates=None, listed=None):
    rows = coverage(s, listed=listed)
    stats = knowledge.comparison_coverage(s, [r["bank"] for r in rows], rates=rates)
    now = observations.instant(store.now())
    pending = {
        key: job["status"]
        for job in s.get("jobs", [])
        if job["status"] in ("running", "queued")
        for key in job["keys"]
        if key not in job["done"]
    }
    for r in rows:
        r.update(stats[r["bank"]])
        if r["bank"] in pending:
            status = pending[r["bank"]]
        elif not r["date"]:
            status = "never"
        elif not r["count"] and not r["tableCount"]:
            status = "failed" if r["errors"] or r["parseErrors"] else "empty"
        elif r["parseErrors"] >= r["count"] + r["tableCount"]:
            status = "failed"
        else:
            status = (
                "partial"
                if r["errors"] or r["pending"] or r["parseErrors"]
                else "checked"
            )
        r["update"] = status
        r["stale"] = observations.age(r["lastSuccess"], now)
        r["attemptStale"] = observations.age(r["date"], now)
    return rows


def digest(s, at=None, partial=False):
    at = at or datetime.now(store.TZ)
    day = at.date().isoformat()

    def recent(v):
        return at - timedelta(days=1) < datetime.fromisoformat(v) <= at

    cov = coverage(s)
    events = [e for e in s["history"] if recent(e["date"]) or e.get("start") == day]
    future = [e for e in s["history"] if e.get("start", "") > day]
    # Most of the archive is outside today's window. Resolve the release
    # time before applying any new editorial rules to a stale label.
    latest = (
        n
        for n in s["news"]
        if not n.get("duplicate")
        and (appeared := publications.release_time(n))
        and at - timedelta(days=1) < appeared <= at
    )
    news = [
        n
        for n in feed.current_context(latest, registry(s))
        if n["topic"] in SIGNAL_TOPICS
    ]
    missing = [
        c["name"]
        for c in cov
        if not (c["count"] or c["tableCount"])
        or not c["lastSuccess"]
        or not recent(c["lastSuccess"])
        or c["errors"]
        or c["parseErrors"]
    ]
    attention = []
    if not any(r["bank"] == "alfa" for r in store.active_rows(s)):
        attention.append(
            "Для сравнения ставок на конкретную дату сверяйте сроки действия условий Альфа-Банка."
            if any(c["bank"] == "alfa" and c["reviews"] for c in cov)
            else "Не хватает подтверждённой базы Альфа-Банка для расчёта разницы."
        )
    if missing:
        attention.append("Нужна повторная проверка · " + ", ".join(missing))
    if news:
        attention.append(
            f"Публикации по ММБ за сутки · {len(news)}. Изменения цен требуют сверки со сборниками."
        )
    if future:
        attention.append("Сверьте будущие изменения до вступления в силу.")
    failed_feeds = [
        k
        for k in feeds(s)
        if not s["checks"].get(k)
        or s["checks"][k].get("failed")
        or not recent(s["checks"][k]["date"])
    ]
    if failed_feeds:
        attention.append("Нет свежей проверки новостей · " + ", ".join(failed_feeds))
    rows = store.active_rows(s, day)
    comparisons = []
    for plan in sorted({r["plan"] for r in rows if r["bank"] == "alfa"}):
        for row in terms.compare(rows, plan):
            if (
                row["bank"] != "alfa"
                and row["delta"] is not None
                and any(e["id"] in (row["id"], row["base"]) for e in events)
            ):
                comparisons.append(dict(row, basePlan=plan))
    return dict(
        comparisons=comparisons,
        day=day,
        created=at.isoformat(timespec="seconds"),
        partial=bool(
            partial
            or missing
            or failed_feeds
            or s["queue"]
            or any(x["status"] != "discovered" for x in cov)
        ),
        coverage=cov,
        missing=missing,
        history=events,
        future=future,
        news=sorted(news, key=lambda n: n.get("importance") != "high"),
        events=[p for p in s["events"] if recent(p["date"]) and listing(p)],
        attention=attention,
    )


def publish(at=None, partial=False, *, cutoff=None, outstanding=()):
    with store.LOCK:
        # Never retain the entire archive while calculating today's digest.
        # The two index collections and prior checks are required to append
        # observations and preserve warnings on editions seen in earlier runs.
        from . import rko_history

        s = store.load(
            "sources",
            "checks",
            "docs",
            "products",
            "events",
            "history",
            "rulings",
            "watch",
            "queue",
            "custom_profiles",
            "profile_prices",
            "profile_history",
            "profile_days",
            "profile_insights",
            "official_pages",
            rko_history.CALENDAR,
            rko_history.OFFERS,
        )
        if db.url():
            s["check_history"] = store.LOCK.history_for_publish()
            s["news"] = store.LOCK.articles()
        data = digest(s, at, partial)
        if db.url():
            del s["news"]
        if cutoff:
            data.update(cutoff=cutoff, outstanding=outstanding)
            if outstanding:
                names = registry(s)
                data["attention"].insert(
                    0,
                    "К "
                    + cutoff
                    + " продолжается проверка · "
                    + ", ".join(names.get(k, [k])[0] for k in outstanding),
                )
                data["missing"] = list(
                    dict.fromkeys(
                        [
                            *data["missing"],
                            *(names[k][0] for k in outstanding if k in names),
                        ]
                    )
                )
        knowledge.checkpoint(s, data["created"])
        data["alerts"] = knowledge.alerts(s)
        if db.url():
            # This is a projection, never a replacement for the full checks.
            del s["check_history"]
        old = (
            store.LOCK.latest_digest(data["day"])
            if db.url()
            else next((d for d in s["digests"] if d["day"] == data["day"]), None)
        )
        if old and all(old.get(k) == v for k, v in data.items() if k != "created"):
            store.commit(s)
            return old
        entry = dict(data, revision=(old or {}).get("revision", 0) + 1)
        if db.url():
            store.LOCK.append_digest(entry)
        else:
            s["digests"].insert(0, entry)
        store.commit(s)
        return entry
