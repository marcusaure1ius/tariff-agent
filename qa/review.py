"""Replay a local, explicitly provided snapshot. Never writes to the source or connects to PG."""

import argparse
import hashlib
import json
import tempfile
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import db, store, triage
from app.fingerprints import digest


def legacy_filter(doc, row, day):
    """Match the matrix 'all segments, all regions, all directions' at f5794b8."""
    plan = (row.get("plan") or "").strip()
    return bool(
        doc.get("active")
        and plan
        and not triage.NUMERIC_PLAN.fullmatch(plan)
        and (row.get("amount") is not None or row.get("individual") or row.get("tiers"))
        and (row.get("start") or doc["date"][:10]) <= day
        and (not row.get("end") or row["end"] >= day)
    )


def measure(s, day):
    view = triage.summarize(s, day, include_ids=True)
    matrix = triage.summarize(s, day, filter_row=lambda d, r: legacy_filter(d, r, day))
    confirmed = sorted(
        (d["id"], r["id"], digest(r))
        for d in s["docs"]
        for r in d["rows"]
        if r["approved"]
    )
    return dict(
        documents=len(s["docs"]),
        active=sum(d["active"] for d in s["docs"]),
        projected=len(store.active_rows(s, day)),
        confirmed=len(confirmed),
        history=len(s["history"]),
        pending=view["pending"],
        inventory=view["counts"],
        unique=view["unique"],
        errors=view["errors"],
        missing=view["missing"],
        questions=view["total"],
        matrixRows=matrix["pending"],
        matrix=matrix["counts"],
        fingerprint=digest(
            [
                confirmed,
                s["history"],
                view["ids"],
                sorted(q["id"] for q in view["questions"]),
            ]
        ),
    )


def repeat(docs, files):
    count = 0
    for d in docs:
        if not d.get("active"):
            continue
        path = files / (d["hash"] + "." + d["kind"])
        if not path.resolve().is_relative_to(files.resolve()):
            raise ValueError("Файл вне каталога документов")
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != d["hash"]:
            raise ValueError("Контрольная сумма файла не совпадает")
        status = store.ingest(
            d["bank"],
            d["url"] or d["key"],
            content,
            d["title"],
            d.get("plan") or "",
            profile=d.get("profile"),
        )
        if status != "Без изменений":
            raise RuntimeError("Повторная загрузка создала редакцию")
        count += 1
    return count


def workbook(path):
    data = path.read_bytes()
    area = dict(
        source="https://www.bspb.ru/business/settlement-service/tariffs",
        caption="Тарифы Москва",
        region="Москва",
    )
    capture = dict(
        id="offline-qa",
        revision=hashlib.sha256(data).hexdigest(),
        observed=store.now(),
        areaEvidence=area,
    )
    return store.ingest(
        "bspb",
        "https://s3.ru-msk.k2.cloud/bucket-cms-prod/" + path.name,
        data,
        area["caption"],
        profile=dict(region="Москва"),
        capture=capture,
    )


def experiment(snapshot, files, day, pair=()):
    if db.url():
        raise RuntimeError("Повтор допустим только без DATABASE_URL")
    with (
        tempfile.TemporaryDirectory(prefix="radar-replay-") as folder,
        patch.object(store, "ROOT", Path(folder)),
    ):
        source = json.loads(snapshot.read_text())
        state = store.defaults(source)
        with store.LOCK:
            store.commit(state)
        initial = measure(store.load(), day)
        if pair:
            workbook(pair[0])
        baseline = measure(store.load(), day)
        copies = []
        for _ in range(3):
            # Old files are supplied by the analyst. The control workbook stays in the sandbox.
            n = repeat(source["docs"], files)
            if pair:
                if workbook(pair[0]) != "Без изменений":
                    raise RuntimeError("Дублирование контрольной редакции")
                n += 1
            current = measure(store.load(), day)
            if current != baseline:
                raise RuntimeError("Повтор изменил список решений или историю")
            copies.append(dict(loaded=n, **current))
        answer = dict(day=day, initial=initial, baseline=baseline, copies=copies)
        if pair:
            prior = store.load()
            workbook(pair[1])
            final = store.load()
            new = [h for h in final["history"] if h not in prior["history"]]
            tracked = [
                (h["before"], h["amount"], h["start"], h["cell"])
                for h in new
                if h["bank"] == "bspb" and h.get("cell") == "F31"
            ]
            if tracked != [(1.8, 1.9, "2027-01-01", "F31")]:
                raise RuntimeError("Не найдено ожидаемое изменение в F31")
            confirmations = {
                (d["id"], r["id"]): r
                for d in final["docs"]
                for r in d["rows"]
                if r["approved"]
            }
            if not all(
                confirmations.get((d["id"], r["id"])) == r
                for d in prior["docs"]
                for r in d["rows"]
                if r["approved"]
            ):
                raise RuntimeError("Утрачено ранее принятое условие")
            if not all(h in final["history"] for h in prior["history"]):
                raise RuntimeError("Утрачена подтверждённая история")
            answer.update(
                after=measure(final, day), change=tracked, addedEvents=len(new)
            )
        return answer


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("files", type=Path)
    cli.add_argument("--day", type=date.fromisoformat, required=True)
    cli.add_argument(
        "--bspb", nargs=2, type=Path, metavar=("DEC_2026", "JAN_2027"), default=[]
    )
    args = cli.parse_args()
    print(
        json.dumps(
            experiment(args.snapshot, args.files, args.day.isoformat(), args.bspb),
            ensure_ascii=False,
            indent=2,
        )
    )
