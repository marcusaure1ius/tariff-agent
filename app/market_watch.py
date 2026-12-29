"""Explanations for the shared feed. Publications never produce tariff facts."""

import re
from urllib.parse import parse_qsl, urlsplit

from .collect import trusted
from .sources import EXTRA

BUSINESS = re.compile(
    r"/(?:b2b|s_m_business|sme|malyj-biznes|business|small-business|dlya-biznesa|msb)/",
    re.I,
)
LEARN = re.compile(
    r"^(?:как |почему |что такое|инструкци|памятка|обзор|советы|подборка|отвечаем на|разбираемся|словарь)"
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
    r"банк|кредитован|финансирован|плат[её]ж|эквайринг|факторинг|лизинг|финтех|расч[её]тны[йех] сч[её]т|сбп\b"
)
BUSINESS_CLIENT = re.compile(
    r"корпоративн\w+ клиент|компан(?:ий|ии)|предпринимат|юрлиц|юридическ\w+ лиц|бизнес|эквайр|мсп|\b(?:ип|рко|ооо|ммб)\b"
)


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
    if key not in banks or item.get("rss"):
        return False
    domains = [urlsplit(u).hostname.removeprefix("www.") for u in banks[key][1]]
    return trusted(item["url"], [*domains, *EXTRA.get(key, [])])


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

    def selected(rule, topic, event, reason, meaning):
        data.update(
            rule=rule,
            topic=topic,
            event=event,
            reason=reason,
            meaning=meaning,
            official=real,
            importance="high" if topic == "tariff" else "medium",
        )
        if bank:
            data["bank"] = bank
        return data

    if not LEARN.search(title):
        if real and (ctx or company) and TARIFF.search(text) and CHANGE.search(text):
            return selected(
                "business-terms",
                "tariff",
                "tariff",
                "Банк объявил об изменении условий для бизнеса.",
                "Сверьте дату и условия с официальным сборником. Публикация не меняет ставки в матрице.",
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
            and re.search(r"акци[яию]|скидк|промоставк|спецпредложени|кешб[эе]к", text)
            and (EVENT.search(text) or CHANGE.search(text) or company)
        ):
            return selected(
                "promotion",
                "product",
                "promo",
                "Банк объявил о временном предложении.",
                "Проверьте срок, аудиторию и условия участия, прежде чем сравнивать предложение с обычным тарифом.",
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
