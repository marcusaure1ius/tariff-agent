"""Short official descriptions. Never count them as tariff books or verified rates."""

from hashlib import sha256

from bs4 import BeautifulSoup

HELP = {
    "https://sup.modulbank.ru/tariff_payment": "Комиссия за обслуживание",
    "https://sup.modulbank.ru/tariff_discount": "Как сэкономить на обслуживании",
    "https://sup.modulbank.ru/tariff_change": "Как поменять тариф",
}
PSB = "https://www.psbank.ru/business/cashservice/rates"


def extract(bank, url, html):
    url = url.split("?")[0].rstrip("/")
    if not ((bank == "psb" and url == PSB) or (bank == "modul" and url in HELP)):
        return None
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.select("nav,script,style,footer,header"):
        tag.decompose()
    text = " ".join(soup.get_text(" ", strip=True).split())
    if bank == "psb":
        start = text.find("Тариф Зачисление наличных и безналичных")
        end = text.find("Тарифы РКО для любого бизнеса", start)
        if start < 0 or end < 0:
            return None
        rows = text[start:end].split("Открыть счет Подробнее")
        if len(rows) < 6 or not all("₽" in row for row in rows[:5]):
            return None
        text = "\n\n".join(row.strip() for row in rows[:5])
        title = "РКО · краткие условия пяти пакетов"
    else:
        title = HELP[url]
        start = text.find("Дата ")
        if (
            title not in text
            or start < 0
            or "публикации" not in text[start : start + 45]
        ):
            return None
        text = (
            text[start:]
            .split("Читайте также")[0]
            .split("Вам помогла эта статья")[0][:6500]
        )
    return dict(
        bank=bank,
        url=url,
        title=title,
        content=text,
        hash=sha256(text.encode()).hexdigest(),
    )


def merge(state, entries, stamp):
    for entry in entries:
        if not entry:
            continue
        refs = state.setdefault("references", [])
        prior = next(
            (x for x in refs if x["url"] == entry["url"] and x["active"]), None
        )
        if prior:
            if prior["observed"] > stamp:
                continue
            if prior["hash"] == entry["hash"]:
                prior["observed"] = stamp
                continue
            prior["active"] = False
        refs.append(dict(entry, observed=stamp, active=True))
