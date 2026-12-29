import re
from difflib import SequenceMatcher
from urllib.parse import unquote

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


def products(state, rows=None):
    """Expose the matrix's evidence without writing curated links to crawl history."""
    from . import store
    from .product_catalog import family, matrix, msk, segments

    if rows is None:
        rows = matrix(state, msk(store.now()))
    raw = {}
    for item in state["products"]:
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
