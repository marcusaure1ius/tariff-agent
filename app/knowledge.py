"""Canonical service view, daily portrait comparisons and in-app watch rules."""

import re
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from . import fingerprints as fp
from . import (
    observations,
    portrait_advice,
    profiles,
    rko_history,
    scenarios,
    store,
    terms,
    vtb_portfolio,
)
from . import portrait_tariffs as ext

SERVICE_CODES = {"cash": "withdraw", "transfers": "payment"}
SCOPE = {SERVICE_CODES.get(k, k): label for k, label in profiles.LABELS.items()}

GROUPS = {
    "monthly": "Обслуживание счёта",
    "opening": "Обслуживание счёта",
    "closing": "Обслуживание счёта",
    "payment": "Платежи бизнесу",
    "limit": "Платежи бизнесу",
    "transfers": "Платежи бизнесу",
    "person": "Переводы физлицам",
    "own": "Переводы физлицам",
    "withdraw": "Наличные",
    "cash": "Наличные",
    "collection": "Наличные",
    "subscription": "Подписки",
    "credit": "Зачисления",
    "card": "Бизнес-карты",
    "issue": "Бизнес-карты",
    "sbp": "СБП",
    "acquiring": "Эквайринг",
    "online": "Эквайринг",
    "loan": "Кредитование",
    "overdraft": "Кредитование",
    "deposit": "Размещение средств",
    "balance": "Размещение средств",
    "conversion": "ВЭД",
    "trade": "ВЭД",
    "swift": "ВЭД",
    "salary": "Зарплатные проекты",
    "factoring": "Финансирование",
    "leasing": "Финансирование",
    "services": "Сервисы для бизнеса",
    "notifications": "Сервисы для бизнеса",
    "sellers": "Селлеры",
    "guarantee": "Финансирование",
}


def group(code):
    return GROUPS.get(code, "Другие услуги")


def rulebook(s):
    # Read the same edition-gated rules used by the calculator, including IP-only plans.
    today = store.now()[:10]
    schedule = vtb_portfolio.Schedule(s, today)
    bases, offers = scenarios.calculate(
        s,
        scenarios.Scenario(segment="ИП", young_ip=True),
        all_bases=True,
        as_of=today,
        schedule=schedule,
    )
    rejected = profiles.rejected_terms(s)
    sources = observations.PriceSources(s)
    for row in bases + offers:
        ext.attach_support(s, row, today)
        if not sources.current(row):
            continue
        bank, plan = row["bank"], row["plan"]

        def record(service, rule, refs, segment="ИП и ЮЛ"):
            return dict(
                bank=bank,
                plan=plan,
                service=SERVICE_CODES.get(service, service),
                group=group(service),
                label=profiles.LABELS[service],
                rule=rule,
                evidence=refs,
                segment=segment,
            )

        segment = "ИП" if bank == "tochka" and plan == "Ноль" else "ИП и ЮЛ"
        monthly = profiles.rub(row["monthly"]) + "/мес."
        if bank == "alfa" and plan == scenarios.DEFAULT:
            monthly = "По объёму поступлений."
        if bank == "sber":
            monthly = "490 ₽/мес. при поступлениях менее 50 000 ₽."
        if bank == "wb" and plan == "Бизнес Топ":
            monthly = "ИП — 18 990 ₽/мес., ЮЛ — 45 000 ₽/мес."
        if bank == "ozon" and plan == "PRO":
            monthly = "ИП — 19 990 ₽/мес., ЮЛ — 50 000 ₽/мес."
        yield record("monthly", monthly + " " + row["note"], row["evidence"], segment)
        n = row["free"]
        rule = (
            "Без ограничения"
            if n is None
            else (f"{n} бесплатно, далее " if n else "")
            + profiles.rub(row["price"])
            + " за платёж"
        )
        yield record("transfers", rule, row["evidence"], segment)
        if (bank, plan) in {("alfa", "Простой"), ("raif", "Суперноль")}:
            refs = (
                profiles.evidence(row, [29, 30]) if bank == "alfa" else row["evidence"]
            )
            if not profiles.blocked(rejected, row, "credit", refs):
                yield record("credit", row["note"], refs)
        if row.get("registration") and bank == "vtb":
            for service, rule, refs in schedule.rules(plan):
                yield record(service, rule, refs, "ИП" if service == "own" else segment)
            continue
        if bank in ext.SUPPORT and not row.get("support"):
            continue
        for service, rule, pages in profiles.rules(row):
            if profiles.blocked(rejected, row, service, profiles.evidence(row, pages)):
                continue
            yield record(
                service,
                rule,
                profiles.evidence(row, pages) + row.get("support", []),
                "ИП" if service == "own" else segment,
            )


def comparison_coverage(s, banks, *, rates=None):
    """Keep package calculations separate from dated, like-for-like rates."""
    rules = {bank: {} for bank in banks}
    for r in rulebook(s):
        if r["bank"] in rules and r["evidence"]:
            segments = rules[r["bank"]].setdefault(r["service"], set())
            segments.update(r["segment"].split(" и "))
    base = rules.get("alfa", {})
    if rates is None:
        rates = store.active_rows(s)
    paired = {bank: set() for bank in rules}
    paired.setdefault("alfa", set())
    reviewed = set(scenarios.reviewed_editions()) | {x[2] for x in ext.SUPPORT.values()}
    archived = {
        (d["bank"], d["key"])
        for d in s["docs"]
        if d.get("key") and not d["active"] and d.get("hash") in reviewed
    }
    revisions = {bank: [] for bank in rules}
    for d in s["docs"]:
        if (
            d["active"]
            and d["bank"] in revisions
            and (d["bank"], d.get("key")) in archived
            and d.get("hash") not in reviewed
        ):
            revisions[d["bank"]].append(d["id"])
    for plan in {r["plan"] for r in rates if r["bank"] == "alfa"}:
        for r in terms.compare(rates, plan):
            if r["bank"] != "alfa" and r["bank"] in paired and r["delta"] is not None:
                paired[r["bank"]].add(r["service"])
                paired["alfa"].add(r["service"])
    return {
        bank: dict(
            covered=[k for k in SCOPE if k in services],
            comparable=[
                k
                for k in SCOPE
                if bank != "alfa"
                and k in base
                and base[k].intersection(services.get(k, ()))
            ],
            rates=sorted({r["service"] for r in rates if r["bank"] == bank}),
            pairedRates=sorted(paired[bank]),
            revisionsToCheck=revisions[bank],
        )
        for bank, services in rules.items()
    }


def classification(r):
    # Suggestions affect search only, never the source record or the calculator.
    code = r["service"]
    if r.get("approved"):
        return code
    name = fp.norm(r.get("name", "")).casefold().replace("ё", "е")
    if (
        code in ("other", "person")
        and re.search(
            r"собственн\w* счет физического лица|на свои счета|перевод\w* себе", name
        )
        and (r.get("segment") == "ИП" or "индивидуального предпринимателя" in name)
    ):
        return "own"
    if code == "other":
        if name.startswith("зачисление средств на счет"):
            return "credit"
        if re.search("валютного контроля|валютному контролю", name):
            return "trade"
        if re.search("машиночитаемых доверенностей|альфа-бухгалтерия|юрист 24", name):
            return "services"
        if re.search(
            "sms[ –-]+оповещение|смс[ –-]+оповещение|уведомления о рисках", name
        ):
            return "notifications"
    return code


def registry(s, rules):
    # One read model for the web application and agent. IDs point to original evidence.
    for r in rules:
        yield dict(
            kind="rules",
            **r,
            decision=fp.digest([r[k] for k in ("bank", "plan", "service", "segment")]),
            ruleHash=fp.digest(fp.norm(r["rule"])),
        )
    docs = {d["id"]: d for d in s["docs"]}
    pending = (
        (d, r)
        for d in docs.values()
        if d["active"]
        for r in d["rows"]
        if not r["approved"] and r.get("status") != "rejected"
    )

    def record(d, r, kind):
        code = classification(r)
        if (
            kind == "review"
            and code == "other"
            and r.get("name")
            and r.get("method") == "LLM"
        ):
            from .semantic_review import identity as label_id

            choice = s.get("service_review", {}).get(label_id(d, r)[0])
            if choice in terms.SERVICES:
                code = choice
        key = [
            d["bank"],
            code,
            r.get("plan"),
            *[r.get(k) for k in terms.PROFILE],
            r.get("clause", ""),
        ]
        if code == "other":
            key.append(fp.norm(r.get("name", "")) or terms.template(r))
        missing = [
            k
            for k in (
                "plan",
                "segment",
                "region",
                "currency",
                "unit",
                "period",
                "start",
            )
            if not r.get(k)
        ]
        return dict(
            kind=kind,
            bank=d["bank"],
            service=code,
            group=group(code),
            doc=d["id"],
            rowId=r["id"],
            decision=fp.digest(key),
            ruleHash=fp.rule(r),
            missing=missing,
            suggested=code != r["service"],
            loc=r["loc"],
            plan=r.get("plan", ""),
            label=r.get("name") or terms.SERVICES.get(code, [code])[0],
        )

    for r in store.active_rows(s):
        yield record(docs[r["doc"]], r, "active")
    for d, r in pending:
        yield record(d, r, "review")


def catalogue(s):
    rules = list(rulebook(s))
    records = list(registry(s, rules))
    revisions = defaultdict(list)
    for rec in records:
        if rec["kind"] != "rules" and not rec["missing"]:
            revisions[rec["decision"]].append(rec)
    for group_rows in revisions.values():
        if len({r["ruleHash"] for r in group_rows}) > 1:
            for r in group_rows:
                r["multiple"] = True
    active = [d for d in s["docs"] if d["active"]]
    audit = dict(
        files=len({d["hash"] for d in active}),
        indexed=sum(bool(d.get("contentHash")) for d in active),
        sections=sum(d.get("sectionCount", 0) for d in active),
        queue=len(s.get("queue", [])),
        migration=s.get("consolidation"),
        recovered=sum(r["rows"] for r in s.get("recoveries", [])),
        suggestions=sum(bool(r.get("suggested")) for r in records),
    )
    return dict(
        groups=GROUPS,
        rules=rules,
        records=records,
        audit=audit,
        watch=s.get("watch", {}),
    )


def costs(s, *, hypothesis=None, capture=None, schedule=None, sources=None):
    sources = sources or observations.PriceSources(s)
    if capture:
        schedule = capture.schedule
    schedule = schedule or vtb_portfolio.Schedule(s, store.now()[:10])
    for preset in profiles.presets(s):
        rows = profiles.observed(
            s,
            profiles.Profile(**preset["profile"]),
            hypothesis=hypothesis,
            as_of=schedule.day,
            schedule=schedule,
        )
        for row in rows:
            # Regional quotes are already recorded for both zones in Capture.finish().
            if capture and not row.get("registration"):
                capture.collect(preset, row)
            if not sources.current(row):
                continue
            yield dict(
                profile=preset["id"],
                access=row["access"],
                paid=row["paid"],
                active=row["active"],
                bank=row["bank"],
                plan=row["plan"],
                addon=row["addon"],
                total=str(row["total"]),
                costs={k: str(v) for k, v in row["costs"].items()},
                estimate=row.get("estimate", False),
                **({"cashNotice": True} if row.get("cashNotice") else {}),
                **(
                    {"transferReview": row["transferBoundary"]["service"]}
                    if row.get("transferBoundary")
                    else {}
                ),
                **({"missingFee": row["missingFee"]} if row.get("missingFee") else {}),
                **(
                    {"pricingRevision": "atm-first-band"}
                    if row["bank"] == "alfa"
                    and profiles.book_id(row) in ("SP308", "SP313")
                    else {}
                ),
                **(
                    {"pricingRevision": vtb_portfolio.MARK}
                    if row.get("registration")
                    else {}
                ),
                docs=list(
                    dict.fromkeys(x["doc"] for x in row["evidence"] if "doc" in x)
                ),
            )


def prime_eligible(s):
    return {
        row["id"]
        for row in profiles.presets(s)
        if profiles.confirmed_prime(row["profile"])
    }


def confirmed_event(r, eligible):
    return not r.get("estimate") and (
        (r.get("bank"), r.get("plan")) != ("sber", "Бизнес Прайм")
        or r.get("profile") in eligible
    )


def comparable_history(s):
    eligible = prime_eligible(s)
    return [r for r in s.get("profile_history", []) if confirmed_event(r, eligible)]


def comparable_days(s):
    # Older triples only store total, number of paid services and access.
    partial = ("alfa", scenarios.ALFA["SP313"][0])
    confirmed = prime_eligible(s)

    def eligible(key, value, day):
        fields = key.split("|")
        bank_plan = tuple(fields[1:3])
        if bank_plan == partial:
            return False
        if bank_plan == ("sber", "Бизнес Прайм"):
            # An archived triple has no fee basis or ATM source.
            return fields[0] in confirmed
        return (
            day <= vtb_portfolio.LEGACY_END
            or fields[1:2] != ["vtb"]
            or value[3:] == [vtb_portfolio.MARK]
        )

    return {
        day: {
            key: value[:3] for key, value in daily.items() if eligible(key, value, day)
        }
        for day, daily in s.get("profile_days", {}).items()
    }


def identity(r):
    return "|".join(r[k] for k in ("profile", "bank", "plan", "addon"))


def insights(s, prices):
    # v3 also excludes transfers straddling a shared allowance.
    signature = fp.digest([3, list(profiles.presets(s)), prices])
    cached = s.get("profile_insights", {})
    if cached.get("signature") == signature:
        return cached
    return dict(
        signature=signature, rows=portrait_advice.analyze(s, portrait_advice.Query())
    )


def checkpoint(s, stamp, *, update_index=True):
    """Persist daily observations and log transitions. An unavailable edition must never cause a zero quote."""
    last = s.setdefault("profile_prices", {})
    events = s.setdefault("profile_history", [])
    seen = set()
    snapshot = {}
    # Saving a custom portrait loads only the profile projection. Rebuilding
    # the market index from it would replace the PG archive with a single day.
    capture = rko_history.Capture(s, stamp) if update_index else None
    prices = list(costs(s, capture=capture))
    if capture is not None:
        capture.finish()
    s["profile_insights"] = dict(insights(s, prices), date=stamp)
    for r in prices:
        key = identity(r)
        if not r.get("missingFee") and not r.get("estimate"):
            snapshot[key] = [r["total"], len(r["paid"]), r["access"]]
            if r.get("pricingRevision") == vtb_portfolio.MARK:
                snapshot[key].append(vtb_portfolio.MARK)
        seen.add(key)
        prev = last.get(key)
        # A calculation fix with unchanged evidence is not a bank price change.
        repriced = prev and prev.get("pricingRevision") != r.get("pricingRevision")
        if (
            prev
            and all(r[k] == prev[k] for k in ("costs", "docs"))
            and not repriced
            and prev.get("access") == r["access"]
            and prev.get("missingFee") == r.get("missingFee")
            and prev.get("estimate", False) == r["estimate"]
            and not prev.get("missing")
        ):
            continue
        if (
            prev
            and not (repriced and (prev["docs"] == r["docs"] or r["bank"] == "vtb"))
            and not prev.get("estimate")
            and not r["estimate"]
            and Decimal(prev["total"]) != Decimal(r["total"])
        ):
            fields = [
                k
                for k, v in r["costs"].items()
                if Decimal(v) != Decimal(prev["costs"][k])
            ]
            events.insert(
                0,
                dict(
                    r,
                    date=stamp,
                    before=prev["total"],
                    beforeDocs=prev["docs"],
                    fields=fields,
                ),
            )
        last[key] = dict(r, date=stamp)
    # One observation per Moscow day, including gaps in coverage.
    s.setdefault("profile_days", {})[stamp[:10]] = snapshot
    for key, prior in last.items():
        if key not in seen:
            prior.setdefault("missing", stamp)


def alerts(s):
    watch = s.get("watch", {})
    if not watch.get("enabled", True):
        return []
    now = datetime.fromisoformat(store.now())
    today = now.date().isoformat()
    days = watch.get("days", 1)
    since = now - timedelta(days=days)
    first_day = (now.date() - timedelta(days=days - 1)).isoformat()

    def recent(stamp):
        if len(stamp) == 10:
            return first_day <= stamp <= today
        dt = datetime.fromisoformat(stamp)
        return since <= (dt if dt.tzinfo else dt.replace(tzinfo=now.tzinfo)) <= now

    result = []

    def include(bank, groups):
        return (not watch.get("bank") or watch["bank"] == bank) and (
            not watch.get("group") or watch["group"] in groups
        )

    for r in s["history"]:
        start = r.get("start", "")
        if not (recent(r["date"]) or start and first_day <= start <= today):
            continue
        if include(r["bank"], [group(r["service"])]):
            result.append(dict(r, type="rate", group=group(r["service"])))
    if watch.get("profiles", True):
        presets = {item["id"]: item for item in profiles.presets(s)}
        eligible = prime_eligible(s)
        for r in s.get("profile_history", []):
            if (
                recent(r["date"])
                and confirmed_event(r, eligible)
                and include(r["bank"], [group(k) for k in r["fields"]])
                and abs(Decimal(r["total"]) - Decimal(r["before"]))
                >= watch.get("threshold", 0)
            ):
                preset = presets.get(r["profile"])
                title = r["profile"]
                if preset:
                    p = preset["profile"]
                    title = (
                        preset.get("name")
                        or f"{p['segment']} · {profiles.rub(p['income'])} · {p['payments']} плат."
                    )
                result.append(
                    dict(
                        r,
                        type="profile",
                        title=title,
                        groups=sorted({group(k) for k in r["fields"]}),
                    )
                )
        # The archive retains every quote, even if a portrait was deleted
        # or a package spelling changed. Compare coverage before alerting.
        available = defaultdict(set)
        gaps = defaultdict(list)
        for row in s.get("profile_prices", {}).values():
            if row["profile"] not in presets or not confirmed_event(row, eligible):
                continue
            plan = row["plan"]
            if row["bank"] == "vtb" and plan == "Все включено":
                plan = "Всё включено"
            key = row["bank"], plan
            if not row.get("missing"):
                available[key].add((row["profile"], row["addon"]))
            elif include(row["bank"], [group(k) for k in row["costs"]]):
                gaps[key].append(row)
        for key, rows in gaps.items():
            absent = [
                r for r in rows if (r["profile"], r["addon"]) not in available[key]
            ]
            if not absent:
                continue
            bank, plan = key
            newest = max(absent, key=lambda r: r["missing"])
            result.append(
                dict(
                    type="missing",
                    bank=bank,
                    plan=plan,
                    date=newest["missing"],
                    docs=newest["docs"],
                    **({"partial": True} if available[key] else {}),
                )
            )
    return sorted(result, key=lambda r: r["date"], reverse=True)
