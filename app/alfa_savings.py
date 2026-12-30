"""Alfa Bank RKO books describe service fees, not a savings account yield."""

import hashlib
import re
from datetime import date

from . import observations, scenarios, sources, store
from .documents import MAX_BYTES
from .reference_fees import received

# Both the approved PDF (scenarios.EDITIONS) and the actual quoted page
# must match. Each tuple is the printed page number and its UTF-8 SHA-256.
PAGES = {
    "SP397": {
        "tax": (59, "dc30fdb508a0ba6e56833bb154eff860adc38976b607c8af0206c3c5a292595a"),
        "savings": (
            64,
            "2a3a7366b20aa6eb31916fa8cf0e2a18e12bacc31a4fba8f1840d12c6c741829",
        ),
    },
    "SP384": {
        "tax": (49, "7bde8f1c4743b64d0c319e412cbc1629fed86c0a2fb89f8b4cf1654c251c7d32"),
        "savings": (
            54,
            "80a0540e65677a95d5025a14007b5c3bfa341122f7728496926c7880a85fc8a8",
        ),
    },
    "SP188": {
        "tax": (59, "e1e10b83f6bad1fafe3d1911eb7af11e139a553f9f2988ac9faef50cb62a7862"),
        "savings": (
            65,
            "9af0f62c41cb2e16105fee4049e1189d0aa148156cca3e4472625b2be8b6e659",
        ),
    },
    "SP308": {
        "tax": (57, "8accc93c70227036eb4a2239bfc38fedd201a81b82df0a08b0f07a7b42af1bd4"),
        "savings": (
            62,
            "183c22bf81f8dd9da5bfce139792348482e56c1cca69fcd1f9e19c4d784ccca0",
        ),
    },
    "SP385": {
        "tax": (58, "882135001244997534fdf9177cad0dc04c09bd4ba51090717b0fb0ad937a5346"),
        "savings": (
            63,
            "46622ca5516f7f187a8e3f3a10153a3dfe018b04985f380d23192be7f751feee",
        ),
    },
    "SP377": {
        "tax": (60, "bc298cead963ccaac1111b4f67b0f55acb24878819c78b13a638f1f628e69154"),
        "savings": (
            65,
            "9ee08240ed5661c951e87b27ac3cfb7cdbee8d30d036fba73a4480e12656a6e1",
        ),
    },
    "SP383": {
        "tax": (35, "9f8b0ed25f5ddb871eba5b0c262bed7f0e2190de8b8950057a3c39b1436e98b2"),
        "savings": (
            40,
            "8f4c66f000f529fbfef1d26a96fc3586b0ac7f0cbd388dc03dd56d6ee53a68f5",
        ),
    },
    "SP313": {
        "tax": (47, "a4ef0095857b9fcab6fb86933a72ab1626a64f10067f56ed3f557577a9e98d91"),
        "savings": (
            48,
            "83eeeb9d0a994b368c14c9d7a5b5649ca7c14f9136eb3439d9d4b4055929689b",
        ),
    },
}


def book_urls():
    return {
        url: code
        for url in sources.COLLECTIONS["alfa"]
        if (code := url.rsplit("/", 1)[1].removesuffix(".pdf")) in PAGES
    }


def original(book, url, check, code):
    doc = book.item
    digest = scenarios.EDITIONS[code]
    if (
        book.bank != "alfa"
        or book.url != url
        or doc.get("url") != url
        or doc.get("hash") != digest
        or doc.get("clipped")
        or doc.get("referenceOnly")
        or not re.fullmatch(
            digest + r"(?:\.[a-f0-9]{64})?", doc.get("textKey", digest) or ""
        )
        or not received(doc, check, url)
    ):
        return False
    path = store.ROOT / "files" / (digest + ".pdf")
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= MAX_BYTES
    ):
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def read(book, url, check, code, product, today):
    if not book or not original(book, url, check, code):
        return None
    revision = date(2026, 12, 11) if code == "SP377" else date(2026, 11, 13)
    if revision > today:
        return None
    page, expected = PAGES[code][product]
    loc = f"Стр. {page}"
    raw = book.blocks.get(loc, "")
    if not isinstance(raw, str) or hashlib.sha256(raw.encode()).hexdigest() != expected:
        return None
    lines = raw.splitlines()
    closed = code == "SP313"
    tax = product == "tax"
    offset = int(closed)

    # Quote only the closing tariff when new connections are suspended.
    first = 30 if tax else 28
    if closed:
        first += 1 if tax else 2
    ranges = [
        (first + offset, 32 + offset),
        (34 + offset, (42 if tax else 43) + offset),
    ]
    if tax:
        ranges[:0] = [(14 + offset, 16 + offset), (24 + offset, 26 + offset)]
    if closed:
        ranges.insert(0, (14, 15))
    proof = [book.evidence(loc, "\n".join(lines[i:j])) for i, j in ranges]
    return dict(
        name=scenarios.ALFA[code][0],
        revision=revision.isoformat(),
        closedSince="2024-05-24" if closed else None,
        opening=None if closed else 0,
        closing=0,
        monthlyOnline=0,
        doc=book.item["id"],
        page=page,
    ), proof


def notice(books, product, check, today):
    packages, proof, visits = [], [], []
    for url, code in book_urls().items():
        book = books.get(url)
        try:
            entry = read(book, url, check, code, product, today)
        except (ValueError, KeyError, OSError, TypeError):
            continue
        if entry:
            row, excerpts = entry
            packages.append(row)
            proof.extend(excerpts)
            visits.append(book.attempt["at"])
    if not packages:
        return None
    packages.sort(key=lambda p: (not p["closedSince"], p["name"]))
    tax = product == "tax"
    notes = []
    if any(p["closedSince"] for p in packages):
        notes.append(
            "С 24 мая 2024 года в пакете «Специальный выбор» банк "
            + (
                "прекратил подключать копилку."
                if tax
                else "прекратил открывать такие счета."
            )
        )
    if tax:
        notes.append(
            "Проценты начисляют на ежедневный остаток. Для открытия нужен рублёвый расчётный счёт с пакетом услуг и «Альфа-Бизнес Онлайн»."
        )
    notes.append(
        "Обслуживание стоит 0 ₽ в месяц в «Альфа-Бизнес Онлайн» при электронных выписках и приложениях. Операции тарифицируются отдельно."
    )
    return dict(
        title="Налоговая копилка · комиссии по пакетам"
        if tax
        else "Накопительный счёт · комиссии по пакетам",
        summary=" ".join(notes),
        action="В таблице указаны комиссии по счёту. Перед расчётом дохода проверьте процентную ставку и доступность пакета.",
        packages=packages,
        packageCount=len(PAGES),
        observed=min(visits, key=observations.instant),
        proof=proof,
    )
