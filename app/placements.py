"""The same evidence and quote selection serve the map, calculators and research."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from statistics import median

from pydantic import Field

from . import deposit_grid, observations, profiles, sources, store
from . import placement_data as coverage
from . import placement_terms as terms
from .operating_days import REFERENCES
from .savings import Model, Rules, Scenario, calculate, money


class Comparison(Model):
    scenario: Scenario
    hypothesis: Rules | None = None
    banks: tuple[str, ...] = Field(default=(), max_length=100)


def identify(source, now=None):
    return terms.extract(source.files, now=now)


def preset_choices():
    # Give an analyst a copy of the approved assumptions, never the underlying profile.
    for item in profiles.presets():
        p = item["profile"]
        yield dict(
            id=item["id"],
            segment=p["segment"],
            band=item["band"],
            share=item["share"],
            income=p["income"],
        )


def overview(s, now=None):
    now = now or datetime.now(store.TZ)
    evidence = coverage.prepare(s)
    offers, issues = identify(evidence, now)
    facts = list(terms.current_facts(offers, issues, now))
    data = coverage.coverage(s, at=now, offers=facts, evidence=evidence)
    for row in data["items"]:
        for fact in facts:
            if (row["bank"], row["product"]) == (fact["bank"], fact["product"]):
                row["proof"].extend(fact["proof"])
    data["profiles"] = list(preset_choices())
    # A later observation of an undated tax grid enriches the same appendix.
    # Count the contractual edition once, including when both views are present.
    data["editions"] = terms.edition_count(offers)
    return data


def money_label(value):
    return f"{money(value):,.2f}".replace(",", "\u00a0").replace(".", ",")


def day_label(days):
    if 11 <= days % 100 <= 14:
        return "дней"
    return {1: "день", 2: "дня", 3: "дня", 4: "дня"}.get(days % 10, "дней")


def observation_log(versions):
    rows = []
    for offer in versions:
        for m in offer.sources:
            rows.append(
                dict(
                    first=m.first,
                    last=m.last,
                    id=m.item["id"],
                    kind=m.kind,
                    url=m.url,
                    hash=m.item["hash"],
                    title=m.item.get("title") or m.url,
                    active=m.item["active"],
                    validFrom=offer.start,
                    validTo=offer.end,
                )
            )
    # A prior publication may also attest the date of its successor.
    # Keep the dates of its own offer when it appears as evidence twice.
    unique = {}
    for row in rows:
        unique.setdefault((row["id"], row["hash"]), row)
    return sorted(
        unique.values(),
        key=lambda row: observations.instant(row["first"]),
        reverse=True,
    )


def sensitivity(o, s, base):
    if not base.get("availableForPlacement"):
        return None
    if s.product == "deposit":
        if s.early:
            change = dict(early=None)
            title = "Если оставить депозит до конца срока"
        else:
            options = [
                n
                for t in o.rules.terms
                if not (t.from_days or t.days) <= s.days <= t.days
                for n in [(t.from_days or t.days) if t.days > s.days else t.days]
            ]
            if not options:
                return None
            days = min(options, key=lambda d: (abs(d - s.days), d))
            change = dict(days=days)
            title = f"Если выбрать срок {days} {day_label(days)}"
    elif s.product == "savings":
        amount = money(s.amount * Decimal("1.10"))
        if amount == s.amount:
            return None
        change = dict(amount=amount)
        title = "Если увеличить начальную сумму на 10%"
    elif s.product == "overnight":
        windows = [w for w in o.rules.windows if not w.start <= s.time <= w.end]
        if not windows:
            return None
        alternative = windows[0]
        when = alternative.start if s.time < alternative.start else alternative.end
        change = dict(time=when)
        title = f"Если зарегистрировать заявку в {when} МСК"
    else:
        inc = 1 if s.share + 1 <= o.rules.share_max else -1
        value = s.share + inc
        if value < o.rules.share_min or value <= 0:
            return None
        change = dict(share=value)
        title = (
            f"Если изменить долю отчислений до {format(value, 'f').replace('.', ',')}%"
        )
    try:
        other = Scenario(**(s.model_dump() | change))
    except ValueError:
        return None
    candidate = calculate(other, o.rules)
    if not candidate["availableForPlacement"]:
        return dict(title=title, reason=candidate["reason"])

    def change_in(field):
        if candidate.get(field) is not None and base.get(field) is not None:
            return candidate[field] - base[field]

    return dict(
        title=title,
        days=candidate["days"],
        returned=candidate["returned"],
        income=candidate.get("income"),
        rate=candidate.get("rate"),
        incomeDelta=change_in("income"),
        availableDelta=change_in("available"),
        reserveDelta=change_in("transferred"),
    )


def history(versions, s, now):
    rows = []
    for effective, o, conflict in terms.points(versions):
        what_if = calculate(s, o.rules)
        valid = not conflict and what_if["availableForPlacement"]
        rows.append(
            dict(
                on=effective,
                edition=o.key,
                until=o.end,
                rate=what_if.get("rate") if valid else None,
                income=what_if.get("income") if valid else None,
                reason="Расхождение редакций" if conflict else what_if.get("reason"),
                future=effective > now.date(),
                proof=o.proof[0],
                source=o.proof[1] if len(o.proof) > 1 else o.proof[0],
            )
        )
    return rows


def explain(o, s, calc, changes, reason, eligible):
    if not calc["availableForPlacement"]:
        return dict(
            summary=calc["reason"],
            action="Откройте источники и проверьте последнюю доступную редакцию."
            if calc.get("sourceIssue")
            else "Сверьте сумму, срок и время регистрации заявки с условиями банка.",
        )
    income = calc["income"]
    unit = {"RUB": "₽", "EUR": "€", "CNY": "¥", "USD": "$"}[s.currency]
    if s.product != "tax" and income is None:
        return dict(
            summary=calc.get("incomeIssue")
            or "Для выбранных условий нет однозначной ставки.",
            action="Уточните ставку в документе банка. До сверки предложение не участвует в рейтинге.",
            changes=[],
        )
    if s.product == "tax":
        if not any(x["receipts"] for x in calc["ledger"]):
            summary = (
                "В сценарии нет поступлений. Начальный остаток не создаёт отчислений."
            )
        else:
            share = format(s.share.normalize(), "f").replace(".", ",")
            summary = f"При доле {share}% в резерв поступит {money_label(calc['transferred'])} {unit}."
            excluded = sum(x["excluded"] for x in calc["ledger"])
            if excluded:
                summary += f" Исключённые поступления · {money_label(excluded)} {unit}."
        summary += (
            f" На расчётном счёте останется {money_label(calc['available'])} {unit}."
        )
        if calc["pending"]:
            pending = sum(row["amount"] for row in calc["pending"])
            summary += f" После окончания периода ожидается перевод {money_label(pending)} {unit}."
        if calc["released"]:
            summary += f" Возврат из резерва · {money_label(calc['released'])} {unit}."
        action = "Проверьте исключённые поступления и переводы, которые ожидают следующего рабочего дня."
        if calc["unfunded"]:
            summary += f" Из-за нехватки средств пропущено {money_label(calc['unfunded'])} {unit}."
        if o.code == "sber-reserve":
            action = "Заложите до одного рабочего дня на возврат денег из копилки. Напрямую заплатить из неё налог нельзя."
            if income is not None:
                summary += f" Доход по копилке за период составит {money_label(income)} {unit}."
        if income is None:
            action += " " + (
                calc.get("incomeIssue") or "Для дохода нужна отдельная шкала ставок."
            )
    else:
        summary = f"За {calc['days']} {day_label(calc['days'])} доход составил бы {money_label(income)} {unit}."
        action = "Проверьте, как меняется результат при другой сумме и сроке."
        if calc.get("shifted"):
            summary += " Дата возврата сдвигается на рабочий день."
            action = "Сопоставьте дату доступности денег с планом платежей."
        if calc.get("conditional"):
            action = "Уточните у банка согласие на досрочное расторжение."
        if s.product == "savings":
            action = "Сравните результат на той же истории остатков и проверьте, сколько денег попало на каждую ступень."
            if any(p.get("closingMonth") for p in calc.get("forfeited", [])):
                summary += " За месяц закрытия счёта проценты исключены."
                action = "Проверьте пакет при открытии и последствия закрытия в другом календарном месяце."
        if o.rules.intro and s.promo:
            action = "Проверьте право на акцию и доход после её окончания."
    deltas = []
    for left, right in zip(changes, changes[1:]):
        if left["income"] is not None and right["income"] is not None:
            deltas.append(
                dict(
                    before=left["on"],
                    after=right["on"],
                    difference=right["income"] - left["income"],
                )
            )
    if not eligible:
        summary = "Предварительная оценка. " + summary + " " + reason
    return dict(summary=summary, action=action, changes=deltas)


def balance_effect(offer, scenario, result):
    """Isolate the effect of the published balance definitions on identical flows."""
    if not offer.balance_difference or result.get("income") is None:
        return None
    changed = offer.rules.model_copy(update={"method": "daily_min"})
    other = calculate(scenario, changed)
    if other.get("income") is None:
        return None
    return dict(
        opening=result["income"],
        dailyMinimum=other["income"],
        difference=result["income"] - other["income"],
    )


def outside_observations(o, state, day, now):
    """Do not project an out-of-date, undated offer into the present or the future."""
    if (
        not o.estimate_from
        or o.example
        or state not in {"failed", "archive", "waiting", "stale"}
    ):
        return False
    if day >= now.astimezone(store.TZ).date():
        return True
    try:
        for m in o.sources:
            if o.rate_from and m.kind == "book":
                continue
            # The last proven copy, not a failed attempt, bounds the
            # period for which an old snapshot remains informative.
            last = observations.instant(m.last)
            if not last or last > now or day > last.astimezone(store.TZ).date():
                return True
    except (TypeError, ValueError, KeyError, OverflowError):
        return True
    return False


def evaluate(o, versions, conflict, issues, query, now, group_status):
    s = query.scenario
    meta = o.as_dict(now)
    periods = history(versions, s, now)
    permitted = meta["verified"]
    caution = meta["reason"]
    conflict = conflict or terms.conflicts(o, issues)
    needs_refresh = outside_observations(o, meta["status"], s.start, now) or (
        s.start >= now.astimezone(store.TZ).date()
        and any(m.receipt_missing for m in o.sources)
    )
    if conflict:
        caution = (
            "Есть разные условия или ещё не разобранная редакция. Требуется сверка."
        )
        permitted = False
        meta["status"] = "conflict"
        meta["verified"] = False
    elif needs_refresh:
        caution += " Для оценки на эту дату нужно повторно получить условия."
        permitted = False
    if conflict or needs_refresh:
        calculation = dict(
            availableForPlacement=False, income=None, reason=caution, sourceIssue=True
        )
    else:
        calculation = calculate(s, o.rules)
    if not calculation["availableForPlacement"]:
        permitted = False
        caution = calculation["reason"]
    elif calculation.get("conditional"):
        permitted = False
        caution = "Досрочное расторжение зависит от решения банка."
    elif (
        permitted
        and o.code == "sber-demand"
        and (s.start.year, s.start.month) != (s.end.year, s.end.month)
        and len(calculation.get("periods", [])) > 1
    ):
        permitted = False
        caution = "Точная дата ежемесячной капитализации не указана. Расчёт с выплатой в конце месяца дан для оценки."
    elif permitted and group_status == "review":
        permitted = False
        caution = "В источниках есть расхождение. Расчёт по сборнику оставлен для справки до сверки условий."
    elif permitted and group_status != "verified":
        permitted = False
        caution = "По этому продукту не проверены все нужные источники. Расчёт предварительный."
    elif permitted and calculation.get("income") is None:
        permitted = False
        caution = "Для сравнения дохода нужна ставка."
    if permitted and s.start != now.date():
        permitted = False
        caution = (
            "Расчёт на другую дату. Для рейтинга текущих предложений выберите сегодня."
        )
    if calculation.get("incomeIssue") and s.product == "savings":
        permitted = False
        caution = calculation["incomeIssue"]
    meta["comparable"] = permitted
    meta["reason"] = caution
    if conflict:
        # Avoid selecting a valid-looking value from conflicting versions.
        meta["proof"] = [
            p
            for v in versions
            if (selected := v.for_day(s.start))
            for p in selected.proof
        ]
    return dict(
        offer=meta,
        result=calculation,
        history=periods,
        observations=observation_log(versions),
        alternative=sensitivity(o, s, calculation),
        balanceEffect=balance_effect(o, s, calculation),
        insight=explain(o, s, calculation, periods, caution, permitted),
        rank=None,
    )


def order(rows):
    """Equal income earns the same position. A single bank never wins a market comparison."""
    groups = defaultdict(list)
    for row in rows:
        if row["offer"]["comparable"]:
            groups[row["result"]["returned"]].append(row)
    summaries = []
    for day, subset in sorted(groups.items()):
        by_bank = defaultdict(list)
        for row in subset:
            by_bank[row["offer"]["bank"]].append(row["result"]["income"])
        best = sorted([max(items) for items in by_bank.values()], reverse=True)
        comparable = len(best) > 1
        summaries.append(
            dict(
                returned=day,
                banks=len(best),
                median=money(median(best)) if comparable else None,
            )
        )
        if comparable:
            for row in subset:
                income = row["result"]["income"]
                row["rank"] = 1 + sum(v > income for v in best)
                row["delta"] = money(income - median(best))
    return summaries


def public_terms(bank, name, notice, scenario):
    indication = dict(notice, bank=bank, bankName=name)
    if notice.get("reserveMode") == "tasks" and scenario.product == "tax":
        share = format(scenario.share.normalize(), "f").replace(".", ",")
        indication["action"] = (
            f"Доля {share}% из сценария здесь не применяется. " + notice["action"]
        )
    if notice.get("program") == "uralsib-classic" and scenario.product == "deposit":
        from . import placement_notices

        indication["eligibility"] = placement_notices.classic_eligibility(scenario)
    if notice.get("program") == "ozon-deposit" and bank == "ozon":
        from . import ozon_selection

        indication["bandSelection"] = ozon_selection.selection(notice, scenario)
    if notice.get("termTable") and scenario.product == "deposit":
        from . import tochka_grid

        indication["termSelection"] = tochka_grid.selection(scenario)
    if grid := notice.get("grid"):
        if scenario.early:
            indication["selection"] = dict(
                note="Для досрочного возврата в этой таблице ставку не определяем."
            )
        elif scenario.promo:
            indication["selection"] = dict(
                note="Обычные ставки таблицы к акции не применяются. Сверьте отдельные правила."
            )
        else:
            indication["selection"] = deposit_grid.selection(
                grid, scenario.amount, scenario.days
            )
    if editions := notice.get("balanceSheets"):
        from . import psb_balance

        indication["balanceSelection"] = psb_balance.select(editions[0], scenario)
    return indication


def missing_edition(versions, day, currency):
    eligible = [o for o in versions if o.rules.currency == currency] or versions
    bounds = [
        (o.earlier or o).estimate_from
        for o in eligible
        if (o.earlier or o).estimate_from
    ]
    if bounds and day < min(bounds):
        if eligible[0].code == "bspb-tax":
            return "Чтобы рассчитать резерв на эту дату, нужно сверить начало действия правил отчислений с реестром банка."
        return (
            "В источниках нет даты начала действия. "
            f"Для оценки есть данные с {min(bounds):%d.%m.%Y}."
        )
    return "На выбранную дату нет применимой редакции."


def comparison(s, query: Comparison, now=None):
    now = now or datetime.now(store.TZ)
    scenario = query.scenario
    product = scenario.product
    selected = set(query.banks)
    if query.hypothesis and query.hypothesis.product != product:
        raise ValueError("Выберите одну категорию для расчёта и гипотезы")
    banks = {
        k: name
        for k, (name, _) in sources.registry(s).items()
        if not selected or k in selected
    }
    if selected.difference(banks):
        raise ValueError("Один из банков отсутствует в реестре")
    evidence = coverage.prepare(s, banks=banks, product=product)
    offers, issues = identify(evidence, now)
    offers = [x for x in offers if x.product == product and x.bank in banks]
    measured = coverage.coverage(
        s,
        at=now,
        offers=list(terms.current_facts(offers, issues, now)),
        evidence=evidence,
    )
    pairs = {
        x["bank"]: x
        for x in measured["items"]
        if x["product"] == product and x["bank"] in banks
    }
    rows = []
    missing = {}
    # If a bank has terms in the requested currency, do not let an older
    # schedule for a different currency hide the gap in its history.
    matching = {o.bank for o in offers if o.rules.currency == scenario.currency}
    for versions in terms.group_offers(offers).values():
        offer, conflict = terms.choose(versions, scenario.start)
        if not offer:
            if (
                versions[0].bank not in missing
                or versions[0].rules.currency == scenario.currency
            ):
                missing[versions[0].bank] = missing_edition(
                    versions, scenario.start, scenario.currency
                )
            continue
        # Show currency alternatives as unavailable only when the bank has no match.
        if offer.bank in matching and offer.rules.currency != scenario.currency:
            continue
        pair = pairs[offer.bank]
        item = evaluate(offer, versions, conflict, issues, query, now, pair["status"])
        item["bankName"] = pair["bankName"]
        rows.append(item)
    seen = {x["offer"]["bank"] for x in rows}
    gaps = [
        dict(
            bank=bank,
            name=banks[bank],
            status=v["status"],
            reason=missing.get(bank)
            or (
                "Сумма отчислений зависит от предстоящих платежей."
                if (v.get("notice") or {}).get("reserveMode") == "tasks"
                and scenario.start == now.date()
                and scenario.currency == "RUB"
                and v["status"] == "review"
                else v["reason"]
            ),
        )
        for bank, v in pairs.items()
        if bank not in seen
    ]
    summaries = order(rows)
    rows.sort(
        key=lambda row: (
            not row["offer"]["comparable"],
            not row["result"]["availableForPlacement"],
            row["result"].get("returned") or scenario.end,
            row["rank"] or 0,
            row["offer"]["status"] == "example",
            row["bankName"],
        )
    )
    years = {
        scenario.start.year,
        scenario.end.year,
        *[r["result"]["returned"].year for r in rows if r["result"].get("returned")],
    }
    return dict(
        asOf=now,
        scenario=scenario.model_dump(mode="json"),
        rows=rows,
        gaps=gaps,
        notices=[
            public_terms(bank, banks[bank], v["notice"], scenario)
            for bank, v in pairs.items()
            if bank not in seen
            and v.get("notice")
            and scenario.currency == "RUB"
            and scenario.start == now.date()
        ],
        archivedNotices=[
            dict(v["archive"], bank=bank, bankName=banks[bank])
            for bank, v in pairs.items()
            if bank not in seen
            and v.get("archive")
            and scenario.currency == "RUB"
            and scenario.start == now.date()
        ],
        groups=summaries,
        banks=len(banks),
        compared=len({x["offer"]["bank"] for x in rows if x["offer"]["comparable"]}),
        calendar=[
            dict(year=y, reference=REFERENCES[y][0], url=REFERENCES[y][1])
            for y in sorted(years)
            if y in REFERENCES
        ]
        if product != "savings"
        else [],
        hypothesis=calculate(scenario, query.hypothesis) if query.hypothesis else None,
    )
