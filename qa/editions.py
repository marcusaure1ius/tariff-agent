"""Replay public originals using the application's parsers, without writing to the app.

The assessor passes a directory containing only immutable files named by SHA-256.
Missing or changed inputs abort the assessment. A document which the application
cannot read produces an empty prediction, never an exclusion from the sample.
"""

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from app import (
    crawl,
    documents,
    ocr,
    official_pages,
    placement_data,
    placement_terms,
    reading,
    regions,
    resolution,
    sources,
    store,
    terms,
    verification,
)
from app.capture_contract import identity
from qa import account_originals, deposit_pages, site_fees
from qa.quality import Change, Fact, Result


class MissingInput(ValueError):
    pass


def original(directory, digest):
    if directory is None or not re.fullmatch("[a-f0-9]{64}", digest):
        raise MissingInput("Требуется оригинал редакции")
    root = Path(directory).absolute()
    if not root.is_dir() or root.resolve() != root:
        raise MissingInput("Проверьте каталог с оригиналами")
    try:
        raw_fd = os.open(root / digest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(raw_fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or not 0 < info.st_size <= documents.MAX_BYTES
            ):
                raise MissingInput("Недопустимый формат или размер оригинала")
            data = handle.read(documents.MAX_BYTES + 1)
    except OSError:
        raise MissingInput("Редакция недоступна") from None
    if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != digest:
        raise MissingInput("Содержимое редакции изменилось")
    return data


def stamp(ref):
    return ref.observed.isoformat() + "T12:00:00+03:00"


@dataclass
class Pages:
    kind: str
    blocks: dict
    scans: dict


def document(blob):
    kind, pages = documents.read_file(blob)
    pages = {k: v.replace("\x00", "") for k, v in pages.items()}
    scans = ocr.recognize(blob, pages) if kind == "pdf" else {}
    if any(x.get("status") == "unavailable" for x in scans.values()):
        raise MissingInput("Для приёмки сканов заранее установите локальную модель OCR")
    return Pages(kind, pages, scans)


def blocks_for_rko(ref, blob):
    if ref.format == "html":
        doc = BeautifulSoup(blob.decode("utf-8", "replace"), "html.parser")
        for tag in doc.select("script,style,noscript,template"):
            tag.decompose()
        for url, i, text, _, _ in crawl.page_tables(doc, ref.url):
            yield url + "#table-" + str(i), Pages("txt", {f"Таблица {i + 1}": text}, {})
    elif ref.format == "document":
        pages = document(blob)
        if pages.kind != "zip":
            yield ref.url, pages


def references(bank, ref, directory):
    """Recover the caption from the frozen index, not a human-provided area."""
    empty = ([{}], "", None)
    if not ref.parent:
        return empty
    parent = ref.parent
    raw = original(directory, parent.digest)
    banks = sources.registry({})
    if bank not in banks or not any(
        sources.canonical(x["url"]) == sources.canonical(parent.url)
        and x["kind"] in ("page", "terms")
        for x in sources.inventory({}, bank)
    ):
        return empty
    domains = [
        urlsplit(u).hostname.removeprefix("www.") for u in banks[bank][1]
    ] + sources.EXTRA.get(bank, [])
    captions = set()
    proofs = {}
    all_titles = {ref.url: set()}
    for kind, link, title in crawl.banking_links(
        raw, parent.url, domains, file_captions=all_titles
    ):
        if kind != "file" or link != ref.url:
            continue
        captions.add(title)
        for area in regions.declaration(title, heading=True):
            proofs.setdefault(
                area,
                dict(
                    parent=parent.url,
                    areaEvidence=dict(
                        region=area, segment="", caption=title, source=parent.url
                    ),
                ),
            )
    if not captions:
        return empty
    # Only use a title from the matching hyperlink. Conflicting captions
    # cannot authenticate either edition of a workbook.
    if bank in verification.WORKBOOKS and (
        len(captions | all_titles[ref.url]) > 1 or parent.observed != ref.observed
    ):
        return empty
    page = None
    if bank in verification.WORKBOOKS:
        page = official_pages.sample(
            raw.decode("utf-8", "replace"),
            dict(kind="page", url=parent.url),
            parent.url,
        )
    return (
        list(proofs.values()) or [dict(parent=parent.url)],
        (next(iter(captions)) if len(captions) == 1 else ""),
        page,
    )


def link_check(state, doc, page):
    """Replay only the evidence inside the frozen pair. Never consult a live bank."""
    if not page or doc["capture"].get("parent") != page["url"]:
        return
    bank, at, capture = doc["bank"], doc["date"], doc["capture"]
    parent, url = page["url"], doc["url"]
    ids = official_pages.merge(state, bank, [page], at, capture["id"])
    if len(ids) != 1:
        return
    state.setdefault("checks", {})[bank] = dict(
        captureId=capture["id"],
        date=at,
        pageIds=ids,
        fileOrigins={url: parent},
        attempts=[
            dict(url=target, state="ok", channel="tariffs", at=at)
            for target in (url, parent)
        ],
        files=[
            dict(id=capture["id"], url=url, parent=parent, revision=capture["revision"])
        ],
    )


def rko_rows(bank, ref, raw, directory):
    locations, caption, listing = references(bank, ref, directory)
    if sources.placement_only({"bank": bank, "url": ref.url}):
        return
    # A named public panel may be present even when the page has no
    # HTML table. A separate tariff table is still processed below.
    yield from site_fees.read(bank, ref, raw)
    state = dict(
        docs=[],
        sources=[],
        history=[],
        notifications=[],
        audit=[],
        aliases={},
        rulings=[],
    )
    for url, pages, place in (
        (url, pages, place)
        for url, pages in blocks_for_rko(ref, raw)
        for place in locations
    ):
        blocks = pages.blocks
        observed = stamp(ref)
        capture = dict(
            id=identity(
                "blind.v1", bank, ref.digest, ref.parent.digest if ref.parent else ""
            ),
            observed=observed,
        )
        capture.update(place)
        profile = (
            {"region": place["areaEvidence"]["region"]}
            if "areaEvidence" in place
            else {}
        )
        capture["revision"] = identity(
            "revision.v1", bank, url, profile.get("region", ""), "", ref.digest
        )
        doc = dict(
            id=ref.digest + ":" + str(len(state["docs"])),
            url=url,
            bank=bank,
            hash=ref.digest,
            title=caption or "Контрольная редакция",
            key=store.source_key(url),
            date=observed,
            capture=capture,
            active=True,
            profile=profile,
            plan="",
            kind=pages.kind,
            ocr=pages.scans,
            start=terms.effective("\n".join(list(blocks.values())[:2])),
        )
        if not resolution.source_type(doc):
            continue
        rows = reading.enrich(
            bank,
            blocks,
            documents.extract(bank, blocks),
            ocr=pages.scans,
            profile=profile,
        )
        doc["rows"] = rows
        store.prepare_rows(state, doc, rows)
        state["docs"].insert(0, doc)
        link_check(state, doc, listing)
        verification.approve_verified(state, doc, blocks)
        for row in rows:
            if (
                row.get("amount") is None
                or not row.get("unit")
                or not row.get("service")
            ):
                continue
            loc = row["loc"] + (" · " + row["cell"] if row.get("cell") else "")
            base = Fact(
                anchor=loc,
                number=Decimal(str(row["amount"])),
                unit=row["unit"],
                service=row["service"],
                plan=row.get("plan") or "",
                region=row.get("region") or "",
                segment=row.get("segment") or "",
                start=row.get("start") or None,
                end=row.get("end") or None,
                condition=row.get("exception") or "",
                auto=bool(row.get("auto") and row.get("approved")),
            )
            yield base
            price = row.get("packagePrice") or {}
            if price.get("preferential") is not None:
                yield base.model_copy(
                    update={
                        "number": Decimal(str(price["preferential"])),
                        "condition": "Льготная плата по условиям пакета",
                    }
                )


def placement_input(bank, ref, blob):
    topics = sources.placement_topics(bank, ref.url)
    if not topics or official_pages.EXCLUDED.search(ref.url.split("?", 1)[0]):
        return None
    date = stamp(ref)
    item = dict(
        bank=bank, id=ref.digest, hash=ref.digest, url=ref.url, date=date, active=True
    )
    if ref.format == "html":
        # Match the public profile used by the collector. Only an exact
        # registered terms index can supply a dated rules entry.
        kind = (
            "terms"
            if any(
                item["kind"] == "terms" and item["url"] == ref.url
                for item in sources.inventory({}, bank)
            )
            else "page"
        )
        sample = official_pages.sample(
            blob.decode("utf-8", "replace"), dict(kind=kind, url=ref.url), ref.url
        )
        if not sample:
            return None
        item.update(
            hash=sample["hash"], clipped=sample["clipped"], source=sample["source"]
        )
        blocks = {"На сайте банка": sample["text"]}
        kind = "page"
    else:
        pages = document(blob)
        if pages.kind not in ("pdf", "docx", "xlsx", "xls"):
            return None
        item.update(kind=pages.kind, ocr=pages.scans)
        blocks = pages.blocks
        kind = "book"
    m = placement_data.Material(
        bank, topics, kind, item, dict(state="ok", at=date, url=ref.url)
    )
    m.__dict__["blocks"] = blocks
    return m


def decimal_text(n):
    return (
        format(n, "f").rstrip("0").rstrip(".")
        if "." in format(n, "f")
        else format(n, "f")
    )


def placement_values(offer, observed, issues):
    rules = offer.rules
    condition = (offer.variant or {}).get("label", "")
    approved = offer.quality(observed)[
        0
    ] == "verified" and not placement_terms.conflicts(offer, issues)

    def locate(early, share):
        # Point to the actual price grid, not the cover sheet of the agreement.
        evidence = offer.proof
        if offer.code == "sber-reserve" and share:
            proof = next(
                p
                for p in evidence
                if p["kind"] == "page" and "автопополнение от" in p["quote"].lower()
            )
        elif offer.code in {"sber-demand", "sber-reserve"}:
            proof = next(
                p
                for p in evidence
                if p["kind"] == "book" and "процентная ставка" in p["quote"].lower()
            )
        elif offer.code.startswith("tbank-classic-"):
            proof = evidence[5 if early else 2]
        elif offer.code == "bspb-tax" and not early and rules.base:
            proof = next(
                p for p in evidence if p["kind"] == "page" and "100 000" in p["quote"]
            )
        elif early:
            proof = next(
                (
                    p
                    for p in evidence
                    if "досроч" in p["quote"].lower() or "0,01%" in p["quote"]
                ),
                evidence[-1],
            )
        else:
            proof = evidence[0]
        member = next(m for m in offer.sources if m.item["hash"] == proof["hash"])
        return member.item["id"][:12] + " · " + proof["loc"]

    def rate(amount, criteria, unit="% годовых", *, early=False):
        share = unit == "% поступления"
        # Interest and automatic transfers can be published separately.
        # Neither the other clause's date nor first observation dates this one.
        applicable = offer.transfer_from if share else offer.rate_from
        return Fact(
            anchor=locate(early, share),
            number=amount,
            unit=unit,
            service=offer.product,
            plan=offer.title,
            region="",
            segment="",
            start=applicable or offer.start,
            end=offer.end,
            condition=" · ".join(filter(None, [rules.currency, condition, criteria])),
            auto=approved,
        )

    for t in rules.terms:
        term = (
            f"{t.from_days}–{t.days}"
            if t.from_days and t.from_days != t.days
            else str(t.days)
        )
        yield rate(t.rate, f"срок {term} дн.")
    for w in rules.windows:
        yield rate(w.rate, f"{w.start}–{w.end} МСК")
    if rules.early_rate is not None:
        yield rate(rules.early_rate, "досрочный возврат", early=True)
    for label, grid in (("остаток", rules.base), ("промопериод", rules.intro)):
        if grid:
            lower = decimal_text(grid.above) if grid.above is not None else "0"
            for tier in grid.tiers:
                upper = decimal_text(tier.until) if tier.until is not None else "∞"
                yield rate(tier.rate, f"{label} {lower}…{upper}")
                lower = upper
    if rules.transfer:
        if rules.share_min > 0:
            yield rate(rules.share_min, "минимальная доля отчислений", "% поступления")
        if rules.share_max < 100:
            yield rate(rules.share_max, "максимальная доля отчислений", "% поступления")


def read_facts(obs, ref, directory):
    # Read and verify every supplied input, even an unknown or unusable appendix.
    originals = [
        (item, original(directory, item.digest)) for item in (ref, *ref.related)
    ]
    if obs.product == "rko":
        return list(rko_rows(obs.bank, ref, originals[0][1], directory))
    if obs.product == "savings" and obs.bank in {"delo", "psb"}:
        return account_originals.facts(obs.bank, ref, originals, placement_input)
    materials = []
    for item, data in originals:
        m = placement_input(obs.bank, item, data)
        if m and obs.product in m.topics:
            materials.append(m)
    if not materials or not any(m.item["id"] == ref.digest for m in materials):
        return []
    now = datetime.fromisoformat(stamp(ref)).astimezone(ZoneInfo("Europe/Moscow"))
    if obs.product == "deposit" and obs.bank in {"tochka", "ubrr"}:
        return deposit_pages.facts(obs.bank, ref, materials, now)
    found, issues = placement_terms.extract(materials, now=now)
    return [
        f
        for o in found
        if o.product == obs.product
        and not o.example
        and any(m.item["id"] == ref.digest for m in o.sources)
        for f in placement_values(o, now, issues)
    ]


def compare(old, new, *, clauses=False):
    def key(f):
        return f.service, f.plan, f.unit, f.region, f.segment, f.condition

    def grouped(values):
        groups = {}
        for value in values:
            groups.setdefault(key(value), []).append(value)
        return groups

    left, right = grouped(old), grouped(new)
    # Missing or ambiguous readings cannot by themselves prove withdrawal or launch.
    for ident, rows in right.items():
        previous = left.get(ident, [])
        if len(rows) == len(previous) == 1:
            a, b = previous[0], rows[0]
            if (
                a.auto
                and b.auto
                and a.number != b.number
                and a.start
                and b.start
                and b.start >= a.start
            ):
                yield Change(before=a, after=b, effective=b.start)
    if not clauses:
        return

    # A fee can stay unchanged while a cited exception changes. Only a
    # one-to-one handover at the same cell and contiguous dates qualifies.
    def by_cell(values):
        result = {}
        for f in values:
            result.setdefault(
                (f.anchor, f.service, f.plan, f.unit, f.region, f.segment), []
            ).append(f)
        return result

    cells = by_cell(old)
    for cell, rows in by_cell(new).items():
        before = cells.get(cell, [])
        if len(before) != 1 or len(rows) != 1:
            continue
        a, b = before[0], rows[0]
        if (
            a.auto
            and b.auto
            and a.start
            and a.end
            and b.start
            and a.number == b.number
            and a.start <= a.end
            and b.start - a.end == timedelta(days=1)
            and a.condition
            and b.condition
            and a.condition != b.condition
        ):
            yield Change(before=a, after=b, effective=b.start)


def replay(obs, directory):
    if obs.kind == "news":
        raise ValueError("Публикация обрабатывается общей логикой Market Watch")

    def parse(ref):
        try:
            return read_facts(obs, ref, directory)
        except MissingInput:
            raise
        except (ValueError, ArithmeticError):
            # Preserve omissions from unreadable originals in the denominator.
            return []

    current = parse(obs.materials[-1])
    if obs.kind == "terms":
        return Result(facts=current)
    previous = parse(obs.materials[0])
    return Result(
        changes=list(compare(previous, current, clauses=obs.product == "rko"))
    )
