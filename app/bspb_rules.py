"""Recognize two active business entries and join settlement rules to the tax appendix.

Only the three public fields of a known active registry entry are retained.
Never infer effectiveness from an upload time or from the filename.
"""

import json
import re
from dataclasses import replace
from datetime import date

REGISTER = "https://www.bspb.ru/business/settlement-service/tariffs"
APPENDIX = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/Usloviya_okazaniya_uslugi_Nalogovaya_kopilka_eb7063e584.pdf"
SERVICE = "https://www.bspb.ru/business/settlement-service/kopilka"
RULES = (
    "https://s3.ru-msk.k2.cloud/bucket-cms-prod/pravila_rko_s_05_11_2026_e64d5bc471.pdf"
)
DIGEST = "2ee9d061b73d1e3ae9eca9f3dcccf2292723ac269c1bf78aea168cd7cd822c02"
LABEL = "Приложение 1 к Правилам КБО Правила расчетно-кассового обслуживания"
EFFECTIVE = date(2026, 11, 5)
REGISTRY_ROW = f"{LABEL} · {EFFECTIVE.isoformat()} · {RULES}"
PANEL = "На сайте банка"
DEPOSITS = "https://s3.ru-msk.k2.cloud/bucket-cms-prod/pravila_provedeniye_depozity_operatsiy_7d9ece0e5f.pdf"
DEPOSIT_LABEL = (
    "Приложение 2 к Правилам КБО Правила проведения депозитных операций юридических лиц"
)
# This is the date of the registry entry. The attached PDF has a later
# effective date. Never assign the earlier day to the PDF or its rates.
DEPOSIT_LISTED = date(2025, 6, 1)
DEPOSIT_ROW = f"{DEPOSIT_LABEL} · {DEPOSIT_LISTED.isoformat()} · {DEPOSITS}"
KNOWN = (REGISTRY_ROW, DEPOSIT_ROW)


def _distinct(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Ambiguous public document index")
    return data


def _active(rows, label, listed, url):
    # Reject two current entries even if just one has the expected URL,
    # or the second one is listed by its older, shorter title.
    name = label.split("к Правилам КБО ")[-1].casefold()
    try:
        (entry,) = (
            row
            for row in rows
            if " ".join(row["label"].split()).casefold().endswith(name)
        )
        return (
            entry["label"].strip() == label
            and entry.get("startDate") == listed.isoformat()
            and entry["endDate"] is None
            and entry.get("url") is None
            and entry["file"].get("url") == url
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def registry_rows(soup):
    """Inspect the public 'Правила и условия' tab, without evaluating scripts."""
    try:
        (node,) = soup.select('script#__NEXT_DATA__[type="application/json"]')
        data = json.loads(node.string, object_pairs_hook=_distinct)
        parts = data["props"]["pageProps"]["collectionData"]["contentSections"]
        (tab,) = (
            t["page_tab"]
            for section in parts
            for t in section.get("tabs", [])
            if t.get("name") == "Правила и условия"
        )
        if tab.get("url") != "rules":
            return []
        active = [
            row
            for section in tab["contentSections"]
            if section.get("__component") == "sections.document-list-section"
            for row in section["list"]
            if row.get("status") == "ACTIVE"
        ]
        return [
            token
            for token, label, listed, url in (
                (REGISTRY_ROW, LABEL, EFFECTIVE, RULES),
                (DEPOSIT_ROW, DEPOSIT_LABEL, DEPOSIT_LISTED, DEPOSITS),
            )
            if _active(active, label, listed, url)
        ]
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return []


def _text(value):
    # Page numbers differ between the appendix and full collection. Preserve
    # punctuation, digits inside the clauses and every exception.
    return re.sub(r"\s+", "", re.sub(r"^\s*\d+\s+", "", value))


def attach(offer, registers, books, now):
    from . import placement_notices, store

    if not now or len(registers) != 1 or len(books) != 1:
        return offer
    register, book, appendix = registers[0], books[0], offer.sources[0]
    if (
        placement_notices.recent(registers, "tax", REGISTER, now, "page") is None
        or placement_notices.recent(books, "tax", RULES, now, "book") is None
        or placement_notices.recent([appendix], "tax", APPENDIX, now, "book") is None
        or book.item["hash"] != DIGEST
        or register.blocks.get(PANEL, "").splitlines().count(REGISTRY_ROW) != 1
        or now.astimezone(store.TZ).date() < EFFECTIVE
    ):
        return offer
    proof = [register.evidence(PANEL, REGISTRY_ROW)]
    for i in range(3):
        loc = f"Стр. {37 + i}"
        full = book.blocks.get(loc, "")
        single = appendix.blocks.get(f"Стр. {i + 1}", "")
        if not _text(full) or _text(full) != _text(single):
            return offer
        lines = [s.strip() for s in full.splitlines() if len(s.strip()) > 20]
        if not lines:
            return offer
        proof.append(book.evidence(loc, lines[0][:240]))
    return replace(
        offer,
        transfer_from=EFFECTIVE,
        estimate_from=None,
        sources=offer.sources + (register, book),
        proof=offer.proof + tuple(proof),
    )
