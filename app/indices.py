"""One source of comparisons for the panel, recurring jobs and API clients."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Literal

from pydantic import Field, model_validator

from . import profiles, sources, vtb_portfolio
from . import rko_history as history
from . import tariff_bundles as bundles
from .model_gateway import Strict

HUNDRED = Decimal(100)


class Choice(Strict):
    plan: str = Field(min_length=1, max_length=160)
    addon: str = Field(default="", max_length=160)
    pro: bool = Field(default=False, strict=True)


class Selection(Strict):
    profile: str = Field(default="ip0", pattern="^(ip|org)[0-5]$")
    mode: Literal["fixed", "best"] = "best"
    terms: bundles.Terms = Field(default_factory=bundles.Terms)
    fixed: dict[str, Choice] = Field(default_factory=dict, max_length=20)


class Window(Selection):
    days: int = Field(default=1, ge=1, le=366, strict=True)
    through: date | None = None

    def query(self, banks, group, today):
        day = self.through or today
        return Query(
            **self.model_dump(exclude={"days", "through"}),
            banks=banks,
            group=group,
            start=day - timedelta(days=self.days - 1),
            end=day,
        )


class Query(Selection):
    start: date
    end: date
    on: date | None = None
    banks: list[str] = Field(default_factory=list, max_length=20)
    group: str = Field(default="", max_length=90)

    @model_validator(mode="after")
    def check(self):
        if not 0 <= (self.end - self.start).days < 366:
            raise ValueError("Укажите период от одного до 366 дней")
        if self.on and not self.start <= self.on <= self.end:
            raise ValueError("Выберите точку внутри периода")
        if (
            len(set(self.banks)) != len(self.banks)
            or set(self.banks) - sources.BANKS.keys()
        ):
            raise ValueError("Выберите банки из справочника без повторов")
        if set(self.fixed) - set(self.members):
            raise ValueError("Фиксированный пакет вне выборки")
        return self

    @property
    def members(self):
        return list(dict.fromkeys(["alfa", *(self.banks or sources.BANKS)]))


def dec(value):
    return Decimal(str(value))


def rounded(number):
    return str(number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def compare(now, base):
    if now is None or base is None:
        return dict(index=None, delta=None, percent=None)
    a, b = dec(now), dec(base)
    return dict(
        index=rounded(a * HUNDRED / b) if b else None,
        delta=rounded(a - b),
        percent=rounded((a - b) * HUNDRED / b) if b else None,
    )


def key(row):
    return dict(plan=row["plan"], addon=row["addon"], pro=bool(row.get("pro")))


def ranked(costs):
    """A tied rank is shared. Alfa is not an observation in the competitor distribution."""
    rivals = {k: v for k, v in costs.items() if k != "alfa"}
    rank = {b: 1 + sum(v < x for v in costs.values()) for b, x in costs.items()}
    stats = {
        "median": median(rivals.values()) if rivals else None,
        "mean": sum(rivals.values()) / len(rivals) if rivals else None,
        "best": min(rivals.values(), default=None),
    }
    return dict(
        ranks=rank,
        count=len(rivals),
        leaders=[b for b, v in rivals.items() if v == stats["best"]],
        benchmarks={
            k: dict(
                value=rounded(v) if v is not None else None,
                **compare(costs.get("alfa"), v),
            )
            for k, v in {**stats, **rivals}.items()
        },
    )


def matched(first, now):
    common = sorted((first.keys() & now.keys()) - {"alfa"})
    if common:
        a, b = median(first[k] for k in common), median(now[k] for k in common)
    else:
        a = b = None
    return dict(
        components=common,
        start=rounded(a) if a is not None else None,
        end=rounded(b) if b is not None else None,
        **compare(b, a),
    )


def offers(s, q, day, record):
    by = {bank: [] for bank in q.members}
    omitted = {bank: [] for bank in q.members}
    for code in record["refs"].get(q.profile, []):
        row = s[history.OFFERS].get(code)
        if not row or (bank := row["bank"]) not in by:
            continue
        if (
            bank == "sber"
            and row["plan"] == "Бизнес Прайм"
            and not profiles.confirmed_prime(record.get("inputs", {}).get(q.profile))
        ):
            adjusted, reason = (
                None,
                "Для этого портрета не подтверждена комиссия за перевод или снятие",
            )
        else:
            adjusted, reason = bundles.composition(row, q.terms, day)
        if adjusted:
            reason = history.scope(row, record, q.terms.region, day.isoformat())
        if adjusted:
            adjusted["warnings"] = [
                record["warnings"][d["id"]]
                for d in row["evidence"]
                if d["id"] in record["warnings"]
            ]
        if reason:
            omitted[bank].append(
                dict(
                    plan=row["plan"],
                    addon=row["addon"],
                    reason=reason,
                    example=adjusted,
                )
            )
            continue
        adjusted["starts"] = max(d["start"] for d in row["evidence"])
        ends = [d["end"] for d in row["evidence"] if d["end"]]
        adjusted["ends"] = min(ends, default="")
        by[bank].append(adjusted)
    for rows in by.values():
        rows.sort(
            key=lambda r: (dec(r["total"]), bool(r["addon"]), r["plan"], r["addon"])
        )
    return by, omitted


def selection(s, q, day, locked):
    stamp = day.isoformat()
    record = s.get(history.CALENDAR, {}).get(stamp)
    if record is None:
        label = (
            "Старая сводка без разбивки и ссылок"
            if stamp in s.get("profile_days", {})
            else "Нет наблюдения на дату"
        )
        return {}, dict.fromkeys(q.members, label), {}, {}
    if record["inputs"].get(q.profile) != history.BUILTINS[q.profile]:
        reason = (
            "Изменились параметры портрета"
            if q.profile in record["inputs"]
            else "Нет проверенных редакций для портрета"
        )
        return {}, dict.fromkeys(q.members, reason), {}, {}
    by, excluded = offers(s, q, day, record)
    result, gaps = {}, {}
    for bank, rows in by.items():
        if day == q.start and rows and bank not in locked:
            locked[bank] = key(rows[0])
        if not rows:
            reasons = list(dict.fromkeys(x["reason"] for x in excluded[bank]))
            gaps[bank] = (
                ". ".join(reasons[:3])
                or record.get("issues", {}).get(q.profile, {}).get(bank)
                or history.missing_bank(bank)
            )
            continue
        if q.mode == "fixed":
            if bank not in locked:
                gaps[bank] = "Не выбран пакет и нет сопоставимой цены на начало периода"
                continue
            item = next((r for r in rows if key(r) == locked[bank]), None)
            if not item:
                gaps[bank] = "Выбранный пакет с этой подпиской недоступен"
                continue
        else:
            item = rows[0]
        result[bank] = item
    return result, gaps, by, excluded


def prices(rows):
    return {k: dec(r["total"]) for k, r in rows.items()}


def movements(before, after, on, options):
    """Separate switches from repricing. Do not attribute a gap to a price change."""
    deltas = []
    for bank in sorted(before.keys() & after.keys()):
        old, new = before[bank], after[bank]
        switch = key(old) != key(new)
        delta = dec(new["total"]) - dec(old["total"])
        differences = {
            k: rounded(dec(v) - dec(old["costs"][k]))
            for k, v in new["costs"].items()
            if dec(v) != dec(old["costs"][k])
        }
        if not (switch or differences):
            continue
        same = next((r for r in options.get(bank, []) if key(r) == key(old)), None)
        deltas.append(
            dict(
                day=on,
                bank=bank,
                old=old["costLabel"],
                new=new["costLabel"],
                switched=switch,
                delta=rounded(delta),
                services=differences,
                repricing=rounded(dec(same["total"]) - dec(old["total"]))
                if same
                else None,
                switching=rounded(dec(new["total"]) - dec(same["total"]))
                if same
                else None,
            )
        )
    return deltas


def explain(point, first, moves, *, initial):
    if not point["values"]:
        return ["Нет сопоставимой стоимости. Откройте причины пропусков по банкам."]
    notes = []
    market = point["market"]
    common = market["components"]
    if first and (point["joined"] or point["left"]):
        notes.append(
            "Изменился состав выборки. В индекс входят только конкуренты с ценой на обе даты."
        )
    if initial:
        notes.append(
            "Это начало периода. Чтобы увидеть изменение цены, выберите более позднюю дату."
        )
    if len(common) == 1:
        name = sources.BANKS[common[0]][0]
        notes.append(
            f"В индексе один конкурент — {name}. По его цене нельзя судить обо всём рынке."
        )
    if not common:
        if first and not initial:
            notes.append(
                "Нет общих конкурентов на обе даты. Рыночная динамика неизвестна."
            )
        elif initial:
            notes.append("Нет подтверждённых цен конкурентов для расчёта индекса.")
    elif market["index"] is None:
        notes.append(
            "Начальная стоимость равна нулю. Процентное изменение рассчитать нельзя."
        )
    elif not initial and len(common) > 1:
        if dec(market["delta"]) == 0:
            notes.append(
                "Медиана сопоставимых конкурентов сохранилась на прежнем уровне."
            )
        else:
            notes.append(
                "Медиана сопоставимых конкурентов изменилась на "
                + market["delta"].replace(".", ",")
                + " ₽."
            )
    if "alfa" in point["values"] and len(point["values"]) == 1:
        notes.append("Для места Альфы в рейтинге нужна цена хотя бы одного конкурента.")
    elif "alfa" in point["values"]:
        notes.append(
            "Место Альфы с учётом равных цен — "
            + str(point["ranks"]["alfa"])
            + " из "
            + str(len(point["values"]))
            + "."
        )
    else:
        notes.append("Подтверждённой цены Альфы нет. Сравнение с ней недоступно.")
    if any(m["switched"] for m in moves):
        notes.append(
            "Менялся состав предложения. Проверьте новый пакет и подписку в истории переходов."
        )
    if not first:
        notes.append(
            "Нет исходной точки. Выберите другую дату начала для расчёта индекса."
        )
    return notes


def analysis(s, q: Query):
    series = []
    locked = {k: v.model_dump() for k, v in q.fixed.items()}
    first, prior = {}, {}
    changes = []
    at = q.on or q.end
    options = {}
    chosen = None
    detail = None
    for i in range((q.end - q.start).days + 1):
        day = q.start + timedelta(days=i)
        stamp = day.isoformat()
        rows, gaps, by, skipped = selection(s, q, day, locked)
        if i == 0:
            first = rows
            options = {
                b: [dict(key(r), title=r["costLabel"]) for r in items]
                for b, items in by.items()
            }
        else:
            changes.extend(movements(prior, rows, stamp, by))
        current = prices(rows)
        base = prices(first)
        record = s.get(history.CALENDAR, {}).get(stamp)
        values = {
            k: dict(
                total=rounded(v), label=rows[k]["costLabel"], **compare(v, base.get(k))
            )
            for k, v in current.items()
        }
        point = dict(
            day=stamp,
            observed=record["observed"] if record else None,
            values=values,
            market=matched(base, current),
            **ranked(current),
            joined=sorted(current.keys() - base.keys()),
            left=sorted(base.keys() - current.keys()),
            gaps=gaps,
        )
        series.append(point)
        if at == day:
            chosen = point
            quoted = {}
            for bank, row in rows.items():
                original = first.get(bank)
                services = {
                    k: dict(
                        value=rounded(dec(v)),
                        **compare(v, original["costs"][k] if original else None),
                    )
                    for k, v in row["costs"].items()
                }
                quoted[bank] = dict(row, services=services)
            detail = dict(quotes=quoted, excluded=skipped, options=by)
        prior = rows
    notes = explain(
        chosen,
        first,
        [m for m in changes if m["day"] <= at.isoformat()],
        initial=at == q.start,
    )
    if detail["quotes"].get("vtb", {}).get("registration"):
        notes.append(vtb_portfolio.ASSUMPTION)
    return dict(
        query=q.model_dump(mode="json"),
        members=q.members,
        inputs=history.BUILTINS[q.profile],
        labels=bundles.LABELS,
        firstChoices=options,
        locked=locked,
        series=series,
        changes=changes,
        selected=chosen,
        detail=detail,
        notes=notes,
    )
