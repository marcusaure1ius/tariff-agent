"""A reproducible intake of single-cell questions. Never counts as release QA."""

import argparse
import json
import re
from bisect import insort
from collections import Counter, defaultdict
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

from app import word
from qa import book_pool, bspb_archive, editions, vtb_frame
from qa import bspb_edition_pool as pool
from qa import sheet_cells as cells
from qa.labels import bspb_exercises
from qa.labels import bspb_label as label
from qa.news_pool import digest, dump, encoded

NS = cells.NS
LIMIT = 120
MAX_UNIQUE = 500_000
MAX_ADDRESSES = 350_000
NAME = "single-cells-v2-stream"
RULES = {
    "service": re.compile(
        r"обслуживани|ведени[еяию]\s+.*?сч[её]т|пакет\w*\s+(?:банковск\w+\s+)?услуг"
        r"|(?:наличн|выдач|сняти|внесени)\w*|физическ\w+\s+лиц|физлиц|перевод|перечислени",
        re.I,
    ),
    "fee": re.compile(
        r"\d[\d\s.,]*(?:%|₽|руб|процент)|бесплатн|не\s+взимает|без\s+(?:взимания\s+)?комисси",
        re.I,
    ),
}
# Do not include long account numbers, e-mail, links or formatted phone numbers
# in the reviewer text. Do not shorten the original and ask about only a prefix.
EXCLUDE = re.compile(r"@|://|\bwww\.|\d{10,}|(?:\+7|8)[\s-]*\(\d{3}\)", re.I)
CELL = re.compile(r"([A-Z]{1,3})([1-9]\d{0,6})")
SHEET = re.compile(r"(?:/xl/)?worksheets/sheet[1-9]\d{0,4}\.xml")
TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"


def flags(node, key="hidden"):
    raw = node.get(key, "0")
    if raw not in {"0", "1", "false", "true"}:
        cells.fail("visibility")
    return raw in {"true", "1"}


def zero(node, attr):
    text = node.get(attr)
    if text is None:
        return False
    if not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,20})?", text):
        cells.fail("dimension")
    return not text.strip("0.")


def column(code):
    n = 0
    for c in code:
        n = 26 * n + ord(c) - 64
    if not 0 < n <= 16_384:
        cells.fail("column")
    return n


def scan_sheet(tree, shared, summary):
    fmt = tree.find(NS + "sheetFormatPr")
    if fmt is not None and flags(fmt, "zeroHeight"):
        cells.fail("defaultHidden")
    hidden = set()
    for item in tree.findall(f"{NS}cols/{NS}col"):
        if flags(item) or zero(item, "width"):
            lo, hi = (cells.number(item.get(k), 16_384) for k in ("min", "max"))
            if hi < lo:
                cells.fail("columns")
            hidden.update(range(lo, hi + 1))
    last_row = 0
    for row in tree.findall(f"{NS}sheetData/{NS}row"):
        number = cells.number(row.get("r"), cells.MAX_ROWS)
        if number <= last_row:
            cells.fail("row")
        last_row = number
        if flags(row) or zero(row, "ht"):
            summary["hiddenRows"] += 1
            continue
        last = 0
        for cell in row.findall(NS + "c"):
            ref = cell.get("r", "")
            match = CELL.fullmatch(ref)
            if not match or int(match[2]) != number or column(match[1]) <= last:
                cells.fail("cell")
            last = column(match[1])
            if last in hidden:
                summary["hiddenCells"] += 1
                continue
            try:
                value = cells.value(cell, shared)
            except cells.Unsupported as exc:
                summary["skipped:" + str(exc)] += 1
                continue
            if not value:
                continue
            summary["literals"] += 1
            if (
                not all(c.isprintable() for c in value)
                or len(value) > label.packet.max_chars
                or EXCLUDE.search(value)
            ):
                summary["outside"] += 1
                continue
            for k, regex in RULES.items():
                if regex.search(value):
                    yield ref, dict(kind=k, text=value)


def read_sheets(raw, totals):
    if not vtb_frame.spreadsheet(raw):
        cells.fail("container")
    with ZipFile(BytesIO(raw)) as z:
        tabs = cells.parse(z, "xl/workbook.xml").findall(f"{NS}sheets/{NS}sheet")
        links = cells.parse(z, "xl/_rels/workbook.xml.rels")
        if not tabs or len(tabs) > 250:
            cells.fail("tabs")
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            shared = [
                cells.text(item)
                for item in cells.parse(z, "xl/sharedStrings.xml").findall(NS + "si")
            ]
        visited = set()
        for page, tab in enumerate(tabs, 1):
            if tab.get("state", "visible") != "visible":
                totals["hiddenSheets"] += 1
                continue
            rid = tab.get(cells.RID)
            matched = [r for r in links if rid and r.get("Id") == rid]
            if len(matched) != 1:
                totals["sheet:relation"] += 1
                continue
            link = matched[0]
            path = "xl/" + link.get("Target", "").removeprefix("/xl/")
            if (
                link.get("TargetMode", "Internal") != "Internal"
                or link.get("Type") != TYPE
                or not SHEET.fullmatch(link.get("Target", ""))
                or path in visited
            ):
                totals["sheet:relation"] += 1
                continue
            visited.add(path)
            stats = Counter()
            try:
                items = list(scan_sheet(cells.parse(z, path), shared, stats))
            except cells.Unsupported as exc:
                totals["sheet:" + str(exc)] += 1
                continue
            totals["sheets"] += 1
            totals.update(stats)
            for cell, row in items:
                yield page, cell, row


def workbooks(folder, frame):
    seen = set()
    for row in frame["entries"]:
        if not row["members"]:
            continue
        raw = editions.original(folder / "originals", row["container"])
        for data, (fmt, part) in zip(
            row["members"], pool.parts(raw, row["format"]), strict=True
        ):
            if data["kind"] != "xlsx" or data["overlap"]:
                continue
            key = data["digest"]
            bspb_archive.require(fmt == "xlsx" and key == digest(part))
            if key in seen:
                continue
            seen.add(key)
            yield key, row["group"], part


def design(frame):
    scripts = [
        Path(__file__),
        *(
            Path(module.__file__)
            for module in (
                bspb_archive,
                pool,
                cells,
                word,
                vtb_frame,
                label,
                label.base,
                bspb_exercises,
            )
        ),
    ]
    scripts.append(Path(label.__file__).with_name("choice_packet.py"))
    return dict(
        frame=frame,
        eligible=False,
        protocol=label.PROTOCOL,
        limit=LIMIT,
        sampler="sha256(frame,question) per kind",
        files={f.name: digest(f.read_bytes()) for f in scripts},
    )


def freeze(path, expected):
    root = book_pool.root(path)
    pool.verify(root, expected)
    target = root / NAME
    target.mkdir(mode=0o700)
    return dict(eligible=False, plan=dump(target / "plan.json", design(expected)))


def collect(folder, frame, sha):
    examples = {
        t
        for group in (label.EXAMPLES, bspb_exercises.CASES, bspb_exercises.CONTROL)
        for items in group.values()
        for t, _ in items
    }
    rows, addresses, groups = {}, defaultdict(list), {}
    ranked = {k: [] for k in RULES}
    seen = {k: set() for k in RULES}
    retained = 0
    totals = Counter()
    for key, group, raw in workbooks(folder, frame):
        totals["seen"] += 1
        stats = Counter()
        try:
            found = list(read_sheets(raw, stats))
        except cells.Unsupported as exc:
            totals["workbook:" + str(exc)] += 1
            continue
        except (
            BadZipFile,
            EOFError,
            NotImplementedError,
            ZlibError,
            OverflowError,
            OSError,
        ):
            totals["workbook:read"] += 1
            continue
        totals.update(stats)
        if stats["sheets"]:
            totals["read"] += 1
        else:
            totals["noVisibleSheet"] += 1
        for page, cell, row in found:
            if row["text"] in examples:
                totals["example"] += 1
                continue
            identity = label.packet.identity(row)
            kind = row["kind"]
            totals["occurrences"] += 1
            if identity not in seen[kind]:
                seen[kind].add(identity)
                if len(seen[kind]) > MAX_UNIQUE:
                    raise ValueError("Превышено число разных фрагментов")
                # The top K threshold only falls, so discarded items can never
                # be selected later. Keep evidence only for the provisional K.
                rank = (digest(encoded([sha, identity])), identity)
                queue = ranked[kind]
                if len(queue) == LIMIT and rank > queue[-1]:
                    continue
                insort(queue, rank)
                if len(queue) > LIMIT:
                    _, drop = queue.pop()
                    retained -= len(addresses.pop(drop))
                    del rows[drop]
                rows[identity] = row
            if identity not in rows:
                continue
            bspb_archive.require(rows[identity] == row)
            addresses[identity].append([key, page, cell])
            groups[key] = group
            retained += 1
            if retained > MAX_ADDRESSES:
                raise ValueError("Превышено число адресов выборки")
    selected, kinds = {}, {}
    for kind in RULES:
        chosen = [identity for _, identity in ranked[kind]]
        selected.update({k: rows[k] for k in chosen})
        sources = [h for k in chosen for h, _, _ in addresses[k]]
        kinds[kind] = dict(
            unique=len(seen[kind]),
            chosen=len(chosen),
            cells=len(sources),
            books=len(set(sources)),
            groups=len({groups[h] for h in sources}),
        )
    bspb_archive.require(bool(selected))
    evidence = {k: sorted(addresses[k]) for k in selected}
    docs = {h for hits in evidence.values() for h, _, _ in hits}
    summary = dict(
        eligible=False,
        intake=dict(totals),
        kinds=kinds,
        books=len(docs),
        groups=len({groups[h] for h in docs}),
        questions=len(selected),
    )
    return dict(protocol=label.PROTOCOL, questions=selected), evidence, summary


def prepare(path, expected, verify=False):
    folder = book_pool.root(path)
    target = book_pool.root(folder / NAME)
    plan = book_pool.verified_json(target, "plan.json", expected)
    bspb_archive.require(encoded(plan) == encoded(design(plan["frame"])))
    frame = pool.verify(folder, plan["frame"])
    batch, evidence, summary = collect(folder, frame, plan["frame"])
    result = dict(
        plan=expected,
        batch=digest(encoded(batch)),
        evidence=digest(encoded(evidence)),
        **summary,
    )
    for filename, payload in (
        ("evidence.json", evidence),
        ("questions.json", batch),
        ("selection.json", result),
    ):
        f = target / filename
        if verify:
            raw = encoded(payload)
            bspb_archive.require(
                f.is_file()
                and f.resolve() == f
                and f.stat().st_size == len(raw)
                and f.read_bytes() == raw
            )
        else:
            dump(f, payload)
    label.packet.load(target, result["batch"])
    return result


def report(path, expected):
    result = prepare(path, expected, verify=True)
    target = book_pool.root(book_pool.root(path) / NAME)
    rows = label.packet.load(target, result["batch"])
    votes = [
        label.packet.validated(target, result["batch"], rows, model)
        for model in label.base.MODELS
    ]
    bspb_archive.require(len(votes) == 2)
    counts = defaultdict(Counter)
    for k, row in rows.items():
        a, b = (voteset[k] for voteset in votes)
        status = (
            "uncertain" if a is None or b is None else "agree" if a == b else "dispute"
        )
        counts[row["kind"]][status] += 1
    return dict(eligible=False, questions=len(rows), counts=dict(counts))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("freeze", "select", "verify", "report"))
    p.add_argument("folder", type=Path)
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    if args.action == "report":
        found = report(args.folder, args.sha256)
    elif args.action == "freeze":
        found = freeze(args.folder, args.sha256)
    else:
        found = prepare(args.folder, args.sha256, args.action == "verify")
    print(json.dumps(found, sort_keys=True))
