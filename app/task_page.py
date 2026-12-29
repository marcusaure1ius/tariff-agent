"""A read-only public HTML source for a personal study, kept outside the tariff registry."""

import http.client
import re
import ssl
from decimal import Decimal
from time import monotonic
from typing import Annotated
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pydantic import AfterValidator

from .public_http import DirectHTTPS, RemoteFailure, safe_url

LIMIT = 2_000_000
LABELS = {"minimum": "Минимальная сумма", "rate": "Ставка"}
NUMBER = r"\d{1,3}(?: \d{3})+|\d+"
MINIMUM = re.compile(
    r"(?i)\b(?:минимальн\w* (?:сумм\w*|размер\w*|взнос\w*|депозит\w*|остат\w*)|мин\.? сумм\w*|сумм[аы] (?:размещения |депозита |вклада )?от)"
    r"[^0-9%\n]{0,50}?("
    + NUMBER
    + r")(?:[,.](\d{1,2}))?\s*(млрд|млн|тыс\.?|миллион\w*|миллиард\w*|тысяч\w*)?\s*(?:₽|руб\w*|RUB|р\.)"
)
RATE = re.compile(
    r"(?i)\b(?:процентн\w* )?ставк\w*[^0-9%\n]{0,50}?(\d{1,3}(?:[.,]\d{1,4})?)\s*%"
)
YEARLY = re.compile(r"(?i)(\d{1,3}(?:[.,]\d{1,4})?)\s*%\s*годов\w*")


def clean_url(value):
    if not value:
        return ""
    try:
        target = urlsplit(safe_url(value))
        if target.port or not re.fullmatch(
            r"[a-z]{2,63}|xn--[a-z0-9-]+", target.hostname.rsplit(".", 1)[-1]
        ):
            raise RemoteFailure("address")
        return "https://" + target.hostname + (urlsplit(value).path or "/")
    except ValueError:
        raise ValueError(
            "Укажите публичную HTTPS-страницу без параметров, пароля и номера порта"
        ) from None


Page = Annotated[str, AfterValidator(clean_url)]


def load(url):
    start = monotonic()
    url = clean_url(url)
    host = urlsplit(url).hostname
    for _ in range(3):
        point = urlsplit(url)
        if point.hostname != host or monotonic() - start > 16:
            raise RemoteFailure("address")
        conn = DirectHTTPS(host, 443, timeout=5, context=ssl.create_default_context())
        try:
            conn.request(
                "GET",
                point.path or "/",
                headers={
                    "User-Agent": "Radar-Agent/1",
                    "Accept": "text/html",
                    "Accept-Encoding": "identity",
                },
            )
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader(
                "Location"
            ):
                url = clean_url(urljoin(url, response.getheader("Location")))
                continue
            if (
                response.status != 200
                or response.headers.get_content_type() != "text/html"
                or response.getheader("Content-Encoding", "identity").lower()
                != "identity"
            ):
                raise RemoteFailure("network")
            raw = bytearray()
            while len(raw) <= LIMIT:
                if monotonic() - start > 16:
                    raise RemoteFailure("network")
                chunk = response.read1(32768)
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) > LIMIT:
                raise RemoteFailure("size")
            encoding = (response.headers.get_content_charset() or "utf-8").lower()
            if encoding not in {"utf-8", "utf8", "windows-1251", "cp1251"}:
                raise RemoteFailure("format")
            return raw.decode(encoding, "replace"), url
        finally:
            conn.close()
    raise RemoteFailure("network")


def number(value):
    return format(value.normalize(), "f").replace(".", ",")


def parse(html, url, query):
    doc = BeautifulSoup(html.replace("\0", ""), "html.parser")
    root = doc.select_one("main,[role=main]") or doc.body or doc
    for el in root.select(
        "script,style,noscript,template,iframe,form,nav,footer,button,svg,[hidden],[aria-hidden=true],input,textarea,select"
    ):
        el.decompose()
    heading = root.find("h1")
    title = (
        " ".join(heading.stripped_strings)[:160] if heading else urlsplit(url).hostname
    )
    for el in root.select("h1,h2,h3,h4,h5,h6,p,li,tr,dt,dd,div,br"):
        el.insert_before("\n")
        el.insert_after("\n")
    lines = [" ".join(x.split()) for x in root.get_text(" ").splitlines() if x.strip()]
    if query:
        hits = {
            j
            for i, line in enumerate(lines)
            if query.casefold() in line.casefold()
            for j in range(max(0, i - 1), min(len(lines), i + 4))
        }
        lines = [lines[i] for i in sorted(hits)]
    amounts, rates = set(), set()
    text = " ".join(lines)[:120000]
    for m in MINIMUM.finditer(text):
        unit = (m[3] or "").lower()
        factor = (
            10**9
            if unit.startswith(("млрд", "миллиард"))
            else 10**6
            if unit.startswith(("млн", "миллион"))
            else 1000
            if unit
            else 1
        )
        if len(m[1]) > 20:
            continue
        value = Decimal(m[1].replace(" ", "") + "." + (m[2] or "0")) * factor
        if 0 <= value <= 10**15:
            amounts.add(number(value) + " ₽")
    for rx in (RATE, YEARLY):
        for m in rx.finditer(text):
            rates.add(number(Decimal(m[1].replace(",", "."))) + " %")
    values = {"minimum": sorted(amounts)[:4], "rate": sorted(rates)[:4]}
    summary = " · ".join(
        LABELS[k] + " — " + ", ".join(v) for k, v in values.items() if v
    )
    excerpt = next(
        (
            i
            for i in lines
            if (query and query.casefold() in i.casefold())
            or MINIMUM.search(i)
            or RATE.search(i)
            or YEARLY.search(i)
        ),
        text,
    )
    if not excerpt:
        return None
    return dict(
        bank="",
        title=title or "Страница",
        url=url,
        text=(" · ".join(filter(None, [summary, excerpt])))[:540],
        kind="page",
        date="",
        location="Открытая страница",
        metrics=values,
    )


def read(url, query):
    try:
        html, target = load(url)
        item = parse(html, target, query)
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        return dict(
            count=0,
            items=[],
            unavailable=True,
            summary="Страницу не удалось прочитать. Проверьте адрес и доступность открытого текста.",
        )
    if not item:
        return dict(
            count=0,
            items=[],
            unavailable=True,
            summary="На странице нет доступного текста с указанной фразой.",
        )
    return dict(
        count=1,
        items=[item],
        summary="Прочитана открытая страница. Наблюдение не меняет подтверждённые тарифы.",
    )
