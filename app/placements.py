"""The same evidence and quote selection serve the map, calculators and research."""

from collections import defaultdict
from datetime import datetime
from statistics import median

from pydantic import Field

from . import placement_data as coverage
from . import placement_terms as terms
from . import profiles, sources, store
from .operating_days import REFERENCES
from .savings import Model, Rules, Scenario, calculate, money


class Comparison(Model):
    scenario: Scenario
    hypothesis: Rules | None = None
    banks: tuple[str, ...] = Field(default=(), max_length=100)


def identify(s):
    return terms.extract(coverage.materials(s, coverage.attempts(s)))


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
    offers, issues = identify(s)
    facts = list(terms.current_facts(offers, issues, now))
    data = coverage.coverage(s, at=now, offers=facts)
    for row in data["items"]:
        for fact in facts:
            if (row["bank"], row["product"]) == (fact["bank"], fact["product"]):
                row["proof"].extend(fact["proof"])
    data["profiles"] = list(preset_choices())
    data["editions"] = len(offers)
    return data


def money_label(value):
    return str(money(value)).replace(".", ",")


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
            action="Сверьте сумму, срок и время регистрации заявки с условиями банка.",
        )
    income = calc["income"]
    if s.product == "tax":
        summary = f"Из поступлений в резерв переведено {money_label(calc['transferred'])} {s.currency}. На расчётном счёте осталось {money_label(calc['available'])} {s.currency}."
        action = "Проверьте исключённые поступления и переводы, которые ожидают следующего рабочего дня."
        if calc["unfunded"]:
            summary += f" Из-за нехватки средств пропущено {money_label(calc['unfunded'])} {s.currency}."
        if income is None:
            action += " " + (
                calc.get("incomeIssue") or "Для дохода нужна отдельная шкала ставок."
            )
    else:
        summary = (
            f"За {calc['days']} дн. доход составит {money_label(income)} {s.currency}."
        )
        action = "Проверьте, как меняется результат при другой сумме и сроке."
        if calc.get("shifted"):
            summary += " Дата возврата сдвигается на рабочий день."
            action = "Сопоставьте дату доступности денег с планом платежей."
        if calc.get("conditional"):
            action = "Уточните у банка согласие на досрочное расторжение."
        if s.product == "savings":
            action = "Сравните результат на той же истории остатков и проверьте, сколько денег попало на каждую ступень."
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
        summary += " " + reason
    return dict(summary=summary, action=action, changes=deltas)


def evaluate(o, versions, conflict, issues, query, now, group_status):
    s = query.scenario
    meta = o.as_dict(now)
    calculation = calculate(s, o.rules)
    periods = history(versions, s, now)
    permitted = meta["verified"]
    caution = meta["reason"]
    if conflict or terms.conflicts(o, issues):
        caution = (
            "Есть разные условия или ещё не разобранная редакция. Требуется сверка."
        )
        permitted = False
        meta["status"] = "conflict"
    elif not calculation["availableForPlacement"]:
        permitted = False
        caution = calculation["reason"]
    elif calculation.get("conditional"):
        permitted = False
        caution = "Досрочное расторжение зависит от решения банка."
    elif (
        permitted
        and o.code == "sber-demand"
        and s.start.month != s.end.month
        and len(calculation.get("periods", [])) > 1
    ):
        permitted = False
        caution = "Точная дата ежемесячной капитализации не указана. Расчёт с выплатой в конце месяца дан для оценки."
    elif permitted and group_status not in {"verified", "review"}:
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
    meta["comparable"] = permitted
    meta["reason"] = caution
    if conflict:
        # Avoid selecting a valid-looking value from conflicting versions.
        calculation = dict(availableForPlacement=False, income=None, reason=caution)
        meta["proof"] = [p for v in versions if v.applies(s.start) for p in v.proof]
    return dict(
        offer=meta,
        result=calculation,
        history=periods,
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
    offers, issues = identify(s)
    offers = [x for x in offers if x.product == product and x.bank in banks]
    measured = coverage.coverage(
        s, at=now, offers=list(terms.current_facts(offers, issues, now))
    )
    pairs = {
        x["bank"]: x
        for x in measured["items"]
        if x["product"] == product and x["bank"] in banks
    }
    rows = []
    missing = {}
    for versions in terms.group_offers(offers).values():
        offer, conflict = terms.choose(versions, scenario.start)
        if not offer:
            missing[versions[0].bank] = "На выбранную дату нет применимой редакции."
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
            reason=missing.get(bank) or v["reason"],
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
