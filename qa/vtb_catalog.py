"""Freeze the dated SME spreadsheet catalogue before reading any workbook.

No production API, account, candidates or labels. Only this bank's dedicated
public archive, the visible SME panel and its exact downloadable path families.
"""

import argparse
import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from playwright.sync_api import Error as BrowserError
from playwright.sync_api import sync_playwright

from app.browser import Browser, public
from qa import book_pool, editions
from qa.news_pool import compact, digest, dump, save

BASE = "https://www.vtb.ru"
INDEX = BASE + "/malyj-biznes/tarify-i-komissii/arkhivnyye-sborniki-tarifov/"
TITLE = (
    "Сборник тарифов вознаграждений за услуги, оказываемые Банком ВТБ (ПАО),"
    " для обслуживания клиентов СМБ"
)
# 2023 starts with the first combined SMB series. Older regional/corporate
# tables are a different population and never fill gaps in this one.
YEARS = (2023, 2024, 2025, 2026)
LINK = re.compile(
    r"/media-files/vtb\.ru/sitepages/(?:tarify/korporativnym-klientam|"
    r"malyj-biznes/tarify-i-komissii/arkhivnyye-sborniki-tarifov_2)/"
    r"(\d{4}-\d{2}-\d{2})-sbornik-tarifov_(?:smb|SMB)\.xlsx",
    re.ASCII,
)
LABEL = re.compile(
    r"((?:(с|со|на) )?(\d\d\.\d\d\.\d{4})(?: по (\d\d\.\d\d\.\d{4}))?)"
    r" \1 \d+(?:[.,]\d+)? кб(?: \| \d{1,2} [а-яё]+(?: \d{4})?)?",
    re.ASCII,
)
MAX_BYTES = 2_000_000
MAX_TOTAL = 128_000_000
MAX_FILES = 220


def extract(raw, year):
    if not 0 < len(raw) <= MAX_BYTES or year not in YEARS:
        raise ValueError("Проверьте год и размер раздела")
    page = BeautifulSoup(raw.decode("utf-8"), "html.parser")
    (panel,) = page.find_all("div", recursive=False)
    header, body = panel.find_all("div", recursive=False)
    links = body.find_all("a")
    if (
        compact(header.get_text(" ", strip=True)) != TITLE
        or panel.find("button")
        or len(links) != len(page.find_all("a"))
        or not 5 < len(links) <= 70
    ):
        raise ValueError("Нужен полностью раскрытый раздел СМБ за год")
    rows = []
    for anchor in links:
        caption = compact(anchor.get_text(" ", strip=True))
        entry = {"year": year, "caption": digest(caption.encode())}
        rows.append(entry)
        label = LABEL.fullmatch(caption)
        href = anchor.get("href", "")
        file = LINK.fullmatch(href)
        if not label:
            entry["skip"] = "caption"
            continue
        title, word, first, last = label.groups()
        if (word == "на" and last) or (not word and not last):
            entry["skip"] = "caption"
            continue
        try:
            start = datetime.strptime(first, "%d.%m.%Y").date()
            end = (
                datetime.strptime(last, "%d.%m.%Y").date()
                if last
                else start
                if word == "на"
                else None
            )
        except ValueError:
            entry["skip"] = "dates"
            continue
        if start.year != year:
            raise ValueError("Вкладка архива содержит другой год")
        if end and (end < start or end.year != year):
            entry["skip"] = "dates"
            continue
        entry.update(
            title=title, start=start.isoformat(), end=end.isoformat() if end else ""
        )
        if not file or file[1] != entry["start"]:
            entry["skip"] = "address"
            continue
        entry["url"] = BASE + href
    if not any(r.get("url") for r in rows):
        raise ValueError("Нет адресов из подтверждённого раздела")
    return rows


def archive_request(request):
    """A clean incognito tab may load the public site itself. No redirects to
    third-party sites, analytics, form submissions, service workers or login.
    A site-generated initialisation request enables the public year controls.
    This rule is not shared with the collector or the research agent.
    """
    u = urlsplit(request.url)
    if (
        u.scheme != "https"
        or u.netloc != "www.vtb.ru"
        or request.resource_type in {"websocket", "image", "media", "font"}
        or (request.is_navigation_request() and request.url != INDEX)
    ):
        return False
    if request.method in ("GET", "HEAD"):
        return True
    return (
        request.method == "POST"
        and request.url == BASE + "/getProjectInfo"
        and request.resource_type in ("xhr", "fetch")
        and len(request.post_data_buffer or b"") < 4000
    )


def visible_year(page, year):
    if page.url != INDEX:
        raise ValueError("Изменился адрес архива")
    tab = page.locator("li").filter(has_text=re.compile(f"^{year}$"))
    section = page.locator('[class*="Row-service-pack"]:visible').filter(
        has_text="клиентов СМБ"
    )
    section.first.wait_for()
    if section.count() != 1:
        raise ValueError("Не удаётся однозначно определить раздел СМБ")
    links = section.locator("a[href]")
    # The first click can land on the server-rendered tab before it receives
    # its event listener. Retry only this local navigation, never a download.
    for _ in range(4):
        tab.click()
        for _ in range(7):
            if re.search(r"\d{2}\.\d{2}\." + str(year), links.first.inner_text()):
                break
            page.wait_for_timeout(225)
        else:
            continue
        break
    else:
        raise ValueError("Вкладка не перешла на выбранный год")
    more = section.get_by_role("button", name="Посмотреть все документы", exact=True)
    if more.count() == 1:
        more.click()
    links.nth(5).wait_for()
    more.wait_for(state="detached")
    raw = section.evaluate("node=>node.outerHTML").encode()
    if page.url != INDEX or len(extract(raw, year)) != links.count():
        raise ValueError("Каталог изменился во время сбора")
    return raw


def listing(folder):
    public(INDEX)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True, executable_path=os.getenv("CHROMIUM") or None
        )
        try:
            ctx = browser.new_context(
                locale="ru-RU",
                timezone_id="Europe/Moscow",
                service_workers="block",
                accept_downloads=False,
            )
            ctx.route(
                "**/*",
                lambda r: r.continue_() if archive_request(r.request) else r.abort(),
            )
            ctx.route_web_socket("**/*", lambda route: route.close())
            page = ctx.new_page()
            page.set_default_timeout(9000)
            seen = []
            page.on(
                "response",
                lambda r: (
                    seen.append(r)
                    if r.url == BASE + "/getProjectInfo" and r.ok
                    else None
                ),
            )
            response = page.goto(INDEX, wait_until="load", timeout=26000)
            if not response or not response.ok or page.url != INDEX:
                raise ValueError("Архив не открылся")
            if not seen:
                page.wait_for_event(
                    "response",
                    predicate=lambda r: r.url == BASE + "/getProjectInfo" and r.ok,
                )
            # A change of year must update the first link. This catches HTML
            # with an inactive control before a JavaScript widget starts up.
            for year in YEARS:
                raw = visible_year(page, year)
                sha = digest(raw)
                save(folder / "index" / sha, raw)
                yield dict(year=year, source=sha, observed=book_pool.stamp())
        finally:
            browser.close()


def design(folder, panels):
    if [panel["year"] for panel in panels] != list(YEARS):
        raise ValueError("Проверьте порядок годовых списков")
    previous = None
    entries = []
    for panel in panels:
        ts = book_pool.instant(panel["observed"])
        if set(panel) != {"year", "source", "observed"} or (previous and ts < previous):
            raise ValueError("Проверьте время получения каталогов")
        previous = ts
        raw = editions.original(folder / "index", panel["source"])
        for row in extract(raw, panel["year"]):
            entries.append(dict(position=len(entries) + 1, **row))
    if len(entries) > MAX_FILES:
        raise ValueError("Превышен лимит размера серии")
    return dict(
        version=1,
        series="vtb.smb.xlsx",
        index=INDEX,
        panels=panels,
        population="all",
        entries=entries,
    )


def freeze(path):
    folder = Path(path).absolute()
    if folder.resolve() != folder or folder.exists() or folder.is_symlink():
        raise ValueError("Выберите новый локальный каталог")
    folder.mkdir(mode=0o700, parents=True)
    panels = list(listing(folder))
    return dump(folder / "design.json", design(folder, panels))


def verify(path, expected):
    folder = book_pool.root(path)
    spec = book_pool.verified_json(folder, "design.json", expected)
    regenerated = design(folder, spec["panels"])
    if spec != regenerated:
        raise ValueError("План расходится с исходными страницами архива")
    return regenerated


def addresses(spec):
    return list(dict.fromkeys(r["url"] for r in spec["entries"] if r.get("url")))


def download(link):
    if not link.startswith(BASE) or not LINK.fullmatch(link.removeprefix(BASE)):
        raise ValueError("Адрес за пределами серии СМБ")
    try:
        with Browser(["www.vtb.ru"]) as browser:
            _, final, downloads = browser.visit(link)
    except (BrowserError, OSError, ValueError, TimeoutError) as exc:
        if re.search(r"HTTP (?:40[13]|429)|Проверка браузера", str(exc)):
            return "denied", None
        return "unavailable", None
    if final != link or list(downloads) != [link]:
        return "unconfirmed", None
    raw = downloads[link]
    if not raw.startswith(b"PK\x03\x04") or not 0 < len(raw) <= MAX_BYTES:
        return "format", None
    return "saved", raw


def capture(path, expected):
    folder = book_pool.root(path)
    spec = verify(folder, expected)
    visits = []
    total = 0
    links = addresses(spec)
    if any(
        (folder / name).exists() or (folder / name).is_symlink()
        for name in ("capture.json", "attempts", "originals")
    ):
        raise FileExistsError("Для новой проверки нужен отдельный снимок")
    stopped = False
    for position, url in enumerate(links, 1):
        if stopped:
            status, raw = "deferred", None
        elif (
            total + MAX_BYTES > MAX_TOTAL
            or shutil.disk_usage(folder).free < 3 * 1024**3
        ):
            status, raw = "budget", None
        else:
            time.sleep(1.5)
            status, raw = download(url)
            if status == "denied":
                stopped = True
        row = dict(url=url, at=book_pool.stamp(), status=status)
        if raw:
            total += len(raw)
            sha = digest(raw)
            save(folder / "originals" / sha, raw)
            row.update(digest=sha, size=len(raw))
        visits.append(row)
        dump(folder / "attempts" / f"{position:03d}.json", row)
        if position % 10 == 0 or status != "saved":
            print(position, len(links), status, total, flush=True)
    return dump(
        folder / "capture.json",
        dict(design=expected, results=visits, finished=book_pool.stamp()),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["freeze", "capture"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "freeze":
        if args.sha256:
            parser.error("Для нового снимка нельзя передать прежнюю сумму")
        sha = freeze(args.folder)
        spec = verify(args.folder, sha)
        print(
            json.dumps(
                dict(
                    design=sha, entries=len(spec["entries"]), files=len(addresses(spec))
                )
            )
        )
    elif args.sha256:
        print(json.dumps(dict(capture=capture(args.folder, args.sha256))))
    else:
        parser.error("Нужна контрольная сумма плана")


if __name__ == "__main__":
    main()
