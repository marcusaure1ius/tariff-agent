"""Answer questions about public RKO packages with a reproducible archived quotation."""

import re
from datetime import datetime

from . import (
    official_pages,
    page_alerts,
    regions,
    site_history,
    site_packages,
    site_query,
    sources,
    store,
)

CURRENT = re.compile(r"\b(?:сайт\w*|страниц\w*)\b")
TOPIC = re.compile(
    r"\b(?:рко|выпуск\w*|сбп|внесен\w*|тариф\w*|пакет\w*|комисси\w*|платеж\w*|перевод\w*|наличн\w*|обслуживан\w*|лимит\w*|сняти\w*|пополнен\w*|расчетн\w+\s+счет\w*)\b"
)
EXCLUDE = re.compile(
    r"://|новост|публикац|анонс|market\s*watch|пресс[- ]релиз|сборник|в документ|ошибк|недоступ|почему не обнов|не загруз|не открыл|сбой|проверк|"
    r"депозит|вклад|накопительн|копилк|овернайт|кредитован|ипотек|эквайринг|подписк|процент\w+ на остат|"
    r"измен|поменя|обнов|подорож|подешев|повыс|снизи|следи\b|отслежива|монитор|динамик|истори|подтвержд|подтверд|действу\w+ с\b"
)
PROFILES = {
    "tbank": {
        "Простой": r"прост(?:ой|ом|ого|ому|ым)",
        "Продвинутый": r"продвинут(?:ый|ом|ого|ому|ым)",
        "Профессиональный": r"профессиональн(?:ый|ом|ого|ому|ым)",
    },
    "tochka": {"Развитие": r"развити[еяию]"},
    "raif": {
        "Оптимум": r"оптимум(?:а|е|у|ом)?",
        "Максимум": r"максимум(?:а|е|у|ом)?",
        "Суперноль": r"супернол(?:ь|я|е|ю|ем)",
    },
}
ALIASES = {
    "monthly": r"обслуживан|ведени[еяю]|абонентск|абонплат|в месяц за счет",
    "own": r"\bсебе\b|собственн\w+ карт|дебетов|кредитн\w+ карт",
    "person": r"физ(?:лиц|ическ)|перевод\w+ людям|сбп\b|по номеру карт",
    "withdraw": r"снят|сним|выдач\w+ налич",
    "cash": r"пополн|внесен|внести",
    "issue": r"выпуск|выпустить",
    "payment": r"платеж|юрлиц|юридическ|контрагент|по номеру счет",
}


def wants(question):
    q = site_history.normalized(question)
    return bool(CURRENT.search(q) and TOPIC.search(q) and not EXCLUDE.search(q))


class Clarify(ValueError):
    pass


def filter_plan(question, bank, banks_for):
    available = PROFILES[bank]
    quoted = [
        word
        for word in site_query.QUOTED.findall(question)
        if not banks_for(word, sources.BANKS)
    ]
    names = {
        name
        for name, pattern in available.items()
        if re.search(r"\b" + pattern + r"\b", question)
    }
    if len(names) > 1 or len(quoted) > 1:
        raise Clarify(
            "Укажите один пакет или уберите названия, чтобы увидеть все пакеты на странице."
        )
    invalid = quoted and not any(re.fullmatch(p, quoted[0]) for p in available.values())
    if (
        invalid
        or not names
        and re.search(
            r"\b(?:пакет|тариф)(?:е|а|у|ом)?\s+(?!по\b|на\b|у\b|для\b|рко\b|банк\w*\b|в\b)\w+",
            question,
        )
    ):
        raise Clarify(
            "Уточните пакет. Для этой страницы поддерживаем "
            + ", ".join("«" + p + "»" for p in available)
            + "."
        )
    return next(iter(names), "")


def kinds(question):
    found = {key for key, pattern in ALIASES.items() if re.search(pattern, question)}
    if not found and ("перевод" in question or "наличн" in question):
        raise Clarify(
            "Уточните операцию. Например, снятие наличных, перевод ИП себе или платёж компании."
        )
    if len(found) > 1 and found != {"person", "withdraw"}:
        raise Clarify("Уточните одну услугу или запросите пакет целиком.")
    return found


def match(row, keys, question):
    label = site_history.normalized(row["service"])
    scopes = {key for key, p in ALIASES.items() if re.search(p, label)}
    if not keys <= scopes:
        return False
    if "own" in keys:
        for which in ("дебетов", "кредитн"):
            if which in question and which not in label:
                return False
    if "по номеру счет" in question and "по номеру счет" not in label:
        return False
    if "сбп" in question and "сбп" not in label:
        return False
    if "по номеру карт" in question and "по номеру карт" not in label:
        return False
    return True


def failure(check, profile, page, now):
    # A bank can have a partial sweep. Never quote its error text or infer the
    # status of this page from other sources, even on the same host.
    attempts = [
        a
        for a in check.get("attempts", ())
        if a.get("url") == profile["url"]
        and not a.get("region")
        and not a.get("segment")
    ]
    clock = now.timestamp()
    read = site_history.moment(page.get("last")) if page else 0
    why = "Нет подтверждения этой страницы за последние сутки."
    if len(attempts) == 1:
        item = attempts[0]
        state = item.get("state")
        if state == "parse_error":
            why = "Радар получил страницу, но не смог разобрать её содержимое."
        elif state == "error":
            why = "При последнем обходе Радар не смог загрузить страницу."
        elif state == "deferred" or item.get("deferredAt"):
            why = (
                "Радар отложил проверку страницы. В этом обходе нет полного результата."
            )
        elif state == "ok" and read and read <= clock - 86400:
            why = "Копия страницы старше суток."
        elif state == "ok" and read > clock:
            why = "Время получения копии ещё не наступило. Проверьте часы сборщика."
        elif state == "ok":
            why = "Страница открылась, но для этой редакции нет однозначного подтверждения в последнем обходе."
    elif not attempts:
        why = "Нет записи о проверке этой страницы в последнем обходе."
    else:
        why = "В последнем обходе есть несколько результатов для одной страницы."
    parts = [why]
    checked = site_history.moment(check.get("date"))
    if 0 < checked <= clock:
        parts.append(
            f"Последний обход банка отмечен {datetime.fromtimestamp(checked, store.TZ):%d.%m.%Y в %H:%M} МСК."
        )
    if (
        page
        and page.get("url") == profile["url"]
        and page.get("siteReceipt")
        and 0 < read <= clock
    ):
        parts.append(
            f"Последняя копия в архиве от {datetime.fromtimestamp(read, store.TZ):%d.%m.%Y в %H:%M} МСК."
        )
    parts.append("Откройте источники банка для проверки.")
    return " ".join(parts)


def current(data, bank, now):
    urls = {url for name, url in site_packages.PANELS if name == bank}
    profiles = [
        p
        for p in sources.inventory(data, bank)
        if p["url"] in urls
        and p["kind"] in {"page", "terms"}
        and not p["region"]
        and not p["segment"]
    ]
    if len(profiles) != 1:
        raise Clarify("В источниках банка нет однозначной страницы пакетов РКО.")
    profile = profiles[0]
    check = data.get("checks", {}).get(bank, {})
    versions = [
        v
        for v in data.get("official_pages", ())
        if v.get("active")
        and v.get("bank") == bank
        and v.get("source") == profile["url"]
        and not v.get("region")
        and not v.get("segment")
    ]
    if not versions:
        raise Clarify(failure(check, profile, None, now))
    if len(versions) != 1:
        raise Clarify(
            "В архиве пока нет однозначной копии страницы. Проверьте источники банка."
        )
    v = versions[0]
    at = site_history.moment(v.get("last"))
    if (
        not v.get("siteReceipt")
        or not re.fullmatch(r"[0-9a-f]{32}", str(v.get("id", "")))
        or v["id"] not in check.get("pageIds", ())
        or not page_alerts.observed(v, check)
        or not now.timestamp() - 86400 < at <= now.timestamp()
    ):
        raise Clarify(failure(check, profile, v, now))
    try:
        text = official_pages.read_text(v)
    except (OSError, ValueError):
        raise Clarify(
            "Сохранённую редакцию не удалось прочитать. Проверьте целостность копии в источниках."
        ) from None
    rows = site_packages.published(bank, v, text)
    if not rows:
        raise Clarify(
            "Не удалось целиком сверить раздел тарифов. Откройте страницу банка и проверьте тарифный сборник."
        )
    return v, rows, datetime.fromtimestamp(at, store.TZ)


def selection(question, bank, banks_for):
    if bank not in PROFILES:
        raise Clarify(
            "По этой странице пока нет разбора пакетов РКО. Можно спросить об условиях на сайтах Т-Банка, Точки и Райффайзенбанка."
        )
    q = site_history.normalized(question)
    if re.search(
        r"\b(?:завтра|вчера|позавчера|было|прошл\w+|стар\w+|раньше|период|дат\w+|\d+)\b|₽|%",
        q,
    ):
        raise Clarify(
            "Здесь можно посмотреть последнюю копию страницы. Для прошлых редакций откройте историю, для расчёта по сумме используйте подтверждённые тарифы."
        )
    if re.search(
        r"рассчит|посчита|сколько (?:заплачу|спишут)|выгодн|выбер[ие]|подбер[ие]", q
    ):
        raise Clarify(
            "Для расчёта и выбора тарифа нужны подтверждённые условия. Используйте сравнение по портретам."
        )
    if regions.question_areas(q, {}) or re.search(
        r"\b(?:в регион\w*|для (?:ип|ооо|юл)|в город\w*|ипотек\w*|населенн\w+ пункт\w*)\b",
        q,
    ):
        raise Clarify(
            "На общей странице нет разделения по региону и сегменту. Сверьте действующий сборник для своих условий."
        )
    if re.search(
        r"зарплат|самозанят|налогов|бюджет|валют|абонемент|закрыти|регистрац|совместн|внутр[ие]|в свой банк|клиент\w* (?:точк|т-?банк|райф)|дивиденд|партнер|акци[яи]|реклам|штраф|уведомлен|овердрафт|бонус|кешбэк|кэшбэк|зачислен|терминал|банкомат",
        q,
    ):
        raise Clarify(
            "Для этих условий нет отдельного разбора на странице. Проверьте тарифный сборник."
        )
    return filter_plan(q, bank, banks_for), kinds(q), q


def quote(row):
    first = row["line"]
    end = first + len(row["lines"]) - 1
    place = f"строка {first}" if first == end else f"строки {first}–{end}"
    return f"{row['plan']} · {row['service']} ({place})\n" + " · ".join(row["lines"])


def resolve(data, question, banks, banks_for, now):
    if len(banks) != 1:
        raise Clarify(
            "Укажите один банк. Например, «Какие условия РКО на сайте Т-Банка по пакету „Простой“?»"
        )
    bank = banks[0]
    plan, keys, q = selection(question, bank, banks_for)
    page, rows, at = current(data, bank, now)
    selected = [
        r for r in rows if (not plan or r["plan"] == plan) and match(r, keys, q)
    ]
    if not selected:
        raise Clarify(
            "На проверенной части страницы нет этой комбинации пакета и услуги. Проверьте тарифный сборник."
        )
    return plan, keys, page, selected, at


def answer(data, question, banks, banks_for, now):
    bank = banks[0] if len(banks) == 1 else ""
    try:
        plan, keys, page, selected, at = resolve(data, question, banks, banks_for, now)
    except Clarify as exc:
        return dict(text=str(exc), refs=[], packageLookup=True, packageBank=bank)

    name = sources.BANKS[bank][0]
    text = [
        f"{name} · РКО на сайте. Радар получил копию {at:%d.%m.%Y в %H:%M} МСК [1]."
    ]
    text.extend(quote(r) for r in selected)
    text.append(
        "На странице могут быть указаны не все ограничения. Дату действия и комиссии для расчёта сверьте с тарифным сборником."
    )
    ref = dict(
        n=1,
        bank=bank,
        title="Пакеты РКО",
        loc="Страница банка",
        page=page["id"],
        url=page["url"],
        date=at.date().isoformat(),
        plan=plan,
    )
    watch = None
    if not keys or len(selected) == 1:
        phrase = plan
        if keys:
            row = selected[0]
            phrase = row["plan"] + " · " + row["service"]
        watch = site_query.watch([bank], "rko", "", "", phrase)
    return dict(
        text="\n\n".join(text),
        refs=[ref],
        watch=watch,
        packageLookup=True,
        packageBank=bank,
    )
