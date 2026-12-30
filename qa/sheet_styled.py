"""Supplement a frozen VTB row sample only for confirmed style-only cells.

The original workbooks and the first packet stay untouched. The old reader still
owns every other check. Never accept a broken string index as a missing value.
"""

import argparse
import json
import os
import re
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import openpyxl

from qa import book_pool, vtb_frame
from qa import sheet_cells as cells
from qa import sheet_plan as plan
from qa.news_pool import digest, dump, encoded

VERSION = "sheet-fees-v2"


def unpopulated(raw, expected):
    """Check those coordinates independently. A missing coordinate is not evidence."""
    try:
        workbook = openpyxl.load_workbook(
            BytesIO(raw), read_only=True, keep_links=False, data_only=False
        )
        try:
            sheet = workbook[cells.SHEET]
            found = set()
            for row in sheet.iter_rows(
                min_col=2, max_col=7, min_row=1, max_row=cells.MAX_ROWS
            ):
                for entry in row:
                    key = getattr(entry, "coordinate", None)
                    if key in expected:
                        if key in found or entry.value is not None:
                            return False
                        found.add(key)
            return found == expected
        finally:
            workbook.close()
    except (KeyError, ValueError, IndexError, TypeError, SyntaxError):
        return False


def confirmed(raw):
    if not vtb_frame.spreadsheet(raw):
        cells.fail("container")
    with ZipFile(BytesIO(raw)) as book:
        name = cells.sheet_path(book)
        sheet = cells.parse(book, name)
        blanks = set()
        for row in sheet.findall(f"{cells.NS}sheetData/{cells.NS}row"):
            for cell in row.findall(cells.NS + "c"):
                address = cell.get("r", "")
                if (
                    cell.get("t") == "s"
                    and re.fullmatch(r"[B-G][1-9]\d{0,5}", address)
                    and set(cell.attrib) == {"r", "s", "t"}
                    and re.fullmatch(r"[0-9]{1,5}", cell.get("s"))
                    and not len(cell)
                    and not (cell.text or "").strip()
                ):
                    blanks.add(address)
                    # This is only a transient view for the pinned v1 reader.
                    del cell.attrib["t"]
        if not blanks or not unpopulated(raw, blanks):
            cells.fail("sharedString")
        preview = BytesIO()
        with ZipFile(preview, "w", compression=ZIP_DEFLATED) as view:
            for member in book.namelist():
                data = (
                    ElementTree.tostring(sheet, encoding="utf-8")
                    if member == name
                    else book.read(member)
                )
                view.writestr(member, data)
    return cells.clips(preview.getvalue()), len(blanks)


def design(previous, baseline):
    return dict(
        version=VERSION,
        previous=previous,
        baseline=baseline,
        protocol=plan.VERSION,
        method="Sole exception for style-only shared strings confirmed empty twice",
        reader=digest(Path(__file__).read_bytes()),
        intake=digest(Path(plan.__file__).read_bytes()),
        verifier=openpyxl.__version__,
        eligible=False,
    )


def freeze(folder, previous):
    folder = book_pool.root(folder)
    baseline = plan.package(folder, previous, verify=True)
    target = folder / VERSION
    target.mkdir(mode=0o700, exist_ok=False)
    return dump(target / "design.json", design(previous, baseline))


def build(folder, prepared):
    folder = book_pool.root(folder)
    config = book_pool.verified_json(
        book_pool.root(folder / VERSION), "design.json", prepared
    )
    previous = config["previous"]
    old_questions, old = plan.build(folder, previous)
    baseline = plan.save(folder, plan.VERSION, old_questions, old, verify=True)
    if encoded(config) != encoded(design(previous, baseline)):
        raise ValueError("Изменились правила дополнения или исходный пакет")
    initial = book_pool.verified_json(
        book_pool.root(folder / plan.VERSION), "design.json", previous
    )
    frame = vtb_frame.verify(folder, initial["frame"])
    extras = {}
    affected = {
        k for k, row in old["documents"].items() if row["status"] == "sharedString"
    }

    def reader(raw):
        key = digest(raw)
        if key not in affected:
            return cells.clips(raw)
        selected, blanks = confirmed(raw)
        extras[key] = blanks
        return selected

    questions, sources = plan.collect(folder, frame, prepared, reader=reader)
    retained = {
        key: [item for item in refs if item["document"] not in affected]
        for key, refs in sources["refs"].items()
    }
    if (
        set(sources["documents"]) != set(old["documents"])
        or any(
            sources["documents"][k] != row
            for k, row in old["documents"].items()
            if k not in affected
        )
        or any(
            questions["questions"].get(k) != row
            for k, row in old_questions["questions"].items()
        )
        or {k: v for k, v in retained.items() if v} != old["refs"]
    ):
        raise ValueError("Изменились строки вне дополнения")
    sources["styleOnly"] = extras
    sources["stats"].update(
        confirmations=sum(extras.values()), supplemented=len(extras)
    )
    return questions, sources


def package(folder, prepared, *, verify=False):
    questions, sources = build(folder, prepared)
    return plan.save(folder, VERSION, questions, sources, verify=verify)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "package", "verify"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    if args.operation == "freeze":
        print(json.dumps(dict(design=freeze(args.folder, args.sha256))))
    else:
        print(
            json.dumps(
                package(args.folder, args.sha256, verify=args.operation == "verify"),
                sort_keys=True,
            )
        )
