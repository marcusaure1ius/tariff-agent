"""Literal instructions for immutable public bank editions. Never execute document text."""

import re
import time
import unicodedata
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field, field_validator

from . import browser, snapshots, store
from .model_gateway import Strict

BANK_LIMIT = 24
CHAR_LIMIT = 9_000_000
Fragment = Annotated[str, Field(min_length=2, max_length=150)]


def clean(text):
    return " ".join(
        unicodedata.normalize("NFKC", str(text)).replace("\xad", "").split()
    )


def norm(text):
    return clean(text).casefold().replace("ё", "е")


class Rule(Strict):
    file: str = Field(default="", max_length=140)
    section: str = Field(default="", max_length=105)
    phrases: list[Fragment] = Field(min_length=1, max_length=8)
    require: list[Fragment] = Field(default_factory=list, max_length=5)
    exclude: list[Fragment] = Field(default_factory=list, max_length=5)

    @field_validator("phrases", "require", "exclude")
    @classmethod
    def fragments(cls, items):
        if any(len(norm(x)) < 2 for x in items):
            raise ValueError("Слишком короткая фраза")
        return list(dict.fromkeys(clean(x) for x in items))


class Check(Strict):
    bank: str = Field(pattern="^[a-z][a-z0-9_-]{1,39}$")
    action: Literal["trial", "read"]
    rule: Rule
    prior: Rule | None = None
    expected: str = Field(default="", max_length=150)
    sample: dict[str, str] = Field(default_factory=dict, max_length=BANK_LIMIT)
    hints: dict[str, str] = Field(default_factory=dict, max_length=120)


def key(book):
    return sha256(
        (
            book["id"]
            + ":"
            + book["hash"]
            + ":"
            + str(book.get("textKey") or "")
            + ":"
            + str(book.get("title") or "")
            + ":"
            + str(book.get("url") or "")
        ).encode()
    ).hexdigest()


def corpus(state, query):
    seen = set()
    docs = []
    for doc in state["docs"]:
        if (
            doc.get("bank") != query.bank
            or not doc.get("hash")
            or not browser.valid_url(doc.get("url") or "")
        ):
            continue
        if doc.get("referenceOnly") or doc.get("channel") in {
            "news",
            "press",
            "rss",
            "catalog",
        }:
            continue
        if not re.fullmatch("[a-f0-9]{32}", doc.get("id", "")):
            continue
        if query.sample:
            if query.sample.get(doc["id"]) != key(doc):
                continue
        elif not doc.get("active"):
            continue
        if doc["id"] in seen:
            continue
        seen.add(doc["id"])
        docs.append(doc)
    return sorted(docs, key=lambda x: (x.get("date", ""), x["id"]), reverse=True)


def extract(doc, pages, rule, hint=""):
    """One occurrence per edition. Recheck a learned location against current text."""
    if norm(rule.file) not in norm(doc.get("title", "") + " " + doc["url"]):
        return None, 0
    if hint == "!":
        return None, 0
    locations = list(pages)
    if hint in pages:
        locations.remove(hint)
        locations.insert(0, hint)
    inspected = 0
    for loc in locations:
        if norm(rule.section) not in norm(loc):
            continue
        inspected += 1
        text = clean(pages[loc])
        normalized = norm(text)
        for phrase in map(norm, rule.phrases):
            start = normalized.find(phrase)
            while start >= 0:
                a, b = max(0, start - 140), start + len(phrase) + 180
                excerpt = normalized[a:b]
                if all(norm(x) in excerpt for x in rule.require) and not any(
                    norm(x) in excerpt for x in rule.exclude
                ):
                    return dict(
                        doc=doc["id"],
                        location=loc,
                        bank=doc["bank"],
                        url="/api/file/" + doc["id"],
                        kind="fragment",
                        text=text[a:b],
                        date=(doc.get("date") or "")[:10],
                        title=doc.get("title") or "Сборник тарифов",
                        phrase=phrase,
                        reference=doc["url"],
                    ), inspected
                start = normalized.find(phrase, start + len(phrase))
    return None, inspected


def score(cases):
    positives = sum(c["expected"] for c in cases)
    found = sum(c["found"] for c in cases)
    hits = sum(c["correct"] and c["found"] for c in cases)
    return dict(
        documents=len(cases),
        positive=positives,
        matched=found,
        correct=hits,
        errors=sum(not c["correct"] for c in cases),
        coverage=round(hits / positives, 4) if positives else None,
        precision=round(hits / found, 4) if found else None,
        pages=sum(c["pages"] for c in cases),
        elapsedMs=round(sum(c["elapsed"] for c in cases), 3),
        tokens=0,
        cases=cases,
    )


def check_one(doc, pages, rule, expected, hint=""):
    begin = time.perf_counter()
    match, inspected = extract(doc, pages, rule, hint)
    elapsed = (time.perf_counter() - begin) * 1000
    yes = bool(expected and any(expected in norm(v) for v in pages.values()))
    valid = bool(match and expected in norm(match["text"])) if yes else not match
    stats = dict(
        doc=doc["id"],
        title=(doc.get("title") or "Документ")[:160],
        location=match["location"] if match else "",
        expected=yes,
        found=bool(match),
        correct=valid,
        pages=inspected,
        elapsed=round(elapsed, 4),
    )
    return match, stats


def execute(q: Check):
    started = time.monotonic()
    docs = corpus(snapshots.read("docs"), q)
    if q.sample and len(docs) != len(q.sample):
        return dict(
            problem="Изменился текст или состав контрольной выборки. Создайте отдельный навык для новой выборки."
        )
    trial = q.action == "trial"
    if trial and len(norm(q.expected)) < 4:
        return dict(problem="Укажите контрольную фразу из текста сборника.")
    primary = []
    baseline = []
    sample = {}
    marks = []
    items = []
    missing = 0
    scan_count = 0
    for d in docs[:BANK_LIMIT]:
        if time.monotonic() - started > 32:
            break
        fingerprint = key(d)
        hint = q.hints.get(fingerprint, "") if not trial else ""
        scan_count += 1
        if hint == "!":
            marks.append(dict(key=fingerprint, location="!", pages=0, reused=True))
            continue
        try:
            layer = store.pages(d)
            if not layer or sum(len(v) for v in layer.values()) > CHAR_LIMIT:
                raise ValueError
        except (ValueError, OSError, TypeError):
            missing += 1
            continue
        sample[d["id"]] = fingerprint
        if trial and q.prior:
            baseline.append(check_one(d, layer, q.prior, norm(q.expected))[1])
        match, stats = check_one(
            d, layer, q.rule, norm(q.expected) if trial else "", hint
        )
        primary.append(stats)
        if match:
            items.append(match)
        marks.append(
            dict(
                key=fingerprint,
                location=match["location"] if match else "!",
                pages=stats["pages"],
                reused=bool(hint),
            )
        )
    if trial:
        if not sample or not any(c["expected"] for c in primary):
            return dict(
                problem="Контрольная фраза не найдена в выбранных редакциях. Сверьте её с оригиналом."
            )
        if missing or scan_count != min(BANK_LIMIT, len(docs)):
            return dict(
                problem="Часть контрольных редакций не прочитана. Повторите после загрузки."
            )
        return dict(
            score=score(primary),
            baseline=score(baseline) if baseline else None,
            sample=sample,
            omitted=max(0, len(docs) - scan_count),
            proof=items[:3],
        )
    skipped = max(0, len(docs) - scan_count)
    summary = f"Обработано редакций · {len(marks)}. Найдено фрагментов · {len(items)}."
    if skipped or missing:
        summary += f" За пределами выборки · {skipped}. Недоступно · {missing}."
    return dict(
        items=items[:12],
        count=len(items),
        summary=summary,
        marks=marks,
        unavailable=bool(missing or skipped or not marks),
        measured=dict(
            pages=sum(m["pages"] for m in marks),
            reused=sum(m["reused"] for m in marks),
            documents=len(marks),
            elapsedMs=int((time.monotonic() - started) * 1000),
            tokens=0,
        ),
    )
