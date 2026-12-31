"""Bounded inspection of consecutive public PDFs. This never creates a price."""

import hashlib
import re
from difflib import SequenceMatcher

from . import fingerprints, observations, resolution, store
from .capture_contract import identity
from .documents import MAX_BYTES

MAX_PAGES = 12
MAX_BLOCKS = 4
TEXT_LIMIT = 6_000_000
LOCATION = re.compile(r"Стр\. ([1-9]\d{0,4})")


def require(value):
    if not value:
        raise ValueError("Проверьте исходные файлы редакций")


def read(doc):
    """Match the immutable file, the processor receipt and the saved text manifest."""
    sha = doc["hash"]
    key = doc.get("textKey", sha)
    profile = doc.get("profile") or {}
    proof = doc["capture"]
    require(
        doc["kind"] == "pdf"
        and not any(
            doc.get(k)
            for k in ("duplicateOf", "referenceOnly", "ocr", "clipped", "detached")
        )
        and resolution.source_type(doc) == "book"
        and re.fullmatch("[a-f0-9]{32}", doc["id"])
        and re.fullmatch("[a-f0-9]{64}", sha)
        and re.fullmatch(sha + r"(?:\.[a-f0-9]{64})?", key)
        and doc["url"].startswith("https://")
        and not proof.get("parseFailure")
        and proof["observed"] == doc["date"]
        and proof["revision"]
        == identity(
            "revision.v1",
            doc["bank"],
            doc["url"],
            profile.get("region") or "",
            profile.get("segment") or "",
            sha,
        )
    )
    file = store.ROOT / "files" / (sha + ".pdf")
    text = file.with_name(key + ".json")
    meta = fingerprints.manifest_path(store.ROOT, doc)
    for p, limit in ((file, MAX_BYTES), (text, TEXT_LIMIT), (meta, TEXT_LIMIT)):
        require(
            p.resolve() == p.absolute()
            and p.is_file()
            and 0 < p.stat().st_size <= limit
        )
    with file.open("rb") as handle:
        require(hashlib.file_digest(handle, "sha256").hexdigest() == sha)
    pages = store.pages(doc)
    require(
        isinstance(pages, dict)
        and 0 < len(pages) <= 1200
        and all(LOCATION.fullmatch(k) and isinstance(v, str) for k, v in pages.items())
    )
    require(fingerprints.matches_manifest(store.ROOT, doc, pages))
    return pages


def excerpt(lines):
    # Preserve exact amounts and strings, explicitly mark any omitted lines.
    parts = []
    size = 0
    for line in lines[:8]:
        if len(line) > 350 or size + len(line) > 760:
            break
        parts.append(line)
        size += len(line) + 1
    return {"text": "\n".join(parts), "truncated": len(parts) < len(lines)}


def compare_page(left, right):
    a, b = left.splitlines(), right.splitlines()
    if max(len(a), len(b)) > 350 or max(len(left), len(right)) > 24000:
        return None
    # Within one physical page only. Never align columns across pages or
    # present two unrelated rows as a change in a verified price.
    groups = []
    for op, i, j, u, v in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        # Repeated PDF columns often wrap the same suffix on its own line.
        # Preserve that text and all repeated amounts in a single excerpt.
        if groups and op == "replace":
            x, y, lft, rgt = groups[-1]
            if (
                x < y
                and lft < rgt
                and i - y == u - rgt == 1
                and max(j - x, v - lft) <= 8
            ):
                groups[-1] = (x, j, lft, v)
                continue
        groups.append((i, j, u, v))
    blocks = []
    for i, j, u, v in groups[:MAX_BLOCKS]:
        if (
            i < j < len(a)
            and u < v < len(b)
            and a[j] == b[v]
            and a[j][:1].islower()
            and max(j - i, v - u) < 8
        ):
            j += 1
            v += 1
        prefix = []
        for k in range(1, min(i, u, 4) + 1):
            if a[i - k] != b[u - k]:
                break
            prefix.insert(0, a[i - k])
        hint = excerpt(prefix)
        blocks.append(
            dict(
                context=hint["text"] if not hint["truncated"] else "",
                before=excerpt(a[i:j]),
                after=excerpt(b[u:v]),
            )
        )
    return dict(blocks=blocks, more=len(groups) > MAX_BLOCKS)


def preview(doc, docs):
    if (
        not doc.get("previous")
        or doc.get("kind") != "pdf"
        or doc.get("changeType") == "layout"
    ):
        return None
    try:
        (old,) = [d for d in docs if d["id"] == doc["previous"]]
        require(
            old["bank"] == doc["bank"]
            and old["url"] == doc["url"]
            and old["key"] == doc["key"] == store.source_key(doc["url"])
            and old["hash"] != doc["hash"]
            and old["id"] != doc["id"]
            and not old.get("active")
            and fingerprints.audience(old.get("plan"), old.get("profile"))
            == fingerprints.audience(doc.get("plan"), doc.get("profile"))
            and observations.instant(old["date"]) <= observations.instant(doc["date"])
        )
        a, b = read(old), read(doc)
        changed = [k for k in a.keys() | b.keys() if a.get(k) != b.get(k)]
        # Keep document order for navigation through insertions and deletions.
        changed.sort(key=lambda k: int(LOCATION.fullmatch(k)[1]))
        pages = []
        for loc in changed[:MAX_PAGES]:
            view = compare_page(a.get(loc, ""), b.get(loc, ""))
            pages.append(
                dict(
                    loc=loc,
                    left=loc in a,
                    right=loc in b,
                    blocks=(view or {}).get("blocks", []),
                    more=not view or view["more"],
                )
            )
        return dict(
            previous=old["id"],
            current=doc["id"],
            previousAt=old["date"],
            currentAt=doc["date"],
            total=len(changed),
            pages=pages,
        )
    except (
        KeyError,
        TypeError,
        ValueError,
        OSError,
        OverflowError,
        RuntimeError,
        IndexError,
        AttributeError,
    ):
        return None
