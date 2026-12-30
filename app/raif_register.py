"""Read only the deposit section of the corporate forms register."""

import hashlib
from urllib.parse import urljoin

REGISTER = "https://www.raiffeisen.ru/corporate/documents/"
ROOT = "https://www.raiffeisen.ru/static/common/corporate/contracts/deposits/"
RULES = ROOT + "obshie_usloviya_deposits_middle.pdf"
AMEND = ROOT + "Pril2_soglashenie_o_rastorjenii_deposits_Middle.pdf"
TIMES = ROOT + "sot_deposits.pdf"
ORDER = (RULES, AMEND, TIMES)
SECTION = "74c8ae0a47b25924f8fbd050580c5ad42952f520d3397cef840a1d398065059b"
TITLE = "Депозиты"


def clean(tag):
    return " ".join(tag.get_text(" ", strip=True).split())


def section(doc):
    """Both links in each row must agree. A date belongs only to its row."""
    try:
        (title,) = (n for n in doc.select("h6") if clean(n) == TITLE)
        matched = [
            a
            for a in doc.select("a[href]")
            if urljoin(REGISTER, a["href"]).startswith(ROOT)
        ]
        if [urljoin(REGISTER, a["href"]) for a in matched] != [
            v for u in ORDER for v in (u, u)
        ]:
            return None
        panel = matched[0].find_parent(class_="AccordeonItem")
        if (
            panel is None
            or panel.find_previous(["h2", "h3", "h4", "h5", "h6"]) is not title
            or hashlib.sha256(clean(panel).encode()).hexdigest() != SECTION
            or doc.find("base")
        ):
            return None
        lines = [TITLE]
        for url, el in zip(ORDER, panel.select("div.File"), strict=True):
            first, second = el.select("a[href]")
            if any(urljoin(REGISTER, a["href"]) != url for a in (first, second)):
                return None
            (info,) = el.select(".FileInfo")
            (size,) = info.select(".FileSize")
            (name,) = info.select("a.FileName")
            if name is not second or clean(first) != "pdf" or not clean(name):
                return None
            label = clean(info).removesuffix(clean(size)).strip()
            if not label.startswith(clean(name)):
                return None
            lines.extend([label, url])
        return "\n".join(lines)
    except (KeyError, ValueError, TypeError, AttributeError):
        return None
