"""Structured, visible press cards on registered bank listings only."""

import re
from urllib.parse import urldefrag, urljoin, urlsplit

from . import publications
from .browser import valid_url
from .collect import trusted
from .documents import clean
from .source_map import BUSINESS_NEWS
from .sources import PRESS

# Bound initial imports like the RSS fetch. Keep the total in the visit report.
WINDOW = 60


def text(node):
    return clean(node.get_text(" ", strip=True)) if node else ""


def single(parent, selector):
    nodes = parent.select(selector, limit=2)
    return nodes[0] if len(nodes) == 1 else None


def tochka(soup):
    for a in soup.select('a[data-at="link-next"][href]'):
        if text(a).casefold() not in {"подробнее", "читать", "читать далее"}:
            continue
        parent = a.parent
        if single(parent, ':scope > a[data-at="link-next"][href]') is not a:
            continue
        # The date, title and deck are siblings, not children of the link.
        # Do not depend on the build-specific CSS prefix.
        nodes = parent.find_all(recursive=False)
        if (
            len(nodes) != 4
            or nodes[-1] is not a
            or not all(x.name == "div" for x in nodes[:3])
            or "fs-xl" not in nodes[1].get("class", [])
            or not any(v.endswith("_date") for v in nodes[0].get("class", []))
            or not re.fullmatch(r"/news/[^/?#]+/?", a["href"])
        ):
            continue
        yield a, text(nodes[1]), text(nodes[0]), text(nodes[2])


def modul(soup):
    for node in soup.select(".search-item__content"):
        if text(single(node, ":scope > a.search-item__category")) != "Новости":
            continue
        a = single(node, ":scope > a.search-item__title[href]")
        if a and re.fullmatch(
            r"/(?!rubric/)[a-z0-9_-]+/[a-z0-9_-]+/?", a["href"], re.I | re.ASCII
        ):
            yield a, text(a), "", ""


def raif(soup):
    for a in soup.select('a.news_item[data-analytics="NewsListItem"][href]'):
        title = single(a, "h2")
        if title and title.find_parent("a") is a:
            date = a.find("div", recursive=False)
            yield a, text(title), text(date), ""


def ubrr(soup):
    for a in soup.select("a.grid__link[href],a.news-list__title[href]"):
        if "grid__link" in a.get("class", []):
            title, date = single(a, ".simple-link-3__link"), single(a, ".grid__text")
        elif (
            "news-list__preview" in a.parent.get("class", [])
            and single(a.parent, ":scope > .news-list__title") is a
        ):
            title, date = a, single(a.parent, ":scope > .news-list__date")
        else:
            continue
        yield a, text(title), text(date), ""


def delo(soup):
    for a in soup.select("a.articles-block-item[href]"):
        yield (
            a,
            text(single(a, ".articles-block-item-text-title")),
            text(single(a, ".articles-block-item-text-line-date")),
            "",
        )


PAGES = {
    PRESS["tochka"]: tochka,
    PRESS["modul"]: modul,
    PRESS["raif"]: raif,
    **{url: raif for url in BUSINESS_NEWS["raif"]},
    PRESS["ubrr"]: ubrr,
    PRESS["delo"]: delo,
}


MARKERS = {
    tochka: 'a[data-at="link-next"][href*="/news/"]',
    modul: ".search-item__content",
    raif: 'a.news_item[data-analytics="NewsListItem"]',
    ubrr: "a.grid__link[href],a.news-list__title[href]",
    delo: "a.articles-block-item[href]",
}


def listing(soup, base, domains):
    extract = PAGES.get(base)
    if not extract or not soup.select_one(MARKERS[extract]):
        return None
    # A recognised but empty listing must not fall through to navigation links.
    if (tag := soup.select_one("base[href]")) and tag["href"] not in {"/", base}:
        return {}
    for hidden in soup.select(
        "script,style,noscript,template,nav,footer,form,[hidden],[aria-hidden=true]"
    ):
        hidden.decompose()
    prefix = urlsplit(base)
    result = {}
    for a, title, date, summary in extract(soup):
        if len(title) < 6 or not re.search("[А-Яа-яЁё]{3}", title):
            continue
        try:
            link = urldefrag(urljoin(base, a["href"])).url
            target = urlsplit(link)
            if (
                not valid_url(link)
                or not trusted(link, domains)
                or target.netloc != prefix.netloc
                or target.query
                or link == base
                or re.search(r"\.[a-zA-Z0-9]{2,5}/?$", target.path)
                or re.search(r"[\\\s]|%2[ef]|%5c", link, re.I)
                or (
                    extract is not modul
                    and not target.path.startswith(prefix.path.rstrip("/") + "/")
                )
            ):
                continue
        except (ValueError, TypeError):
            continue
        fields = dict(title=title[:300], pressCard=True)
        if summary:
            fields["summary"] = summary[:500]
        # Only a complete calendar date in a separate metadata field is proof.
        # Do not turn dates in the announcement into publication times.
        if publications.DATE.fullmatch(date) and (dt := publications.stamp(date)):
            fields.update(dt, dateSource="card")
        result.setdefault(link, fields)
    return result
