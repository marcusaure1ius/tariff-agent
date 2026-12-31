"""Replay frozen public listing bytes offline. Checks discovery only, never release accuracy."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

from app import collect, crawl, market_watch, publications, sources
from qa.labels import news_label


def key(url):
    return market_watch.identifier({"url": url})


def observed(row, blob):
    if row["kind"] == "rss":
        items = collect.listing_entries(row["bank"], row["url"], set(), blob)
        return {key(n["url"]): not n["undated"] for n in items}
    if row["kind"] != "press":
        raise ValueError("Неизвестный вид ленты")
    host = urlsplit(row["url"]).hostname.removeprefix("www.")
    domains = [host, *sources.EXTRA.get(row["bank"], [])]
    if not collect.trusted(row["final"], domains):
        raise ValueError("Изменился домен источника")
    cards = {}
    found = {}
    for kind, link, title in crawl.banking_links(
        blob, row["final"], domains, True, cards
    ):
        if kind != "news":
            continue
        info = cards[link]
        proof = info.get("date") or (
            not info.get("pressCard")
            and publications.headline(info.get("title") or title)
        )
        found[key(link)] = bool(proof)
    return found


def replay(folder, expected):
    """Report denominators even for retrieval failures and source pages without links."""
    by_list = defaultdict(list)
    for item in news_label.frame(folder, expected).values():
        index = (item["bank"], item["kind"], item["source"])
        by_list[index].append(item)
    inputs = json.loads((folder / "listings.json").read_bytes())
    totals = Counter()
    groups = defaultdict(Counter)
    gaps = []
    for row in inputs["results"]:
        kind = row["kind"]
        counters = Counter(pages=1)
        if row["status"] == "error":
            counters["failed"] += 1
        else:
            digest = row["digest"]
            blob = (folder / "listings" / digest).read_bytes()
            if news_label.sha(blob) != digest:
                raise ValueError("Исходная лента изменилась")
            subset = by_list.pop((row["bank"], kind, digest), [])
            counters["sampled"] = len(subset)
            try:
                found = observed(row, blob)
            except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
                counters["unreadable"] += 1
                found = {}
            else:
                counters["withLinks" if found else "empty"] += 1
            for card in subset:
                k = key(card["url"])
                if k in found:
                    counters["matched"] += 1
                    counters["dated"] += found[k]
                else:
                    counters["missed"] += 1
                    gaps.append(card["digest"])
        totals.update(counters)
        groups[kind].update(counters)
    if by_list or totals["matched"] + totals["missed"] != totals["sampled"]:
        raise ValueError("Не учтены все материалы")
    return dict(
        eligible=False,
        metric="listing-links",
        frame=expected,
        byKind=dict(groups),
        totals=totals,
        missed=gaps,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("frame")
    args = parser.parse_args()
    print(json.dumps(replay(args.folder, args.frame), ensure_ascii=False, indent=2))
