import re
from difflib import SequenceMatcher
from urllib.parse import unquote, urlsplit

CATEGORIES = {
    "sellers": ("Селлеры", "селлер|маркетплейс|seller|marketplace"),
    "acquiring": (
        "Эквайринг",
        "эквайр|acquir|ekvajr|ekvair|qr[- ]|терминал|касс[ауые]",
    ),
    "trade": ("ВЭД", "вэд|валют|международн|foreign|currency|ved[-/]|valyut"),
    "salary": ("Зарплатные проекты", "зарплат|salary|zarplat"),
    "financing": (
        "Финансирование",
        "факторинг|гаранти|лизинг|factoring|lizing|leasing|garanti",
    ),
    "loan": (
        "Кредитование",
        "кредит|овердрафт|займ|кредитн|credit|kredit|overdraft|loan",
    ),
    "deposit": (
        "Размещение средств",
        "депозит|накопительн|вклад|остаток|deposit|depozit",
    ),
    "card": ("Бизнес-карты", "карт[а-я]*\\b|card|karta|karty"),
    "cash": ("Наличные", "наличн|инкассац|cash[-/]|nalich"),
    "payments": ("Платежи и переводы", "плат[её]ж|перевод|сбп|платить|payment|perevod"),
    "services": (
        "Сервисы для бизнеса",
        "бухгалтер|регистраци|юридическ[аи]е усл|эдо|документооборот|регистрация|accounting|registr|налог|онлайн-сервис|конструктор|кассовый аппарат",
    ),
    "promo": (
        "Подписки и акции",
        "подписк|акци[яиюй]|скидк|бонус|promo|subscription|offers",
    ),
    "rko": ("РКО", "рко|тариф|сч[её]т|пакет услуг|rko|tarif|account|schet"),
    "other": ("Другие продукты", "(?!x)x"),
}


def category(title, url=""):
    for text in [title, unquote(url)]:
        for key, (_, pattern) in CATEGORIES.items():
            if re.search(pattern, text, re.I):
                return key
    return "other"


def similar(a, b):
    def tokens(s):
        return set(re.findall(r"[а-яa-z0-9]{3,}", s.lower().replace("ё", "е")))

    x, y = tokens(a), tokens(b)
    if not x or not y:
        return 0
    return max(
        len(x & y) / len(x | y),
        SequenceMatcher(None, a.casefold(), b.casefold()).ratio(),
    )


NAVIGATION = re.compile(
    r"/(?:chastnym-klientam|chastnym-litsam|individuals|personal|private|retail|"
    r"logo-generator|qr-generator|site-generator|vidy-deyatelnosti|contacts-hotline[^/]*)(?:/|$)"
    r"|/leasing/catalog/.+|/registration-(?:ip|ooo)/v(?:o)?-[^/]+"
)
BANNER = re.compile(
    r"\bреклама\b|^\.?\s*url\b|потребительск\w* кредит|^горячая линия|"
    r"^(?:акции и спецпредложения|все акции|все предложения|все продукты)\W*$",
    re.I,
)


def navigation(url):
    return bool(NAVIGATION.search(unquote(urlsplit(url).path).casefold()))


def listing(p):
    """Exclude individual ads, navigation and retail from the business product index only."""
    return not (
        navigation(p.get("url", "")) or BANNER.search(p.get("title", "").strip())
    )


def new_pages(events):
    """Keep the discovery trail without announcing each link as a new product."""
    seen = set()
    for p in events:
        url = p.get("url", "")
        key = (p.get("bank"), url.split("#")[0].rstrip("/"))
        if (
            p.get("kind") != "Новое предложение"
            or not url.startswith("https://")
            or key in seen
            or not listing(p)
        ):
            continue
        seen.add(key)
        yield {k: p.get(k) for k in ("bank", "url", "title", "id")}


def daily_events(events, highlights):
    """Distinguish first discovery in the catalogue from a documented launch in the press."""
    from .product_catalog import family

    found = {p["id"] for p in highlights if p["kind"] == "found"}
    emitted = set()
    for p in events:
        if not listing(p):
            continue
        label = p.get("kind", "")
        if label == "Новое предложение":
            if p.get("id") not in found:
                continue
            label = "Впервые в каталоге · дата запуска не подтверждена"
        key = family(p.get("title", ""))
        group = (p.get("bank"), key, label)
        if not key or group in emitted:
            continue
        emitted.add(group)
        yield dict(p, kind=label)


def listings(state, prepared=None):
    """Filter once per snapshot. Never retain links or titles across requests."""
    if prepared is not None:
        return prepared
    return tuple(p for p in state["products"] if listing(p))


def products(state, rows=None, *, listed=None):
    """Expose the matrix's evidence without writing curated links to crawl history."""
    from . import store
    from .product_catalog import family, matrix, msk, segments

    listed = listings(state, listed)
    if rows is None:
        rows = matrix(state, msk(store.now()), listed=listed)
    raw = {}
    for item in listed:
        raw_key = item["bank"], item["url"].rstrip("/")
        raw[raw_key] = dict(
            item, segments=segments(item["title"]), analog=None, gap=False, families=[]
        )
    for row in rows:
        alfa = row["cells"].get("alfa", [])
        for bank, links in row["cells"].items():
            for link in links:
                if link["kind"] == "news":
                    continue
                key = bank, link["url"].rstrip("/")
                if key not in raw:
                    raw[key] = dict(
                        id=f"index-{bank}-{key[1]}",
                        bank=bank,
                        title=link["title"],
                        url=link["url"],
                        seen=link["date"],
                        category=row["category"],
                        kind="index",
                        segments=link["segments"],
                        analog=None,
                        gap=False,
                        families=[],
                    )
                item = raw[key]
                if not item["families"] or family(item["title"]) == row["key"]:
                    item["analog"] = (
                        alfa[0]["title"] if alfa and bank != "alfa" else None
                    )
                    item["gap"] = bank != "alfa" and not alfa
                    item["segments"] = link["segments"]
                item["families"].append(row["key"])
    yield from raw.values()
