"""One crawl per bank. Discovery and ingestion are independent so crashes can be retried."""

import hashlib
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup, NavigableString

from . import (
    link_order,
    official_pages,
    press_cards,
    publications,
    raif_register,
    regions,
    supplement,
)
from .browser import Browser, installer, valid_url
from .catalog import category, navigation
from .collect import (
    BrowserTimeout,
    document_error,
    download_report,
    error_text,
    fetch,
    trusted,
)
from .documents import clean
from .sources import EXTRA, PRESS, inventory, registry


def fetch_retry(url, domains):
    # After a full timeout go straight to the independent browser attempt.
    # Keep one retry for short interruptions. Every URL is still checked.
    start = time.monotonic()
    try:
        return fetch(url, domains)
    except Exception as exc:
        if "HTTP 4" in str(exc) or (
            isinstance(exc, (httpx.TimeoutException, TimeoutError))
            and time.monotonic() - start >= 12
        ):
            raise
    time.sleep(0.5)
    return fetch(url, domains)


DOC = re.compile(
    r"/(?:documents?|file)/[a-f0-9-]{4,}$|\.(?:pdf|xlsx?|docx)(?:$|[?#])|/links/tariffs/|/documents/businesstariffs",
    re.I,
)
SKIP = re.compile(
    "архив|архивн|archive|прошлые редакции|политик|персональных данных|лицензи|кредитных организац|согласи[ея]|заявлени[яе]|cookie|анкета|анкет[ыу]|войти|инструкци|доверенност|реквизит|обработк[иа] данных|положени[ея] о",
    re.I,
)
TERMS = re.compile(
    "тариф|сборник|полные условия|подробные условия|стоимость услуг|условия пакет|приложение|комисси|условия (?:акц|обслуживания|предоставления)|tarif|rates|рко|стоимость обслуживания|условия пользования|правила акци",
    re.I,
)
NEWS = re.compile("новост|novosti|news|release|press|article|blog|/help/", re.I)
PRODUCT = re.compile(
    "business|biznes|sme|s_m_|rko|msb|предпринимат|бизнес|юрлиц|ип$|сч[её]т|сервис|пакет услуг",
    re.I,
)


def page_tables(doc, u, profile=None):
    """Extract each public tariff table with adjacent labels and footnotes."""
    htmltables = []
    for i, t in enumerate(doc.select("table")):
        content = "\n".join(
            " | ".join(clean(td.get_text(" ", strip=True)) for td in tr.select("th,td"))
            for tr in t.select("tr")
        )
        if (
            re.search("₽|%|руб", content)
            and TERMS.search(content)
            and len(content) > 80
        ):
            scope = profile or {}
            labels = []
            if t.caption:
                labels.append(clean(t.caption.get_text(" ", strip=True)))
            intro = t.find_previous_sibling(["h2", "h3", "h4"])
            if intro:
                labels.append(clean(intro.get_text(" ", strip=True)))
            for sibling in t.find_next_siblings(limit=3):
                note = clean(sibling.get_text(" ", strip=True))
                if not re.match(r"^(?:\*|\(\d+\)|лимит)", note, re.I):
                    break
                content += "\n" + note[:1600]
            if labels:
                content = "\n".join([*labels, content])
            htmltables.append(
                (
                    u,
                    i,
                    content[:120000],
                    scope.get("region", ""),
                    scope.get("segment", ""),
                )
            )
    return htmltables


def banking_links(
    html,
    base,
    domains,
    press=False,
    cards=None,
    *,
    file_captions=None,
    filtered=None,
    listed=None,
):
    # HTMLParser otherwise decodes the "&reg" prefix in raw "&regionID=" as ®.
    if isinstance(html, BeautifulSoup):
        soup = html
    else:
        if isinstance(html, bytes):
            html = html.decode("utf-8", "replace")
        html = re.sub(r"&(?=[a-zA-Z0-9_-]{1,80}=)", "&amp;", html)
        soup = BeautifulSoup(html, "html.parser")
    if press and (listing := press_cards.listing(soup, base, domains)) is not None:
        if listed is not None:
            listed.update(listing)
        for i, (link, fields) in enumerate(listing.items()):
            if i >= press_cards.WINDOW:
                break
            if cards is not None:
                cards[link] = fields
            yield "news", link, fields["title"]
        return
    if tag := soup.select_one("base[href]"):
        proposed = urljoin(base, tag["href"])
        if trusted(proposed, domains):
            base = proposed
    for a in soup.select("a[href],iframe[src],embed[src],object[data]"):
        raw = a.get("href") or a.get("src") or a.get("data")
        if not raw or raw.startswith("#"):
            continue
        href = urldefrag(urljoin(base, raw)).url
        if not valid_url(href) or not trusted(href, domains) or href == base:
            continue
        if installer(href):
            if filtered is not None:
                filtered.add(href)
            continue
        title = clean(
            a.get_text(" ", strip=True) or a.get("title", "") or a.get("aria-label", "")
        )[:260]
        # A frozen index can point to the same file twice, once in an archive.
        # Keep both captions for validation without following excluded links.
        if file_captions is not None and href in file_captions and title:
            file_captions[href].add(title)
        path = urlsplit(href).path
        if "/cashservice/business/" in path or (
            "tbank.ru" in base
            and "/business/" in base
            and not ("/business/" in path or DOC.search(href))
        ):
            continue
        if SKIP.search(title + " " + path):
            continue
        if DOC.search(href) or a.has_attr("download"):
            if press:
                continue
            if (
                TERMS.search(title + " " + path.split("/")[-1])
                or "/links/tariffs/" in href
                or a.name != "a"
                or (len(title) > 12 and category(title) != "other")
            ):
                yield "file", href, title or path.split("/")[-1]
        elif (
            NEWS.search(href)
            and (len(title) > 26 or (len(title) >= 8 and TERMS.search(title)))
            and not re.search("все новости|все статьи", title, re.I)
        ):
            if cards is not None:
                cards.setdefault(href, {}).update(publications.card(a))
            yield "news", href, title
        elif not press and len(title) > 2 and len(title) < 150:
            if TERMS.search(title) or re.search(
                "standard.*tarif|/tariff[s]?/?$|/rates/?$|/doc(uments)?/?$", path, re.I
            ):
                yield "terms", href, title
            elif (
                PRODUCT.search(path)
                or not re.search(
                    r"/(personal|private|fiz|retail|about|mortgage|mobile-operator|invest|premium)/",
                    path,
                )
            ) and (category(title) != "other" or PRODUCT.search(title)):
                if not re.search(
                    "^(как |что |все |подробнее|помощь|открыть |стать |подключить|оформить|войти)",
                    title,
                    re.I,
                ):
                    yield "product", href, title


def product_text(doc):
    """Page chrome alone cannot attest that a product address was readable."""
    container = doc.select_one("main,[role=main]") or doc.body or doc
    for node in container.descendants:
        if type(node) is not NavigableString or not str(node).strip():
            continue
        if not any(
            parent.name in {"head", "title", "nav", "footer", "form", "svg"}
            or (
                parent.name == "header"
                and parent.find_parent(["main", "section", "article"]) is None
            )
            or parent.has_attr("hidden")
            or parent.get("aria-hidden") == "true"
            or parent.get("role") in {"navigation", "banner", "contentinfo"}
            for parent in node.parents
        ):
            return True
    return False


def complete_newsroom(bank, url, resolved, cards):
    """The business journal publishes a fully dated list in its HTML.

    Its separate business press centre needs JavaScript. Keep rendering it
    and fall back to Chromium if the journal changes shape or redirects.
    """
    return (
        bank == "tbank"
        and url == resolved == PRESS["tbank"]
        and len(cards) >= 10
        and all(
            c.get("title") and c.get("date") and c.get("dateSource") == "card"
            for c in cards.values()
        )
    )


def rko_edition(title):
    """A discovery hint only. Approval still checks the actual book and its provenance."""
    text = " ".join(title.casefold().split())
    if "тариф" not in text or not re.search(r"\bрко\b|расч[её]тно-кассов", text):
        return None
    dates = re.findall(r"\b(с|до) (\d{2}\.\d{2}\.20\d\d)\b", text)
    if len(dates) != 1 or "архив" in text:
        return None
    try:
        return (
            dates[0][0] == "до",
            -datetime.strptime(dates[0][1], "%d.%m.%Y").toordinal(),
        )
    except ValueError:
        return None


def file_queue(files, saved, priority, pending, scoped, origins, budget):
    """Revisit primary books and regional editions while guaranteeing progress through deferred links."""
    candidates = [u for u in files if u not in saved]
    order = {v: i for i, (kind, v, _) in enumerate(pending) if kind == "file"}

    editions = {
        u: e for u in candidates if u in origins and (e := rko_edition(files[u]))
    }
    newest_end = min((e for e in editions.values() if e[0]), default=None)

    def strength(u):
        title = files[u].casefold()
        is_tariff = "тариф" in title or "tarif" in urlsplit(u).path.casefold()
        edition = editions.get(u)
        latest = edition is not None and (not edition[0] or edition == newest_end)
        return (
            u not in priority,
            not ((scoped.get(u) and is_tariff) or latest),
            not (is_tariff and u in origins),
            edition if latest else (False, 0),
            "полн" not in title,
            not is_tariff,
        )

    strong = sorted(
        (u for u in candidates if not all(strength(u)[:3])),
        key=lambda u: (strength(u), order.get(u, 999999)),
    )
    # At a budget of one, rotate everything. More generally, reserve a slot for
    # pending material even when all of the bank's direct links fill the batch.
    head = strong[: max(0, min(budget - 1, max(len(priority), budget // 2)))]
    chosen = set(head)
    return head + sorted(
        (u for u in candidates if u not in chosen),
        key=lambda u: (order.get(u, 999999), strength(u)),
    )


class DiscoveryTimeouts:
    """A pause applies only to this bank run, host and transport workload.

    Never suppress a registered address. Even on a persistently slow origin
    the first carried URL of each queue must advance on the next pass.
    """

    def __init__(self, configured, pending):
        self.fixed = {s["url"] for s in configured}
        self.waiting = {}
        self.paused = []
        self.streak = {}
        for kind, url, _ in pending:
            if url not in self.fixed and valid_url(url):
                self.waiting.setdefault(self.key(kind, url), set()).add(url)

    @staticmethod
    def key(kind, url):
        return (kind == "file", urlsplit(url).hostname)

    def postpone(self, kind, url):
        if url in self.fixed:
            return False
        key = self.key(kind, url)
        waiting = self.waiting.get(key)
        if waiting and url in waiting:
            self.waiting.pop(key)
            return False
        if self.streak.get(key, 0) < 3:
            return False
        self.paused.append(url)
        return True

    def finish(self, kind, url, double_timeout=False):
        key = self.key(kind, url)
        if not double_timeout:
            self.streak.pop(key, None)
        elif url not in self.fixed:
            self.streak[key] = self.streak.get(key, 0) + 1


def timed_out(error):
    return isinstance(error, (httpx.TimeoutException, BrowserTimeout, TimeoutError))


def collect(bank, state, save, progress=lambda *a: None, *, on_step=lambda *a: None):
    label, roots = registry(state)[bank]
    configured = inventory(state, bank)
    domains = [urlsplit(u).hostname.removeprefix("www.") for u in roots] + EXTRA.get(
        bank, []
    )

    files = {s["url"]: s["title"] for s in configured if s["kind"] == "file"}
    priority_books = set(files)
    pages = {s["url"]: s["kind"] for s in configured if s["kind"] != "file"}
    regular = set(pages)
    filtered = set()

    def outside(kind, url, title):
        # Only incidental product navigation may be excluded. Registered
        # pages, tariffs, press and documents follow their own queue.
        if (
            kind == "product"
            and url not in files
            and url not in regular
            and navigation(url)
            and not (
                TERMS.search(title)
                or re.search("депозит|накопительн|копилк|овернайт|ставк", title, re.I)
            )
        ):
            filtered.add(url)
            return True
        return False

    pending = state.get("checks", {}).get(bank, {}).get("pending", [])
    timeouts = DiscoveryTimeouts(configured, pending)
    carried_titles = {u: title for kind, u, title in pending if kind != "file"}
    for kind, u, title in pending:
        if not valid_url(u) or not trusted(u, domains) or u in regular or u in files:
            continue
        if installer(u):
            filtered.add(u)
            continue
        if outside(kind, u, title):
            continue
        if kind == "file":
            files.setdefault(u, title)
        else:
            pages.setdefault(u, kind)
    # One download may be linked from multiple explicitly named tariff zones.
    origins = {}
    linked = {
        u: v
        for u, v in state.get("checks", {})
        .get(bank, {})
        .get("regionalLinks", {})
        .items()
        if u in files and u not in {item["url"] for item in configured}
    }

    def scopes(u):
        explicit = [
            s
            for s in configured
            if s["url"] == u
            and s["kind"] == "file"
            and (s.get("region") or s.get("segment"))
        ]
        return explicit or linked.get(u) or [{}]

    logs = []
    products = {}
    news = {}
    deferred = []
    saved = set()
    failed = []
    found = {}
    htmltables = []
    references = {}
    page_text = {}

    attempts = []
    resolved = set()

    def record(
        url, msg, error=False, *, kind="file", method="", profile=None, story_count=None
    ):
        scope = profile or {}
        attempts.append(
            dict(
                url=url,
                kind=kind,
                method=method,
                region=scope.get("region", ""),
                segment=scope.get("segment", ""),
                state="error" if error else "ok",
                reason=msg,
                at=datetime.now(ZoneInfo("Europe/Moscow")).isoformat(
                    timespec="seconds"
                ),
            )
        )
        if story_count is not None:
            attempts[-1]["storyLinks"] = story_count
        logs.append([url, msg])
        if error:
            failed.append(url)
        progress(bank, msg)

    def accept(u, body, title, method="HTTP", profile=None, *, direct_failure=None):
        if not body.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
            raise ValueError("Вместо документа получен ответ другого формата")
        scope = {
            k: profile[k] for k in ("region", "segment") if profile and profile.get(k)
        }
        key = (u, scope.get("region", ""), scope.get("segment", ""))
        if key in resolved:
            return
        msg = save(bank, u, body, title, **scope)
        resolved.add(key)
        saved.add(u)
        if direct_failure:
            msg = download_report(direct_failure, msg)
        record(u, msg, method=method, profile=scope)

    def scan(html, u, kind, profile=None, *, listed=None, attachments=False):
        if isinstance(html, bytes):
            html = html.decode("utf-8", "replace")
        if kind == "press":
            html = re.sub(r"&(?=[a-zA-Z0-9_-]{1,80}=)", "&amp;", html)
        doc = BeautifulSoup(html, "html.parser")
        for tag in doc.select("script,style,noscript,template"):
            tag.decompose()
        visible = clean(doc.get_text(" ", strip=True))
        if re.search(
            "проверяем браузер|access denied|antibot challenge|captcha|доступ ограничен",
            visible[:320],
            re.I,
        ):
            raise ValueError("Сайт ограничил доступ к странице")
        if profile and profile.get("url") == raif_register.REGISTER and kind == "page":
            # This index also carries hundreds of unrelated corporate files.
            # The two relevant PDFs have direct, separately tracked requests.
            page = official_pages.sample(html, profile, u)
            if not page:
                raise ValueError("Не удалось сверить раздел депозитов в реестре банка")
            page_text[profile["url"], page["region"], page["segment"]] = page
            return {}
        if kind in ("page", "terms") and profile and profile.get("directions"):
            if not product_text(doc):
                # A wrapper can contain no text but still deliver a document.
                if not attachments and not any(
                    typ == "file" for typ, *_ in banking_links(doc, u, domains)
                ):
                    raise ValueError("На странице нет доступного текста")
        elif (
            not visible
            and not doc.select_one("a[href],iframe[src],embed[src],object[data]")
            and not attachments
        ):
            raise ValueError("На странице нет доступного текста")
        if (
            kind in ("page", "terms")
            and profile
            and (page := official_pages.sample(html, profile, u))
        ):
            slot = profile["url"], page["region"], page["segment"]
            page_text[slot] = official_pages.capture_page(
                page_text.get(slot), page, profile, html
            )
        if (
            kind in ("page", "terms")
            and not (profile and (profile.get("region") or profile.get("segment")))
            and (item := supplement.extract(bank, u, html))
        ):
            references[item["url"]] = item
        if kind in ("terms", "page") and "<table" in html.lower():
            htmltables.extend(page_tables(doc, u, profile))
        cards = {}
        for typ, link, title in banking_links(
            doc if kind == "press" else html,
            u,
            domains,
            kind == "press",
            cards,
            filtered=filtered,
            listed=listed,
        ):
            if typ == "news":
                entry = news.setdefault(
                    link, dict(url=link, title=title, source=label, bank=bank)
                )
                entry.update(cards[link])
                if kind == "press" or not entry.get("discoveredAt"):
                    entry["discoveredAt"] = u
            elif typ == "file":
                files.setdefault(link, title)
                if kind in ("terms", "page"):
                    # A rediscovered book may have moved to the archive since
                    # the last check. Keep the title from its actual referrer.
                    if (
                        link not in priority_books
                        and link not in origins
                        and title.strip()
                    ):
                        files[link] = title
                    origins.setdefault(link, u)
                areas = regions.declaration(title, heading=True)
                selected = (profile or {}).get("region", "")
                if not areas and selected:
                    areas = [selected]
                for region in areas:
                    item = dict(
                        region=region,
                        segment=(profile or {}).get("segment", ""),
                        source=u,
                        caption=title,
                    )
                    if item not in linked.setdefault(link, []):
                        linked[link].append(item)
            elif typ in ("product", "terms"):
                if outside(typ, link, title):
                    continue
                if typ == "terms" or link not in found:
                    found[link] = (typ, title)
                if typ == "product" or category(title) not in ("rko", "other"):
                    products.setdefault(
                        link,
                        dict(
                            bank=bank,
                            url=link,
                            title=title,
                            category=category(title, link),
                            source=u,
                        ),
                    )

        return cards

    def process(u, kind, render, profile=None):
        stories = set()
        listed = set()
        profile = profile or {}
        success = False
        http_timeout = double_timeout = False
        message = ""
        method = "HTTP"
        scoped = bool(profile.get("region") or profile.get("segment"))
        if not scoped:
            on_step(kind, "HTTP")
            try:
                body, final = fetch_retry(u, domains)
                if body.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
                    if profile.get("url") == raif_register.REGISTER and kind == "page":
                        raise ValueError("Вместо реестра депозитов получен файл")
                    if kind == "press":
                        raise ValueError("Вместо пресс-центра получен файл")
                    accept(u, body, "Документ")
                    timeouts.finish(kind, u)
                    return
                articles = scan(body, final, kind, profile, listed=listed)
                if profile.get("url") == raif_register.REGISTER and kind == "page":
                    render = False
                del body
                stories.update(articles)
                if kind == "press" and complete_newsroom(bank, u, final, articles):
                    render = False
                    message = "HTTP · заголовки и даты получены из разметки"
                success = True
            except Exception as e:
                http_timeout = timed_out(e)
                message = error_text(e)
        if render or not success or scoped:
            cause = message
            on_step(kind, "Chromium")
            try:
                html, final, attachments = browser.visit(
                    u, profile.get("region", ""), profile.get("segment", "")
                )
                if kind == "press" or (
                    kind == "page" and profile.get("url") == raif_register.REGISTER
                ):
                    attachments = {}
                if html or not attachments:
                    stories.update(
                        scan(
                            html,
                            final,
                            kind,
                            profile,
                            listed=listed,
                            attachments=bool(attachments),
                        )
                    )
                for link, content in attachments.items():
                    accept(link, content, "Документ из браузера", "Chromium", profile)
                method = "Chromium"
                message = (
                    cause + " · " if cause else ""
                ) + "страница получена в браузере"
                success = True
            except Exception as e:
                double_timeout = http_timeout and timed_out(e)
                method = (
                    "HTTP" if success else "Chromium" if scoped else "HTTP + Chromium"
                )
                detail = error_text(e)
                if success:
                    message = "HTTP доступен · " + detail
                elif cause and cause != detail:
                    message = cause + " · " + detail
                else:
                    message = detail
                if scoped:
                    success = False
            message += " " + " ".join(
                filter(None, [profile.get("region"), profile.get("segment")])
            )
        timeouts.finish(kind, u, double_timeout)
        # Count distinct article URLs in this source across HTTP and Chromium.
        # Previously seen articles still demonstrate that the listing is readable.
        story_count = len(stories) if kind == "press" and success else None
        if story_count is not None:
            note = (
                f"Ссылок на публикации · {story_count}"
                if story_count
                else "Страница открылась, ссылки на публикации не найдены"
            )
            if listed - stories:
                note = f"Взято карточек из списка банка · {story_count} из {len(listed | stories)}. Лимит на одну страницу · {press_cards.WINDOW}."
            message = " · ".join(filter(None, [message.strip(), note]))
        record(
            u,
            message.strip() or "HTTP · проверено",
            not success,
            story_count=story_count,
            kind=kind,
            method=method,
            profile=profile,
        )

    with Browser(domains) as browser:
        initial = set(pages)
        maxpages = int(os.getenv("CRAWL_PAGES", "12"))
        maxfiles = int(os.getenv("CRAWL_FILES", "16"))
        plan = link_order.order(pages, regular, pending, maxpages)
        requested_pages = set()
        for i, (u, kind) in enumerate(plan.entries):
            if i >= maxpages or timeouts.postpone(kind, u):
                deferred.append([kind, u, carried_titles.get(u, "")])
                continue
            requested_pages.add(u)
            profiles = [s for s in configured if s["url"] == u]
            for profile in profiles or [{}]:
                process(
                    u,
                    kind,
                    kind in ("catalog", "press", "page", "terms") or bank == "sber",
                    profile,
                )
        budget = max(0, maxpages - len(initial))
        while True:
            new = sorted(
                (typ, u, t) for u, (typ, t) in found.items() if u not in initial
            )
            if not new:
                break
            typ, u, t = min(
                new, key=lambda a: (a[0] != "terms", "тариф" not in a[2].lower(), a[1])
            )
            initial.add(u)
            if budget <= 0:
                deferred.extend([k, v, n] for k, v, n in new)
                break
            budget -= 1
            if timeouts.postpone(typ, u):
                deferred.append([typ, u, t])
                continue
            process(u, typ, False)
        for i, u in enumerate(
            file_queue(files, saved, priority_books, pending, linked, origins, maxfiles)
        ):
            if i >= maxfiles or timeouts.postpone("file", u):
                deferred.append(["file", u, files[u]])
                continue
            on_step("file", "HTTP")
            double_timeout = False
            try:
                body, _ = fetch_retry(u, domains)
                for profile in scopes(u):
                    accept(u, body, profile.get("caption") or files[u], profile=profile)
            except Exception as e:
                direct_failure = document_error(e)
                on_step("file", "Chromium")
                try:
                    html, final, attachments = browser.visit(u)
                    if not attachments:
                        raise ValueError("Нет документа")
                    for link, content in attachments.items():
                        for profile in scopes(u):
                            accept(
                                link,
                                content,
                                profile.get("caption") or files[u],
                                "Chromium",
                                profile,
                                direct_failure=direct_failure,
                            )
                except Exception as browser_error:
                    double_timeout = timed_out(e) and timed_out(browser_error)
                    for profile in scopes(u):
                        record(
                            u,
                            download_report(
                                direct_failure, document_error(browser_error)
                            ),
                            True,
                            method="HTTP + Chromium",
                            profile=profile,
                        )
            timeouts.finish("file", u, double_timeout)
    filtered.difference_update(files, initial, pages, found)
    return dict(
        pagePriority=plan.summary(requested_pages),
        timeoutDeferred=timeouts.paused,
        filteredNavigation=len(filtered),
        count=len(resolved),
        attempts=attempts,
        logs=logs,
        failed=failed,
        skipped=len(deferred),
        pending=deferred,
        products=list(products.values()),
        press=list(news.values()),
        tables=list(
            dict.fromkeys((u, i, t) for u, i, t, r, s in htmltables if not r and not s)
        ),
        scopedTables=list(dict.fromkeys(row for row in htmltables if row[3] or row[4])),
        references=list(references.values()),
        officialPages=list(page_text.values()),
        found=list(files),
        downloaded=list(saved),
        regionalLinks=linked,
        fileOrigins=origins,
    )


# Reproducible local acquisition spool for inspecting a first run before importing it.
if __name__ == "__main__":
    from concurrent.futures import ThreadPoolExecutor

    from .sources import BANKS

    root = Path("data/acquisition")
    root.mkdir(exist_ok=True, parents=True)

    def probe(key):
        manifest = []

        def save(bank, url, body, title, **scope):
            if not body.startswith((b"%PDF", b"PK", b"\xd0\xcf")):
                raise ValueError("Нет PDF или Excel")
            sha = hashlib.sha256(body).hexdigest()
            (root / sha).write_bytes(body)
            manifest.append([url, sha, title])
            return "Получен файл"

        res = collect(key, {}, save)
        res.update(
            manifest=manifest, date=datetime.now(ZoneInfo("Europe/Moscow")).isoformat()
        )
        (root / (key + ".json")).write_text(json.dumps(res, ensure_ascii=False))
        print(
            key,
            res["count"],
            len(res["products"]),
            len(res["press"]),
            len(res["pending"]),
            flush=True,
        )

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(probe, BANKS))
