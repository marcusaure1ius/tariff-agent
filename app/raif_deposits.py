"""Verified clause excerpts and local submission times for corporate deposits.

The negotiated rate is missing. Never use the early repayment clause as a
regular rate or infer same-day execution from a time printed in a form.
"""

import hashlib
import json
import re
from contextlib import closing

from . import fingerprints, store
from .capture_contract import identity
from .documents import PDF_LOCK, clean, pypdfium2
from .raif_register import REGISTER, RULES, TIMES
from .reference_fees import current_receipt

INDEX = "18a59ee2bc75dd2882bc4106df654bcb2c4c1a154b0327e99db36b3457c28024"
SITE = "На сайте банка"
# A new PDF needs review even if the linearized text did not change:
# the placement of a cell, a merged header or a footnote could have moved.
DOCUMENTS = {
    RULES: (
        "7af0919642b555994991a1c7de241afa26bfbe948938451170f7064b026ba7a9",
        "a44a701f270e805edb832150a0acceceadbea46b2de2693eef29aeb5f85b40f1",
    ),
    TIMES: (
        "c5d21ca2192e53c178d730901c8a71c1dd75c07cfc13a6a33f5e4788aec1a75b",
        "f75e34cd45513b4a78a47581dde672c69f8472bce8b63c7ed03e6ca507a9b3c2",
    ),
}
MATRIX = "c954d1f1dfe10c689710e4962c6eb44397e1b7110949798770b61ec6ed0c3eb8"
# Seven city headings after the operation name. Coordinates in PDF points
# measured from the top left corner of the single landscape page.
X = (15, 324, 475, 534, 596, 650, 712, 770, 828)
Y = (22, 122, 134, 155, 167, 178, 201, 224)
MAX_BYTES = 1_000_000


def digest(data):
    plain = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(plain.encode()).hexdigest()


def original(book, url, check):
    if not book or book.bank != "raif" or book.kind != "book" or book.url != url:
        return None
    key, text_key = DOCUMENTS[url]
    item = book.item
    if (
        item.get("kind") != "pdf"
        or item.get("ocr")
        or item.get("clipped")
        or item.get("url") != url
        or item.get("hash") != key
        or item.get("textKey", key) != key
        or (item.get("capture") or {}).get("revision")
        != identity("revision.v1", "raif", url, "", "", key)
        or any(r.get("status") == "rejected" for r in item.get("rows", ()))
        or not current_receipt(item, check, url)
    ):
        return None
    path = store.ROOT / "files" / (key + ".pdf")
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= MAX_BYTES
    ):
        return None
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if (
        hashlib.sha256(data).hexdigest() != key
        or digest(book.blocks) != text_key
        or not fingerprints.matches_manifest(store.ROOT, item, book.blocks)
    ):
        return None
    return data


def groups(matrix):
    if (
        len(matrix) != 7
        or not all(len(row) == 8 for row in matrix)
        or digest(matrix) != MATRIX
    ):
        return []
    # The three operation pairs (submission, replacement, amendment)
    # have the same hours in this particular copy only.
    if any(matrix[i][1:] != matrix[i + 2][1:] for i in (1, 2, 3, 4)):
        return []
    cities = set()
    results = []
    for heading, paper, digital in zip(*(r[1:] for r in matrix[:3]), strict=True):
        labels = heading.split(", ")
        if (
            not all(
                re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", v) for v in (paper, digital)
            )
            or any(not name or name in cities for name in labels)
            or len(set(labels)) != len(labels)
        ):
            return []
        cities.update(labels)
        results.append(dict(cities=labels, paper=paper, digital=digital))
    return results if len(cities) == 46 else []


def clock_table(data):
    if hashlib.sha256(data).hexdigest() != DOCUMENTS[TIMES][0]:
        return []
    with PDF_LOCK, pypdfium2.PdfDocument(data) as doc:
        if len(doc) != 1:
            return []
        with closing(doc[0]) as page, closing(page.get_textpage()) as text:
            height = page.get_height()
            matrix = [
                [
                    clean(text.get_text_bounded(a, height - bottom, b, height - top))
                    for a, b in zip(X[:-1], X[1:], strict=True)
                ]
                for top, bottom in zip(Y[:-1], Y[1:], strict=True)
            ]
    return groups(matrix)


def notice(page, rules, times, check):
    if (
        not page
        or page.bank != "raif"
        or page.kind != "page"
        or page.url != REGISTER
        or page.item.get("clipped")
        or not check.get("captureId")
        or page.item.get("latestCheck") != check["captureId"]
        or page.item.get("id") not in check.get("pageIds", ())
        or page.item.get("hash") != INDEX
    ):
        return None
    try:
        registry = page.blocks.get(SITE, "")
        if hashlib.sha256(registry.encode()).hexdigest() != INDEX or not original(
            rules, RULES, check
        ):
            return None
        entry = registry.splitlines()
        proof = [page.evidence(SITE, entry[1])]
        for n, start, end in (
            (1, 12, 14),
            (1, 25, 27),
            (2, 2, 5),
            (2, 12, 16),
            (2, 37, 47),
            (4, 28, 41),
        ):
            key = f"Стр. {n}"
            phrase = "\n".join(rules.blocks[key].splitlines()[start:end])
            if start == 2:
                phrase = phrase.split(". При этом")[0] + "."
            proof.append(rules.evidence(key, phrase))
    except (KeyError, ValueError, IndexError, OSError, TypeError):
        return None
    result = dict(
        program="raif-application",
        title="Срочный депозит по согласованной заявке",
        summary=(
            "В разделе для среднего и крупного бизнеса банк публикует условия для ИП и юридических лиц, кроме кредитных организаций. "
            "Ставку согласуют с учётом срока и суммы. Проценты начисляют со следующего дня после зачисления по день выплаты включительно. "
            "В году учитывают 365 или 366 дней."
        ),
        action=(
            "Уточните ставку и доступность продукта в банке. Для досрочного возврата всей суммы нужно согласие банка. "
            "В этом случае для рублей указано 0,01% годовых, если стороны не договорились об иной ставке."
        ),
        proof=proof,
        observed=page.last,
    )
    try:
        raw = original(times, TIMES, check)
        if raw and (schedule := clock_table(raw)):
            proof.extend(
                [
                    page.evidence(SITE, entry[5]),
                    times.evidence("Стр. 1", times.blocks["Стр. 1"].splitlines()[0]),
                ]
            )
            result["submissionTimes"] = schedule
    except (
        OSError,
        ValueError,
        IndexError,
        KeyError,
        TypeError,
        pypdfium2.PdfiumError,
    ):
        pass
    if "submissionTimes" not in result:
        result["submissionNote"] = (
            "При последней проверке не удалось сверить таблицу по городам. "
            "Уточните срок подачи заявки в банке."
        )
    return result
