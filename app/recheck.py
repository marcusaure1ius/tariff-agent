"""Re-evaluate registered captures with a new reader. No network calls or new editions."""

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict

from psycopg.conninfo import conninfo_to_dict

from . import (
    batches,
    city_packages,
    db,
    documents,
    ocr,
    reading,
    store,
    terms,
    verification,
)
from . import fingerprints as fp

READ = (
    "docs",
    "sources",
    "rulings",
    "history",
    "notifications",
    "audit",
    "aliases",
    "queue",
    "checks",
    "official_pages",
)
WRITE = ("docs", "history", "notifications", "audit", "aliases", "queue")


def snapshot(state):
    # Do not encode the whole database a second time for the concurrency check.
    return fp.digest(
        [[fp.digest(d) for d in state["docs"]], *[state.get(k) for k in READ[1:]]]
    )


def save_previous(doc):
    """Retain the previous extraction independently of the immutable source."""
    folder = store.ROOT / "reader-archive"
    folder.mkdir(parents=True, exist_ok=True)
    data = json.dumps(doc, ensure_ascii=False).encode()
    digest = hashlib.sha256(data).hexdigest()
    path = folder / (digest + ".json")
    if not path.exists():
        tmp = folder / store.uid()
        tmp.write_bytes(data)
        tmp.replace(path)
    return digest


def protected_pages(doc):
    locked = set()
    for row in doc["rows"]:
        if not protected(row):
            continue
        locked.add(row["loc"])
        for key in ("context", "footnotes", "supplements"):
            locked.update(v["loc"] for v in row.get(key, []) if v.get("loc"))
    return locked


def reread(doc, *, pending_only=False):
    sha = doc["hash"]
    if doc["kind"] not in ("pdf", "xlsx", "xls", "txt", "docx"):
        raise ValueError("Неизвестный формат файла")
    raw = (store.ROOT / "files" / (sha + "." + doc["kind"])).read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("Файл отличается от сохранённой редакции")
    pages = store.pages(doc)
    if doc["kind"] == "txt":
        if len(pages) != 1 or next(iter(pages.values())) != raw.decode().replace(
            "\0", ""
        ):
            raise ValueError("Исходная таблица отличается от сохранённой")
        return pages, {}, {}
    scans = dict(doc.get("ocr") or {})
    # The capture's byte digest was checked above. Prefer the indexed text for
    # the same file, down to the exact page, to preserve existing references.
    if not fp.matches_manifest(store.ROOT, doc, pages):
        kind, original = documents.read_file(raw)
        if kind != doc["kind"] or list(pages) != list(original):
            raise ValueError("Разметка отличается от исходного файла")
        if any(
            text.replace("\0", "") != pages[loc]
            and scans.get(loc, {}).get("status") != "read"
            for loc, text in original.items()
        ):
            raise ValueError("Текст отличается от оригинала")
    changed = {}
    if doc["kind"] == "pdf":
        locked = protected_pages(doc)
        if pending_only:
            pending = ocr.outstanding(scans)
            # Attempt never-processed pages first. A failing cover must not
            # consume the per-pass budget ahead of the rest of the book.
            deferred = {k for k, v in pending.items() if v == "deferred"} - locked
            locked.update(set(pages) - (deferred or set(pending)))
        else:
            locked.update(k for k, v in scans.items() if v["status"] == "read")
            locked.update(
                k for k, v in pages.items() if v.strip() and not ocr.broken_layer(v)
            )
        draft = dict(pages)
        attempted = ocr.recognize(raw, draft, skip=locked)
        for loc, info in attempted.items():
            if loc in locked:
                raise ValueError(
                    "Закреплённая страница не подлежит повторному распознаванию"
                )
            scans[loc] = info
            if info["status"] == "read":
                changed[loc] = draft[loc]
        if pending_only:
            for loc in set(pending) - locked - set(attempted):
                scans.pop(loc)
        pages.update(changed)
    return pages, scans, changed


def resume_ocr(doc, capture):
    """Finish a previously captured PDF without inventing a bank revision or price."""
    from .sources import placement_only

    prior = fp.digest(doc)
    pages, scans, changed = reread(doc, pending_only=True)
    fresh = []
    if changed and not placement_only(doc) and not doc.get("referenceOnly"):
        bank, plan = doc["bank"], doc.get("plan", "")
        fresh = [
            row
            for row in reading.enrich(
                bank,
                pages,
                documents.extract(bank, pages, plan),
                plan,
                scans,
                doc.get("profile"),
            )
            if row["loc"] in changed
        ]
        # Specialized table readers can add their rows after normal OCR tagging.
        for row in fresh:
            row.update(
                method="ocr",
                ocr=scans[row["loc"]],
                approved=False,
                needsContext="Проверьте число по изображению скана",
            )
    with store.LOCK:
        live = store.load("docs", "queue", "audit", "aliases")
        current = next((d for d in live["docs"] if d["id"] == doc["id"]), None)
        if current is None or fp.digest(current) != prior:
            raise ValueError("Карточка документа изменилась во время распознавания")
        if scans != current.get("ocr"):
            archive = save_previous(current)
            current["ocr"] = scans
            if changed:
                batches.remap_ocr(live, current, store.pages(current), pages, changed)
                current["textKey"] = store.save_text(current["hash"], pages)
                fp.describe(current, fp.manifest(store.ROOT, current, pages))
                db.replace_fragments(current["id"], changed)
                # reread() locks all pages cited by previous decisions. Keep
                # unrelated rows, references and task histories intact.
                store.prepare_rows(live, current, fresh)
                current["rows"] = [
                    r for r in current["rows"] if r["loc"] not in changed
                ] + fresh
            live["audit"].append(
                dict(
                    action="ocr_resume",
                    doc=doc["id"],
                    date=store.now(),
                    capture=capture["id"],
                    pages=list(changed),
                    archive=archive,
                    pending=len(ocr.outstanding(scans)),
                )
            )
        current["ocrCheckId"] = capture["id"]
        store.commit(live)
    ocr.report_pending(capture, scans, protected_pages(doc))
    return "Распознавание продолжено" if changed else "Без изменений"


def protected(r):
    return (
        r.get("approved")
        or r.get("status") not in (None, "review")
        or r.get("method", "parser") not in ("parser", "ocr")
        or r.get("reusedFrom")
    )


def evidence(row):
    return row.get("loc"), fp.norm(row.get("quote", "")), row.get("cell")


def merge(s, d, fresh):
    # Treat an analyst's rejection as binding even if this reader chose another label.
    retained = [r for r in d["rows"] if protected(r)]
    fixed = {fp.row_key(r) for r in retained}
    prior_cells = {
        (
            r["loc"],
            r.get("service"),
            r.get("plan", "").split(" · ")[0],
            r.get("region") or "",
        )
        for r in retained
        if r.get("plan")
    }
    rejected = {evidence(r) for r in retained if r.get("status") == "rejected"}
    old = defaultdict(list)
    for row in d["rows"]:
        if not protected(row):
            old[fp.row_key(row)].append(row["id"])
    store.prepare_rows(s, d, fresh)
    selected = []
    for row in fresh:
        key = fp.row_key(row)
        if row.get("readerRule") in (
            city_packages.METHOD,
            *(m.METHOD for m in verification.WORKBOOKS.values()),
        ):
            cell = (row["loc"], row["service"], row["plan"])
            if any(
                (*cell, area) in prior_cells for area in ("", "Россия", row["region"])
            ):
                continue
        if key in fixed or evidence(row) in rejected:
            continue
        if old[key]:
            row["id"] = old[key].pop()
        selected.append(row)
    d["rows"] = retained + selected
    return selected


def run(apply=False, *, bank=None, limit=None):
    from .sources import placement_only

    if apply and (
        os.getenv("RADAR_ENV") != "test"
        or (
            db.url()
            and conninfo_to_dict(db.url()).get("dbname")
            not in ("radar_test", "radar_ci")
        )
    ):
        raise RuntimeError("Запись разрешена только в изолированном тестовом контуре")
    state = store.load()
    if apply and any(j["status"] in ("running", "queued") for j in state["jobs"]):
        raise RuntimeError("Дождитесь завершения сбора")
    before = snapshot(state)
    summary = Counter()
    tables = set()
    jobs = len(state["queue"])
    errors = []
    index = {}
    for d in reversed(state["docs"]):
        if (
            (bank and d["bank"] != bank)
            or d.get("kind") == "zip"
            or placement_only(d)
            or not d.get("capture")
            or d.get("reader") == store.reader_for(d["bank"])
        ):
            continue
        if limit is not None and summary["checked"] >= limit:
            break
        summary["checked"] += 1
        try:
            pages, scans, changed = reread(d)
            plan = d.get("plan", "")
            fresh = reading.enrich(
                d["bank"],
                pages,
                documents.extract(d["bank"], pages, plan),
                plan,
                scans,
                d.get("profile"),
            )
        except (OSError, RuntimeError, ValueError, KeyError, IndexError) as exc:
            errors.append(dict(doc=d["id"], bank=d["bank"], reason=type(exc).__name__))
            continue
        prior = save_previous(d) if apply else None
        previous = d.get("reader", "legacy")
        original = len(d["rows"])
        known = {r["id"] for r in d["rows"]}
        # An older reader may have missed a native date on the cover. Never
        # change existing decisions, OCR text or an explicit date on replay.
        if not d.get("start") and not any(protected(r) for r in d["rows"]):
            header = list(pages)[:2]
            day = terms.effective("\n".join(pages[k] for k in header))
            if (
                day
                and not any(scans.get(k, {}).get("status") == "read" for k in header)
                and any(
                    terms.effective(line) == day
                    for k in header
                    for line in pages[k].splitlines()
                )
            ):
                d["start"] = day
                summary["dates"] += 1
        selected = merge(state, d, fresh)
        d.update(reader=store.reader_for(d["bank"]), ocr=scans)
        if d["kind"] in ("xlsx", "xls"):
            tables.add(d["id"])
        if changed:
            batches.remap_ocr(state, d, store.pages(d), pages, changed)
        if changed and apply:
            d["textKey"] = store.save_text(d["hash"], pages)
            fp.describe(d, fp.manifest(store.ROOT, d, pages))
            index[d["id"]] = changed
        auto = verification.approve_verified(state, d, pages, selected)
        ids = {r["id"] for r in d["rows"]}
        delta = dict(
            added=len(ids - known),
            replaced=len(known - ids),
            kept=len(ids & known),
            initial=original,
            final=len(d["rows"]),
            auto=auto,
            ocr=len(changed),
        )
        summary.update(delta)
        state["audit"].append(
            dict(
                action="reread",
                doc=d["id"],
                date=store.now(),
                reader=d["reader"],
                previous=previous,
                archive=prior,
                **delta,
            )
        )
    if tables:
        batches.optimize(state, tables)
    summary.update(previousQueue=jobs, queue=len(state["queue"]))
    if apply and summary["checked"] and not errors:
        with store.LOCK:
            live = store.load()
            if before != snapshot(live) or any(
                j["status"] in ("running", "queued") for j in live["jobs"]
            ):
                raise RuntimeError(
                    "Данные изменились во время разбора. Повторите после завершения работы."
                )
            for key in WRITE:
                if key in state:
                    live[key] = state[key]
            for doc_id, changed in index.items():
                db.replace_fragments(doc_id, changed)
            store.commit(live)
    return dict(
        mode="apply" if apply else "preview",
        reader=store.reader_for(bank),
        **summary,
        errors=errors,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--apply", action="store_true")
    p.add_argument("--bank")
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    result = run(args.apply, bank=args.bank, limit=args.limit)
    print(json.dumps(result, ensure_ascii=False))
    if result["errors"]:
        raise SystemExit(1)
