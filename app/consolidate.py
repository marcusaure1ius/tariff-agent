"""Offline, idempotent audit of the existing snapshot. Never calls a model."""

import argparse
import hashlib
import json
from collections import defaultdict

from . import batches, config, extraction, knowledge, store, terms
from . import fingerprints as fp


def scope(d):
    return fp.digest(
        [
            d["bank"],
            d["hash"],
            d.get("textKey", d["hash"]),
            fp.context(d.get("plan"), d.get("profile")),
            d.get("start") or "",
            d.get("end") or "",
        ]
    )


def merge_rows(d, rows):
    # Keep every distinct quote, clause, variant, tier and manual decision.
    index = {}
    out = []
    for r in sorted(
        rows, key=lambda x: (not x["approved"], x.get("status") != "rejected")
    ):
        key = fp.row_key(r)
        if key in index and not r["approved"] and r.get("status") != "rejected":
            prior = index[key]
            if prior["id"] != r["id"]:
                prior.setdefault("sameEvidence", []).append(r["id"])
        else:
            index[key] = r
            out.append(r)
    d["rows"] = out


def merge_queue(s, group, primary):
    s["queue"] = [part for t in s["queue"] for part in batches.expand(t)]
    ids = {d["id"] for d in group}
    mapped = defaultdict(lambda: defaultdict(list))
    for t in s["queue"]:
        if t["doc"] in ids:
            mapped[t["index"]][t["doc"]].append(t)
    # Compare frontiers only for identical original chunk schedules.
    schedules = {d["id"]: [fp.digest(c) for c in extraction.chunks(d)] for d in group}
    if not all(x == schedules[primary["id"]] for x in schedules.values()):
        raise ValueError("Разные планы разбора одного файла")
    queue = [t for t in s["queue"] if t["doc"] not in ids]
    for i, by_doc in mapped.items():
        if i >= len(schedules[primary["id"]]):
            raise ValueError("Задание без фрагмента")
        if any(d.get("queued") and d["id"] not in by_doc for d in group):
            # That chunk has already finished, including its split subtasks.
            continue

        def volume(tasks):
            return sum(t.get("stop", 6500) - t.get("offset", 0) for t in tasks)

        # One complete pending frontier is sufficient. Never splice two different trees.
        todo = min(by_doc.values(), key=volume)
        queue.extend(dict(t, doc=primary["id"]) for t in todo)
    s["queue"] = queue


def recover_versions(s):
    """Repair a legacy partial queue only if both schedules and scopes can be proven."""
    docs = {d["id"]: d for d in s["docs"]}
    recovered = []
    for d in docs.values():
        prev = docs.get(d.get("previous"))
        if not d["active"] or not prev or prev["active"] or prev.get("duplicateOf"):
            continue
        pending = [t for t in s["queue"] if t["doc"] == prev["id"]]
        if not pending:
            continue

        def scope(doc):
            return (
                doc["bank"],
                doc["key"],
                doc["kind"],
                doc.get("start") or "",
                doc.get("end") or "",
                fp.context(doc.get("plan"), doc.get("profile")),
            )

        if scope(d) != scope(prev) or not d.get("queued") or d.get("pendingPages"):
            raise ValueError("Различаются параметры обработки редакций")
        old, content = store.pages(prev), store.pages(d)
        diff = fp.delta(
            fp.manifest(store.ROOT, prev, old),
            fp.manifest(store.ROOT, d, content),
            old,
            content,
        )
        if diff["changed"] != d["changed"] or diff["ranges"] or d.get("ranges"):
            raise ValueError(
                "Невозможно однозначно восстановить последовательность разбора"
            )
        current = [
            part
            for t in s["queue"]
            if t["doc"] == d["id"]
            for part in batches.expand(t)
        ]
        s["queue"] = [t for t in s["queue"] if t["doc"] != d["id"]]
        before = list(extraction.chunks(d))
        count = len(d["rows"])
        fp.carry(prev, d, diff, content, store.uid)
        extraction.transfer(s, prev, d, diff)
        after = list(extraction.chunks(d))
        indices = [i for i, (c, _) in enumerate(after) if next(iter(c)) in d["changed"]]
        if [after[i] for i in indices] != before or len(
            d.get("transferred", [])
        ) != len(after) - len(before):
            raise ValueError("Границы заданий изменились")
        s["queue"].extend(dict(t, index=indices[t["index"]]) for t in current)
        d.update(
            reusedPages=len(diff["reuse"]),
            changeType="content",
            removed=diff["removed"],
        )
        recovered.append(
            dict(
                doc=d["id"],
                previous=prev["id"],
                rows=len(d["rows"]) - count,
                tasks=sum(t["loc"] in diff["reuse"].values() for t in pending),
                retired=sum(t["loc"] not in diff["reuse"].values() for t in pending),
            )
        )
    return recovered


def stats(s):
    active = [d for d in s["docs"] if d["active"]]
    return dict(
        documents=len(active),
        files=len({d["hash"] for d in active}),
        queue=len(s["queue"]),
        review=sum(
            not r["approved"] and r.get("status") != "rejected"
            for d in active
            for r in d["rows"]
        ),
        verified=len(store.active_rows(s)),
        rules=len(list(knowledge.rulebook(s))),
        prices=len(list(knowledge.costs(s))),
    )


def migrate(s):
    if any(j["status"] in {"running", "queued"} for j in s["jobs"]):
        raise RuntimeError("Идёт сбор данных")
    start = stats(s)

    def protection():
        return (
            sorted(
                (r["id"], terms.signature(r), fp.rule(r)) for r in store.active_rows(s)
            ),
            sorted(
                (knowledge.identity(r), r["total"], str(r["costs"]))
                for r in knowledge.costs(s)
            ),
            sorted(
                (r["bank"], r["plan"], r["service"], r["rule"])
                for r in knowledge.rulebook(s)
            ),
        )

    before = protection()
    groups = defaultdict(list)
    checked = {}
    for d in s["docs"]:
        text_id = d.get("textKey", d["hash"])
        if text_id not in checked:
            blob = (store.ROOT / "files" / (d["hash"] + "." + d["kind"])).read_bytes()
            if hashlib.sha256(blob).hexdigest() != d["hash"]:
                raise ValueError("Повреждён оригинал")
            checked[text_id] = fp.manifest(store.ROOT, d, store.pages(d), blob)
        fp.describe(d, checked[text_id])
        if d["active"]:
            groups[scope(d)].append(d)
    merged = []
    for group in groups.values():
        primary = max(
            group,
            key=lambda d: (
                "/active/" in d["url"],
                sum(r["approved"] for r in d["rows"]),
                len(d["rows"]),
            ),
        )
        if len(group) > 1:
            merge_queue(s, group, primary)
            primary["incomplete"] = sorted(
                {loc for d in group for loc in d.get("incomplete", [])}
            )
            primary["queued"] = any(d.get("queued") for d in group)
            for d in group:
                if d is primary:
                    continue
                d.update(active=False, duplicateOf=primary["id"])
                primary.setdefault("origins", []).append(
                    dict(url=d["url"], key=d["key"], title=d["title"], id=d["id"])
                )
                merged.append([d["id"], primary["id"]])
        merge_rows(primary, [dict(r) for d in group for r in d["rows"]])
    recovered = recover_versions(s)
    batches.optimize(
        s, {d["id"] for d in s["docs"] if d["active"] and d["kind"] in ("xlsx", "xls")}
    )
    active = {d["id"] for d in s["docs"] if d["active"]}
    if any(t["doc"] not in active for t in s["queue"]):
        raise ValueError("Остались задания без активного сборника")
    # Index only evidence-backed mappings, never use a fuzzy match as an approval.
    mappings = defaultdict(set)
    for r in store.active_rows(s):
        if r["service"] != "other" and r.get("quote"):
            mappings[terms.mapping_key(r["bank"], r)].add(r["service"])
    for k, v in mappings.items():
        if len(v) == 1:
            s["aliases"].setdefault(k, next(iter(v)))
    if before != protection():
        raise ValueError("Изменились подтверждённые ставки или расчёты")
    after = stats(s)
    report = dict(
        before=start,
        after=after,
        merged=merged,
        recovered=recovered,
        checkedFiles=len(checked),
        mappings=len(s["aliases"]),
    )
    if not s.get("consolidation") or merged:
        s["consolidation"] = dict(report, date=store.now())
    if recovered:
        s.setdefault("recoveries", []).extend(recovered)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config.init()
    with store.LOCK:
        state = store.load()
        report = migrate(state)
        if args.apply:
            store.commit(state)
    print(json.dumps(report, ensure_ascii=False, indent=2))
