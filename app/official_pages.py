"""Versioned public product text, separate from news, documents and verified amounts."""

import hashlib
import os
import re
import stat
from collections import Counter
from datetime import datetime
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from . import (
    bspb_rules,
    raif_register,
    sber_overnight,
    site_packages,
    store,
    tochka_grid,
    ubrr_history,
)
from . import fingerprints as fp
from .browser import valid_url
from .collect import trusted
from .documents import clean
from .sources import EXTRA, canonical, inventory, registry

LIMIT = 40000
SIGNAL = re.compile(
    r"срок[аи]?\b|годовых|пополнен|досрочн|начислен|выплат[ыа]|процент|депозит|овернайт|копилк|тариф|комисси|остат[ко]|накопительн|резервир|стоимость обслуживан|сняти[ея]|перевод[ыа]? |акци[яи] |ставк[аиу]|бесплатно|\d\s*(?:%|₽|руб)",
    re.I,
)
NOISE = re.compile(
    r"файл[ыа]? cookie|использу\w* cookie|рекламны[хе] сообщен|политик[ауи] конфиденциальности",
    re.I,
)
EXCLUDED = re.compile(
    r"/(?:press(?:-center)?|news|blog|novosti|article|auth|login)(?:/|$)", re.I
)


def sample(html, profile, final):
    """Only the text of a public page. No script, input values, tracking state or markup."""
    if not profile or profile.get("kind") not in ("terms", "page"):
        return None
    if not valid_url(final) or EXCLUDED.search(urlsplit(final).path):
        return None
    doc = BeautifulSoup(html.replace("\x00", ""), "html.parser")
    if raif_register.REGISTER in (profile["url"], final):
        if (
            profile["url"] != final
            or profile["kind"] != "page"
            or not (body := raif_register.section(doc))
        ):
            return None
        return dict(
            source=profile["url"],
            url=final,
            title="Депозиты · формы и сроки",
            region=profile.get("region", ""),
            segment=profile.get("segment", ""),
            clipped=False,
            text=body,
            hash=hashlib.sha256(body.encode()).hexdigest(),
        )
    catalog = profile["url"] == final == tochka_grid.URL
    table = tochka_grid.table(doc) if catalog and profile["kind"] == "page" else None
    registry_rows = (
        bspb_rules.registry_rows(doc)
        if profile["url"] == final == bspb_rules.REGISTER and profile["kind"] == "terms"
        else []
    )
    root = doc.select_one("main,[role=main]") or doc.body or doc
    for el in root.select(
        'script,style,noscript,template,iframe,form,nav,footer,button,svg,[hidden],[aria-hidden="true"],input,textarea,select'
    ):
        el.decompose()
    title = root.find("h1")
    name = clean(
        title.get_text(" ", strip=True) if title else profile.get("title", "")
    )[:220]
    for el in root.select("h1,h2,h3,h4,h5,h6,p,li,tr,dt,dd,section,article,div,br"):
        el.insert_before("\n")
        el.insert_after("\n")
    # Keep adjacent section headings and limiting clauses, not just the attractive number.
    lines = [clean(x) for x in root.get_text(" ").splitlines() if x.strip()]
    lines = [s for s in lines if s and not NOISE.search(s)]
    relevant = {
        j
        for i, s in enumerate(lines)
        if SIGNAL.search(s)
        for j in range(max(0, i - 3), min(len(lines), i + 5))
    }
    if not relevant:
        return None
    chosen = []
    last = None
    for i in sorted(relevant):
        if last is not None and i != last + 1:
            chosen.append("[…]")
        if not chosen or lines[i] != chosen[-1]:
            chosen.append(lines[i])
        last = i
    # Only project a row parsed from the public document list. Text from
    # the visible page must never impersonate this metadata.
    if final == bspb_rules.REGISTER:
        chosen = registry_rows + [
            line for line in chosen if line not in bspb_rules.KNOWN
        ]
    if tochka_grid.URL in (profile["url"], final):
        chosen = tochka_grid.annotate(chosen, table)
    text = "\n".join(chosen)
    if len(text) < 24:
        return None
    return dict(
        source=profile["url"],
        url=final,
        title=name or "Условия на сайте",
        region=profile.get("region", ""),
        segment=profile.get("segment", ""),
        clipped=len(text) > LIMIT or len(lines) != len(relevant),
        text=text[:LIMIT],
        hash=hashlib.sha256(text[:LIMIT].encode()).hexdigest(),
    )


def capture_page(prior, page, profile, html):
    """Preserve the actual public index, not a reconstruction of its metadata.

    A crawl can see the same URL first via HTTP and then in Chromium.
    The latter strips all scripts, including the index. Keep one whole
    snapshot from this visit. Never copy a row into a different version.
    """
    if (
        prior
        and profile.get("kind") == "terms"
        and prior["url"] == page["url"] == page["source"] == bspb_rules.REGISTER
        and not (page["region"] or page["segment"])
        and prior["source"] == profile.get("url") == bspb_rules.REGISTER
        and not any(p.get(k) for p in (profile, prior) for k in ("region", "segment"))
        and prior["text"].partition("\n")[0] in bspb_rules.KNOWN
        and "__NEXT_DATA__" not in html
    ):
        return prior
    if (
        prior
        and profile.get("kind") == "page"
        and prior["source"]
        == prior["url"]
        == page["url"]
        == page["source"]
        == profile.get("url")
        == tochka_grid.URL
        and not any(
            p.get(k)
            for p in (prior, page, profile)
            for k in ("clipped", "region", "segment")
        )
        and "self.__next_f.push(" not in html
        and tochka_grid.read(prior["text"])
        and [
            x for x in prior["text"].splitlines() if not x.startswith(tochka_grid.MARK)
        ]
        == page["text"].splitlines()
    ):
        return prior
    return page


def text_path(key):
    if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise ValueError("Неизвестная редакция страницы")
    folder = store.ROOT / "page-text"
    if folder.is_symlink():
        raise ValueError("Текст страницы должен храниться в каталоге данных")
    return folder / (key + ".txt")


def read_text(item):
    key = item.get("hash")
    path = text_path(key)
    # Read the same regular file we inspect. A broken cache entry must
    # never cause a reader to block or load an arbitrary volume of bytes.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= LIMIT * 4:
            raise ValueError("Неизвестный формат текста страницы")
        body = handle.read(LIMIT * 4 + 1)
    if len(body) != info.st_size or hashlib.sha256(body).hexdigest() != key:
        raise ValueError("Текст не совпал с сохранённой редакцией")
    text = body.decode()
    if len(text) > LIMIT:
        raise ValueError("Сохранённый текст превышает лимит")
    return text


def store_text(key, text):
    file = text_path(key)
    body = text.encode()
    if not 0 < len(text) <= LIMIT or hashlib.sha256(body).hexdigest() != key:
        raise ValueError("Текст не совпал с полученной редакцией")
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        if read_text({"hash": key}) == text:
            return
    except (FileNotFoundError, ValueError):
        # A fresh copy verified against its own content address repairs
        # the missing or damaged bytes. Don't advance the timestamp first.
        pass
    temp = file.parent / store.uid()
    if file.exists() and not file.is_file():
        raise ValueError("Ожидается обычный файл текста страницы")
    out = temp.open("xb")
    try:
        with out:
            out.write(body)
        temp.replace(file)
    finally:
        temp.unlink(missing_ok=True)


def same_edition(last, item):
    # The text digest covers excerpts only. A title may be outside them.
    return (
        last is not None
        and all(last[k] == item[k] for k in ("hash", "url", "source"))
        and last["title"] == item["title"][:220]
        and last.get("clipped") is item.get("clipped", True)
    )


def merge(s, bank, pages, at, capture):
    if not pages or bank not in registry(s):
        return []
    roster = {
        (canonical(r["url"]), r["region"], r["segment"])
        for r in inventory(s, bank)
        if r["kind"] in ("terms", "page")
    }
    domains = [
        urlsplit(link).hostname.removeprefix("www.") for link in registry(s)[bank][1]
    ] + EXTRA.get(bank, [])
    saved = []
    seen = set()
    versions = s.setdefault("official_pages", [])
    for item in pages:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(k), str)
            for k in ("source", "region", "segment", "text", "hash", "title", "url")
        ):
            continue
        source, region, segment = (item[k] for k in ("source", "region", "segment"))
        key = (canonical(source), region, segment)
        body = item["text"]
        if (
            key not in roster
            or key in seen
            or not valid_url(source)
            or not valid_url(item["url"])
            or not trusted(item["url"], domains)
            or EXCLUDED.search(urlsplit(item["url"]).path)
            or not isinstance(item.get("clipped", True), bool)
            or not body
            or len(body) > LIMIT
            or hashlib.sha256(body.encode()).hexdigest() != item["hash"]
        ):
            continue
        seen.add(key)
        series = fp.digest([bank, key])
        last = next(
            (x for x in versions if x["series"] == series and x["active"]), None
        )
        if last and datetime.fromisoformat(at) < datetime.fromisoformat(last["last"]):
            continue
        store_text(item["hash"], body)
        if same_edition(last, item):
            last.update(last=at, latestCheck=capture)
            saved.append(last["id"])
            continue
        if last:
            last["active"] = False
        entry = dict(
            id=store.uid(),
            series=series,
            bank=bank,
            source=source,
            url=item["url"],
            region=region,
            segment=segment,
            title=item["title"][:220],
            hash=item["hash"],
            clipped=item.get("clipped", True),
            first=at,
            last=at,
            active=True,
            previous=last["id"] if last else None,
            capture=capture,
            latestCheck=capture,
        )
        versions.insert(0, entry)
        saved.append(entry["id"])
    return saved


def details(item, versions):
    before = next((x for x in versions if x["id"] == item["previous"]), None)
    current = read_text(item)
    old = ""
    unavailable = bool(item.get("previous")) and before is None
    if before:
        try:
            old = read_text(before)
        except (ValueError, OSError):
            # The current edition is still readable. Never turn a missing
            # earlier file into an apparent addition of every current line.
            unavailable = True
    prior = Counter(old.splitlines())
    now = Counter(current.splitlines())
    prior.pop("[…]", None)
    now.pop("[…]", None)
    comparable = before and not unavailable
    added = list((now - prior).elements()) if comparable else []
    removed = list((prior - now).elements()) if comparable else []
    changes = []
    terms = []
    if comparable and site_packages.same_scope(before, item):
        if (item["bank"], item["url"]) == ("tochka", tochka_grid.URL):
            terms = tochka_grid.edits(
                old,
                current,
                complete=not (before.get("clipped") or item.get("clipped")),
            )
        elif ubrr_history.target(item):
            terms = ubrr_history.edits(
                before, item, {p["id"]: p for p in versions}, old, current, read_text
            )
        changes = site_packages.edits(item["bank"], item["url"], old, current)
    return dict(
        **item,
        **(
            {
                "overnightSummary": sber_overnight.panel(
                    item, versions, current, read_text
                )
            }
            if sber_overnight.registered(item)
            else {}
        ),
        packageTerms=site_packages.published(item["bank"], item, current)
        if item.get("siteReceipt")
        else [],
        packageChanges=changes,
        termChanges=terms,
        text=current,
        previousDate=before["last"] if before else None,
        previousUnavailable=unavailable,
        previousClipped=before.get("clipped", True) if before else None,
        previousTitle=before["title"] if before else None,
        addressChanged=bool(
            before
            and (before["source"] != item["source"] or before["url"] != item["url"])
        ),
        sameText=bool(comparable and old == current),
        limited=(len(added) > 30 or len(removed) > 30),
        added=added[:30],
        removed=removed[:30],
    )
