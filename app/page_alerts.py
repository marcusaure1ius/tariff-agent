"""Recognise a change of published wording without creating a rate or a news story."""

import re
from decimal import Decimal

from . import (
    official_pages,
    roster,
    sber_overnight,
    site_packages,
    sources,
    tochka_grid,
    ubrr_history,
)
from . import placement_notices as terms
from .source_map import PLACEMENTS, URAL_CLASSIC

# The same source may also sell a different product. Recognise the whole
# paragraph including audience and limits, even for a single number.
HEADLINES = {
    ("sber", PLACEMENTS["sber"]["deposit"]): (
        terms.FLOATING,
        "Депозит с плавающей ставкой · для новых клиентов",
        "до ",
    ),
    ("tochka", PLACEMENTS["tochka"]["overnight"]): (
        terms.AUTO,
        "Автоовернайт для резидентов РФ · от 3 млн до 1 млрд ₽",
        "",
    ),
}


def product(bank, url):
    """Label the observed section, even when a URL also sells another product."""
    key = bank, url
    if key in {
        ("sber", PLACEMENTS["sber"]["deposit"]),
        ("uralsib", URAL_CLASSIC),
        ("tochka", tochka_grid.URL),
        ("ubrr", ubrr_history.DETAIL),
        ("ubrr", ubrr_history.CATALOG),
    }:
        return "deposit"
    if key == ("tochka", PLACEMENTS["tochka"]["overnight"]):
        return "overnight"
    return "" if sources.placement_topics(bank, url) else "rko"


def advertised(bank, url, text):
    if (bank, url) == ("uralsib", URAL_CLASSIC):
        if found := terms.classic_section(text):
            return "Депозит «Классический»", "до ", found[1]
    elif entry := HEADLINES.get((bank, url)):
        pattern, title, prefix = entry
        if match := terms.headline(pattern, text):
            return title, prefix, match[1].replace(".", ",")
    return None


def amount(value):
    return Decimal(value.replace(" ", "").replace(",", "."))


# Compare whole rows only. Multiple packages, a modified qualifier, or
# omitted context must never turn "from" into an exact fee.
RUB = r"(?P<number>(?:0|[1-9][0-9]{0,8}|[1-9][0-9]{0,2}(?: [0-9]{3}){1,2})(?:[,.][0-9]{1,2})?) (?:₽|руб\.?)"
PERCENT = r"(?P<number>[0-9]{1,2}(?:[,.][0-9]{1,3})?) ?%"
ROWS = {
    "Ведение счёта": r"(?:Ведение|Обслуживание) сч[её]та "
    + RUB
    + r"(?: в месяц|/мес\.?)",
    "Переводы физлицам без комиссии": r"Переводы (?:физическим лицам|физлицам) до "
    + RUB
    + r"(?: в месяц)? без комиссии",
    "Переводы физлицам сверх лимита": r"Переводы (?:физическим лицам|физлицам) сверх лимита "
    + PERCENT,
    "Снятие наличных": r"Снятие наличных(?: в банкоматах)? " + PERCENT,
    "Платёж в другой банк сверх лимита": r"Плат[её]ж в другой банк сверх лимита " + RUB,
}
FEES = {name: re.compile(pattern, re.I) for name, pattern in ROWS.items()}


def fee_rows(text):
    lines = text.splitlines()
    found = {}
    for i, line in enumerate(lines):
        for name, pattern in FEES.items():
            hit = pattern.fullmatch(line)
            if not hit:
                continue
            if name in found:
                return None
            found[name] = (hit["number"], line)
            lines[i] = line[: hit.start("number")] + "#" + line[hit.end("number") :]
            break
    return lines, found


def describe(bank, url, older, newer, *, complete, detail=None):
    if (bank, url) == ("tochka", tochka_grid.URL):
        changes = tochka_grid.edits(older, newer, complete=complete)
        if not changes:
            return None
        if detail is not None:
            detail["termChanges"] = changes
        return tochka_grid.summary(changes)
    if site_packages.OUTSIDE.search(older) or site_packages.OUTSIDE.search(newer):
        return None
    if sources.placement_topics(bank, url):
        prev = advertised(bank, url, older)
        now = advertised(bank, url, newer)
        if (
            not prev
            or not now
            or prev[:2] != now[:2]
            or amount(prev[2]) == amount(now[2])
        ):
            return None
        title, prefix, raw = now
        return title, f"{prefix}{prev[2]}% → {prefix}{raw}% годовых"
    if (bank, url) in site_packages.PANELS:
        changes = site_packages.edits(bank, url, older, newer)
        if changes:
            if detail is not None:
                detail["packageChanges"] = changes
            return site_packages.summary(changes)
    if not complete or url not in sources.BANKS.get(bank, ("", ()))[1]:
        return None
    earlier, later = fee_rows(older), fee_rows(newer)
    if (
        not earlier
        or not later
        or earlier[0] != later[0]
        or earlier[1].keys() != later[1].keys()
    ):
        return None
    changes = []
    for name, (before, line) in earlier[1].items():
        after, current = later[1][name]
        if amount(before) != amount(after):
            changes.append(f"{line} → {current}")
    if changes:
        return "РКО · условия на странице банка", ". ".join(changes)
    return None


def observed(p, check):
    """Only a successful visit in this exact capture can certify freshness."""
    if (
        not check.get("captureId")
        or p.get("latestCheck") != check["captureId"]
        or p.get("last") != check.get("date")
        or p["url"] != p["source"]
        or not p["url"].startswith("https://")
    ):
        return False
    key = roster.key(p)
    receipts = [
        visit
        for visit in check.get("attempts", ())
        if visit.get("url") and roster.key(visit) == key
    ]
    return bool(
        len(receipts) == 1
        and receipts[0]["url"] == p["url"]
        and receipts[0].get("kind") in {"page", "terms"}
        and receipts[0].get("channel", "tariffs") == "tariffs"
        and receipts[0].get("state") == "ok"
        and not receipts[0].get("deferredAt")
    )


def revisions(state, check):
    """Require a successful scoped request for BOTH observations. A retry may
    establish a baseline. It cannot publish the same edit a second time.
    """
    capture = check.get("captureId")
    if not capture or not check.get("pageIds"):
        return
    versions = {p["id"]: p for p in state.get("official_pages", [])}
    for ref in check["pageIds"]:
        p = versions[ref]
        ubrr = ubrr_history.target(p)
        if (p.get("siteReceipt") and not ubrr) or not observed(p, check):
            continue
        link = p["url"]
        p["siteReceipt"] = p.get("siteReceipt") or capture
        if sber_overnight.target(p):
            event = sber_overnight.event(p, versions, official_pages.read_text)
            if event:
                yield event
        if ubrr and not ubrr_history.pair(
            p, check, versions, observed, official_pages.read_text
        ):
            continue
        old = versions.get(p["previous"])
        if not site_packages.same_scope(old, p):
            continue
        try:
            prior = official_pages.read_text(old)
            current = official_pages.read_text(p)
        except (OSError, ValueError):
            # Damaged previous evidence must not block archiving the new page.
            continue
        detail = {}
        if ubrr:
            edits = ubrr_history.edits(
                old, p, versions, prior, current, official_pages.read_text
            )
            if not edits:
                continue
            detail["termChanges"] = edits
            change = ubrr_history.summary(edits)
        else:
            change = describe(
                p["bank"],
                link,
                prior,
                current,
                complete=not (p["clipped"] or old["clipped"]),
                detail=detail,
            )
        if change:
            title, body = change
            yield dict(
                id="site:" + ref,
                event=ref,
                previous=old["id"],
                scope="system",
                date=p["last"],
                bank=p["bank"],
                url=link,
                title=title,
                body=body,
                region=p["region"],
                segment=p["segment"],
                kind="site.revised",
                **detail,
            )
