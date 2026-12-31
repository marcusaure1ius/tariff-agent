import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import archive_reference, db, ocr, reading, resolution, terms, word
from . import fingerprints as fp
from .documents import SERVICES, extract, read_file
from .sources import SUPPORT, placement_only, placement_topics

ROOT = Path(os.getenv("TARIFF_DATA", "data"))
TZ = ZoneInfo("Europe/Moscow")
LOCK = db.LOCK
READER = "reader-7"


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def uid():
    return uuid4().hex


def defaults(s):
    for k in (
        "docs",
        "news",
        "history",
        "sources",
        "products",
        "jobs",
        "digests",
        "audit",
        "check_history",
        "events",
        "queue",
    ):
        s.setdefault(k, [])
    for k in ("checks", "preferences", "aliases", "custom_services"):
        s.setdefault(k, {})
    from .cadence import DEFAULT

    if "schedule" not in s:
        s["schedule"] = dict(
            time=DEFAULT[0],
            times=list(DEFAULT),
            publish="09:00",
            last="",
            days=list(range(7)),
        )
    config = s["schedule"]
    if (
        "times" not in config
        and not config.get("custom")
        and config.get("time") == DEFAULT[0]
        and config.get("publish", "09:00") == "09:00"
    ):
        config["times"] = list(DEFAULT)
    config.setdefault("publish", "09:00")
    config.setdefault("last", "")
    return s


def load(*collections):
    """Read/update the named PG collections only. The file fallback always commits a whole snapshot."""
    data = defaults(LOCK.read(*collections))
    if db.url() and collections:
        return {key: data[key] for key in collections if key in data}
    return data


def commit(s):
    LOCK.write(s)


def pages(d):
    return json.loads(
        (ROOT / "files" / (d.get("textKey", d["hash"]) + ".json")).read_text()
    )


def save_text(sha, content):
    """Keep the first text layer immutable, including when a later OCR run reads more."""
    folder = ROOT / "files"
    data = json.dumps(content, ensure_ascii=False).encode()
    key = sha
    base = folder / f"{sha}.json"
    if base.exists() and list(json.loads(base.read_bytes()).items()) != list(
        content.items()
    ):
        key += "." + hashlib.sha256(data).hexdigest()
    target = folder / f"{key}.json"
    if not target.exists():
        tmp = folder / uid()
        tmp.write_bytes(data)
        tmp.replace(target)
    return key


def initialize():
    db.initialize()
    with LOCK:
        # On an initialized database only the schedule can need defaults.
        # Leave documents, users, queues and monitoring history in PostgreSQL.
        meta = LOCK.read("version", "custom_services", "schedule") if db.url() else {}
        if meta.get("version"):
            existing = LOCK.collections()
            current = defaults(meta)
            SERVICES.update(current["custom_services"])
            commit(
                {
                    k: v
                    for k, v in current.items()
                    if k == "schedule" or k not in existing
                }
            )
        else:
            _initialize_data()
    from . import polza

    polza.bootstrap()


def _initialize_data():
    """Initial import, file storage and unversioned data still need the full state."""
    raw = LOCK.read()
    if db.url() and not raw:
        raw = db.local_read(ROOT)
    s = defaults(raw)
    if not s.get("version"):
        if s["schedule"].get("days") == []:
            s["schedule"].update(time="06:00", days=list(range(7)))
        s["schedule"].setdefault("publish", "09:00")
        for d in s["docs"]:
            text = pages(d)
            d["start"] = terms.effective("\n".join(list(text.values())[:2]))
            for r in d["rows"]:
                terms.prepare(r, d)
                if d["bank"] == "ozon" and "юридического лица" in r["quote"]:
                    r["segment"] = "ЮЛ"
                if "Москва" in r["plan"]:
                    r["region"] = "Москва"
            db.index(d["id"], text)
        s["version"] = 2
    SERVICES.update(s["custom_services"])
    commit(s)


def source_key(url):
    return re.sub(r"/update-\d{8}/?$", "/", url)


def active_rows(state, day=None, *, region="", segment=""):
    return resolution.view(state, day or now()[:10], region, segment)[0]


def remember(s, d, r, auto=False):
    if not resolution.source_type(d):
        raise ValueError("Новость или справочная страница не подтверждает тариф")
    key = resolution.scope(d["bank"], r)
    if any(
        a["approved"]
        and resolution.scope(d["bank"], a) == key
        and a.get("start") == r.get("start")
        for a in d["rows"]
    ):
        raise ValueError("Ставка уже подтверждена")
    prior = None
    if resolution.source_type(d) == "upload":
        prior = resolution.decide(
            resolution.groups(s, key).get(key, []), r.get("start") or now()[:10]
        )[0]
    r.update(approved=True, status="approved", auto=auto, verified=now())
    s["aliases"][terms.mapping_key(d["bank"], r)] = r["service"]
    changes = resolution.refresh_history(s, d["bank"], r, prior_upload=prior)
    resolution.notify(s, changes)
    s["audit"].append(
        dict(
            row=r["id"],
            doc=d["id"],
            action="auto" if auto else "approve",
            date=now(),
            service=r["service"],
        )
    )


def reader_for(bank):
    # Only the reviewed regional PDF reader changed in this edition.
    return READER + "-raif-2" if bank == "raif" else READER


def prepare_rows(s, d, rows):
    bank = d["bank"]
    capture = d.get("capture")
    profile = d.get("profile")
    for row in rows:
        row.update(id=uid(), **{k: v for k, v in (profile or {}).items() if v})
        if not row.get("start"):
            row["start"] = d["start"]
        if capture and (proof := capture.get("areaEvidence")):
            row.setdefault("context", []).append(
                dict(
                    field="region",
                    loc="Раздел тарифов банка",
                    quote=proof["caption"],
                    source=proof["source"],
                )
            )
        terms.prepare(row, d)
        label = terms.mapped(s, bank, row)
        if label and label in SERVICES:
            row.update(service=label, matched="Подтверждённое соответствие")


def ingest(bank, url, blob, title, plan="", *, text=None, profile=None, capture=None):
    sha = hashlib.sha256(blob).hexdigest()
    series = source_key(url)
    check_pack = (
        capture is not None
        and text is None
        and archive_reference.candidate(bank, url, blob)
    )
    attachment = None

    scope = fp.context(plan, profile)
    audience = fp.audience(plan, profile)

    def previous(s):
        return next(
            (
                d
                for d in s["docs"]
                if d["active"]
                and d["bank"] == bank
                and d["key"] == series
                and fp.audience(d.get("plan"), d.get("profile")) == audience
            ),
            None,
        )

    def already_known(s, prev):
        # A redirect, mirror or repeated upload is not a new edition.
        match = next(
            (
                d
                for d in ([prev] if prev else s["docs"])
                if d["active"]
                # Identical bytes do not turn a local import into evidence of a
                # bank publication. Read the first captured copy independently.
                and (not capture or d.get("capture"))
                and d["bank"] == bank
                and d["hash"] == sha
                and fp.context(d.get("plan"), d.get("profile")) == scope
            ),
            None,
        )
        if match is None:
            # A dated archival link can remain on the site after /active/ advances.
            return series != url and any(
                not d["active"]
                and d["bank"] == bank
                and d["hash"] == sha
                and fp.context(d.get("plan"), d.get("profile")) == scope
                and any(o["url"] == url for o in [d, *d.get("origins", [])])
                for d in s["docs"]
            )
        ocr.report_pending(capture, match.get("ocr"))
        if check_pack and match.get("attachments"):
            # A repeated digest is still an incomplete read. Never copy the
            # previous receipt over the current capture's id, scope or timestamp.
            for name in ("parseFailure", "bundleNote"):
                if value := (match.get("capture") or {}).get(name):
                    capture[name] = value
        public = url if url.startswith("https://") else ""
        if (match["key"], match["url"]) != (series, public) and not any(
            (o["key"], o["url"]) == (series, public) for o in match.get("origins", [])
        ):
            match.setdefault("origins", []).append(
                dict(key=series, url=public, title=title[:220])
            )
            commit(s)
        return True

    with LOCK:
        if db.url() and not check_pack:
            for (
                digest,
                stored,
                variant,
                fields,
                observed,
                prior_scans,
            ) in db.edition_headers(bank, series):
                if fp.audience(variant, fields) != audience:
                    continue
                if (
                    digest == sha
                    and (not capture or observed and not ocr.outstanding(prior_scans))
                    and fp.context(variant, fields) == scope
                    and stored == (url if url.startswith("https://") else "")
                ):
                    return "Без изменений"
                break
        s = load("docs")
        prev = previous(s)
        if already_known(s, prev):
            if not (
                capture
                and capture.get("pendingOcr")
                and capture.get("id")
                and prev
                and prev.get("kind") == "pdf"
                and prev.get("url") == url
                and prev["hash"] == sha
                and prev.get("capture")
                and capture["id"]
                not in (prev["capture"].get("id"), prev.get("ocrCheckId"))
            ):
                return "Без изменений"
        else:
            prev = None
    del s
    if prev:
        # Recognition must not hold the transaction during a long scan.
        from .recheck import resume_ocr

        return resume_ocr(prev, capture)
    try:
        kind, content = ("txt", text) if text is not None else read_file(blob)
    except word.DocumentBundle:
        attachment = (
            archive_reference.reference(bank, url, blob) if check_pack else None
        )
        if not attachment or attachment.digest != sha:
            raise
        kind, content = "zip", attachment.text
        capture["bundleNote"] = attachment.note
        if attachment.partial:
            capture["parseFailure"] = "DocumentBundle"
    content = {k: v.replace("\x00", "") for k, v in content.items()}
    scans = ocr.recognize(blob, content) if kind == "pdf" else {}
    if kind == "pdf" and not any(value.strip() for value in content.values()):
        raise ocr.UnreadablePDF(scans)
    placements = placement_only(dict(bank=bank, url=url))
    rows = (
        []
        if placements or kind == "zip"
        else reading.enrich(
            bank, content, extract(bank, content, plan), plan, scans, profile
        )
    )
    folder = ROOT / "files"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{sha}.{kind}"
    if not target.exists():
        tmp = folder / uid()
        tmp.write_bytes(blob)
        tmp.replace(target)
    with LOCK:
        key = save_text(sha, content)
    index = fp.manifest(ROOT, dict(hash=sha, kind=kind, textKey=key), content, blob)
    with LOCK:
        names = [
            "docs",
            "sources",
            "audit",
            "history",
            "aliases",
            "rulings",
            "notifications",
            "document_events",
            "custom_services",
        ]
        # An existing revision may have in-flight work to transfer.
        s = load(*names)
        prev = previous(s)
        if attachment and prev and not prev.get("referenceOnly"):
            # An attachment cannot retire a previously priced standalone edition.
            raise word.DocumentBundle("Нужен отдельный документ")
        if prev and "queue" not in s:
            s.update(load("queue"))
        if already_known(s, prev):
            return "Без изменений"
        d = dict(
            id=uid(),
            key=series,
            bank=bank,
            hash=sha,
            textKey=key,
            reader=reader_for(bank),
            kind=kind,
            title=title[:220],
            url=url if url.startswith("https://") else "",
            date=capture["observed"] if capture else now(),
            rows=rows,
            active=True,
            previous=None,
            changed=[],
            start=""
            if kind == "zip"
            else terms.effective("\n".join(list(content.values())[:2])),
            profile=profile or {},
            plan=plan,
            ocr=scans,
        )
        if attachment:
            d["attachments"] = attachment.summary
        if placements:
            d["directions"] = list(placement_topics(bank, url))
        if capture:
            d["capture"] = capture
        # A mirror may start returning its own series. Retain the old address as provenance only.
        for item in s["docs"]:
            if (
                item["active"]
                and item["bank"] == bank
                and item["hash"] != sha
                and fp.audience(item.get("plan"), item.get("profile")) == audience
            ):
                for origin in item.get("origins", []):
                    if (origin["key"], origin["url"]) == (series, d["url"]):
                        origin["detached"] = True
        if kind == "zip" or (bank in SUPPORT and url == SUPPORT[bank][0]):
            d["referenceOnly"] = True
        fp.describe(d, index)
        d["changeType"] = "initial"
        first_receipt = bool(
            capture
            and prev
            and not prev.get("capture")
            and prev["hash"] == sha
            and scope == fp.context(prev.get("plan"), prev.get("profile"))
        )
        if prev:
            prev["active"] = False
            d["previous"] = prev["id"]
            old = pages(prev)
            diff = fp.delta(fp.manifest(ROOT, prev, old), index, old, content)
            shared_change = diff["sensitive"] or bool(diff["changedSheets"])
            if (
                scope != fp.context(prev.get("plan"), prev.get("profile"))
                or d["start"] != (prev.get("start") or "")
                or prev["kind"] != kind
            ):
                diff.update(changed=list(content), reuse={}, ranges={}, sensitive=True)
            d["changeType"] = (
                "context"
                if diff["sensitive"]
                else (
                    "layout"
                    if prev.get("contentHash") == index["content"]
                    else "content"
                )
            )
            d.update(
                changed=diff["changed"],
                removed=diff["removed"],
                ranges=diff["ranges"],
                reusedPages=len(diff["reuse"]),
                sensitive=diff["sensitive"] or bool(diff["changedSheets"]),
            )
            # Preserve unfinished work, including split ranges, without reopening finished pages.
            from . import extraction

            if kind == "zip" or placements:
                extraction.park_reference_tasks(s, prev)
            else:
                extraction.transfer(s, prev, d, diff)
        prepare_rows(s, d, rows)
        if prev and not placements and kind != "zip":
            fp.carry(prev, d, diff, content, uid)
        s["docs"].insert(0, d)
        if capture and prev and not first_receipt and d["changeType"] != "layout":
            # Revision activity is distinct from a verified price change.
            event = dict(
                id=d["id"],
                kind="document.revised",
                bank=bank,
                doc=d["id"],
                previous=prev["id"],
                date=d["date"],
                start=d["start"],
                url=d["url"],
                title=d["title"],
                revision=capture["revision"],
            )
            s.setdefault("document_events", []).insert(0, event)
            s.setdefault("notifications", []).insert(
                0,
                dict(
                    id="revision:" + d["id"],
                    event=d["id"],
                    scope="system",
                    date=d["date"],
                    title="Обновлён документ",
                    body=d["title"],
                    bank=bank,
                    url=d["url"],
                    kind="document.revised",
                ),
            )
        if capture:
            from .verification import approve_verified

            approve_verified(s, d, content)
        elif prev and not shared_change:
            groups = resolution.groups(s)
            counts = Counter(terms.signature(r) for r in rows)
            for r in rows:
                if not r.get("start") or r.get("needsContext"):
                    continue
                prior = groups.get(resolution.scope(bank, r), [])
                old = resolution.decide(prior, r["start"], s.get("rulings"))[0]
                if (
                    r.get("status") != "rejected"
                    and not r.get("reusedFrom")
                    and old
                    and old["doc"] == prev["id"]
                    and terms.automatic(old, r)
                    and counts[terms.signature(r)] == 1
                ):
                    remember(s, d, r, True)
        db.index(d["id"], content)
        commit(s)
    ocr.report_pending(capture, scans)
    if first_receipt:
        return "Первая автоматическая проверка"
    return "Новая версия" if prev else "Загружен сборник"


def approve(doc_id, row_id, fields):
    with LOCK:
        s = load()
        d = next(x for x in s["docs"] if x["id"] == doc_id and x["active"])
        if d.get("kind") == "zip":
            raise ValueError("Выберите отдельное издание из архива")
        if placement_only(d):
            raise ValueError("Условия накоплений нельзя подтвердить как комиссию РКО")
        if row_id:
            r = next(
                x
                for x in d["rows"]
                if x["id"] == row_id
                and not x["approved"]
                and x.get("status") != "rejected"
            )
        else:
            text = pages(d)
            if fields["loc"] not in text or fields["quote"] not in text[fields["loc"]]:
                raise ValueError("Укажите строку из документа")
            r = dict(
                id=uid(),
                quote=fields["quote"],
                loc=fields["loc"],
                approved=False,
                method="manual",
            )
            d["rows"].append(r)
        if fields.get("action") == "reject":
            r.update(status="rejected", reason=fields.get("note", ""))
            s["audit"].append(dict(row=row_id, doc=doc_id, date=now(), action="reject"))
            commit(s)
            return
        for k in (
            "service",
            "amount",
            "plan",
            "note",
            *terms.PROFILE,
            *terms.RULES,
            "start",
            "end",
            "clause",
            "category",
            "published",
        ):
            if k in fields:
                r[k] = fields[k]
        terms.prepare(r, d)
        if r.get("end") and r["end"] < r["start"]:
            raise ValueError("Неверные даты действия")
        if r.get("individual"):
            r["amount"] = None
        if not terms.verified_numbers(r, reading.evidence_text(r)):
            raise ValueError("Все числовые значения должны присутствовать в цитате")
        if r["amount"] is None and not r["individual"] and not r.get("tiers"):
            raise ValueError("Укажите ставку или структуру комиссии")
        remember(s, d, r)
        commit(s)
