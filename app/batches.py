"""Pack contiguous spreadsheet rows for the model without changing citation labels."""

import re
from collections import defaultdict

from . import fingerprints as fp
from . import store

MONEY = re.compile(r"\d[,. 0-9]*\s*(?:руб|₽|%)", re.I)


def expand(task):
    if "parts" not in task:
        return [task]
    base = {k: v for k, v in task.items() if k != "parts"}
    return [
        dict(base, index=i, loc=loc, focus=focus) for i, loc, focus in task["parts"]
    ]


def pack(rows):
    if len(rows) == 1:
        return rows[0]
    return dict(
        rows[0],
        focus=any(r["focus"] for r in rows),
        parts=[[r["index"], r["loc"], r["focus"]] for r in rows],
    )


def split(task):
    rows = expand(task)
    mid = len(rows) // 2
    return [
        dict(pack(group), depth=task.get("depth", 0) + 1)
        for group in (rows[:mid], rows[mid:])
        if group
    ]


def bundle(d, tasks, pages=None):
    """Keep sheet, document, range, retry and splitting boundaries explicit."""
    if d["kind"] not in ("xls", "xlsx") or len(tasks) < 2:
        return tasks
    if pages is None:
        pages = store.pages(d)
    result = []
    group = []
    size = fees = 0
    for task in tasks:
        loc = task["loc"]
        text = pages.get(loc, "")
        sheet = fp.sheet(loc)
        cost = len(loc) + len(text) + 20
        count = len(MONEY.findall(text))
        eligible = bool(
            sheet
            and text
            and cost <= 2800
            and count <= 4
            and set(task) <= {"doc", "loc", "index", "image", "focus"}
            and "focus" in task
            and not task["image"]
        )
        if group and (
            not eligible
            or sheet != fp.sheet(group[-1]["loc"])
            or task["index"] != group[-1]["index"] + 1
            or len(group) >= 14
            or size + cost > 2800
            or fees + count > 4
        ):
            result.append(pack(group))
            group = []
            size = fees = 0
        if not eligible:
            result.append(task)
            continue
        group.append(task)
        size += cost
        fees += count
    if group:
        result.append(pack(group))
    return result


def optimize(s, ids):
    """Already-started subranges and retries are left alone."""
    pending = defaultdict(list)
    keep = []
    for t in s["queue"]:
        if t["doc"] in ids:
            pending[t["doc"]].append(t)
        else:
            keep.append(t)
    docs = {d["id"]: d for d in s["docs"]}
    for ident, tasks in pending.items():
        keep.extend(bundle(docs[ident], sorted(tasks, key=lambda t: t["index"])))
    s["queue"] = keep


def remap_ocr(s, d, old, pages, changed):
    """Refresh only changed pages. Rebase all remaining indices after the text grows."""
    from .extraction import chunks

    if not d["active"] or not d.get("queued"):
        return
    before = list(chunks(d, old))
    d["pendingPages"] = list(dict.fromkeys([*d.get("pendingPages", []), *changed]))
    for loc in changed:
        d.get("ranges", {}).pop(loc, None)
    after = list(chunks(d, pages))
    untouched = {}
    added = []
    j = 0
    for i, (part, image) in enumerate(after):
        loc, text = next(iter(part.items()))
        if loc in changed:
            added.append(
                dict(
                    doc=d["id"],
                    index=i,
                    loc=loc,
                    image=image,
                    focus=bool(MONEY.search(text)),
                )
            )
        else:
            while j < len(before) and next(iter(before[j][0])) in changed:
                j += 1
            if j >= len(before) or before[j] != (part, image):
                raise ValueError("Не удалось восстановить границы заданий")
            untouched[j] = i
            j += 1
    kept = []
    for task in s["queue"]:
        if task["doc"] != d["id"]:
            kept.append(task)
        elif task["loc"] not in changed:
            if (
                task["index"] not in untouched
                or task["loc"] not in before[task["index"]][0]
            ):
                raise ValueError("Очередь указывает на другую страницу")
            kept.append(dict(task, index=untouched[task["index"]]))
    d["transferred"] = [
        untouched[i] for i in d.get("transferred", []) if i in untouched
    ]
    s["queue"] = kept + added
