"""Publication evidence from bank cards and article headers, separate from crawl time."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from heapq import nsmallest
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Comment

from . import db, store
from .collect import SIGNAL_TOPICS, fetch, trusted
from .documents import clean
from .sources import EXTRA, PRESS, feeds, registry

MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
DATE = re.compile(
    r"(\d{1,2})\s+("
    + "|".join(MONTHS)
    + r")\s+(20\d\d)(?:\s+года?)?|(?:\d{2}\.\d{2}\.20\d\d)",
    re.I,
)


def stamp(raw):
    raw = clean(raw)
    match = DATE.fullmatch(raw)
    try:
        if match and match[1]:
            dt = datetime(
                int(match[3]), MONTHS.index(match[2].lower()) + 1, int(match[1])
            )
        elif match:
            dt = datetime.strptime(raw, "%d.%m.%Y")
        else:
            dt = datetime.fromisoformat(raw)
    except (ValueError, OverflowError):
        return {}
    if not dt.tzinfo:
        dt = dt.replace(tzinfo=store.TZ)
    return dict(
        date=dt.astimezone(store.TZ).isoformat(),
        undated=False,
        dayOnly=bool(match or len(raw) == 10),
    )


def headline(title):
    # A standalone date at the edge of a card can label it. Dates inside
    # a sentence commonly describe when new terms come into force.
    text = clean(title)
    match = DATE.match(text)
    if match and text[match.end() :].startswith(" "):
        rest = text[match.end() :].strip()
    else:
        match = next((m for m in DATE.finditer(text) if m.end() == len(text)), None)
        if not match or not match.start() or not text[match.start() - 1].isspace():
            return {}
        rest = text[: match.start()].strip()
        if re.search(r"\b(с|от|до|по|на|после|к|за|в)\s*$", rest, re.I):
            return {}
    data = stamp(match[0])
    return dict(data, title=rest, dateSource="headline") if data and rest else {}


def card(anchor):
    result = {}
    heading = anchor.select_one(
        "h2, h3, h4, [itemprop=headline], [data-testid=preview-title]"
    )
    if heading:
        title = clean(heading.get_text(" ", strip=True))
        if title:
            result["title"] = title[:300]
            deck = anchor.select_one("p, [itemprop=description]")
            if deck and deck != heading:
                result["summary"] = clean(deck.get_text(" ", strip=True))[:500]
    scope = anchor.parent if anchor.parent.name == "article" else anchor
    node = scope.select_one(
        '[itemprop="datePublished"], time:not([itemprop="dateModified"])'
    )
    if node:
        value = stamp(
            node.get("datetime") or node.get("content") or node.get_text(strip=True)
        )
        if value:
            result.update(value, dateSource="card")
    return result


def structured(soup):
    for node in soup.select(
        'meta[property="article:published_time"], meta[name="pubdate"], meta[name="publish-date"], meta[name="datePublished"], [itemprop="datePublished"]'
    ):
        yield node.get("content") or node.get("datetime") or node.get_text(strip=True)
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            raw = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        nodes = raw if isinstance(raw, list) else [raw]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            for obj in [node, *(node.get("@graph") or [])]:
                if isinstance(obj, dict) and obj.get("@type") in (
                    "Article",
                    "NewsArticle",
                    "BlogPosting",
                    "ReportageNewsArticle",
                ):
                    yield obj.get("datePublished")
    h1 = soup.find("h1")
    if not h1:
        return
    for node in soup.select(
        "article header time, main header time, article > time, main > time"
    ):
        if (
            "modif" not in str(node.attrs).lower()
            and "обнов" not in node.parent.get_text(" ", strip=True).lower()[:18]
        ):
            yield node.get("datetime") or node.get_text(strip=True)
    # The T-Bank news template puts a date on its own line just below h1.
    for node in h1.find_all_next(string=True, limit=14):
        if (
            isinstance(node, Comment)
            or node.parent.name in ("script", "style")
            or node.find_parent("h1")
        ):
            continue
        text = clean(str(node))
        if not text:
            continue
        yield re.sub(r"^Опубликовано\s*:?\s*", "", text, flags=re.I)
        break


def article(html, title):
    soup = BeautifulSoup(html, "html.parser")
    result = {}
    for raw in structured(soup):
        if isinstance(raw, str) and (value := stamp(raw)):
            result.update(value, dateSource="article")
            break
    if h1 := soup.find("h1"):
        main = clean(h1.get_text(" ", strip=True))
        if len(main) >= 12 and title.startswith(main + " "):
            result.update(title=main, summary=title[len(main) :].strip())
    return result


def release_time(item):
    """Time for the daily brief, without changing the displayed publication date.

    A source often gives just a day. A story labelled midnight might first
    appear in the noon crawl, after the morning brief. Accept the original
    observation for the same or next Moscow day. A fresh import of an older
    archive cannot turn old headlines into today's news.
    """
    if item.get("undated") or not item.get("date"):
        return None
    published = wall_time(item["date"])
    if not published:
        return None
    first = wall_time(item.get("observed"))
    if item.get("rss") and (edited := wall_time((item.get("rssEdit") or {}).get("at"))):
        # A correction is a new signal. The publication date remains the original.
        if not first or edited >= first:
            return max(edited, published)
    if not first:
        return published
    if first.date() - published.date() > timedelta(days=1):
        return None
    return max(published, first)


def wall_time(raw):
    try:
        dt = datetime.fromisoformat(raw)
        return dt.astimezone(store.TZ) if dt.tzinfo else dt.replace(tzinfo=store.TZ)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def archive_entry(item):
    """A retrospective import remains searchable without creating an inbox alert."""
    if not item.get("pressCard") or item.get("undated"):
        return False
    first = wall_time(item.get("observed"))
    published = wall_time(item.get("date"))
    return bool(first and published and (first.date() - published.date()).days >= 30)


def order(date, undated):
    published = wall_time(date)
    if not published:
        return False, float("-inf")
    return not undated, published.timestamp()


def sort_news(items):
    items.sort(key=lambda n: order(n.get("date"), n.get("undated")), reverse=True)


def apply_updates(updates):
    def apply(rows):
        for item in rows:
            if item["url"] in updates and item.get("undated"):
                patch = updates[item["url"]]
                if item.get("rss"):
                    # Do not alternate between a web headline and an RSS headline
                    # on every sweep. Only this feed can revise the stored text.
                    patch = {
                        k: v for k, v in patch.items() if k not in ("title", "summary")
                    }
                item.update(patch)
        sort_news(rows)

    with store.LOCK:
        if db.url():
            return store.LOCK.edit_articles(apply, urls=list(updates), reorder=True)
        state = store.load("news")
        apply(state["news"])
        store.commit(state)


def fill_missing(limit=36, bank=None):
    state = store.load("sources")
    banks = registry(state)
    rss = feeds(state)
    candidates = nsmallest(
        limit,
        (
            n
            for n in store.LOCK.articles(undated=True)
            if n.get("undated")
            and not n.get("duplicate")
            and (not bank or n.get("bank") == bank)
        ),
        key=lambda n: (
            n.get("dateChecked", ""),
            n["topic"] not in SIGNAL_TOPICS,
            n["topic"] == "ignore",
        ),
    )
    if not candidates:
        return 0

    def lookup(n):
        name = n.get("bank")
        if n.get("rss"):
            roots = [rss.get(n["source"], "")]
        else:
            roots = [*banks.get(name, ("", []))[1], PRESS.get(name, "")]
        domains = [urlsplit(u).hostname.removeprefix("www.") for u in roots if u]
        if not n.get("rss"):
            domains.extend(EXTRA.get(name, []))
        if not domains or not trusted(n["url"], domains):
            return {}
        body, final = fetch(n["url"], domains)
        if urlsplit(n["url"]).path.rstrip("/") != urlsplit(final).path.rstrip("/"):
            return {}
        return article(body.decode("utf-8", "replace"), n["title"])

    def group(items):
        patches = {}
        for n in items:
            try:
                patch = lookup(n)
            except Exception:
                # A failed press centre must not hold up the whole collection.
                patches[n["url"]] = dict(dateChecked=store.now())
                break
            patches[n["url"]] = dict(patch, dateChecked=store.now())
        return patches

    groups = {}
    for n in candidates:
        groups.setdefault(urlsplit(n["url"]).hostname, []).append(n)
    with ThreadPoolExecutor(3) as pool:
        updates = {
            k: v for batch in pool.map(group, groups.values()) for k, v in batch.items()
        }
    apply_updates(updates)
    return sum(1 for patch in updates.values() if patch.get("date"))
