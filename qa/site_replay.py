"""Replay public tariff pages in memory with controlled, hypothetical edits.

Separate from a release measurement. Only the three pinned calibration pages
are permitted. No downloads, server, login, live state or private examples.
"""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from app import inbox, official_pages, page_alerts, site_packages, store
from qa import editions

EXAMPLES = {
    "raif": ("e04cef4d160014f9004af16dcc41c5174d005498f8c420e3c644b4c72e05e102", 8),
    "tochka": ("fa2e822f3bc6b4f66864fa74d7b43a605a702c5e6b9e24313eb2551cc7091bfc", 4),
    "tbank": ("14ead33abdfac3b266c129959636a4287ffda8e8171f60655ee608d637370ba7", 12),
}


def require(condition):
    if not condition:
        raise ValueError("Проверьте сопоставление условий на странице РКО")


def edit(bank, baseline, lines):
    state = store.defaults({})
    body = "\n".join(lines)
    altered = dict(baseline, text=body, hash=hashlib.sha256(body.encode()).hexdigest())
    for i, record in enumerate([baseline, altered, altered], 1):
        at = f"2026-12-0{i}T00:00:00+03:00"
        saved = official_pages.merge(state, bank, [record], at, str(i))
        require(len(saved) == 1)
        report = dict(
            date=at,
            captureId=str(i),
            pageIds=saved,
            attempts=[dict(url=record["url"], kind="page", state="ok")],
        )
        notices = list(page_alerts.revisions(state, report))
        if i != 2:
            require(not notices)
        state.setdefault("notifications", []).extend(notices)
    entries = list(inbox.public_changes(state))
    require(len(entries) == 1 and entries[0]["kind"] == "site")
    latest, previous = state["official_pages"]
    for version in (previous, latest):
        detail = official_pages.details(version, state["official_pages"])
        source = detail["text"].splitlines()
        fees = detail["packageTerms"]
        require(len(fees) == EXAMPLES[bank][1])
        for row in fees:
            i = row["line"] - 1
            require(row["lines"] == source[i : i + len(row["lines"])])
    require(
        entries[0]["page"] == latest["id"] and entries[0]["previous"] == previous["id"]
    )
    require(not state["history"] and not state["news"] and not state["docs"])
    return entries[0], official_pages.details(latest, state["official_pages"])


def exercise(bank, profile, panel):
    original = profile["text"]
    extracted = site_packages.read(panel, original)
    require(extracted and len(extracted) == EXAMPLES[bank][1])
    lines = original.splitlines()
    start = lines.index(panel.start)
    rejected = 0
    for plan, service, a, b in panel.cells:
        selected = lines.copy()
        index = start + a
        previous = lines[index]
        selected[index] = site_packages.NUM.sub("8", previous, count=1)
        note, detail = edit(bank, profile, selected)
        [row] = detail["packageChanges"]
        require(row["plan"] == plan and row["service"] == service)
        fee = [
            x
            for x in detail["packageTerms"]
            if x["plan"] == plan and x["service"] == service
        ]
        require(
            len(fee) == 1
            and fee[0]["line"] == index + 1
            and fee[0]["lines"] == row["after"]
        )
        require(row["before"] == lines[index : start + b + 1])
        require(row["after"] == selected[index : start + b + 1])
        require(plan in note["title"] and previous in note["body"])
        for replacement in (
            previous + "*",
            "[…]",
            "от " + previous,
            "с " + previous,
            "Проверить",
        ):
            selected[index] = replacement
            require(
                page_alerts.describe(
                    bank, profile["url"], original, "\n".join(selected), complete=False
                )
                is None
            )
            rejected += 1
    if bank == "tbank":
        # Same numbers, different package. A bag of lines loses this fact.
        pair = next(
            (a for _, _, a, _ in panel.cells if lines[start + a] == "49 ₽"), None
        )
        other = next(
            (a for _, _, a, _ in panel.cells if lines[start + a] == "29 ₽"), None
        )
        require(pair is not None and other is not None)
        selected = lines.copy()
        i, j = start + pair, start + other
        selected[i], selected[j] = selected[j], selected[i]
        _, detail = edit(bank, profile, selected)
        require(not detail["added"] and not detail["removed"])
        require(
            [(r["plan"], r["after"]) for r in detail["packageChanges"]]
            == [("Простой", ["29 ₽"]), ("Продвинутый", ["49 ₽"])]
        )
    return dict(observed=len(extracted), exclusions=rejected, swapped=bank == "tbank")


def run(folder):
    used = set(json.loads(Path(__file__).with_name("tuning_digests.json").read_bytes()))
    cases = {}
    with tempfile.TemporaryDirectory() as temp, patch.object(store, "ROOT", Path(temp)):
        for (bank, url), panel in site_packages.PANELS.items():
            key = EXAMPLES[bank][0]
            require(key in used)
            raw = editions.original(folder, key)
            profile = official_pages.sample(
                raw.decode(), dict(kind="page", url=url), url
            )
            require(profile and profile["hash"] in used)
            cases[bank] = exercise(bank, profile, panel)
        require(cases.keys() == EXAMPLES.keys())
    return dict(scope="offline", eligible=False, examples=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder), ensure_ascii=False))
