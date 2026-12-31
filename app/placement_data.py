"""Public business product evidence. An attempted URL is not a quote."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from . import (
    catalog,
    observations,
    official_pages,
    placement_archive,
    placement_notices,
    roster,
    sources,
    store,
)
from .capture_contract import identity
from .collect import trusted
from .source_map import TOPIC

PRODUCTS = {"rko": "РКО", **sources.DIRECTIONS}
STATES = {
    "verified": "Условия подтверждены",
    "individual": "Индивидуальная ставка",
    "private": "Нет публичных условий",
    "absent": "Продукта нет",
    "partial": "Часть источников недоступна",
    "failed": "Ошибка проверки",
    "review": "Нужна сверка",
    "candidate": "Ссылка из каталога",
    "stale": "Данные устарели",
    "waiting": "Ещё не проверено",
    "unknown": "Источник не найден",
}
FINAL = {"verified", "individual", "private", "absent"}
ISSUE = {"error", "parse_error"}
RETAIL = re.compile(
    r"для\s+(?:физических лиц|физлиц|частных лиц)|розничн\w+ клиент", re.I
)
LINK_KINDS = {"terms", "page", "file"}
# Necessary, not sufficient. Each hit still has to pass the full-line patterns.
STATUS_WORDS = (
    "предлага",
    "предоставля",
    "открыва",
    "индивидуально",
    "публикуют",
    "доступны",
)


def candidate_lines(blocks):
    """Scan each edition once. Substrings never establish a status by themselves."""
    for loc, text in blocks.items():
        lowered = text.lower()
        if not any(word in lowered for word in STATUS_WORDS):
            continue
        for line in text.splitlines():
            if not line:
                continue
            normalized = " ".join(line.split()).lower().strip(" .")
            if len(normalized) <= 240 and any(
                word in normalized for word in STATUS_WORDS
            ):
                yield loc, line.strip()


def stamp(value):
    return observations.instant(value)


def status_sentence(line, product):
    """Closed patterns only. A nearby maximum, missing paragraph or empty result proves nothing."""
    line = " ".join(line.split()).lower().strip(" .")
    if len(line) > 240 or RETAIL.search(line):
        return None
    name = rf"(?:{TOPIC[product]})"
    actor = r"(?:для (?:ип и юридических лиц|юридических лиц и ип|бизнеса|компаний))"
    if re.fullmatch(
        rf"(?:банк )?не (?:предлагает|предоставляет|открывает) {name} {actor}|{name} {actor} (?:не предоставляется|не предлагается|не открывается|не предоставляются|не предлагаются|не открываются)",
        line,
    ):
        return "absent"
    if re.fullmatch(
        rf"(?:процентная )?ставка по {name}(?: {actor})? (?:определяется|устанавливается|рассчитывается|согласовывается) индивидуально(?: для каждого клиента)?",
        line,
    ):
        return "individual"
    if re.fullmatch(
        rf"(?:условия|ставки) по {name}(?: {actor})? (?:не публикуются|доступны только (?:в личном кабинете|после авторизации|в интернет-банке))",
        line,
    ):
        return "private"
    return None


def file_scope(item):
    return item["url"], item.get("region", ""), item.get("segment", "")


def file_manifest(check):
    """Index exact links in one capture. Multiple versions at a scope are ambiguous."""
    entries = check.get("files")
    if not isinstance(entries, (list, tuple)):
        return {}
    result = {}
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("url"), str):
            continue
        key = file_scope(entry)
        if all(isinstance(part, str) for part in key):
            result[key] = entry if key not in result else None
    return result


def file_revision(item, when, check, receipt, parsed):
    """A repeated GET must identify the bytes read in this particular check."""
    if (
        not receipt
        or receipt.get("parseFailure")
        or not check.get("captureId")
        or receipt.get("id") != check["captureId"]
        or item.get("channel", "tariffs") != "tariffs"
        or item.get("state") != "ok"
    ):
        return None
    revision = receipt.get("revision")
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{64}", revision):
        return None
    try:
        if (
            receipt.get("observed") and parsed(receipt["observed"]) != parsed(when)
        ) or parsed(when) > parsed(check.get("date")):
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return revision


def attempts(s, banks=None):
    """Collapse transports for the same timestamp but keep exact geography and failed parses."""
    index = {}
    latest_slot = {}
    received = defaultdict(dict)
    scopes = {}
    priority = {"parse_error": 4, "ok": 3, "error": 2}
    instants = {}

    def parsed(value):
        if value not in instants:
            instants[value] = stamp(value)
        return instants[value]

    history = [
        (row["key"], row) for row in s.get("check_history", []) if row.get("key")
    ]
    for bank, check in [*history, *s.get("checks", {}).items()]:
        if banks is not None and bank not in banks:
            continue
        indexed = "captureId" in check or "files" in check
        files = file_manifest(check) if indexed else {}
        for item in check.get("attempts", []):
            if not item.get("url") or item.get("channel") in {"news", "catalog"}:
                continue
            # An address can occur in many runs and on multiple transports.
            raw = file_scope(item)
            if raw not in scopes:
                scopes[raw] = roster.key(item)
            key = bank, scopes[raw]
            previous = index.get(key)
            when = item.get("at") or check.get("date")
            if not when:
                continue
            if item.get("state") == "deferred":
                if key not in latest_slot or parsed(when) > parsed(latest_slot[key]):
                    latest_slot[key] = when
                continue
            revision = (
                file_revision(item, when, check, files.get(raw), parsed)
                if indexed
                else None
            )
            if revision:
                prior = received[key].get(revision)
                if not prior or parsed(when) > parsed(prior):
                    received[key][revision] = when
            if previous and (
                parsed(previous["at"]),
                priority.get(previous["state"], 0),
            ) >= (parsed(when), priority.get(item.get("state"), 0)):
                continue
            visit = dict(item, at=when)
            if indexed:
                visit["_edition"] = revision
            if "pageIds" in check or check.get("captureId"):
                # Keep the manifest on its own visit, even if a newer
                # partial check only touched another address.
                visit["_pages"] = (
                    check.get("pageIds") or (),
                    check.get("captureId"),
                    check.get("date"),
                )
            index[key] = visit
    for key, editions in received.items():
        index[key]["_received"] = editions
    for key, at in latest_slot.items():
        if key not in index:
            index[key] = dict(
                state="deferred", at=at, reason="Ссылка ожидает следующего обхода"
            )
        elif parsed(index[key]["at"]) < parsed(at):
            index[key]["deferredAt"] = at
    return index


@dataclass
class Material:
    bank: str
    topics: tuple
    kind: str
    item: dict
    attempt: dict

    @property
    def url(self):
        return self.item.get("source") or self.item["url"]

    @property
    def first(self):
        return self.item.get("first") or self.item["date"]

    @property
    def revision(self):
        profile = self.item.get("profile") or self.item
        return identity(
            "revision.v1",
            self.bank,
            self.url,
            profile.get("region") or "",
            profile.get("segment") or "",
            self.item["hash"],
        )

    @property
    def receipt_missing(self):
        if (
            self.kind != "book"
            or not self.item.get("active")
            or self.attempt.get("state") != "ok"
        ):
            return False
        if "_edition" in self.attempt:
            return self.attempt["_edition"] != self.revision
        # Old local snapshots may not have a manifest. They can still
        # describe the original observation, never a new copy.
        try:
            return bool(self.item.get("capture")) and stamp(
                self.attempt.get("at")
            ) > stamp(self.last)
        except (TypeError, ValueError, KeyError, OverflowError):
            return True

    @property
    def last(self):
        observed = self.item.get("last") or self.first
        if self.kind == "book" and "_received" in self.attempt:
            return observations.latest(
                observed, self.attempt["_received"].get(self.revision)
            )
        return observed

    def reading_status(self, now):
        """A successful request alone cannot renew an old page or book."""
        if not self.item.get("active"):
            return "archive"
        if self.attempt.get("state") in ISSUE:
            return "failed"
        if (
            self.receipt_missing
            or self.attempt.get("state") != "ok"
            or self.attempt.get("deferredAt")
        ):
            return "waiting"
        try:
            received = stamp(self.last)
            checked = stamp(self.attempt.get("at"))
            first = stamp(self.first)
            if not received or not checked or not first or first > received:
                return "waiting"
            if now is not None:
                if max(checked, received) > now:
                    return "waiting"
                if any(
                    observations.age(x, now) for x in (self.last, self.attempt["at"])
                ):
                    return "stale"
        except (ValueError, TypeError, KeyError, OverflowError):
            return "waiting"
        return "read"

    def current_at(self, url, now):
        """An unscoped publication at the original registered address."""
        return (
            self.reading_status(now) == "read"
            and self.item.get("url") == self.url == self.attempt.get("url") == url
            and self.attempt.get("channel", "tariffs") == "tariffs"
            and not any(
                obj.get(field)
                for obj in (self.item, self.item.get("profile") or {}, self.attempt)
                for field in ("region", "segment")
            )
        )

    def link(self):
        i = self.item
        return dict(
            id=i["id"],
            kind=self.kind,
            url=self.url,
            finalUrl=i["url"],
            bank=self.bank,
            title=i.get("title") or self.url,
            hash=i["hash"],
            first=self.first,
            last=self.last,
            active=i["active"],
            clipped=bool(i.get("clipped")),
            previous=i.get("previous"),
        )

    @cached_property
    def blocks(self):
        try:
            if self.kind == "page":
                return {"На сайте банка": official_pages.read_text(self.item)}
            return store.pages(self.item)
        except (OSError, ValueError, KeyError):
            return {}

    @cached_property
    def candidates(self):
        # Material is created per read. Never cache a quote across requests.
        return tuple(candidate_lines(self.blocks))

    def evidence(self, location, phrase):
        raw = self.blocks.get(location, "")
        if not phrase or phrase not in raw:
            raise ValueError("Фрагмент отсутствует в указанной редакции")
        return dict(self.link(), loc=location, quote=phrase)


def placement_book(item):
    """A byte-identical mirror may carry the registered UTF-8 spelling.

    Keep the stored document ID and final URL. Do not infer aliases by
    decoding a separator, dropping a query or trusting an unrelated mirror.
    """
    if not item.get("origins") or item.get("source"):
        return item
    url = item.get("url") or ""
    if not url.startswith("https://") or url.isascii():
        return item
    parts = urlsplit(url)
    if not parts.netloc.isascii() or parts.path.isascii():
        return item
    path = re.sub(r"[^\x00-\x7f]+", lambda m: quote(m[0], safe=""), parts.path)
    encoded = parts._replace(path=path).geturl()
    if any(
        x.get("url") == encoded and not x.get("detached") for x in item["origins"]
    ) and sources.placement_topics(item["bank"], encoded):
        return dict(item, source=encoded)
    return item


def page_received(item, visit):
    """Keep a previous page for dating, not as the result of a later request."""
    if "_pages" not in visit:
        # Old projections had only a timestamp. Don't borrow a success
        # from a different request, even within the same calendar day.
        try:
            return stamp(item.get("last")) == stamp(visit["at"])
        except (ValueError, TypeError, KeyError, OverflowError):
            return False
    saved, capture, date = visit["_pages"]
    return (
        isinstance(saved, (tuple, list))
        and item.get("id") in saved
        and (not capture or item.get("latestCheck") == capture)
        and (not date or item.get("last") == date)
    )


def materials(s, index, *, receipts=None):
    for kind, key in [("book", "docs"), ("page", "official_pages")]:
        for item in s.get(key, []):
            if kind == "book":
                item = placement_book(item)
            url = item.get("source") or item.get("url", "")
            bank = item["bank"]
            topics = sources.placement_topics(bank, url)
            if (
                not topics
                or item.get("duplicateOf")
                or item.get("channel") in {"news", "press", "rss"}
                or not url.startswith("https://")
                or official_pages.EXCLUDED.search(urlsplit(item["url"]).path)
                or kind == "book"
                and item.get("kind") not in {"pdf", "xlsx", "xls", "docx"}
            ):
                continue
            profile = item.get("profile") or item
            scope = roster.key(
                dict(
                    url=url,
                    region=profile.get("region", ""),
                    segment=profile.get("segment", ""),
                )
            )
            visit = index.get((bank, scope), {})
            material = Material(bank, topics, kind, item, visit)
            matched = (
                kind != "page"
                or not item.get("active")
                or visit.get("state") != "ok"
                or page_received(item, visit)
            )
            if receipts is not None and item.get("active"):
                receipts[bank, scope].append((material, matched))
            if matched:
                yield material


@dataclass(frozen=True)
class Evidence:
    """One read-only inventory for extraction and coverage within this request."""

    visits: dict
    files: tuple
    banks: frozenset
    products: tuple
    receipts: dict


def prepare(s, *, banks=None, product=None):
    scope = frozenset(sources.registry(s) if banks is None else banks)
    index = attempts(s, scope)
    receipts = defaultdict(list)
    pool = tuple(
        m
        for m in materials(s, index, receipts=receipts)
        if m.bank in scope and (product is None or product in m.topics)
    )
    return Evidence(
        index,
        pool,
        scope,
        tuple(PRODUCTS) if product is None else (product,),
        dict(receipts),
    )


def declarations(materials, product, *, now=None):
    signals = []
    for m in materials:
        if (
            not m.item["active"]
            or product not in m.topics
            or (now is not None and not m.current_at(m.url, now))
            # A restriction in a single package must never close the bank.
            or (m.kind == "book" and sources.shared_rko(m.bank, m.url))
            or RETAIL.search(m.item.get("title", ""))
        ):
            continue
        for loc, line in m.candidates:
            if code := status_sentence(line, product):
                signals.append(dict(code=code, proof=m.evidence(loc, line)))
    books = [x for x in signals if x["proof"]["kind"] == "book"]
    return books or signals


def receipt_summary(link, visit, archive, now):
    """Return only receipt dates. A retained snapshot is not a current price."""
    if link["state"] in ISSUE:
        code = observations.failure_cause(visit)
        if code in observations.CAUSES:
            label, hint = observations.CAUSES[code]
            link["issue"] = dict(code=code, label=label, hint=hint)
    link["receivedAt"] = None
    link["retained"] = False
    for material, matched in archive:
        try:
            received = stamp(material.last)
            if not received or received > now or stamp(material.first) > received:
                continue
            link["receivedAt"] = observations.latest(link["receivedAt"], material.last)
            if (
                matched
                and visit.get("state") == "ok"
                and not material.receipt_missing
                and material.url == link["url"] == visit.get("url")
                and (
                    received == stamp(link["at"])
                    or material.kind == "page"
                    and "_pages" in visit
                )
            ):
                link["retained"] = True
        except (TypeError, KeyError, ValueError, OverflowError):
            continue


def source_list(s, bank, product, index, *, specs=None, receipts=None, now=None):
    result = []
    for spec in specs if specs is not None else sources.inventory(s, bank):
        if spec["kind"] not in LINK_KINDS:
            continue
        topics = spec.get("directions", ())
        if product == "rko":
            if topics and not sources.shared_rko(bank, spec["url"]):
                continue
        elif product not in topics:
            continue
        slot = bank, roster.key(spec)
        visit = index.get(slot, {})
        result.append(
            dict(
                **spec,
                state=visit.get("state", "unknown"),
                at=visit.get("at"),
                deferredAt=visit.get("deferredAt"),
                reason=visit.get("reason", ""),
            )
        )
        if product != "rko" and receipts is not None:
            receipt_summary(result[-1], visit, receipts.get(slot, ()), now)
    return result


def discovery_key(url):
    """Fold menu campaign markers on unverified hints only. Never fold terms, plan or geography."""
    host, path, query = sources.canonical(url)
    params = [
        (k, v)
        for k, v in parse_qsl(query, keep_blank_values=True)
        if k not in {"internal_source", "from_medium"}
        and not (k == "from" and v in {"pred-footer", "footer", "menu"})
    ]
    return host, path, urlencode(params)


def catalog_findings(s, bank, product, links, *, entries=None):
    """A clue is only a target for investigation, never an approved source or a price."""
    if product == "rko":
        return []
    domains = [
        urlsplit(u).hostname.removeprefix("www.") for u in sources.registry(s)[bank][1]
    ] + sources.EXTRA.get(bank, [])
    known = {discovery_key(link["url"]) for link in links}
    found = []
    for page in entries if entries is not None else s.get("products", []):
        url = page.get("url", "")
        title = page.get("title", "").strip()
        if (
            page.get("bank") != bank
            or page.get("archived")
            or not url.startswith("https://")
            or not re.search(TOPIC[product], title, re.I)
            or RETAIL.search(title)
            or not trusted(url, domains)
            or official_pages.EXCLUDED.search(urlsplit(url).path)
            or not catalog.listing(page)
            or discovery_key(url) in known
        ):
            continue
        known.add(discovery_key(url))
        found.append(dict(title=title[:200], url=url, at=page.get("seen")))
    return sorted(found, key=lambda x: x["at"] or "", reverse=True)[:8]


def catalog_check(s, bank):
    """Keep the scan date apart from an actual request for product terms."""
    record = s.get("catalog_scans", {}).get(bank, {})
    candidates = [
        r
        for r in s.get("checks", {}).get(bank, {}).get("attempts", [])
        if r.get("state") in {"ok", "error", "parse_error"}
        and r.get("url")
        and (
            r.get("kind") == "catalog"
            or (
                bank in sources.CATALOGS
                and sources.canonical(r["url"])
                == sources.canonical(sources.CATALOGS[bank])
            )
        )
        and r.get("at")
    ]
    if candidates:
        latest = max(candidates, key=lambda r: stamp(r["at"]))
        if not record.get("date") or stamp(latest["at"]) >= stamp(record["date"]):
            return dict(at=latest["at"], url=latest["url"], status=latest["state"])
    if record.get("date"):
        return dict(
            at=record["date"],
            url=sources.CATALOGS.get(bank),
            status="ok" if record.get("found") else "error",
        )
    return None


def decision(links, signals, terms, available, stale, *, future=False):
    failed = [x for x in links if x["state"] in ISSUE]
    if not links:
        return (
            "unknown",
            "В реестре пока нет отдельного источника. Наличие продукта не установлено.",
        )
    if failed:
        code = "failed" if len(failed) == len(links) else "partial"
        detail = (
            failed[0].get("issue", {}).get("label")
            or failed[0]["reason"]
            or "Нужен повторный запрос."
        )
        if len(links) == 1:
            return code, detail.rstrip(".") + "."
        return (
            code,
            f"Не удалось проверить {len(failed)} из {len(links)} источников. " + detail,
        )
    if not all(x["state"] == "ok" and not x.get("deferredAt") for x in links):
        return "waiting", "Остались адреса без результата последней проверки."
    if future:
        return (
            "waiting",
            "Время запроса указано в будущем. Дождитесь новой проверки источников.",
        )
    if stale:
        return "stale", "Хотя бы один источник не проверяли сутки или дольше."
    codes = {x["code"] for x in signals}
    if terms and "absent" in codes or len(codes) > 1:
        return (
            "review",
            "В источниках есть расхождение. Проверьте область действия и даты.",
        )
    if terms:
        return "verified", f"Подтверждено условий на дату · {len(terms)}"
    if codes:
        return signals[0]["code"], signals[0]["proof"]["quote"]
    if links and all(item.get("retained") is False for item in links):
        return (
            "review",
            "Адрес проверили, но сохранить текст условий не удалось. Наличие продукта пока не подтверждено.",
        )
    if available:
        return (
            "review",
            "Материалы сохранены. Для сравнения требуется сверка условий, сроков и области действия.",
        )
    return "review", "Адрес открылся, но подтверждённых условий для бизнеса пока нет."


def coverage(s, *, at=None, offers=(), evidence=None):
    now = at or datetime.now(store.TZ)
    today = now.date().isoformat()
    evidence = evidence or prepare(s)
    by_bank = defaultdict(list)
    for item in evidence.files:
        by_bank[item.bank].append(item)
    candidates = defaultdict(list)
    for entry in s.get("products", ()):
        candidates[entry.get("bank")].append(entry)
    rates = defaultdict(list)
    if "rko" in evidence.products:
        for r in store.active_rows(s, today):
            if not r.get("warning") and r["sourceType"] in ("book", "page"):
                rates[r["bank"], "rko"].append(r)
    for fact in offers:
        if fact["verified"]:
            rates[fact["bank"], fact["product"]].append(fact)
    results = []
    for bank, (name, _) in sources.registry(s).items():
        if bank not in evidence.banks:
            continue
        check = s.get("checks", {}).get(bank, {})
        discovery = catalog_check(s, bank)
        specs = sources.inventory(s, bank)
        for product in evidence.products:
            links = source_list(
                s,
                bank,
                product,
                evidence.visits,
                specs=specs,
                receipts=evidence.receipts,
                now=now,
            )
            signals = (
                declarations(by_bank[bank], product, now=now)
                if product != "rko"
                else []
            )
            terms = rates[bank, product]
            available = [
                item.link()
                for item in by_bank[bank]
                if item.item["active"] and product in item.topics
            ]
            stale = any(observations.age(x["at"], now) for x in links)
            status, reason = decision(
                links,
                signals,
                terms,
                available,
                stale,
                future=any(stamp(x["at"]) > now for x in links if x.get("at")),
            )
            if status not in {"failed", "partial", "stale", "unknown"} and any(
                product in m.topics and m.receipt_missing for m in by_bank[bank]
            ):
                status = "waiting"
                reason = "Адрес открылся, но получение сохранённой редакции файла не подтверждено. Нужна повторная загрузка."
            clues = catalog_findings(s, bank, product, links, entries=candidates[bank])
            if not links and clues:
                status, reason = (
                    "candidate",
                    "В каталоге есть похожее предложение. Условия и доступность для бизнеса ещё не подтверждены.",
                )
            elif not links and discovery and discovery["status"] in ISSUE:
                status, reason = (
                    "failed",
                    "Отдельного адреса нет. Последняя попытка прочитать каталог банка завершилась ошибкой.",
                )
            comparable = status == "verified" and any(
                (
                    not t.get("individual")
                    and (t.get("amount") is not None or t.get("tiers"))
                )
                if product == "rko"
                else t["comparable"]
                for t in terms
            )
            notice = None
            if not terms and not signals and status in {"review", "waiting", "partial"}:
                # A missing annex suppresses the annex, never certifies the pair.
                notice = placement_notices.notice(
                    bank, product, by_bank[bank], now, check=check
                )
                if (
                    bank == "sber"
                    and product == "overnight"
                    and status == "review"
                    and available
                    and not notice
                ):
                    from .sber_overnight import PENDING

                    reason = PENDING
            results.append(
                dict(
                    bank=bank,
                    bankName=name,
                    product=product,
                    status=status,
                    reason=reason,
                    asOf=today,
                    checkedAt=observations.latest(
                        *(x["at"] for x in links if x["state"] != "deferred")
                    ),
                    bankCheckedAt=check.get("date"),
                    complete=status in FINAL,
                    comparable=comparable,
                    terms=len(terms),
                    sources=links,
                    catalog=discovery,
                    candidates=clues,
                    proof=[x["proof"] for x in signals],
                    materials=available,
                    # Archives stay separate from today's verified offers, source
                    # notices, and comparison coverage, even for the same URL.
                    archive=placement_archive.previous_balance(
                        by_bank[bank], s.get("check_history", ()), now
                    )
                    if (bank, product) == ("psb", "savings")
                    and status in {"failed", "partial"}
                    and not notice
                    and not terms
                    and not signals
                    else None,
                    notice=notice,
                )
            )
    cohort = [r for r in results if r["bank"] in sources.BANKS]
    return dict(
        asOf=now.isoformat(timespec="seconds"),
        products=PRODUCTS,
        states=STATES,
        items=results,
        totals=dict(
            pairs=len(cohort),
            complete=sum(x["complete"] for x in cohort),
            comparable=sum(x["comparable"] for x in cohort),
            byStatus=dict(Counter(x["status"] for x in cohort)),
        ),
    )
