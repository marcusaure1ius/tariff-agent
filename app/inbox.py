"""The inbox is a view over existing facts, with a private read receipt per person."""

import heapq
import json
import re
from datetime import datetime
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter
from pydantic import Field

from . import (
    identity,
    market_watch,
    news_archive,
    publications,
    regions,
    rss_updates,
    snapshots,
    sources,
    store,
    workspaces,
)
from . import identity_db as repo
from .collect import SIGNAL_TOPICS
from .documents import SERVICES
from .fingerprints import digest
from .model_gateway import Strict
from .research_tools import public_url

router = APIRouter(prefix="/api/inbox", tags=["Уведомления"])
Key = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
LIMIT = 100
KINDS = ("task", "rate", "document", "site", "market", "daily")


class Mark(Strict):
    events: list[Key] = Field(min_length=1, max_length=LIMIT * len(KINDS))
    read: bool = Field(strict=True)


def moment(source):
    try:
        d = datetime.fromisoformat(str(source))
        return int((d if d.tzinfo else d.replace(tzinfo=store.TZ)).timestamp())
    except (ValueError, OverflowError, OSError):
        return 0


def item(kind, ref, at, title, text, **detail):
    return dict(
        id=digest([kind, ref]), kind=kind, at=at, title=title, body=text, **detail
    )


@lru_cache(maxsize=32)
def registered_sites(bank):
    return frozenset(
        source["url"]
        for source in sources.inventory({}, bank)
        if source["kind"] in {"page", "terms"}
    )


def site_changes(s, *, preview=False):
    """Public site revisions only. Read receipts and private task results stay private."""
    reviewed = set()
    newest = []
    size = 3 if preview else LIMIT
    for note in s.get("notifications", ()):
        if note.get("kind") != "site.revised" or note.get("scope") != "system":
            continue
        page, previous = note.get("event"), note.get("previous")
        bank = note.get("bank")
        allowed = sources.BANKS.get(bank)
        url = public_url(note.get("url"))
        at = moment(note.get("date"))
        if (
            not allowed
            or not at
            or not url
            or not all(
                isinstance(k, str) and re.fullmatch(r"[0-9a-f]{32}", k)
                for k in (page, previous)
            )
            or page == previous
            or note.get("id") != "site:" + page
            or url not in registered_sites(bank)
            or page in reviewed
            or not note.get("title")
            or not note.get("body")
        ):
            continue
        entry = item(
            "site",
            note["id"],
            at,
            note["title"],
            note["body"],
            bank=bank,
            url=url,
            page=page,
            previous=previous,
            scope=" · ".join(filter(None, [note.get("region"), note.get("segment")])),
        )
        reviewed.add(page)
        # Keep the preview bounded even when the archive spans many years.
        ranked = (at, entry["id"], entry)
        if len(newest) == size:
            heapq.heappushpop(newest, ranked)
        else:
            heapq.heappush(newest, ranked)
    return dict(
        siteChanges=[record for _, _, record in sorted(newest, reverse=True)],
        siteTotal=len(reviewed),
    )


def public_changes(s):
    attention = {
        r.get("event")
        for r in s.get("notifications", [])
        if r.get("kind") == "tariff.anomaly"
    }
    for change in regions.group_events(s["history"]):
        key = change.get("eventKey")
        if not key or not change.get("approved"):
            continue
        flag = bool(change.get("attention") or key in attention)
        service = SERVICES.get(change.get("service"), ["Условие тарифа"])[0]
        title = " · ".join(filter(None, [change.get("plan"), service]))
        before = change.get("before")
        after = change.get("amount")
        if before is None or after is None:
            continue
        area = ", ".join(i["region"] for i in change.get("areas", [])) or change.get(
            "region"
        )
        scope = " · ".join(filter(None, [area, change.get("segment")]))
        text = f"{before} → {after} {change.get('unit', '')}".strip()
        yield item(
            "rate",
            key,
            moment(change.get("date")),
            title,
            text,
            bank=change.get("bank"),
            attention=flag,
            event=key,
            scope=scope,
            start=change.get("start"),
            doc=change.get("doc"),
            location=change.get("loc"),
            impact=change.get("impact", ""),
            examples=change.get("examples", [])[:3],
        )
    yield from site_changes(s)["siteChanges"]
    for note in s.get("notifications", []):
        if note.get("kind") == "document.revised" and note.get("id"):
            yield item(
                "document",
                note["id"],
                moment(note.get("date")),
                "Обновлён документ",
                note.get("body") or "Проверьте содержание новой редакции.",
                bank=note.get("bank"),
                url=public_url(note.get("url")),
                doc=note.get("event"),
            )
    for n in news_archive.reviewed(s["news"], sources.registry(s)):
        if (
            n.get("duplicate")
            or n.get("topic") not in SIGNAL_TOPICS
            or publications.archive_entry(n)
            or not public_url(n.get("url"))
        ):
            continue
        edit = n.get("rssEdit") if n.get("rss") else None
        ref = market_watch.identifier(n)
        if edit:
            ref = ("rss-edit", ref, edit["number"], rss_updates.version(n, dated=False))
        yield item(
            "market",
            ref,
            moment((edit or {}).get("at") or n.get("observed") or n.get("date")),
            ("Уточнение · " if edit else "") + n["title"],
            (n.get("meaning") or n.get("reason") or n.get("summary") or "")[:360],
            bank=n.get("bank"),
            url=n["url"],
            article=n.get("id"),
            source=n.get("source"),
            published=None if n.get("undated") else n.get("date"),
        )
    for d in s["digests"]:
        if not d.get("day"):
            continue
        day = d["day"]
        rates = regions.group_events(d.get("history", []))
        news = [
            n
            for n in d.get("news", [])
            if not n.get("duplicate") and public_url(n.get("url"))
        ]
        yield item(
            "daily",
            day,
            moment(d.get("created", day)),
            "Ежедневная сводка",
            f"Изменений тарифов · {len(rates)}. Публикаций · {len(news)}. Предстоящих изменений · {len(regions.group_events(d.get('future', [])))}.",
            day=day,
            partial=bool(d.get("partial")),
            news=[
                dict(url=n["url"], title=n.get("title") or "Публикация")
                for n in news[:4]
            ],
            changes=[r.get("eventKey") for r in rates[:6] if r.get("eventKey")],
        )


def common():
    return snapshots.news_projection(
        lambda s: list(public_changes(s)),
        "history",
        "notifications",
        "sources",
        "news",
        "digests",
        digest_view="inbox",
    )


def assignment_items(c, actor):
    # The join checks current membership. An administrator can read all team
    # assignments, but cannot inspect another person's private reports.
    rows = c.all(
        """SELECT r.id,r.task,r.finished,r.message,r.status,v.spec,a.team,t.name
        FROM assignment_runs r
        JOIN assignments a ON a.id=r.task
        JOIN assignment_versions v ON r.task=v.task AND r.version=v.version
        LEFT JOIN teams t ON a.team=t.id
        WHERE r.alert=1 AND r.finished IS NOT NULL AND (
            (a.team IS NULL AND a.creator=?) OR (a.team IS NOT NULL AND
            (?=1 OR EXISTS(SELECT 1 FROM membership m WHERE m.team=a.team AND m.account=?))))
        ORDER BY r.finished DESC,r.id DESC LIMIT 100""",
        (actor.id, int(actor.admin), actor.id),
    )
    for row in rows:
        spec = json.loads(row["spec"])
        yield item(
            "task",
            row["id"],
            row["finished"],
            spec["title"],
            row["message"],
            task=row["task"],
            run=row["id"],
            team=row["team"],
            owner=row["name"],
            status=row["status"],
            url=public_url(spec.get("page")) or None,
        )


def latest(c, actor, system):
    items = {}
    totals = {}
    for event in sorted(
        [*system, *assignment_items(c, actor)],
        key=lambda x: (x["at"], x["id"]),
        reverse=True,
    ):
        kind = event["kind"]
        if event["id"] in items or totals.get(kind, 0) >= LIMIT:
            continue
        items[event["id"]] = dict(event)
        totals[kind] = totals.get(kind, 0) + 1
    return items


@router.get("")
def view():
    identity.user()
    system = common()
    with repo.connect() as c:
        actor = workspaces.user(c)
        items = latest(c, actor, system)
        keys = list(items)
        if keys:
            args = ",".join("?" for _ in keys)
            receipts = c.all(
                "SELECT event,stamp FROM inbox_receipts WHERE account=? AND event IN ("
                + args
                + ")",
                (actor.id, *keys),
            )
        else:
            receipts = []
    for receipt in receipts:
        items[receipt["event"]]["readAt"] = receipt["stamp"]
    return dict(
        items=list(items.values()), unread=len(items) - len(receipts), limit=LIMIT
    )


@router.post("")
def mark(update: Mark):
    identity.user()
    system = common()
    with repo.connect(write=True) as c:
        actor = workspaces.user(c)
        keys = set(update.events)
        if not keys.issubset(latest(c, actor, system)):
            raise identity.AccessError(
                "Список изменился или уведомление уже недоступно. Обновите его.", 404
            )
        stamp = identity.now()
        if update.read:
            args = ",".join("(?,?,?)" for _ in keys)
            values = tuple(v for key in sorted(keys) for v in (actor.id, key, stamp))
            c.run(
                "INSERT INTO inbox_receipts(account,event,stamp) VALUES "
                + args
                + " ON CONFLICT(account,event) DO NOTHING",
                values,
            )
        else:
            args = ",".join("?" for _ in keys)
            c.run(
                "DELETE FROM inbox_receipts WHERE account=? AND event IN ("
                + args
                + ")",
                (actor.id, *sorted(keys)),
            )
    return dict(marked=len(keys), read=update.read)
