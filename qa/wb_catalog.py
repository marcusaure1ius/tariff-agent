"""Pin WB's public archive for business clients without opening the files.

No login, candidate, model, or rate extraction. The cutoff in a bank
caption is a sort key only. It does not determine either end of an accrual.
"""

import argparse
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

from qa import book_pool, editions, quality
from qa.news_pool import compact, digest, dump, encoded, save

ORIGIN = "https://wb-bank.ru"
INDEX = ORIGIN + "/documents/business"
TITLE = "Депозиты для бизнеса"
RATE = "product-percent-rates-for-business-deposits"
TERMS = "obshchie-usloviya-dogovora-razmeshcheniya-denezhnyh-sredstv"
FAMILIES = {
    "rates": RATE,
    "classic": "deposit-classic",
    "overnight": "deposit-overnight",
    "general": TERMS,
}
CAPTIONS = {
    **{
        f"Процентные ставки по депозитам ЮЛ и ИП в ООО «{name} Банк» / Действовали": "rates"
        for name in ("ВБ", "Вайлдберриз")
    },
    "Депозит Классический / Действовал": "classic",
    "Депозит Овернайт / Действовал": "overnight",
    "Общие условия договора размещения денежных средств в депозит / Действовали": "general",
    "Общие условия договора размещения денежных средств / Действовали": "general",
}
# One edition was used during source selection. A second was surfaced in
# search results before the protocol was fixed. Leave both in the denominator.
EXPOSED = {
    "/documents/product-percent-rates-for-business-deposits-do-2026-04-26.pdf",
    "/documents/deposit-overnight-do-2025_09_14.pdf",
}
MAX_FILES = 48
MAX_INDEX = 1_800_000


def require(value):
    if not value:
        raise ValueError("Проверьте состав публичного архива бизнес-депозитов WB Банка")


def snapshot(raw):
    """Read one public JSON island, validate against the visible document links."""
    require(0 < len(raw) <= MAX_INDEX)
    doc = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    (panel,) = doc.select("section#deposits")
    (anchor,) = panel.select('h3 a[href="#deposits"]')
    (button,) = panel.select("button")
    require(
        compact(anchor.get_text(" ", strip=True)) == TITLE
        and compact(button.get_text(" ", strip=True)) == "Архив"
    )
    # There must be a single complete plain JSON object, never execute
    # the script or accept a textual anchor embedded in the HTML body.
    (script,) = (
        node.string
        for node in doc.select("script:not([src])")
        if node.string and RATE in node.string and "self.__next_f.push(" in node.string
    )
    prefix = "self.__next_f.push("
    require(script.startswith(prefix) and script.endswith(")"))
    flag, stream = json.loads(
        script[len(prefix) : -1], object_pairs_hook=quality.unique
    )
    require(type(flag) is int and flag == 1 and type(stream) is str)
    start = '{"id":"121","title":"Бизнесу",'
    require(stream.count(start) == 1)
    branch, _ = json.JSONDecoder(object_pairs_hook=quality.unique).raw_decode(
        stream, stream.index(start)
    )
    require(branch["code"] == "business" and branch["parent"] is None)
    (series,) = (
        q for q in branch["children"] if q["code"] == "deposits" or q["title"] == TITLE
    )
    require(
        series["code"] == "deposits"
        and series["title"] == TITLE
        and series["parent"] == "121"
        and series["id"] == "188"
    )
    (archive,) = (
        q for q in series["children"] if q["title"] == "Архив" or q["children"]
    )
    require(
        archive["title"] == "Архив"
        and archive["parent"] == "188"
        and archive["id"] == "193"
        and not archive["link"]
        and not archive["fileUrl"]
    )
    live = [r["fileUrl"] for r in series["children"] if r != archive]
    require(
        live and [a["href"] for a in panel.select("a[href]")] == ["#deposits", *live]
    )
    rows = archive["children"]
    require(isinstance(rows, list) and 0 < len(rows) <= MAX_FILES)
    for k in ("id", "fileId", "fileUrl", "code"):
        require(all(type(x[k]) is str and x[k] for x in rows))
        ids = {x[k] for x in rows}
        require(
            len(ids) == len(rows)
            and not ids.intersection(x[k] for x in series["children"])
        )
    return rows


def row_info(item, position):
    caption = compact(item["title"])
    text, sep, cutoff = caption.rpartition(" до ")
    family = CAPTIONS.get(text)
    require(family and sep and re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.20[0-9]{2}", cutoff))
    value = datetime.strptime(cutoff, "%d.%m.%Y").date()
    # These exact spelling variants occur in the archive. Only the supplied
    # fileUrl is requested; never synthesize an alternative link.
    name = FAMILIES[family]
    valid = {
        name + "-do-" + value.strftime(fmt) + ".pdf"
        for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%Y_%m_%d")
    }
    if family in ("classic", "overnight"):
        valid.add(name + "_" + value.strftime("%d-%m-%Y") + ".pdf")
    path = item["fileUrl"]
    require(
        item["parent"] == "193"
        and not item["link"]
        and item["children"] == []
        and item["code"] in valid
        and path == "/documents/" + item["code"]
        and re.fullmatch("[0-9]+", item["id"])
    )
    return dict(
        order=position,
        series=family,
        cutoff=value.isoformat(),
        caption=digest(caption.encode()),
        url=ORIGIN + path,
        prior=path in EXPOSED,
    )


def listing(raw):
    try:
        rows = [row_info(x, i) for i, x in enumerate(snapshot(raw), 1)]
        require(set(x["series"] for x in rows) == set(FAMILIES))
        require(len(set((r["series"], r["cutoff"]) for r in rows)) == len(rows))
        return rows
    except (
        AttributeError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
    ) as exc:
        raise ValueError("Не удалось однозначно прочитать реестр WB Банка") from exc


def plan(raw, source_at):
    rows = listing(raw)
    require(
        book_pool.instant(source_at).date()
        >= max(datetime.fromisoformat(x["cutoff"]).date() for x in rows)
    )
    return dict(
        version=1,
        bank="wb",
        index=INDEX,
        source=digest(raw),
        sourceAt=source_at,
        scope="entire-business-deposit-archive",
        entries=rows,
    )


def freeze(folder, archive, sha):
    """Start from a previously collected, public catalogue. It is never a case."""
    archive = book_pool.root(archive)
    manifest = archive / "wb.json"
    require(
        not manifest.is_symlink()
        and manifest.is_file()
        and manifest.stat().st_size <= MAX_INDEX
    )
    candidates = json.loads(manifest.read_bytes(), object_pairs_hook=quality.unique)
    (row,) = (
        entry
        for entry in candidates
        if entry.get("bank") == "wb"
        and entry.get("category") == "deposit"
        and entry["url"] == INDEX
        and entry.get("status") == "matched"
        and entry.get("digest") == sha
        and entry.get("final") == INDEX
    )
    raw = editions.original(archive, sha)
    design = plan(raw, row["at"])
    folder = Path(folder).absolute()
    require(
        folder == folder.resolve() and not folder.exists() and not folder.is_symlink()
    )
    folder.mkdir(parents=True, mode=0o700, exist_ok=False)
    save(folder / "index" / sha, raw)
    key = dump(folder / "design.json", design)
    rows = design["entries"]
    return dict(
        sha256=key,
        counts=Counter(x["series"] for x in rows),
        total=len(rows),
        prior=sum(x["prior"] for x in rows),
    )


def read_plan(folder, expected):
    folder = book_pool.root(folder)
    saved = book_pool.verified_json(folder, "design.json", expected)
    raw = editions.original(folder / "index", saved["source"])
    actual = plan(raw, saved["sourceAt"])
    require(digest(encoded(actual)) == expected)
    return actual


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(freeze(args.folder, args.archive, args.sha256)))
