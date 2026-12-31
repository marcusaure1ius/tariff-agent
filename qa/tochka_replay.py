"""Replay one excluded calibration page offline, including conflicting copies."""

import argparse
import json
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from app import deposit_answers, official_pages, page_alerts, site_history, store
from app import tochka_grid as grid
from qa import editions

CALIBRATION = "92f7c8d9f83ee5288a7d039267f36dcdd6708cbc4b0d4b4d33083ccf3ae2d37f"
PROFILE = dict(url=grid.URL, kind="page")


def require(condition):
    if not condition:
        raise ValueError("Проверьте сравнение ставок на двух вкладках каталога")


def visit(text):
    return official_pages.sample(text, PROFILE, grid.URL)


def example(html):
    """One static calibration frame. Never execute or deliver any of its code."""
    doc = BeautifulSoup(html, "html.parser")
    slots = doc.select('[data-at="rates-table-body"] > p')
    require(len(slots) == 24 and grid.table(doc))
    # Find the frame structurally, not by a quoted rate in unrelated page data.
    prefix = "self.__next_f.push("
    found = []
    for el in doc.find_all("script"):
        body = (el.string or "").strip().removesuffix(";")
        if not body.startswith(prefix + "[1,") or not body.endswith(")"):
            continue
        payload = json.loads(body[len(prefix) : -1])[1]
        if len(list(grid.SLOT.finditer(payload))) == 2:
            found.append((el, payload))
    ((script, data),) = found

    def updated(changes, components=("products", "rates")):
        # The caller chooses which of the two independent occurrences to edit.
        payload = data
        for match in reversed(list(grid.SLOT.finditer(data))):
            if match[1] not in components:
                continue
            rows, end = json.JSONDecoder().raw_decode(data[match.end() :])
            periods = [cell for row in rows for cell in row["rates"]]
            for i, value in changes.items():
                periods[i]["rate"] = value
            payload = (
                payload[: match.end()]
                + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
                + payload[match.end() + end :]
            )
        script.string = (
            prefix
            + json.dumps([1, payload], ensure_ascii=False, separators=(",", ":"))
            + ")"
        )

    def change(changes):
        updated(changes)
        for i, value in changes.items():
            slots[2 * i + 1].string = value.removesuffix("0").replace(".", ",") + "%"
        return visit(str(doc))

    for i, cell in enumerate(slots):
        value = cell.string
        cell.string = "38,52%" if i % 2 else "0"
        require(not grid.table(doc))
        cell.string = value
    for side in ("products", "rates"):
        for i in range(12):
            updated({i: "38.52"}, (side,))
            require(not grid.table(doc))
    updated({})
    require(grid.table(doc))
    return change


def observe(state, page, step):
    at = f"2026-12-{step:02d}T12:00:00+03:00"
    key = str(step)
    refs = official_pages.merge(state, "tochka", [page], at, key)
    require(len(refs) == 1)
    check = dict(
        date=at, captureId=key, pageIds=refs, attempts=[dict(PROFILE, state="ok")]
    )
    notices = list(page_alerts.revisions(state, check))
    state.setdefault("notifications", []).extend(notices)
    return notices


def full_terms(page, tabs):
    state = store.defaults({})
    at = datetime.fromisoformat("2026-12-31T02:11:09+03:00")
    stamp = at.isoformat()
    refs = official_pages.merge(state, "tochka", [page], stamp, "grid")
    state["checks"]["tochka"] = dict(
        date=stamp,
        captureId="grid",
        pageIds=refs,
        attempts=[dict(PROFILE, state="ok", at=stamp)],
    )
    count = 0
    for i, (_, plan, bands) in enumerate(grid.TABS[:2]):
        for days in range(1, 366):
            question = f"Точка, какая ставка по «{plan}» на {days} дн.?"
            answer, ref = deposit_answers.answer(state, "tochka", question, at)
            require(ref and ref["url"] == grid.URL and ref["page"] == refs[0])
            require(f"«{plan}»" in answer and grid.TABS[1 - i][1] + "»" not in answer)
            if i == 1 and days == 1:
                require("ставка не указана" in answer and "%" not in answer)
            else:
                chosen = next(j for j, (a, b) in enumerate(bands) if a <= days <= b)
                require(
                    f"— {tabs[i][chosen]} годовых" in answer and answer.count("%") == 1
                )
            count += 1
    return count


def run(folder):
    used = set(json.loads(Path(__file__).with_name("tuning_digests.json").read_bytes()))
    require(CALIBRATION in used)
    html = editions.original(folder, CALIBRATION).decode()
    baseline = visit(html)
    require(baseline and baseline["hash"] in used and not baseline["clipped"])
    tabs, _ = grid.read(baseline["text"])
    values = [f"{grid.shown(rate):.2f}" for tab in tabs for rate in tab]
    require(len(values) == 12 and "38.52" not in values)
    change = example(html)
    with tempfile.TemporaryDirectory() as root, patch.object(store, "ROOT", Path(root)):
        questions = full_terms(baseline, tabs)
        for i in range(12):
            # Restore all rows each time. One price changes in all three representations.
            proposal = dict(enumerate(values))
            proposal[i] = "38.52"
            page = change(proposal)
            require(page and grid.read(page["text"]) and not page["clipped"])
            state = store.defaults({})
            require(not observe(state, baseline, 1))
            require(len(observe(state, page, 2)) == int(i != 11))
            require(not observe(state, page, 3))
            result = site_history.site_changes(state, product="deposit")
            require(
                not site_history.site_changes(state, product="overnight")["siteTotal"]
            )
            require(not state["history"] and not state["news"] and not state["docs"])
            if i == 11:
                require(not result["siteTotal"])
                continue
            (event,) = result["siteChanges"]
            (actual,) = event["termChanges"]
            _, name, bands = grid.TABS[1 if i >= 6 else 0]
            start, end = bands[i - 6 if i >= 6 else i]
            require(
                actual["plan"] == name
                and (actual["start"], actual["end"]) == (start, end)
            )
            require(
                grid.shown(actual["before"])
                == grid.shown(values[i].replace(".", ",") + "%")
            )
            require(actual["after"] == "38,52%")
            query = name + " на " + str(start) + " дн."
            require(site_history.site_changes(state, query=query)["siteTotal"] == 1)
        state = store.defaults({})
        # Swap two percentages whose source strings originally have the same precision.
        proposal = dict(enumerate(values))
        proposal[2], proposal[7] = proposal[7], proposal[2]
        page = change(proposal)
        require(not observe(state, baseline, 1))
        require(len(observe(state, page, 2)) == 1)
        rows = state["official_pages"]
        details = official_pages.details(rows[0], rows)
        require(len(details["termChanges"]) == 2)
        require(not details["added"] and not details["removed"])
        require(len(observe(state, baseline, 3)) == 1)
        require(site_history.site_changes(state)["siteTotal"] == 2)
    return dict(
        scope="offline",
        eligible=False,
        disagreements=48,
        termQuestions=questions,
        edits=11,
        automaticExcluded=True,
        swap=2,
        returnObserved=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(run(parser.parse_args().folder), ensure_ascii=False))
