"""Conservative document, section and tariff identities. No network operations."""

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pypdfium2 as pdf

from . import terms
from .documents import PDF_LOCK, clean

VERSION = 1
CLAUSE = re.compile(
    r"(?m)^[ \t]*(\d{1,3}(?:\.\d{1,3}){1,5})\.?(?=[ \t]+[А-Яа-яA-Za-z])"
)
# A global footnote or change of applicability invalidates local comparisons.
SHARED = re.compile(
    r"примечани|сноск|\*|общие условия|порядок применения|распространяется на|вступает в силу|действует с|исключени|согласно п|при условии|если |кроме |см\. п|\bлимит общий|общий лимит",
    re.I,
)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def norm(text):
    return clean(unicodedata.normalize("NFC", text))


def context(plan, profile):
    return [
        plan or "",
        {k: v for k, v in (profile or {}).items() if v not in (None, "")},
    ]


def normalized(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (float, int)):
        return {"number": format(Decimal(str(v)).normalize(), "f")}
    if isinstance(v, str):
        return norm(v)
    if isinstance(v, list):
        return [normalized(x) for x in v]
    if isinstance(v, dict):
        return {k: normalized(x) for k, x in v.items() if x is not None}
    return v


def rule(r):
    """Economic terms; keep provenance and applicability dates separately."""
    return digest(
        normalized(
            {
                k: r.get(k)
                for k in ("amount", *terms.RULES, "note")
                if r.get(k) is not None
            }
        )
    )


def row_key(r):
    # Only collapse identical evidence in the same context, never two tariff columns.
    return digest(
        [
            terms.signature(r),
            rule(r),
            r.get("loc"),
            norm(r.get("quote", "")),
            r.get("clause", ""),
            r.get("name", ""),
            r.get("start", ""),
            r.get("end", ""),
            r.get("published", ""),
        ]
    )


def sheet(loc):
    return loc.rsplit(" · строка ", 1)[0] if " · строка " in loc else ""


def sections(text):
    matches = list(CLAUSE.finditer(text))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        yield m[1], m.start(), end


def scans(kind, pages, blob):
    if kind != "pdf":
        return {}
    result = {}
    with PDF_LOCK, pdf.PdfDocument(blob) as doc:
        for i, page in enumerate(doc):
            try:
                loc = f"Стр. {i + 1}"
                # Raster content may change while the OCR text remains unchanged.
                if len(pages.get(loc, "")) < 65 or any(
                    o.type == pdf.raw.FPDF_PAGEOBJ_IMAGE for o in page.get_objects()
                ):
                    bitmap = page.render(scale=min(2, 1750 / max(page.get_size())))
                    result[loc] = hashlib.sha256(bytes(bitmap.buffer)).hexdigest()
                    bitmap.close()
            finally:
                page.close()
    return result


def build(kind, pages, images=None):
    records = {}
    for loc, text in pages.items():
        # Keep line, sheet, column and row order. Never strip numbers, footnotes or signs.
        lines = [norm(v) for v in text.splitlines() if norm(v)]
        img = (images or {}).get(loc)
        blocks = [(key, digest(norm(text[a:b])), a, b) for key, a, b in sections(text)]
        records[loc] = dict(
            hash=digest([sheet(loc), lines, img]), image=img, blocks=blocks
        )
    return dict(
        version=VERSION,
        content=digest([kind, [r["hash"] for r in records.values()]]),
        pages=records,
    )


def manifest_path(root, doc):
    return (
        Path(root)
        / "fingerprints"
        / (doc.get("textKey", doc["hash"]) + f".{VERSION}.json")
    )


def matches_manifest(root, doc, pages):
    """Check the original extracted text even when another PDF renderer wraps it differently."""
    path = manifest_path(root, doc)
    if (
        not path.exists()
        or not doc.get("contentHash")
        or doc.get("indexVersion") != VERSION
    ):
        return False
    original = json.loads(path.read_text())
    if list(original["pages"]) != list(pages):
        return False
    images = {k: v["image"] for k, v in original["pages"].items()}
    reconstructed = build(doc["kind"], pages, images)
    return (
        digest(reconstructed) == digest(original)
        and reconstructed["content"] == doc["contentHash"]
    )


def manifest(root, doc, pages, blob=None):
    folder = Path(root) / "fingerprints"
    path = manifest_path(root, doc)
    if path.exists():
        return json.loads(path.read_text())
    folder.mkdir(parents=True, exist_ok=True)
    if doc["kind"] == "pdf" and blob is None:
        blob = (Path(root) / "files" / (doc["hash"] + ".pdf")).read_bytes()
    index = build(doc["kind"], pages, scans(doc["kind"], pages, blob))
    tmp = folder / uuid4().hex
    tmp.write_text(json.dumps(index, ensure_ascii=False))
    tmp.replace(path)
    return index


def describe(d, index):
    d.update(
        contentHash=index["content"],
        indexVersion=VERSION,
        sectionCount=sum(max(1, len(x["blocks"])) for x in index["pages"].values()),
    )


def delta(old, new, old_text, text):
    """Map unchanged locations across pagination changes. Ambiguity means recheck."""
    before, after = old["pages"], new["pages"]
    by_hash = defaultdict(list)
    for loc, v in before.items():
        by_hash[v["hash"]].append(loc)
    counts = Counter(x["hash"] for x in after.values())
    reuse = {}
    for loc, v in after.items():
        matches = by_hash[v["hash"]]
        if len(matches) == counts[v["hash"]] == 1:
            reuse[loc] = matches[0]
        elif loc in matches:
            reuse[loc] = loc
    removed = set(before) - set(reuse.values())
    changed = [loc for loc in after if loc not in reuse]
    sensitive = any(SHARED.search(text[k]) for k in changed) or any(
        SHARED.search(old_text[k]) for k in removed
    )
    # Excel headers can define a tariff for every following row.
    changed_sheets = {
        sheet(k)
        for k in changed + list(removed)
        if sheet(k) and k.endswith(" · строка 1")
    }
    if sensitive or changed_sheets:
        reuse = {
            k: v
            for k, v in reuse.items()
            if not sensitive and sheet(k) not in changed_sheets
        }
        changed = [loc for loc in after if loc not in reuse]
    ranges = {}
    for loc in changed:
        prev = before.get(loc)
        cur = after[loc]
        if (
            sensitive
            or not prev
            or cur["image"]
            or prev["image"]
            or sheet(loc)
            or loc not in removed
        ):
            continue
        a, b = prev["blocks"], cur["blocks"]
        ids = [t[0] for t in a]
        if len(ids) < 2 or len(set(ids)) != len(ids) or ids != [t[0] for t in b]:
            continue
        if norm(old_text[loc][: a[0][2]]) != norm(text[loc][: b[0][2]]):
            continue
        edits = [[v[2], v[3]] for u, v in zip(a, b) if u[1] != v[1]]
        if edits and len(edits) < len(b):
            ranges[loc] = edits
    return dict(
        changed=changed,
        removed=[k for k in before if k not in reuse.values() and k not in after],
        reuse=reuse,
        ranges=ranges,
        sensitive=sensitive,
        changedSheets=sorted(changed_sheets),
    )


def audience(plan, profile):
    p, fields = context(plan, profile)
    return p, {
        k: v for k, v in fields.items() if k not in ("start", "end", "published")
    }


def carry(prev, d, diff, content, new_id):
    """Reuse only backed candidates. Confirmations remain attached to their original evidence."""
    locations = {v: k for k, v in diff["reuse"].items()}
    keep = {loc: norm(content[loc]) for loc in locations.values()}
    for loc, ranges in diff["ranges"].items():
        locations[loc] = loc
        chunks = []
        last = 0
        for a, b in ranges:
            chunks.append(norm(content[loc][last:a]))
            last = b
        chunks.append(norm(content[loc][last:]))
        keep[loc] = "\0".join(chunks)
    known = {row_key(r): r for r in d["rows"]}
    for r in prev["rows"]:
        loc = locations.get(r.get("loc"))
        q = norm(r.get("quote", ""))
        if not loc or not q or q not in keep[loc] or not terms.verified_numbers(r, q):
            continue
        row = dict(r, loc=loc)
        k = row_key(row)
        if k in known:
            if row["approved"] and not terms.automatic(row, known[k]):
                # Keep the approved citation in its edition. Do not send its exact copy for review.
                known[k]["priorApproval"] = row["id"]
            if row.get("status") == "rejected":
                known[k].update(
                    status="rejected", reason=row.get("reason", ""), reusedFrom=r["id"]
                )
            continue
        # A stored suggestion from an unobserved import cannot become a new
        # candidate under the bank's receipt. Exact rejections above still hold.
        if r["approved"] or (d.get("capture") and not prev.get("capture")):
            continue
        row.update(id=new_id(), reusedFrom=r["id"])
        d["rows"].append(row)
        known[k] = row
    d["rows"][:] = [r for r in d["rows"] if not r.get("priorApproval")]
    d["incomplete"] = [
        locations[k] for k in prev.get("incomplete", []) if k in locations
    ]
