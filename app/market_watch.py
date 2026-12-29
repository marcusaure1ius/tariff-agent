"""Explanations for the shared feed. Publications never produce tariff facts."""

import re
from urllib.parse import parse_qsl, urlsplit

from .collect import trusted
from .source_map import TOPIC
from .sources import EXTRA

REVISION = "market-3"
BUSINESS = re.compile(
    r"/(?:b2b|s_m_business|sme|malyj-biznes|business|small-business|dlya-biznesa|msb)/",
    re.I,
)
LEARN = re.compile(
    r"^(?:как |зачем |нуж(?:ен|но|на) ли |почему |что такое|инструкци|памятка|обзор|советы|подборка|отвечаем на|разбираемся|словарь)|:\s*(?:зачем |как (?:выбрать|открыть))"
)
CHANGE = re.compile(
    r"измен|сниз|снижен|повыс|повыш|введ|ввод|нов(?:а[яю]|ы[йех]|ое|ом)|обнов|корректиров|взимани|пересмотр|отмен|начн|вступ|перемен"
)
TARIFF = re.compile(
    r"тариф|комисси|стоимост. обслуживан|лимит.{0,15}(?:плат|перевод|снят)|изменени.{0,30}став(?:к|ок)"
)
RETAIL = re.compile(r"физическ\w* лиц|физлиц|частн\w* клиент|розничн|населени")
PLACEMENT = re.compile(
    r"накопительн|депозит|вклад|сбережен|остат(?:ок|к)|овернайт|копилк"
)
EVENT = re.compile(
    r"запу[сщ]|внедр|представи|предложи|добав|нача|тестиру|стал[оаи]? доступ|выш(?:ел|ла)|подбира|открыл"
)
INTELLIGENCE = re.compile(
    r"\b(?:ии|ai)\b|нейросет|искусственн\w* интеллект|персонализац|машинн\w* обучени"
)
PARTNERSHIP = re.compile(
    r"партн[её]р|соглашени|сотрудничеств|объединили|совместн\w+ (?:с|запус|проект)"
)
BANKING = re.compile(
    r"банк|кредитован|финансирован|плат[её]ж|эквайринг|факторинг|лизинг|финтех|расч[её]тн\w* сч[её]т|сбп\b|овердрафт|карта для бизнеса"
)
BUSINESS_CLIENT = re.compile(
    r"корпоративн\w+ клиент|компан(?:ий|ии)|предпринимат|юрлиц|юридическ\w+ лиц|бизнес|эквайр|мсп|\b(?:ип|рко|ооо|ммб)\b"
)


REGULATOR = re.compile(r"^(?:банк россии|цб(?: рф)?|центробанк|регулятор)\b")
REGULATED = re.compile(
    r"цифров\w+ рубл|тариф|комисси|платеж|сбп\b|перевод|вклад|депозит|расчетн\w+ счет"
)
RATING = re.compile(r"\b(?:кредитн\w+ рейтинг|рейтинг кредитоспособности)\b")


EDITORIAL = {
    "secrets.tbank.ru": re.compile(r"^(?:т[- ]?банк|тинькофф)\b"),
    "delo.modulbank.ru": re.compile(r"^модуль[- ]?банк\b"),
}


def editorial(item):
    pattern = EDITORIAL.get(urlsplit(item.get("url", "")).hostname)
    if not pattern:
        return False
    title = re.sub(
        r"[\W_]+", " ", item.get("title", "").casefold().replace("\u2060", "")
    ).strip()
    return not bool(pattern.search(title))


def context(title):
    if REGULATOR.search(title) and REGULATED.search(title):
        return "regulation"
    if (
        RATING.search(title)
        and "банк" in title
        and re.search("подтверд|повыс|присво|пониз|измен|сниз|отозв", title)
    ):
        return "rating"
    return None


def identifier(item):
    address = urlsplit(item["url"])
    query = tuple(
        sorted(
            (k, v)
            for k, v in parse_qsl(address.query, keep_blank_values=True)
            if not k.lower().startswith("utm_")
        )
    )
    return address.hostname, address.path.rstrip("/"), query


def official(item, banks):
    key = item.get("bank")
    if key not in banks or item.get("rss") or editorial(item):
        return False
    domains = [urlsplit(u).hostname.removeprefix("www.") for u in banks[key][1]]
    return trusted(item["url"], [*domains, *EXTRA.get(key, [])])


ACCOUNT = re.compile(
    r"\bрко\b|расч[её]тн\w* сч[её]т|расч[её]тно[- ]кассов|комисси\w* за (?:перевод|снятие|плат[её]ж|обслуживание)|"
    r"сняти\w+ наличн|перевод\w* физлиц|плат[её]жн\w* поручени|пакет\w* услуг для бизнес",
    re.I,
)
TERM_DEPOSIT = re.compile(
    r"\bвклад(?:ы|ов|а|ах|ам|у|е|ами|ом)?\b(?!\s+в\s+(?:экономик|развити|формировани))|\bдепозитн\w+\s+(?:продукт|ставк|предложени)",
    re.I,
)
PRODUCT_TAGS = {k: re.compile(v, re.I) for k, v in TOPIC.items()}


def directions(item):
    """Explicit subjects only. A generic adjacent signal stays in the shared feed."""
    text = (item["title"] + " " + item.get("summary", "")).casefold().replace("ё", "е")
    matches = {k for k, pattern in PRODUCT_TAGS.items() if pattern.search(text)}
    if TERM_DEPOSIT.search(text):
        matches.add("deposit")
    # A single overnight is often called a one-night deposit. Do not infer a second product.
    if "overnight" in matches and not re.search(
        r"срочн\w+ (?:депозит|вклад)|депозит\w* (?:и|или) (?:авто)?овернайт|\bвклад\w* и ",
        text,
    ):
        matches.discard("deposit")
    if "tax" in matches and not re.search(r"накопительн\w+ сч[её]т", text):
        matches.discard("savings")
    if ACCOUNT.search(text) or (
        not matches
        and item.get("topic") == "tariff"
        and not re.search("кредит|ипотек|эквайр|брокер", text)
    ):
        matches.add("rko")
    return sorted(matches)


def explain(item, banks, decision):
    """Return a topic and an auditable reason even with the model disabled."""
    data = dict(decision)
    title = item["title"].strip().casefold().replace("ё", "е")
    text = (title + " " + item.get("summary", "").casefold().replace("ё", "е")).strip()
    real = official(item, banks)
    ctx = BUSINESS.search(urlsplit(item["url"]).path)
    company = BUSINESS_CLIENT.search(text)
    bank = item.get("bank") if real else data.get("bank")
    financial = real or BANKING.search(text)
    magazine = editorial(item)

    def selected(rule, topic, event, reason, meaning):
        data.update(
            rule=rule,
            rulesRevision=REVISION,
            editorial=magazine,
            topic=topic,
            event=event,
            reason=reason,
            meaning=meaning,
            official=real,
            importance="high" if topic == "tariff" else "medium",
        )
        data["directions"] = directions(dict(item, topic=topic))
        if bank:
            data["bank"] = bank
        return data

    if LEARN.search(title) or re.search(
        r"признания клиент\w+ .{0,70}квалифицированными инвесторами", title
    ):
        return selected(
            "background",
            "ignore",
            "other",
            "Справочный материал без сообщения о новом продукте или условиях.",
            "",
        )
    subject = context(title)
    if subject == "regulation":
        return selected(
            "market-rules",
            "market",
            "regulation",
            "Сообщение касается правил Банка России.",
            "Сверьте сроки и круг участников с сообщением регулятора. Условия конкретного банка проверяются отдельно.",
        )
    if subject == "rating":
        return selected(
            "bank-rating",
            "market",
            "rating",
            "Опубликовано решение о кредитном рейтинге банка.",
            "Сопоставьте оценку с предыдущим решением агентства. По рейтингу нельзя судить об изменении ставок.",
        )
    if real and (ctx or company) and TARIFF.search(text) and CHANGE.search(text):
        return selected(
            "business-terms",
            "tariff",
            "tariff",
            "Банк объявил об изменении условий для бизнеса.",
            "Сверьте дату и условия с официальным сборником. Публикация не меняет ставки в матрице.",
        )
    if (
        real
        and not (ctx or company or RETAIL.search(text))
        and re.fullmatch(
            r"(?:об )?(?:изменени[ияех]|обновлени[еяи])(?: в)? тариф(?:ов|ах|а)\W*",
            title,
        )
    ):
        return selected(
            "scope-unknown",
            "market",
            "other",
            "Банк сообщил об изменении тарифов без указания сегмента.",
            "Откройте сообщение и уточните, относится ли оно к бизнесу.",
        )
    if (
        real
        and (company or ctx)
        and re.search(r"смогут|сможет|стали доступны|можно будет|теперь можно", title)
        and re.search("приложени|интернет[- ]банк|мобильн|онлайн", title)
    ):
        return selected(
            "business-feature",
            "product",
            "product",
            "Банк сообщил о новой возможности для бизнеса онлайн.",
            "Проверьте условия доступа и путь клиента в дистанционном канале.",
        )
    if real and "залог" in text and re.search("автоматиз|внедр|запус", title):
        return selected(
            "business-process",
            "market",
            "innovation",
            "Банк изменил процесс работы с залогами.",
            "Уточните, как решение меняет сроки и документы для компаний.",
        )
    if PLACEMENT.search(text) and INTELLIGENCE.search(text) and EVENT.search(text):
        route = "для розницы" if RETAIL.search(text) else "для клиентов"
        return selected(
            "savings-method",
            "product",
            "innovation",
            f"Новый способ подбора условий накоплений {route}.",
            "Команде накоплений стоит проверить, поможет ли похожий подбор ставки компаниям с разными сроками размещения.",
        )
    if (
        financial
        and PARTNERSHIP.search(text)
        and re.search(
            "подпис|заключ|запус|объяв|стали|нача|догово|совместно|старт|расшир",
            text,
        )
    ):
        return selected(
            "distribution",
            "product",
            "partnership",
            "Банк и партнёр запускают или расширяют сотрудничество.",
            "Команде РКО стоит проверить, как партнёр привлекает клиентов и где в этом процессе можно предложить расчётный счёт.",
        )
    if (
        financial
        and re.search(r"\bакци[яию]\b|скидк|промоставк|спецпредложени|кешб[эе]к", text)
        and (EVENT.search(text) or CHANGE.search(text) or company)
    ):
        return selected(
            "promotion",
            "product",
            "promo",
            "Банк объявил о временном предложении.",
            "Проверьте срок, аудиторию и условия участия, прежде чем сравнивать предложение с обычным тарифом.",
        )
    if magazine and not (BANKING.search(text) or PLACEMENT.search(text)):
        return selected(
            "editorial",
            "ignore",
            "other",
            "В материале редакции нет события о финансовых услугах.",
            "",
        )
    if (
        magazine
        and (company or financial)
        and (
            EVENT.search(title)
            or CHANGE.search(title)
            or data.get("topic") in ("product", "tariff")
        )
    ):
        return selected(
            "industry",
            "market",
            "other",
            "Редакция сообщила о событии на рынке.",
            "Уточните участника и первоисточник до сравнения с условиями банка.",
        )
    if (
        financial
        and (ctx and real or company)
        and (EVENT.search(text) or CHANGE.search(text))
        and (BANKING.search(text) or PLACEMENT.search(text) or "услови" in text)
    ):
        return selected(
            "business-product",
            "product",
            "product",
            "Вышло сообщение об изменении бизнес-продукта.",
            "Проверьте, для каких компаний доступна функция и как изменился путь клиента.",
        )
    topic = data["topic"]
    if topic == "market":
        return selected(
            "market-context",
            "market",
            "other",
            "Публикация о банковском рынке.",
            "Уточните, какие продукты затрагивает сообщение.",
        )
    if topic == "tariff":
        return selected(
            "terms-signal",
            "tariff",
            "tariff",
            "В материале упоминаются комиссии или тарифы для бизнеса.",
            "Откройте первоисточник и сверьте сообщение с тарифным сборником.",
        )
    if topic == "product":
        return selected(
            "product-signal",
            "product",
            data.get("event", "product"),
            "Материал касается банковских продуктов для бизнеса.",
            "Проверьте, как это влияет на условия для предпринимателей.",
        )
    return selected(
        topic,
        topic,
        "other",
        "Нужно уточнить продукт или сегмент."
        if topic == "review"
        else "Не найдено события, связанного с продуктами Радара.",
        "",
    )
