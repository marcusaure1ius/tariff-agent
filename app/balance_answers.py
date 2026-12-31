"""Current, single-bank questions about balances and tax reserves.

A question is never an instruction to open an account, a payment or a
numerical research trigger. Only public editions from the relevant scope
can support a reply. The same reading is available to background research.
"""

import re

from . import (
    account_answers,
    bspb_rules,
    observations,
    overnight_answers,
    ozon_answers,
    placement_data,
    placement_terms,
    placements,
    sources,
    store,
)
from .balance_inputs import amount_label, numbers, percent
from .deposit_answers import normal
from .savings import HUNDRED, money
from .source_map import TOPIC

OTHER_INTENT = re.compile(
    r"://|www\.|сравн|конкурент|по рынку|лучше|выгоднее|динамик|измен|обнов|истори|"
    r"поменя|запустил|новост|market\s*watch|анонс|опублик|пресс-релиз|добав|отслед|следи|монитор|"
    r"уведом|источник|ошибк|недоступ|сбой|загруз|свежест|почему не|проверь ссыл|"
    r"в документ|в сборник|по договору|\bрко\b|срочн\w+ вклад|овернайт|депозит|подписк|"
    r"кажд\w+ (?:день|утро|недел)|по будням|запланир"
)
OTHER_DAY = re.compile(
    r"вчера|завтра|прошл|до этого|раньше|на дату|за последн|истор|"
    r"\b(?:январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*\b|"
    r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|\b20\d{2}[-/]\d\d[-/]\d\d\b|\b20\d\d год"
)
FOREIGN = re.compile(
    r"[$€¥£]|евро|доллар|юан|тенге|фунт|валют|\b(?:usd|eur|cny|by[nr]|kzt)\b"
)
RECEIPT = re.compile(r"выручк|поступлен\w* от клиент|оплат\w* от покупател")
ADDITIONAL = re.compile(
    r"остат|возврат|собствен|сво[иеё]|кредит|заем|займ|наличн|касс|снять|сняти|"
    r"процент\w* с|процент\w* по|годовых|ставк|налог\w* режим|усн|ндс|ндфл|размер налог|сумм\w* налог|сколько налог|"
    r"поступлени[яй] (?:по|из)|ежеднев|кажд|дней|месяц|недел|в год|квартал|нескольк|двух|по \d|налог(?:ов|а|у)?\s*\d|вычет|\bза \w+ дн"
)
ALLOCATE = re.compile(
    r"отчисл|откладыв|отлож|резервир|дол[яюие]|перечисл|уйд[еу]т|сумм\w+ резерв"
)
MISSING = "Нужны одна сумма выручки в рублях и одна доля отчислений. Для нескольких операций откройте сценарий в «Накоплениях»."
UNKNOWN = "Сейчас нет подтверждённых условий по этой копилке. "


def intent(question, banks):
    q = normal(question)
    if len(banks) == 1 and overnight_answers.matches(banks[0], q):
        return "overnight"
    if len(banks) != 1 or OTHER_INTENT.search(q):
        return ""
    bank = banks[0]
    if (
        re.search(TOPIC["tax"], q)
        or (bank == "tbank" and re.search(r"\bбизнес[- ]копилк", q))
        or (bank == "sber" and "копилк" in q and "налог" in q)
    ):
        if re.search(r"накопительн\w*\s+счет", q):
            return ""
        return "tax"
    if account_answers.matches(bank, q) and "налог" not in q:
        return "savings"
    return ""


def read(state, bank, product, now):
    evidence = placement_data.prepare(state, banks=[bank], product=product)
    offers, issues = placements.identify(evidence, now)
    facts = list(placement_terms.current_facts(offers, issues, now))
    coverage = placement_data.coverage(state, at=now, offers=facts, evidence=evidence)
    row = next(
        p for p in coverage["items"] if p["bank"] == bank and p["product"] == product
    )
    # The last visit can name just one of two accidentally active copies.
    # Inspect all active receipts in its scope, including the unmatched one.
    for (scope_bank, _scope), receipts in evidence.receipts.items():
        if scope_bank != bank:
            continue
        active = [(m.kind, m.url) for m, _ in receipts if product in m.topics]
        if len(active) != len(set(active)):
            return row, [], True
    chosen = []
    for versions in placement_terms.group_offers(offers).values():
        if (versions[0].bank, versions[0].product) != (bank, product):
            continue
        offer, conflict = placement_terms.choose(versions, now.date())
        if offer is None:
            continue
        if conflict or placement_terms.conflicts(offer, issues):
            return row, [], True
        status = offer.quality(now)[0]
        if status == "example" and offer.code != "vtb-illustration":
            continue
        if status in {
            "archive",
            "stale",
            "failed",
            "waiting",
        }:
            continue
        if all(
            m.current_at(m.url, now)
            and sum(
                v.kind == m.kind and v.url == m.url and v.item.get("active") is True
                for v in evidence.files
            )
            == 1
            for m in offer.sources
        ):
            chosen.append(offer)
    return row, chosen, False


def reserve(q, offer, amount, share):
    """A single, explicitly specified gross sales receipt. No invented flows."""
    if not (RECEIPT.search(q) and ALLOCATE.search(q)) or ADDITIONAL.search(q):
        return MISSING
    r = offer.rules
    if share < r.share_min:
        return (
            f"Минимальная доля отчислений по описанию банка — {percent(r.share_min)}."
        )
    if share > r.share_max:
        return f"Предельная доля отчислений — {percent(r.share_max)}."
    if "sales" in r.exclude + r.unclear_receipts:
        return MISSING
    part = money(amount * share / HUNDRED)
    return (
        f"С одного поступления выручки {amount_label(amount)} при выбранной доле {percent(share)} "
        f"расчётная сумма резерва составит {amount_label(part)}. "
        "Размер налога и доход на остаток считаются отдельно."
    )


def bspb_yield(offer, amount):
    r = offer.rules
    if not r.base or not offer.rate_seen:
        return "Подтверждённой шкалы для дохода на остаток нет."
    if amount is not None:
        if amount in r.uncertain_bounds:
            return f"Минимальный остаток {amount_label(amount)} находится на границе диапазонов. У банка нужно уточнить, какая ставка применяется."
        tier = next(t for t in r.base.tiers if t.until is None or amount <= t.until)
        outcome = (
            f"ставка по таблице {percent(tier.rate)} годовых"
            if tier.rate
            else "проценты по таблице не начисляются"
        )
        text = f"При минимальном входящем остатке за месяц {amount_label(amount)} {outcome}."
    else:
        _, mid, large, _ = r.base.tiers
        text = (
            f"Для минимального входящего остатка за месяц между 100 тыс. и 500 тыс. ₽ в таблице указано {percent(mid.rate)} годовых, "
            f"между 500 тыс. и 2 млн ₽ — {percent(large.rate)}. "
            "Ниже первой и выше последней границы проценты не начисляются. На самих границах ставку нужно уточнить."
        )
    return f"{text} Дата начала действия шкалы на сайте не указана. При закрытии за неполный месяц проценты не начисляются."


def describe(q, offer):
    """Do not equate a reserve percentage to the yield on a balance."""
    try:
        amount, share = numbers(q)
    except ValueError:
        return MISSING, None
    transfer = income = ""
    if share is not None:
        if amount is None:
            return MISSING, None
        transfer = reserve(q, offer, amount, share)
        if transfer == MISSING:
            return MISSING, None
        amount = None
    elif amount is not None and not re.search(r"\bостат(?:к|ок)", q):
        return MISSING, None
    text = offer.description
    if offer.bank == "sber":
        rate = offer.rules.base.tiers[0].rate
        income = (
            f"Ставка по сборнику с {offer.rate_from:%d.%m.%Y} составляет {percent(rate)} годовых. "
            "В сборнике указан ежедневный входящий остаток, на странице банка — минимум за день. "
            "Для оценки берём условие сборника. Расхождение требует проверки."
        )
    elif offer.bank == "bspb":
        if amount is not None and not re.search(
            r"минимальн\w+(?: входящ\w+)? остат", q
        ):
            return (
                "Для ставки по этой копилке укажите минимальный входящий остаток за месяц.",
                None,
            )
        income = bspb_yield(offer, amount)
        text += " Исключены собственные переводы, возвраты, наличные, кредитные средства и проценты."
        if offer.transfer_from:
            text += f" Порядок отчислений действует с {offer.transfer_from:%d.%m.%Y}."
        else:
            text += " Начало действия порядка отчислений не подтверждено."
    else:
        income = "Ставка дохода на остаток в копилке не подтверждена."
    if offer.bank != "bspb":
        text += " Дата начала действия автопополнения не указана."
    if transfer and offer.bank == "bspb":
        income = "Ставка на минимальный остаток определяется отдельно от доли резерва."
    return " ".join(s for s in (transfer, text, income) if s), offer.proof


def reference_title(bank, url, page, product):
    if bank == "ozon" and product in {"savings", "deposit"}:
        return (
            "Депозит · две шкалы ставок"
            if product == "deposit"
            else "Базовая ставка накопительного счёта"
        )
    if product == "overnight":
        return overnight_answers.reference(bank, url)
    if bank == "bspb" and product == "tax":
        return {
            bspb_rules.APPENDIX: "Порядок отчислений и выплаты",
            bspb_rules.REGISTER: "Список действующих правил",
            bspb_rules.RULES: "Правила обслуживания",
            bspb_rules.SERVICE: "Шкала на минимальный остаток",
        }.get(url, "Условия копилки")
    if product == "savings":
        if bank == "ubrr":
            return (
                "Пакеты и ставки"
                if page
                else (
                    "Соглашение к договору комплексного обслуживания"
                    if "dkbo" in url
                    else "Соглашение к договору банковского счёта"
                )
            )
        if bank == "psb":
            return "Базовые ставки по счёту «Деньги в деле»"
        if bank == "sovcom":
            return "Порядок начисления процентов"
        if bank == "vtb":
            return "Пример расчёта банка"
        if bank == "delo":
            return (
                "Январский справочник"
                if url.endswith("01012027.pdf")
                else "Справочник филиала «Дело»"
            )
    if bank == "sber":
        return "Описание счёта-копилки" if page else "Условия вклада до востребования"
    if bank == "alfa":
        return "Тарифный сборник"
    if product == "tax":
        return "Как работает копилка"
    return "Страница банка" if page else "Документ банка"


def references(bank, product, proof, now):
    grouped = {}
    for p in proof:
        url = p.get("url")
        try:
            observed = observations.instant(p.get("last"))
        except (TypeError, ValueError, OverflowError):
            return []
        if (
            p.get("bank") != bank
            or not p.get("active")
            or not all(
                isinstance(p.get(k), str) and p[k].strip()
                for k in ("quote", "loc", "id")
            )
            or p.get("kind") not in {"book", "page"}
            or not isinstance(url, str)
            or not url.startswith("https://")
            or url != p.get("finalUrl")
            or product not in sources.placement_topics(bank, url)
            or not observed
            or observed > now
            or observations.age(p["last"], now)
        ):
            return []
        group = grouped.setdefault(
            url,
            dict(key=p["id"], at=observed, kind=p["kind"], places=[], fragments=[]),
        )
        if (
            group["key"] != p["id"]
            or group["at"] != observed
            or group["kind"] != p["kind"]
        ):
            return []
        if p["loc"] not in group["places"]:
            group["places"].append(p["loc"])
        quote = p["quote"].strip()
        piece = dict(loc=p["loc"], text=quote[:1200], shortened=len(quote) > 1200)
        if piece not in group["fragments"]:
            group["fragments"].append(piece)
    if len(grouped) > 12:
        return []
    refs = []
    for idx, (url, group) in enumerate(grouped.items(), 1):
        page = group["kind"] == "page"
        entry = dict(
            n=idx,
            bank=bank,
            url=url,
            title=reference_title(bank, url, page, product),
            excerpt=" ".join(
                " ".join(part["text"] for part in group["fragments"]).split()
            )[:360],
            fragments=group["fragments"],
            loc=", ".join(group["places"]),
            date=group["at"].astimezone(store.TZ).date().isoformat(),
        )
        if page:
            entry["page"] = group["key"]
        elif bank == "ozon" and url == ozon_answers.OZON_BOOK:
            entry["file"] = group["key"]
        refs.append(entry)
    return refs


def package_summary(notice):
    parts = []
    for row in notice["packages"]:
        text = f"«{row['name']}»"
        if row["closedSince"]:
            text += " (подключение закрыто)"
        parts.append(text)
    return " ".join(
        (
            f"Сверены пакеты ({len(parts)} из {notice['packageCount']}) — "
            + ", ".join(parts)
            + ".",
            notice["summary"],
            notice["action"],
        )
    )


def answer(state, bank, product, question, now):
    q = normal(question)
    if (
        bank not in sources.BANKS
        or product not in {"tax", "savings", "overnight"}
        or intent(q, [bank]) != product
    ):
        return "Уточните банк и продукт.", []
    if OTHER_DAY.search(q):
        return (
            "Здесь можно проверить текущие условия. Для другой даты нужна отдельная редакция.",
            [],
        )
    if re.search(
        r"\bфиз(?:ическ\w* )?лиц\w*|\bфизик\w*|\bчастн\w* лиц\w*|для населения|\bb2c\b|для граждан",
        q,
    ):
        return (
            "Здесь собраны условия для бизнеса. Для частных лиц нужна отдельная проверка.",
            [],
        )
    if FOREIGN.search(q):
        return "В этом ответе можно проверить только рублёвые условия.", []
    now = now.astimezone(store.TZ)
    row, chosen, conflict = read(state, bank, product, now)
    notice = row.get("notice") or {}
    if (
        conflict
        or (len(chosen) > 1 and not (bank == "delo" and product == "savings"))
        or row.get("proof")
        and (chosen or notice)
    ):
        return (
            "Есть разные условия или новая редакция на проверке. Уточните их в источниках банка.",
            [],
        )
    if product == "overnight":
        text, proof = overnight_answers.answer(q, bank, row)
    elif chosen:
        text, proof = (
            account_answers.term(q, chosen)
            if product == "savings"
            else describe(q, chosen[0])
        )
    elif bank == "ozon" and product == "savings" and notice.get("proof"):
        text, proof = ozon_answers.account(q, notice)
    elif bank == "psb" and product == "savings" and notice.get("balanceSheets"):
        text, proof = account_answers.psb(q, notice, now.date())
    elif bank == "sovcom" and product == "savings" and notice.get("proof"):
        text, proof = notice["summary"] + " " + notice["action"], notice["proof"]
    elif bank == "tochka" and notice.get("reserveMode") == "tasks":
        text = notice["summary"] + " " + notice["action"]
        proof = notice["proof"]
    elif bank == "alfa" and notice.get("packages"):
        text = package_summary(notice)
        proof = notice["proof"]
    elif row.get("proof") and row["status"] in {"private", "individual", "absent"}:
        text = row["reason"].rstrip(".") + "."
        proof = row["proof"]
    else:
        if product == "savings":
            extra = (
                " Есть архивная редакция. Её условия нельзя считать действующими."
                if row.get("archive")
                else ""
            )
            return "Текущие условия по счёту не подтверждены. " + row[
                "reason"
            ] + extra, []
        return UNKNOWN + row["reason"], []
    if not proof:
        return text, []
    refs = references(bank, product, proof, now)
    if not refs:
        return "Не удалось связать условия с последними копиями источников.", []
    if (bank, product) == ("sber", "overnight") and notice.get("checkThreshold"):
        refs[0]["jointMinimum"] = True
    packages = {p["doc"]: p["name"] for p in notice.get("packages", ())}
    if bank == "alfa" and packages:
        for ref in refs:
            doc = next(p["id"] for p in proof if p["url"] == ref["url"])
            if doc in packages:
                ref["title"] = f"Пакет «{packages[doc]}»"
    at = min(observations.instant(p["last"]) for p in proof).astimezone(store.TZ)
    text = sources.BANKS[bank][0] + ". " + text
    if row["status"] in {"partial", "waiting", "failed", "stale"}:
        text += " Часть источников по продукту ещё не проверена."
    text += f" Данные от {at:%d.%m.%Y, %H:%M} МСК."
    return text, refs
