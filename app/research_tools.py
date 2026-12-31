"""Read-only tools shared by interactive, scheduled and background research."""

import re
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field

from . import (
    account_change,
    agent,
    assistant,
    balance_answers,
    browser_grants,
    change_notes,
    change_watch,
    deposit_answers,
    exchange,
    fee_watch,
    indices,
    indices_api,
    news_archive,
    news_watch,
    observations,
    placement_watch,
    placements,
    rate_watch,
    regions,
    sber_overnight,
    site_answers,
    site_history,
    site_query,
    snapshots,
    sources,
    store,
    task_page,
    task_signals,
    transfer_answers,
    ubrr_answers,
)
from .collect import SIGNAL_TOPICS
from .documents import SERVICES
from .placement_data import PRODUCTS
from .savings import Scenario
from .source_map import TOPIC

TOOLS = {
    "page": "Открытая страница по ссылке",
    "skill": "Применение навыка к сборнику",
    "mcp": "Чтение источника MCP",
    "browser": "Поиск сборника через Browser Use",
    "changes": "Изменения тарифов",
    "sites": "Изменения на сайтах банков",
    "rates": "Подтверждённые ставки РКО",
    "news": "События Market Watch",
    "coverage": "Состояние источников",
    "documents": "Поиск в сборниках",
    "placement": "Сценарий накоплений",
    "indices": "Стоимость месяца и индексы РКО",
}
ALIASES = {
    "alfa": r"\bальф[аеуы]|alfa",
    "tbank": r"\bт[- ]?банк|\bтинькоф",
    "tochka": r"\bточк[еиау]",
    "sber": r"\bсбер",
    "bspb": r"\bбспб\b|" + regions.BSPB_NAME,
    "modul": r"\bмодульбанк",
    "ozon": r"\b(?:озон|ozon)",
    "wb": r"\bвб банк|\bwb[- ]?банк",
    "ubrr": r"\b(?:убрир(?:[аеу]|ом)?|ubrr)\b",
    "vtb": r"\bвтб\b",
    "gpb": r"\bгазпромбанк|\bгпб\b",
    "rshb": r"\bроссельхозбанк|\bрсхб\b",
    "fora": r"\bфора[- ]?банк",
    "psb": r"\bпсб\b|\bпромсвязьбанк",
    "delo": r"\b(?:дело[- ]?банк|delobank)",
    "sovcom": r"\bсовком[- ]?банк",
    "raif": r"\bрайф(?:ф?(?:айзен)?(?:банк)?)?(?:[аеуы]|ом)?\b",
}


class Read(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Literal[
        "page",
        "browser",
        "changes",
        "sites",
        "rates",
        "news",
        "coverage",
        "documents",
        "placement",
        "indices",
    ]
    question: str = Field(min_length=1, max_length=2400)
    banks: list[str] = Field(default_factory=list, max_length=20)
    product: Literal["rko", "savings", "deposit", "overnight", "tax", ""] = ""
    query: str = Field(default="", max_length=150)
    area: str = Field(default="", max_length=90)
    segment: Literal["", "ИП", "ЮЛ"] = ""
    independent: bool = Field(default=False, strict=True)
    newsFilter: news_watch.Selection | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    newsWatch: news_watch.Cursor | None = Field(
        default=None, exclude_if=lambda x: x is None
    )
    changeWatch: change_watch.Cursor | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    rateWatch: rate_watch.Cursor | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    placementWatch: placement_watch.Cursor | None = Field(
        default=None, exclude_if=lambda x: x is None
    )
    market: bool = Field(default=False, strict=True)
    page: task_page.Page = ""
    scenario: Scenario | None = None
    portfolio: indices.Window | None = None
    fee: fee_watch.Selection | None = None
    edition: account_change.Selection | None = None
    published: exchange.Published | None = None
    group: str = Field(default="", max_length=90)


def public_url(url):
    if not isinstance(url, str) or len(url) > 2100 or re.search(r"[\x00-\x20\\]", url):
        return ""
    if re.fullmatch(r"/api/file/[a-fA-F0-9]{32}(?:#page=\d+)?", url):
        return url
    try:
        match = urlsplit(url)
        return (
            url
            if match.scheme == "https"
            and match.hostname
            and not (match.username or match.password)
            else ""
        )
    except ValueError:
        return ""


def banks_for(text, banks):
    text = text.casefold().replace("ё", "е").replace("‑", "-").replace("–", "-")
    return [
        k
        for k, (name, _) in banks.items()
        if re.search(
            ALIASES.get(k, r"\b" + re.escape(name.casefold().replace("ё", "е"))), text
        )
    ]


def product_for(text):
    if deposit_bank(text) or ubrr_answers.PLAN.search(text.casefold()):
        return "deposit"
    if edition_bank(text):
        return "savings"
    if target := balance_target(text):
        return target[1]
    for key in ("tax", "overnight", "savings", "deposit"):
        if re.search(TOPIC[key], text, re.I):
            return key
    return "rko" if re.search(r"\bрко\b|расч[её]тн\w+ сч[её]т", text, re.I) else ""


def deposit_bank(question):
    if not deposit_answers.DEPOSIT.search(question.casefold()):
        return ""
    return deposit_answers.intent(question, banks_for(question, sources.BANKS))


def table_bank(request, product):
    """Explicit editor settings take priority over a free-form question."""
    if product != "deposit" or any(
        (
            request.scenario,
            request.independent,
            request.market,
            request.area,
            request.segment,
            request.query,
        )
    ):
        return ""
    bank = deposit_bank(request.question)
    return bank if not request.banks or request.banks == [bank] else ""


PLACEMENT_KEYS = (*snapshots.TARIFFS, "official_pages", "products", "catalog_scans")


def deposit_answer(question, bank, *, now=None):
    text, ref = deposit_answers.answer(
        snapshots.read(*PLACEMENT_KEYS, facts=True),
        bank,
        question,
        now or datetime.now(store.TZ),
    )
    return dict(
        text=text + (" [1]" if ref else ""),
        refs=[ref] if ref else [],
        depositLookup=True,
        depositBank=bank,
    )


def edition_bank(question):
    return account_change.intent(question, banks_for(question, sources.BANKS))


def edition_answer(question, bank, *, now=None):
    now = now or datetime.now(store.TZ)
    try:
        choice = account_change.select(bank, question, now.astimezone(store.TZ).date())
    except account_change.Clarify as why:
        text, refs, choice = str(why), [], None
    else:
        text, refs, _ = account_change.resolve(
            snapshots.read("docs", "checks", facts=True), choice, now
        )
    return dict(
        text=text,
        refs=refs,
        balanceLookup="savings",
        balanceBank=bank,
        editionComparison=True,
        watch=choice.draft() if choice and refs else None,
    )


def edition_request(request, product):
    if product != "savings" or any(
        (
            request.scenario,
            request.market,
            request.independent,
            request.query,
            request.area,
            request.segment,
        )
    ):
        return ""
    bank = edition_bank(request.question)
    return bank if not request.banks or request.banks == [bank] else ""


def balance_target(question):
    banks = banks_for(question, sources.BANKS)
    product = balance_answers.intent(question, banks)
    return (banks[0], product) if product else None


def balance_answer(question, bank, product, *, now=None):
    text, refs = balance_answers.answer(
        snapshots.read(*PLACEMENT_KEYS, facts=True),
        bank,
        product,
        question,
        now or datetime.now(store.TZ),
    )
    result = dict(
        text=text + "".join(f" [{r['n']}]" for r in refs),
        refs=refs,
        balanceLookup=product,
        balanceBank=bank,
    )
    if (
        (bank, product) == ("sber", "overnight")
        and len(refs) == 1
        and refs[0].get("jointMinimum")
    ):
        audience = sber_overnight.audience(question)
        watch = site_query.watch([bank], product, "", "", audience)
        if watch:
            watch.update(
                title="Сбер · минимальная сумма овернайта",
                goal="Следи за изменением минимальной суммы овернайта на сайте Сбера.",
            )
            result.update(watch=watch, minimumWatch=True)
    return result


def plain_balance_request(request, category):
    if category not in {"tax", "savings", "overnight"} or any(
        (
            request.scenario,
            request.market,
            request.independent,
            request.query,
            request.area,
            request.segment,
        )
    ):
        return None
    target = balance_target(request.question)
    if (
        not target
        or target[1] != category
        or request.banks
        and request.banks != [target[0]]
    ):
        return None
    return target


def balance_report(request, data, category, selected):
    if len(selected) != 1:
        return None
    bank = selected[0]
    edition = edition_request(request, category) == bank
    if edition:
        text, refs = account_change.answer(
            data, bank, request.question, datetime.now(store.TZ)
        )
    elif plain_balance_request(request, category) == (bank, category):
        text, refs = balance_answers.answer(
            data, bank, category, request.question, datetime.now(store.TZ)
        )
    else:
        return None
    return balance_result(bank, category, text, refs, edition)


def balance_result(bank, category, text, refs, edition):
    rows = []
    for ref in refs:
        if not public_url(ref["url"]):
            return result(
                [],
                "",
                "Проверьте ссылку на источник.",
                compared=0,
                measurements={},
                example=False,
            )
        rows.append(
            cite(
                bank,
                ref["title"],
                text if len(refs) == 1 and len(text) <= 540 else ref["excerpt"],
                ref["url"],
                "estimate",
                ref["date"],
                ref["loc"],
                comparable=False,
                rate=None,
                income=None,
                rank=None,
                returned="",
            )
        )
    return result(
        rows,
        text,
        text,
        compared=0,
        measurements={},
        balanceLookup=category,
        example=False,
        **({"editionComparison": bank} if edition else {}),
    )


def wants_transfer(text):
    return transfer_answers.wants(text, banks_for(text, sources.BANKS))


def transfer_answer(text):
    return transfer_answers.answer(snapshots.read(*snapshots.TARIFFS), text, banks_for)


def transfer_request(request, product):
    if product not in ("", "rko") or any(
        (
            request.fee,
            request.market,
            request.independent,
            request.scenario,
            request.portfolio,
            request.published,
            request.query,
            request.area,
            request.segment,
        )
    ):
        return False
    return (
        not request.banks or request.banks == [transfer_answers.BANK]
    ) and wants_transfer(request.question)


def transfer_report(request, data):
    bank = transfer_answers.BANK
    answer = transfer_answers.answer(data, request.question, banks_for)
    scales = answer.get("transferScales", [])
    if not scales:
        return result([], "", answer["text"], transferLookup=True, gaps=True)
    ref = answer["refs"][0]
    entries = []
    for scale in scales:
        volume = scale["monthly"]
        title = " · ".join(
            [sources.BANKS[bank][0], scale["plan"], "п. " + scale["clause"]]
        )
        lines = []
        for t in scale["tiers"]:
            if volume and scale["activeLower"] != t["lower"]:
                continue
            label = transfer_answers.interval(t)
            lines.append(f"{label} · {transfer_answers.fmt(t['percent'])} %")
        detail = "Ставка на часть переводов физлицам"
        if volume:
            detail += f" при {transfer_answers.fmt(volume)} ₽ в месяц"
        entries.append(
            cite(
                bank,
                title,
                detail
                + ". "
                + ". ".join(lines)
                + ". Верхняя граница включена. Учитываются предыдущие переводы за месяц. Итоговая комиссия зависит от состава операций и исключений.",
                ref["url"],
                "rate",
                ref["date"],
                ref["loc"],
            )
        )
    return result(
        entries,
        answer["text"].splitlines()[0],
        transferLookup=True,
        gaps=bool(answer.get("incomplete")),
    )


def wants_packages(text):
    return site_answers.wants(text)


def package_answer(question):
    return site_answers.answer(
        snapshots.read("sources", "official_pages", "checks"),
        question,
        banks_for(question, sources.BANKS),
        banks_for,
        datetime.now(store.TZ),
    )


def wants_sites(text):
    """A watched page, an announcement and a tariff decision are distinct."""
    q = text.casefold().replace("ё", "е")
    return bool(
        re.search(r"\b(?:сайт\w*|страниц\w*)\b", q)
        and re.search(
            r"измен|поменя|обнов|подорож|подешев|повыс|снизи|следи\b|отслежива|монитор|динамик|истори",
            q,
        )
        and not re.search(
            r"https?://|новост|публикац|анонс|market\s*watch|пресс[- ]релиз|сборник|в документ|ошибк|недоступ|почему не обнов|не загруз|не открыл|сбой|последн\w* проверк",
            q,
        )
    )


def plan(text, product="", scenario=False):
    q = text.lower().replace("ё", "е")
    result = ["sites"] if wants_sites(q) else []
    if re.search(r"источник|провер[еия]|свеж|загруз|охват|досту[пн]", q):
        result.append("coverage")
    if re.search(
        r"новост|рынк|market|партнер|технолог|инновац|запуск|анонс|акци[июя]", q
    ):
        result.append("news")
    if re.search(r"измен|поменя|динамик|подорож|повыс|снизи|истори", q):
        result.append("changes")
    if re.search(r"документ|сборник|фрагмент|в тексте", q):
        result.append("documents")
    if scenario or (product or product_for(q)) not in {"", "rko"}:
        result.extend(["placement", "coverage", "news"])
    elif re.search(r"тариф|сравн|снят|ставк|рко|платеж|перевод|наличн", q):
        result.extend(["rates", "changes"])
    return list(dict.fromkeys(result + ["coverage", "changes", "news"]))


def cite(bank, title, text, url, kind, date="", loc="", **fields):
    return dict(
        bank=bank,
        title=str(title or "Источник")[:180],
        text=" ".join(str(text).split())[:540],
        url=public_url(url),
        kind=kind,
        date=str(date or "")[:10],
        location=str(loc or "")[:160],
        **fields,
    )


def result(entries, caption, empty="По выбранным условиям доказательств нет.", **extra):
    return dict(
        summary=(caption if entries else empty),
        items=entries[:12],
        count=len(entries),
        **extra,
    )


def chosen_banks(request, data):
    banks = sources.registry(data)
    selected = request.banks or (
        list(banks) if request.market else banks_for(request.question, banks)
    )
    if set(selected) - banks.keys():
        raise ValueError("Банк не входит в реестр")
    selected = selected or list(banks)
    return banks, selected


def market_report(request, data):
    selector = request.newsFilter
    if selector is not None:
        banks = sources.registry(data)
        selected = set(request.banks)
        if selected - banks.keys():
            raise ValueError("Банк не входит в реестр")
        product = request.product
        phrase = news_archive.normalize(selector.phrase)
    else:
        banks, selected = chosen_banks(request, data)
        product = request.product or product_for(request.question)

    def candidates():
        for n in news_archive.reviewed(data["news"], banks):
            match = {}
            if selector is not None:
                if not news_archive.matches(
                    n, selector.topic, selected, product, None, None
                ):
                    continue
                if phrase:
                    field = news_archive.search_field(n, phrase)
                    if not field:
                        continue
                    match["matchedField"] = field
            elif (
                (not request.independent and n.get("topic") not in SIGNAL_TOPICS)
                or n.get("duplicate")
                or (product and product not in n.get("directions", []))
                or (
                    request.independent
                    and request.query
                    and request.query.casefold()
                    not in " ".join(
                        str(n.get(k, "")) for k in ("title", "summary", "meaning")
                    ).casefold()
                )
            ):
                continue
            elif (n.get("bank") or len(selected) != len(banks)) and n.get(
                "bank"
            ) not in selected:
                continue
            if not public_url(n.get("url")):
                continue
            yield cite(
                n.get("bank", ""),
                n.get("title"),
                n.get("meaning") or n.get("reason") or n.get("summary", ""),
                n["url"],
                "news",
                "" if n.get("undated") else n.get("date", ""),
                n.get("source") or "Публикация",
                reason=(n.get("reason") or "")[:250],
                event=n.get("event", ""),
                **match,
                **(
                    {"_newsKey": news_watch.fingerprint(n)} if request.newsWatch else {}
                ),
            )

    if request.newsWatch is not None:
        return news_watch.scan(candidates(), request.newsWatch)
    items, count = news_archive.ranked(candidates(), 12, key=lambda x: x["date"])
    report = result(
        items,
        f"Сигналов рынка · {count}. Публикации сами по себе не подтверждают ставку.",
        "По этому запросу в доступных источниках нет публикаций."
        if request.independent
        else "В выбранной части ленты нет сигналов с подходящими источниками.",
    )
    report["count"] = count
    return report


SITE_COLLECTIONS = ("sources", "notifications", "official_pages", "checks")


def package_request(request, product):
    # A saved watch always reads the change log. It must not count current
    # prices as new events even when its free-form title looks like a lookup.
    return (
        product in {"", "rko"}
        and not any(
            (
                request.independent,
                request.query,
                request.area,
                request.segment,
                request.market,
                request.published,
                request.group,
                request.scenario,
                request.portfolio,
                request.fee,
                request.edition,
            )
        )
        and wants_packages(request.question)
    )


def package_report(request, data, *, now=None):
    now = now or datetime.now(store.TZ)
    banks, selected = chosen_banks(request, data)
    named = banks_for(request.question, banks)
    try:
        if named and request.banks and set(named) != set(request.banks):
            raise site_answers.Clarify(
                "Проверьте банк в вопросе и в параметрах исследования."
            )
        _, _, page, rows, at = site_answers.resolve(
            data, request.question, selected, banks_for, now
        )
    except site_answers.Clarify as e:
        return result([], "", str(e), packageLookup=True, gaps=True, siteProduct="rko")
    entries = []
    for row in rows:
        label, body = site_answers.quote(row).split("\n", 1)
        entries.append(
            cite(
                selected[0],
                label,
                body,
                page["url"],
                "site",
                at.date().isoformat(),
                "На сайте банка",
                page=page["id"],
                observedAt=int(at.timestamp()),
                packagePlan=row["plan"],
                firstLine=row["line"],
                lineCount=len(row["lines"]),
            )
        )
    return result(
        entries,
        f"{banks[selected[0]][0]} · РКО на сайте. Найдено условий · {len(entries)}. Копия от {at:%d.%m.%Y в %H:%M} МСК.",
        packageLookup=True,
        gaps=False,
        siteProduct="rko",
    )


def site_report(request, data, *, offer=False):
    banks, selected = chosen_banks(request, data)
    now = datetime.now(store.TZ)
    try:
        grid_request = (
            selected == ["ubrr"]
            and (request.product or product_for(request.question)) == "deposit"
        )
        since, until, period = site_query.interval(
            request.question, now, cash=grid_request
        )
        area, segment, phrase = site_query.criteria(request, banks_for, banks)
        if (
            not request.independent
            and not request.query
            and selected == ["tochka"]
            and (request.product or product_for(request.question)) == "deposit"
        ):
            phrase = site_query.term_filter(request.question, phrase)
        elif not request.independent and not request.query and grid_request:
            phrase = site_query.amount_filter(request.question, phrase)
        elif (
            not request.independent
            and not request.query
            and selected == ["sber"]
            and (request.product or product_for(request.question)) == "overnight"
        ):
            phrase = sber_overnight.audience(request.question, phrase)
    except site_query.Clarify as exc:
        return result([], "", str(exc), unavailable=True)
    if not (
        request.market or request.banks or banks_for(request.question, banks)
    ) and re.search(r"\b(?:сайте|сайта|странице|страницы)\s", request.question, re.I):
        return result(
            [],
            "",
            "Укажите название одного банка из реестра или запросите изменения на сайтах всех банков.",
            unavailable=True,
        )
    if (
        not request.independent
        and sum(
            bool(re.search(pattern, request.question, re.I))
            for pattern in [*TOPIC.values(), r"\bрко\b|расч[её]тн\w+ сч[её]т"]
        )
        > 1
    ):
        return result(
            [],
            "",
            "Уточните один продукт для поиска или создайте задание по нескольким продуктам.",
            unavailable=True,
        )
    product = request.product or product_for(request.question)
    archive = site_history.site_changes(
        data,
        banks=set(selected),
        product=product,
        limit=12,
        query=phrase,
        area=area,
        segment=segment,
        since=since,
        until=until,
    )
    items = []
    for event in archive["siteChanges"]:
        observed = datetime.fromtimestamp(event["at"], store.TZ)
        items.append(
            cite(
                event["bank"],
                event["title"],
                event["body"],
                event["url"],
                "site",
                observed.date().isoformat(),
                "Страница банка",
                page=event["page"],
                scope=event["scope"],
                observedAt=event["at"],
                **({"siteSection": "overnight"} if "overnightLimits" in event else {}),
            )
        )
    count = archive["siteTotal"]
    report = result(
        items,
        f"Изменений на сайтах банков · {count}."
        + ("" if offer else " Сверьте применимость условий с тарифным сборником."),
        "В архиве пока нет подходящих изменений на сайтах.",
    )
    status = site_history.freshness(
        data,
        selected,
        product,
        area,
        segment,
        int(now.timestamp()),
    )
    report.update(
        count=count, siteProduct=product, siteCoverage=status, gaps=status["gaps"]
    )
    report["summary"] = " ".join(
        filter(None, [period, report["summary"], status["caption"]])
    )
    if offer and status["total"]:
        report["watch"] = site_query.watch(selected, product, area, segment, phrase)
    return report


def site_answer(question):
    """Answer only from stored observations. No text from pages is sent to a model."""
    report = site_report(
        Read(tool="sites", question=question),
        snapshots.read(*SITE_COLLECTIONS),
        offer=True,
    )
    lines = [report["summary"]]
    refs = []
    for i, row in enumerate(report["items"][:4], 1):
        observed = datetime.fromtimestamp(row["observedAt"], store.TZ)
        name = sources.BANKS[row["bank"]][0]
        context = " · ".join(filter(None, [name, row["title"], row["scope"]]))
        lines.append(
            f"{context}\n{row['text']}\nЗамечено {observed:%d.%m.%Y в %H:%M} МСК [{i}]"
        )
        refs.append(
            dict(
                n=i,
                bank=row["bank"],
                url=row["url"],
                title=row["title"],
                date=row["date"],
                loc="Страница банка",
                page=row["page"],
            )
        )
    if report["count"] > len(refs):
        lines.append(
            f"Показаны последние {len(refs)}. Уточните пакет или период, чтобы посмотреть остальные."
        )
    if refs:
        lines.append(
            "Время указано по наблюдению Радара. Дату вступления в силу и условия проверьте в тарифном сборнике."
        )
    return dict(
        text="\n\n".join(lines), refs=refs, siteHistory=True, watch=report.get("watch")
    )


def execute(request: Read):
    tool = request.tool
    if choice := request.edition:
        if tool != "placement":
            raise ValueError("Нужен источник условий накопительного счёта.")
        choice.scope(request)
        text, refs, signal = account_change.resolve(
            snapshots.read("docs", "checks", facts=True), choice, datetime.now(store.TZ)
        )
        report = balance_result(choice.bank, "savings", text, refs, True)
        report["editionSignal"] = signal if report["count"] == 2 else None
        report["gaps"] = not bool(report["editionSignal"])
        return report
    if request.published:
        return exchange.publish(request.published, tool)
    if tool == "indices":
        return portfolio_report(request)
    if tool == "page":
        if not request.page:
            raise ValueError("Нужна ссылка на страницу")
        return task_page.read(request.page, request.query)
    if tool == "sites":
        if package_request(request, request.product):
            return package_report(
                request, snapshots.read("sources", "official_pages", "checks")
            )
        return site_report(
            request,
            snapshots.read(*SITE_COLLECTIONS),
        )
    if tool == "news":
        return snapshots.news_projection(
            lambda s: market_report(request, s), "sources", "news"
        )
    keys = {
        "browser": ("docs", "sources"),
        "changes": ("history", "sources", "docs", "checks", "check_history"),
        "rates": snapshots.TARIFFS,
        "coverage": ("checks", "sources"),
        "documents": ("docs", "sources"),
        "placement": PLACEMENT_KEYS,
    }[tool]
    data = snapshots.read(*keys)
    banks, selected = chosen_banks(request, data)
    query = request.question
    product = request.product or product_for(query)
    items = []
    if tool == "rates" and transfer_request(request, product):
        return transfer_report(request, data)
    if tool == "browser":
        if len(selected) != 1 or selected[0] not in sources.BANKS:
            raise ValueError("Выберите один банк из реестра")
        bank = selected[0]
        try:
            log = []
            candidates, visited = browser_grants.recover(data, bank, product, log)
        except (ValueError, KeyError, httpx.HTTPError):
            return result(
                [],
                "",
                "Браузер не смог открыть разрешённые страницы. Проверьте доступность раздела документов.",
                unavailable=True,
            )
        for row in candidates:
            text = (
                "Содержимое совпало с предыдущей редакцией. Документ доступен по другому адресу."
                if row["moved"]
                else "Такая редакция уже сохранена. Сверьте ссылку и срок действия."
                if row.get("archived")
                else "Файл уже есть в реестре. Проверьте срок действия."
                if row["known"]
                else "Найден доступный файл. Содержимое и применимость должен проверить сборщик."
            )
            items.append(
                cite(
                    bank,
                    row["title"],
                    text,
                    row["url"],
                    "relocated" if row["moved"] else "discovered",
                    store.now(),
                    "Скачать файл",
                    via=public_url(row["via"]),
                    digest=row["digest"],
                    filename=urlsplit(row["url"]).path.split("/")[-1][:210],
                    known=row["known"],
                    previous=public_url(row["previous"]),
                )
            )
        errors = [x for x in log if not x["ok"]]
        why = " " + errors[0]["reason"] if errors else ""
        return result(
            items,
            f"Проверено страниц · {visited}. Доступных файлов · {len(items)}." + why,
            f"Проверено страниц · {visited}. Подходящий сборник не найден." + why
            if visited
            else "Раздел документов банка не открылся." + why,
            visited=visited,
            attempts=log,
            unavailable=bool(errors or not visited),
        )
    if tool == "coverage":
        missed = 0
        recent = 0
        for b in selected:
            check = data["checks"].get(b, {})
            rows = check.get("attempts", [])
            ok = [v for v in rows if v.get("state") == "ok" and not v.get("deferredAt")]
            errors = [v for v in rows if v.get("state") in ("error", "parse_error")]
            fresh = [
                v
                for v in ok
                if v.get("at") and not observations.age(v["at"], datetime.now(store.TZ))
            ]
            missed += len(errors)
            recent += len(fresh)
            sample = (errors or ok or rows or sources.inventory(data, b) or [{}])[0]
            when = check.get("date", "")
            desc = f"Успешных проверок за сутки · {len(fresh)}. Ошибок загрузки · {len(errors)}. В журнале · {len(rows)}."
            if not rows:
                desc = "В журнале ещё нет проверки этого банка."
            items.append(
                cite(
                    b,
                    banks[b][0],
                    desc,
                    sample.get("url", ""),
                    "monitoring",
                    when,
                    "Пример ошибки" if errors else "Источник",
                    errors=len(errors),
                    recent=len(fresh),
                )
            )
        items.sort(key=lambda x: (-x["errors"], x["recent"]))
        return result(
            items,
            f"Банков в выборке · {len(selected)}. Успешных проверок за сутки · {recent}. Ошибок · {missed}.",
            totalErrors=missed,
            totalRead=recent,
        )
    if tool == "documents":
        term = request.query or next(
            iter(re.findall(r"[«\"]([^»\"]{2,90})[»\"]", query)), ""
        )
        if not term:
            term = next(
                iter(
                    re.findall(
                        r"(?:перевод|сняти|овернайт|ставк|комисси|налог|депозит|остат[ко]|обслуживани)\w*",
                        query,
                        re.I,
                    )
                ),
                "тариф",
            )
        approved = {
            d["id"]
            for d in data["docs"]
            if d.get("bank") in selected
            and d.get("active")
            and d.get("kind") != "upload"
            and not d.get("referenceOnly")
            and public_url(d.get("url"))
        }
        docs = {"docs": [d for d in data["docs"] if d["id"] in approved]}
        if approved:
            for x in assistant.find_text(docs, term):
                items.append(
                    cite(
                        x["bank"],
                        f"Фрагмент по запросу «{term}»",
                        x["text"],
                        "/api/file/" + x["doc"],
                        "fragment",
                        x.get("date"),
                        x["loc"],
                    )
                )
        return result(
            items,
            f"Фрагментов в доступных документах · {len(items)}. Применимость ещё нужно сверить.",
        )
    if tool == "placement":
        category = request.scenario.product if request.scenario else product
        if category not in sources.DIRECTIONS:
            return result([], "", "Уточните продукт накоплений.")
        if (bank := table_bank(request, category)) and selected == [bank]:
            text, ref = deposit_answers.answer(
                data, bank, query, datetime.now(store.TZ)
            )
            rows = []
            if ref:
                rows.append(
                    cite(
                        bank,
                        ref["title"],
                        text,
                        ref["url"],
                        "estimate",
                        ref["date"],
                        ref["loc"],
                        comparable=False,
                        rate=None,
                        income=None,
                        rank=None,
                        returned="",
                    )
                )
            return result(
                rows,
                "Подача заявки на депозит по таблице банка."
                if bank == "raif"
                else "Условия УБРиР по суммам, срокам и продуктам."
                if bank == "ubrr"
                else "Ставки для бизнеса в сборнике Озон Банка."
                if bank == "ozon"
                else "Ставки по срокам депозита на сайте банка.",
                text,
                compared=0,
                measurements={},
                depositLookup=bank,
                example=False,
            )
        if response := balance_report(request, data, category, selected):
            return response
        scenario = request.scenario or Scenario(
            product=category,
            amount=1000000,
            start=store.now()[:10],
            days=1 if category == "overnight" else 30,
            share=6 if category == "tax" else None,
        )
        comparison = placements.comparison(
            data, placements.Comparison(scenario=scenario, banks=tuple(selected))
        )
        cited = []
        for x in comparison["rows"]:
            o = x["offer"]
            if not o["proof"] or not public_url(o["proof"][0].get("url")):
                continue
            cited.append(x)
            proof = o["proof"][0]
            usable = (
                o["comparable"]
                and x["result"]["availableForPlacement"]
                and x["result"].get("income") is not None
            )
            reason = x["insight"]["summary"]
            items.append(
                cite(
                    o["bank"],
                    o["title"],
                    reason,
                    proof["url"],
                    "quote" if usable else "estimate",
                    o.get("validFrom") or proof.get("date"),
                    proof.get("loc"),
                    rank=x.get("rank") if usable else None,
                    returned=str(x["result"].get("returned") or "") if usable else "",
                    comparable=usable,
                    income=str(x["result"]["income"])
                    if usable and x["result"].get("income") is not None
                    else None,
                    rate=str(x["result"]["rate"])
                    if usable and x["result"].get("rate") is not None
                    else None,
                )
            )
        for notice in comparison.get("notices", []):
            grid_proof = (
                ubrr_answers.scenario_proof(notice) if request.scenario else None
            )
            document_reference = notice.get("program") in {
                "ozon-deposit",
                "ozon-savings",
            }
            if document_reference:
                from . import ozon_answers

                source = ozon_answers.proof(
                    notice, 15 if category == "deposit" else 14
                )[0]
            else:
                source = notice["proof"][0]
            proof = grid_proof or source
            if not public_url(proof.get("url")):
                continue
            items.append(
                cite(
                    notice["bank"],
                    notice["title"],
                    " ".join(
                        part
                        for part in (
                            "Сведения из сборника банка."
                            if document_reference
                            else "Ориентир с сайта.",
                            deposit_answers.scenario_line(notice)
                            if request.scenario
                            else None,
                            notice.get("eligibility"),
                            None if grid_proof else notice["summary"],
                            notice["action"],
                            "В расчёт и рейтинг не входит.",
                        )
                        if part
                    ),
                    proof["url"],
                    "estimate",
                    proof["last"] if grid_proof else notice["observed"],
                    proof["loc"],
                    comparable=False,
                    rank=None,
                    income=None,
                    rate=None,
                    returned="",
                )
            )
        title = (
            PRODUCTS[category]
            + f". Сопоставимых банков · {comparison['compared']} из {len(selected)}."
        )
        report = result(
            items,
            title,
            "Условия для расчёта не подтверждены.",
            compared=comparison["compared"],
            measurements=task_signals.measurements(items, selected),
            scenario=scenario.model_dump(mode="json"),
            example=request.scenario is None,
        )
        if request.placementWatch and request.scenario:
            return placement_watch.scan(
                report, cited, items, selected, request.placementWatch, category
            )
        return report
    if product not in ("", "rko"):
        return result(
            [],
            "",
            "Цены РКО исключены из исследования накоплений. Смотрите редакции условий выбранного продукта.",
        )
    service = agent.route(query, local=True).service
    areas = (
        {regions.canonical(request.area)}
        if request.area
        else regions.question_areas(query, data)
    )
    if len(areas) > 1:
        return result(
            [],
            "",
            "В запросе несколько регионов. Для сравнения РКО укажите один регион.",
        )
    area = next(iter(areas), "")
    segment = request.segment or (
        "ИП"
        if re.search(r"\bип\b", query, re.I)
        else "ЮЛ"
        if re.search(r"\b(?:юл|ооо)\b", query, re.I)
        else ""
    )
    monitoring = tool == "changes" and request.changeWatch is not None
    omitted = 0
    transitions = []
    if tool == "changes":
        scoped = [
            r
            for r in data["history"]
            if r.get("bank") in selected
            and (not service or service == r.get("service"))
            and (not segment or r.get("segment") in (segment, "Все"))
            and regions.matches_region(r, area)
            and (
                not monitoring
                or not request.changeWatch.bank
                or r.get("bank") == request.changeWatch.bank
            )
        ]
        if monitoring:
            rows, omitted = change_watch.prepare(
                data, scoped, request.changeWatch, public_url
            )
        else:
            rows = change_notes.annotate(data, regions.group_events(scoped))
    else:
        current = store.now()
        day = current[:10]
        if request.rateWatch is not None and not request.fee:
            return rate_watch.report(
                data,
                selected,
                request.rateWatch,
                service,
                current,
                area,
                segment,
                public_url,
                cite,
            )
        rows = store.active_rows(data, day, region=area, segment=segment)
        if request.fee:
            if request.fee.monthly_rub is not None:
                rows = transfer_answers.eligible_rows(
                    data, rows, observations.instant(current)
                )
            return fee_watch.read(
                request.fee, selected, rows, banks, date.fromisoformat(day), cite
            )
    for r in rows:
        band_text = (
            (r.get("analysis") or {}).get("bandSummary") if tool == "changes" else ""
        )
        if (
            r.get("bank") not in selected
            or not r.get("approved")
            or (r.get("amount") is None and not band_text)
            or r.get("sourceType") == "upload"
            or not public_url(r.get("source"))
        ):
            continue
        if service and service != r.get("service"):
            continue
        if tool == "changes" and not r.get("analysis"):
            continue
        ref = public_url(r.get("source")) or public_url(
            "/api/file/" + str(r.get("doc", ""))
        )
        if not ref:
            continue
        title = SERVICES.get(r.get("service"), [r.get("service", "Услуга")])[0]
        places = ", ".join(a["region"] for a in r.get("areas", []))
        dimension = " · ".join(
            x
            for x in (
                r.get("plan"),
                r.get("segment"),
                r.get("variant") if r.get("variant") != "Стандарт" else "",
                places or r.get("region"),
            )
            if x
        )
        value = band_text or f"{r['amount']} {r.get('unit', '')}"
        if tool == "changes" and r.get("before") is not None:
            value = f"{r['before']} {r.get('unit', '')} → " + value
        scheduled = bool(r.get("start") and r["start"] > store.now()[:10])
        items.append(
            cite(
                r["bank"],
                title,
                f"{value} · {dimension}" if band_text else f"{dimension} · {value}",
                ref,
                "scheduled" if scheduled else "change" if tool == "changes" else "rate",
                r.get("start") or r.get("date"),
                r.get("cell") or r.get("loc"),
                effective=r.get("start") or "",
                end=r.get("end") or "",
                warning=bool(
                    r.get("warning") or (r.get("analysis") or {}).get("warning")
                ),
                **({"analysis": r["analysis"]} if r.get("analysis") else {}),
            )
        )
        if monitoring:
            transitions.append((items[-1], r))
    if monitoring:
        return change_watch.scan(transitions, request.changeWatch, omitted)
    items.sort(key=lambda x: x["date"], reverse=True)
    return result(
        items,
        (
            "Событий РКО с датами и основанием"
            if tool == "changes"
            else "Подтверждённых условий РКО"
        )
        + f" · {len(items)}.",
    )


def portfolio_report(request):
    from datetime import date

    from .fingerprints import digest

    if not request.portfolio or request.product != "rko":
        raise ValueError("Укажите параметры сравнения РКО")
    query = request.portfolio.query(
        request.banks, request.group, date.fromisoformat(store.now()[:10])
    )
    result = indices_api.evaluate(query)
    point = result["selected"]
    summary = point["benchmarks"]
    rows = []
    measurements = {}
    complete = len(point["values"]) == len(result["members"])
    matched = digest(sorted(result["members"]))
    for bank in result["members"]:
        offer = result["detail"]["quotes"].get(bank)
        if not offer:
            continue
        entry = point["values"][bank]
        proof = offer["evidence"][0]
        url = "/api/file/" + proof["id"]
        page = re.match(r"Стр\. (\d+)$", proof["locs"][0])
        if page:
            url += "#page=" + page[1]
        text = (
            entry["total"].replace(".", ",")
            + " ₽ за месяц. Место "
            + str(point["ranks"][bank])
            + " из "
            + str(len(point["values"]))
            + "."
        )
        if entry["index"] is not None:
            text += " Индекс " + entry["index"].replace(".", ",") + "."
        item = cite(
            bank,
            entry["label"],
            text,
            url,
            "portfolio",
            offer["starts"],
            ", ".join(proof["locs"]),
            total=entry["total"],
            position=point["ranks"][bank],
            comparable=True,
            warning=bool(offer["warnings"]),
            observed=point["observed"],
            costs=offer["costs"],
            evidence=offer["evidence"],
        )
        rows.append(item)
        if complete and item["url"] and not item["warning"]:
            measurements[bank] = dict(
                rank=point["ranks"][bank], cohort=matched, rankSource=item["url"]
            )
    if any(row["warning"] for row in rows):
        measurements = {}
    title = f"Расходы на РКО за месяц · {query.terms.region} · {len(rows)} из {len(result['members'])} банков."
    if summary["median"]["value"] is not None:
        title += (
            " Медиана конкурентов "
            + summary["median"]["value"].replace(".", ",")
            + " ₽."
        )
    return dict(
        items=rows,
        count=len(rows),
        summary=title + " " + " ".join(result["notes"]),
        portfolio=dict(
            query=result["query"],
            point=point,
            notes=result["notes"],
            labels=result["labels"],
            offers=list(result["detail"]["quotes"].values()),
            inputs=result["inputs"],
            preview=result["preview"],
            changesCount=len(result["changes"]),
            changes=result["changes"][-40:],
        ),
        gaps=bool(point["gaps"]),
        measurements=measurements,
    )
