"""Small projections for the analyst's daily view and explicit matrix gaps."""

import hashlib
import os
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from threading import Lock

import httpx
from pydantic_core import to_json

from . import cadence, db, observations, regions, resolution, roster, store, triage
from .sources import feeds, registry

_review_lock = Lock()
_last_review = (None, None)


def review_snapshot(s, day):
    """Cache the common display only. Writes always recheck the full current decision."""
    global _last_review
    # Hash each document in order without making a second copy of every
    # tariff in one allocation. JSON escapes newlines inside string values.
    fingerprint = hashlib.sha256(
        to_json([day, s.get("audit", []), s.get("rulings", {})])
    )
    for doc in s.get("docs", []):
        fingerprint.update(b"\n")
        fingerprint.update(to_json(doc))
    token = fingerprint.digest()
    with _review_lock:
        if token != _last_review[0]:
            _last_review = token, triage.summarize(s, day)
        return deepcopy(_last_review[1])


def channel(s, keys, name, at):
    stats = Counter()
    rows = []
    for key in keys:
        check = s.get("checks", {}).get(key, {})
        entry = check.get("freshness", {}).get(name, {})
        t = entry.get("lastSuccess")
        attempted = entry.get("attemptedAt")
        status = entry.get("status", "never")
        fresh = bool(
            status in ("checked", "partial")
            and t
            and at - timedelta(days=1) < observations.instant(t) <= at
        )
        unresolved = entry.get("errors", 0)
        waiting = entry.get("deferred", 0)
        stats["fresh"] += int(fresh)
        stats["partial"] += int(fresh and status == "partial")
        stats["withoutArticles"] += entry.get("withoutArticles", 0)
        stats["errors"] += unresolved
        stats["deferred"] += waiting
        stats["unknown"] += int(not attempted)
        stats["failed"] += int(status == "failed")
        stats["old"] += int(bool(t) and observations.age(t, at))
        rows.append(
            dict(
                key=key,
                status=status,
                fresh=fresh,
                lastSuccess=t,
                attemptedAt=attempted,
                received=entry.get("lastReceived"),
                errors=unresolved,
                deferred=waiting,
                causes=observations.causes(check, name),
                **roster.error_origins(check, name, unresolved),
                **(
                    {"withoutArticles": entry["withoutArticles"]}
                    if entry.get("withoutArticles")
                    else {}
                ),
            )
        )
    return dict(
        total=len(rows),
        fresh=stats["fresh"],
        partial=stats["partial"],
        **(
            {"withoutArticles": stats["withoutArticles"]}
            if stats["withoutArticles"]
            else {}
        ),
        failed=stats["failed"],
        errors=stats["errors"],
        deferred=stats["deferred"],
        old=stats["old"],
        unknown=stats["unknown"],
        rows=sorted(rows, key=lambda r: (r["fresh"], -r["errors"], -r["deferred"])),
    )


def summary(s, rows, at=None):
    at = at or observations.instant(store.now())
    banks = registry(s)
    return dict(
        asOf=at.isoformat(),
        tariffs=channel(s, banks, "tariffs", at),
        news=channel(s, banks, "news", at),
        feeds=channel(s, feeds(s), "news", at),
        confirmed=len(rows),
        banks=len({r["bank"] for r in rows}),
        warnings=sum(bool(r.get("warning")) for r in rows),
        revisions=len(
            [
                r
                for r in s.get("document_events", [])
                if at - timedelta(days=1) < observations.instant(r["date"]) <= at
            ]
        ),
        newArticles=s["_newsLastDay"]
        if "_newsLastDay" in s
        else sum(
            not n.get("duplicate")
            and bool(n.get("date"))
            and at - timedelta(days=1) < observations.instant(n["date"]) <= at
            for n in s.get("news", [])
        ),
    )


def missing(s, day, filters, issues):
    """Explain a missing comparison, without converting a candidate into a rate."""
    areas = regions.canonical(filters.region)
    grouped = defaultdict(Counter)
    for d in s["docs"]:
        if not resolution.source_type(d) or d.get("duplicateOf"):
            continue
        for r in d["rows"]:
            service = r.get("service")
            if (
                not service
                or (filters.service and service != filters.service)
                or (filters.category and r.get("category") != filters.category)
            ):
                continue
            if (not d.get("active") and not r["approved"]) or r.get("status") in (
                "rejected",
                "superseded",
            ):
                continue
            key = (d["bank"], service)
            if r.get("start") and day < r["start"]:
                grouped[key]["future"] += 1
            elif r.get("end") and day > r["end"]:
                grouped[key]["expired"] += 1
            elif (areas and not r.get("region")) or (
                filters.segment and not r.get("segment")
            ):
                grouped[key]["scope"] += 1
            elif not regions.same_area(r, areas, filters.segment):
                grouped[key]["elsewhere"] += 1
            elif not r["approved"]:
                grouped[key]["research" if triage.gap(r) else "unverified"] += 1
    result = defaultdict(dict)
    for (bank, k), counts in grouped.items():
        result[bank][k] = dict(counts)
    for issue in issues:
        if issue.get("bank") and issue.get("service"):
            result[issue["bank"]].setdefault(issue["service"], {})[issue["kind"]] = 1
    return dict(result)


def heartbeat(at):
    path = store.ROOT / ".heartbeat"
    try:
        seen = datetime.fromtimestamp(path.stat().st_mtime, tz=store.TZ)
    except OSError:
        return dict(state="unknown", at=None)
    return dict(
        state="current"
        if timedelta(0) <= at - seen < timedelta(seconds=150)
        else "late",
        at=seen.isoformat(timespec="seconds"),
    )


def agent_state():
    url = os.getenv("RADAR_AGENT_URL", "").rstrip("/")
    if not url:
        return "local"
    if not os.getenv("RADAR_AGENT_TOKEN"):
        return "unconfigured"
    try:
        response = httpx.get(
            url + "/health", trust_env=False, timeout=1.2, follow_redirects=False
        )
        if response.status_code == 200 and response.json().get("ok") is True:
            return "ready"
    except (ValueError, httpx.HTTPError, AttributeError):
        pass
    return "unavailable"


def capture_progress(value, now):
    """Only render known operation codes, including during rolling upgrades."""
    if not isinstance(value, dict):
        return None
    step, kind, transport = value.get("step"), value.get("kind"), value.get("transport")
    if (
        type(step) is not int
        or not 0 < step < 1_000_000
        or kind not in ("page", "press", "terms", "file", "catalog", "product", "rss")
        or transport not in ("HTTP", "Chromium")
    ):
        return None
    try:
        stamp = datetime.fromisoformat(value["at"])
        if not stamp.tzinfo:
            return None
        elapsed = max(0, int((now - stamp).total_seconds()))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return dict(step=step, kind=kind, transport=transport, seconds=elapsed)


def activity():
    """Poll just the job and collector phase. Never read the document corpus for a heartbeat."""
    at = observations.instant(store.now())
    pending = []
    if db.url():
        with db.connect() as c:
            row = c.execute(
                "SELECT payload FROM radar WHERE collection='jobs'"
            ).fetchone()
            jobs = row[0] if row else []
            job = cadence.choose(jobs)
            if job:
                pending = [
                    dict(
                        key=source,
                        detail=capture_progress(progress, at)
                        if started and not received
                        else None,
                        phase="processing"
                        if received
                        else "collecting"
                        if started
                        else "waiting",
                        since=(received or started or queued)
                        .astimezone(store.TZ)
                        .isoformat(timespec="seconds"),
                    )
                    for source, queued, started, received, progress in c.execute(
                        """
                    SELECT q.payload->>'source',q.created_at,a.started_at,r.received_at,a.progress
                    FROM capture_requests q LEFT JOIN capture_results r ON r.request_id=q.id
                    LEFT JOIN capture_receipts p ON p.request_id=q.id
                    LEFT JOIN LATERAL (
                      SELECT started_at,progress FROM capture_attempts a WHERE a.request_id=q.id
                        AND a.finished_at IS NULL ORDER BY a.id DESC LIMIT 1
                    ) a ON true
                    WHERE q.payload->>'job'=%s AND p.request_id IS NULL
                    ORDER BY q.created_at LIMIT 20""",
                        (job["id"],),
                    )
                ]
    else:
        jobs = store.load()["jobs"]
        job = cadence.choose(jobs)
    latest = job or (jobs or [None])[0]
    return dict(
        time=at.isoformat(),
        processor=heartbeat(at),
        agent=agent_state(),
        pending=pending,
        running=bool(job),
        stage=latest.get("stage") if latest else None,
        checkpoint=[
            latest["id"],
            latest["status"],
            len(latest.get("done", [])),
            latest.get("processed", 0),
        ]
        if latest
        else None,
    )


def compact(payload):
    """One morning snapshot. Fetch raw logs, full document rows and catalog only on demand."""
    expert = {
        row["row"]
        for q in payload["review"]["questions"]
        for row in q.get("members", [])
    }
    areas = {item["region"] for item in payload["sources"] if item.get("region")}

    def document(d):
        rows = d["rows"]
        areas.update(r["region"] for r in rows if r.get("region"))
        for r in rows:
            if r.get("approved") and r.get("regionSource") == "registration":
                if r.get("bank") == "vtb" and "registration" in (
                    r.get("proof") or {}
                ).get("checked", ()):
                    areas.update(regions.REGISTRATION)
                areas.update(
                    (r.get("packagePrice") or {})
                    .get("registration", {})
                    .get("areas", ())
                )
        return dict(
            id=d["id"],
            date=d["date"],
            bank=d["bank"],
            hash=d["hash"],
            title=d["title"],
            url=d.get("url", ""),
            kind=d["kind"],
            active=d["active"],
            referenceOnly=d.get("referenceOnly", False),
            attachments=d.get("attachments"),
            previous=d.get("previous"),
            changeType=d.get("changeType"),
            changeCount=len(d.get("changed", [])),
            rowCount=len(rows),
            planCount=sum(bool(r.get("plan")) for r in rows),
            rows=[
                r
                if r["approved"] or r["id"] in expert
                else dict(id=r["id"], approved=False, status="rejected")
                for r in rows
                if r["approved"] or r["id"] in expert or r.get("status") == "rejected"
            ],
        )

    payload["docs"] = [document(d) for d in payload["docs"]]
    if payload.get("newsCount", 0) > len(payload.get("news", ())):
        # The product panel needs all launches. Market Watch ranks just
        # five matching stories on the server when opening the feed.
        info = payload["intelligence"]
        info["highlights"] = [
            n for n in info["highlights"] if n["kind"] in ("launch", "feature", "found")
        ]
    checks = {}
    for key, c in payload["checks"].items():
        areas.update(r["region"] for r in c.get("attempts", []) if r.get("region"))
        checks[key] = dict(freshness=c.get("freshness", {}))
    payload.update(
        checks=checks,
        knownAreas=sorted(areas),
        events=[],
        catalogScans={},
        compact=True,
    )
    return payload


# Repeated quotations may span dozens of cities. Only collapse byte-identical
# fields within a single already-authorised response. Keep every row ID, region,
# amount, date, comparison, review decision and access flag on its own row.
EVIDENCE = (
    "context",
    "footnotes",
    "supplements",
    "quote",
    "proof",
    "packagePrice",
    "exception",
    "note",
)


def pack_evidence(payload):
    positions = {}
    clauses = []

    def encode(row):
        if not row.get("readerRule") or not row.get("approved") or "clauseRef" in row:
            return row
        details = {k: row[k] for k in EVIDENCE if k in row}
        raw = to_json(details)
        if len(raw) < 512:
            return row
        position = positions.get(raw)
        if position is None:
            position = len(clauses)
            positions[raw] = position
            clauses.append(details)
        return {
            **{k: v for k, v in row.items() if k not in EVIDENCE},
            "clauseRef": position,
        }

    if (
        "clauses" in payload
        or any("clauseRef" in x for x in payload["rows"])
        or any("clauseRef" in x for d in payload.get("docs", ()) for x in d["rows"])
    ):
        return payload
    data = dict(payload, rows=[encode(row) for row in payload["rows"]])
    if "docs" in payload:
        data["docs"] = [
            dict(d, rows=[encode(r) for r in d["rows"]]) for d in payload["docs"]
        ]
    if clauses:
        data["clauses"] = clauses
    return data


# Only the browser's desk view opts in. These keys are added by resolution
# after projection. Never fold a decision, a changed amount, or different proof.
DERIVED = frozenset({"observed", "bank", "sourceType", "digest", "source", "doc"})


def pack_dashboard(payload):
    packed = pack_evidence(payload)
    if "rowLayout" in packed or "clauses" in payload:
        return packed
    positions = {}
    for i, row in enumerate(packed["rows"]):
        if row.get("approved") and row.get("id") and row.get("doc"):
            key = (row["doc"], row["id"])
            # Ambiguous identity must stay inline.
            positions[key] = None if key in positions else i

    def ref(doc, row):
        if not row.get("approved") or not row.get("id"):
            return row
        index = positions.get((doc["id"], row["id"]))
        if index is None:
            return row
        resolved = packed["rows"][index]
        original = {k: v for k, v in resolved.items() if k not in DERIVED}
        return index if to_json(row) == to_json(original) else row

    # The dashboard renders live alerts. The complete historical digest
    # including its frozen alerts is available via /api/digests.
    data = dict(packed, rowLayout="desk-v2")
    if isinstance(packed.get("digest"), dict):
        data["digest"] = {k: v for k, v in packed["digest"].items() if k != "alerts"}
    data["docs"] = [
        dict(doc, rows=[ref(doc, row) for row in doc["rows"]]) for doc in packed["docs"]
    ]
    return data
