"""Event monitoring compares like-for-like observations. A missing rank is unknown."""

import re
from collections import defaultdict
from decimal import Decimal

from . import (
    account_change,
    account_editions,
    change_watch,
    fee_watch,
    news_watch,
    placement_watch,
    rate_watch,
    sources,
    task_alerts,
)
from .fingerprints import digest


def measurements(items, selected):
    """Only an equal-date, complete group yields ranks, before the 12-item display cap."""
    pool = defaultdict(dict)
    signals = {}
    for item in items:
        if not item.get("comparable"):
            continue
        bank = item["bank"]
        rate = item.get("rate")
        row = signals.setdefault(bank, {})
        if rate is not None and (
            "rate" not in row or Decimal(rate) > Decimal(row["rate"])
        ):
            row.update(rate=rate, rateSource=item["url"])
        if item.get("returned") and item.get("rank"):
            day = item["returned"]
            other = pool[day].get(bank)
            if not other or other["rank"] > item["rank"]:
                pool[day][bank] = item
    groups = [rows for rows in pool.values() if set(rows) == set(selected)]
    if len(groups) == 1:
        cohort = digest(sorted(selected))
        for bank, item in groups[0].items():
            signals[bank].update(
                rank=item["rank"], cohort=cohort, rankSource=item["url"]
            )
    return signals


def threshold(condition, old, steps):
    label = "место" if condition.kind in task_alerts.RANK_KINDS else "ставка"
    key = "rank" if condition.kind in task_alerts.RANK_KINDS else "rate"
    record = next(
        (
            s.get("measurements", {}).get(condition.bank)
            for s in steps
            if s["tool"] in ("placement", "indices")
        ),
        None,
    )
    if (
        not record
        or record.get(key) is None
        or not record.get(key + "Source")
        or (key == "rank" and not record.get("cohort"))
    ):
        return (
            old,
            False,
            "Не хватает сопоставимых данных. Изменение не определено.",
            True,
        )
    value = Decimal(str(record[key]))
    previous = old and old.get("value")
    if key == "rank" and old and old.get("cohort") != record["cohort"]:
        previous = None

    crosses = task_alerts.CROSSED[condition.kind]
    alarm = (
        previous is not None
        and crosses(value, condition.threshold)
        and not crosses(Decimal(previous), condition.threshold)
    )
    stamp = dict(value=str(value), cohort=record.get("cohort"))

    def formatted(x):
        return str(x).replace(".", ",") + (" %" if key == "rate" else "")

    if previous is None:
        return stamp, False, f"Первое наблюдение · {label} {formatted(value)}.", False
    change = f"{formatted(previous)} → {formatted(value)}"
    if alarm and key == "rank":
        basis = (
            "по расходам на РКО"
            if any(s["tool"] == "indices" for s in steps)
            else "по доходу"
        )
        direction = "вошёл в" if condition.kind == "rank_enter" else "вышел из"
        text = (
            f"Банк {direction} топ-{int(condition.threshold)} {basis}. Место {change}."
        )
    elif alarm:
        side = {
            "rate_above": "выше",
            "rate_below": "ниже",
            "rate_at_least": "не ниже",
            "rate_at_most": "не выше",
        }[condition.kind]
        text = f"Лучшая сопоставимая ставка теперь {side} {formatted(condition.threshold)}. Ставка {change}."
    else:
        text = f"{label.capitalize()} · {change}."
    if alarm:
        name = sources.BANKS.get(condition.bank, (condition.bank,))[0]
        text = f"{name} · {text}"
    return stamp, alarm, text, False


def identity(tool, item):
    if tool == "indices":
        return digest([tool, item["bank"], item["title"], item["costs"]])
    if tool == "news":
        return digest([tool, item.get("url")])
    if tool == "placement":
        return digest(
            [
                tool,
                item["bank"],
                item["title"],
                item["url"],
                item.get("rate"),
                item.get("income"),
                item.get("rank"),
            ]
        )
    return digest(
        [
            tool,
            item.get("bank"),
            item.get("title"),
            item.get("url"),
            item.get("location"),
            item.get("text"),
        ]
    )


def page_metric(key, old, steps):
    from .task_page import LABELS

    label = LABELS[key]
    rows = [
        i
        for s in steps
        if s["tool"] == "page" and not s.get("unavailable")
        for i in s["items"]
    ]
    candidates = {v for item in rows for v in item.get("metrics", {}).get(key, [])}
    if len(candidates) != 1:
        reason = (
            "Несколько значений на странице. Уточните фразу для поиска."
            if candidates
            else "На странице не удалось найти значение."
        )
        return old, False, f"{label}. {reason}", True
    value = candidates.pop()
    stamp = dict(value=value, source=rows[0]["url"])
    if not old or old.get("source") != stamp["source"]:
        return stamp, False, f"Первое наблюдение. {label} · {value}.", False
    if old["value"] == value:
        return stamp, False, f"{label} · {value}. Изменений нет.", False
    return stamp, True, f"{label} · {old['value']} → {value}.", False


def site_delta(step, old, known, bank):
    """A site event is an observed pair, even when a price returns to a prior value.

    The archive is append-only. Track its filtered size as well as the displayed
    IDs so bursts of more than 12 changes and late arrivals do not disappear.
    """
    rows = [r for r in step["items"] if not bank or r["bank"] == bank]
    # A single edition can change both the headline deposit and the
    # overnight minimum. Preserve legacy keys for ordinary site events.
    visible = {
        digest(
            ["sites", r["page"]]
            + (["overnight"] if r.get("siteSection") == "overnight" else [])
        ): r
        for r in rows
    }
    fresh = [r for key, r in visible.items() if key not in known]
    count = len(rows) if bank else step["count"]
    previous = (old or {}).get("siteCounts", {}).get(step["siteProduct"], count)
    return count, max(len(fresh), count - previous), list(visible), fresh


def edition_update(condition, old, steps, expected_choice=None):
    """Watch one edition only. A missing document never resets the last good pair."""
    missing = (
        old,
        False,
        "Не удалось сверить обе редакции. Последнее наблюдение сохранено."
        if old
        else "Для первой проверки нужны оба сборника.",
        True,
    )
    if len(steps) != 1 or condition.kind != "changed":
        return missing
    step = steps[0]
    signal = step.get("editionSignal")
    if (
        not signal
        or step.get("tool") != "placement"
        or step.get("unavailable")
        or step.get("gaps")
    ):
        return missing
    try:
        choice = account_change.Selection.model_validate(signal["choice"])
        if expected_choice is not None and choice != expected_choice:
            return missing
        bank = choice.bank
        phase = signal["phase"]
        prices = signal["prices"]
        changed, total = signal["changed"], signal["total"]
        # Two independent links and the exact number of requested rate pairs.
        expected = (1 if choice.package else len(account_editions.GROUPS[bank])) * (
            1 if choice.amount is not None else len(account_editions.BANDS[bank])
        )
        if not (
            phase in {"published", "effective"}
            and step.get("editionComparison") == bank
            and condition.bank in (None, bank)
            and step.get("count") == 2
            and tuple(r["url"] for r in step["items"]) == account_editions.PAIRS[bank]
            and all(
                r["bank"] == bank and r["comparable"] is False for r in step["items"]
            )
            and isinstance(prices, str)
            and re.fullmatch("[a-f0-9]{64}", prices)
            and type(changed) is int
            and type(total) is int
            and 0 <= changed <= total == expected
        ):
            return missing
    except (ValueError, KeyError, TypeError, AttributeError):
        return missing
    key = digest(
        [
            bank,
            choice.effective.isoformat(),
            choice.package,
            format(choice.amount, ".2f") if choice.amount is not None else None,
        ]
    )
    stamp = dict(edition=key, phase=phase, prices=prices)
    label = choice.title()
    if not old or old.get("edition") != key:
        return stamp, False, f"Первое наблюдение. {label}. Обе редакции сверены.", False
    if old.get("phase") not in ("published", "effective") or not old.get("prices"):
        return missing
    activated = old["phase"] == "published" and phase == "effective"
    if old["phase"] == "effective" and phase == "published":
        return missing
    if activated or old["prices"] != prices:
        reason = (
            "Переход подтверждён." if activated else "Ставки в сборниках обновлены."
        )
        detail = (
            f"Ставки до и после различаются в {changed} из {total} случаев."
            if changed
            else "Базовые ставки совпадают."
        )
        return stamp, True, f"{label}. {reason} {detail}", False
    return stamp, False, "Перехода и изменений базовых ставок нет.", False


def evaluate(condition, old, steps):
    if any("editionSignal" in step for step in steps) or (old and "edition" in old):
        return edition_update(condition, old, steps)
    if condition.kind in fee_watch.KINDS:
        return fee_watch.observe(condition, old, steps)
    if condition.kind in ("page_minimum", "page_rate"):
        return page_metric(condition.kind.removeprefix("page_"), old, steps)
    if condition.kind in task_alerts.METRICS:
        return threshold(condition, old, steps)
    news = news_watch.merge(steps, old)
    if news is False:
        note = "Не удалось сверить всю выборку публикаций. Проверьте охват задания."
        other = [s for s in steps if s["tool"] != "news"]
        if condition.kind == "changed" and other:
            stamp, hit, text, _ = content(condition, old, other, None)
            return stamp, hit, (text + " " if hit else "") + note, True
        return old, False, note, True
    return content(condition, old, steps, news)


def content(condition, old, steps, news):
    known = (old or {}).get("seen", [])
    site_counts = dict((old or {}).get("siteCounts", {}))
    recent_sites = []
    site_new = 0
    site_ids = []
    values = []
    # A feed is append-only. Prices, however, can move A → B → A and must
    # be compared against the last observed value for the same series.
    current = defaultdict(list)
    available = False
    books = dict((old or {}).get("placementSeen", {}))
    quote_updates = set()
    quote_count = 0
    quote_gap = False
    prices = (old or {}).get("rateSeen")
    price_gap = False
    price_count = 0
    rko_events = (old or {}).get("rkoEvents")
    rko_fresh = 0
    rko_size = 0
    rko_gap = False
    for step in steps:
        if condition.kind == "news" and step["tool"] != "news":
            continue
        if step["tool"] == "rates" and (
            prices is not None or "rateDelta" in step or step.get("rateIncomplete")
        ):
            collection = rate_watch.merge(step, prices)
            if collection is None:
                price_gap = True
                continue
            latest, size, changed, gaps = collection
            if size:
                prices = latest
                quote_updates.update(changed)
                available = True
                price_count += size
            price_gap |= gaps or not size
            continue
        if step["tool"] == "changes" and (
            rko_events is not None
            or "changeDelta" in step
            or step.get("changeIncomplete")
        ):
            view = change_watch.merge(step, rko_events)
            if view is None:
                rko_gap = True
                continue
            identities, additional, groups = view
            rko_gap |= bool(step.get("gaps"))
            if groups or not step.get("gaps"):
                rko_events = identities
                rko_fresh += additional
                rko_size += groups
                available = True
            continue
        if step["tool"] == "placement" and (
            books or "placementBook" in step or step.get("placementIncomplete")
        ):
            reading = (
                placement_watch.merge(step, books)
                if not step.get("unavailable")
                else None
            )
            if reading is None:
                quote_gap = True
                continue
            product, quotes, size, changed = reading
            if size:
                books[product] = quotes
                available = True
                quote_count += size
                quote_updates.update(changed)
            quote_gap |= bool(step.get("gaps") or step["missingQuotes"] or not size)
            continue
        if step.get("unavailable"):
            continue
        if step["tool"] == "sites":
            count, delta, ids, fresh = site_delta(step, old, known, condition.bank)
            site_counts[step["siteProduct"]] = count
            site_ids.extend(ids)
            site_new += delta
            recent_sites.extend(fresh)
            available = True
            continue
        if step["tool"] == "news":
            available = True
            if news is not None:
                continue
        for item in step.get("items", []):
            if condition.bank and item.get("bank") != condition.bank:
                continue
            if item.get("warning") or item.get("comparable") is False:
                continue
            if step["tool"] == "coverage" and len(steps) > 1:
                continue
            tool = step["tool"]
            fingerprint = identity(tool, item)
            if tool in ("news", "changes"):
                values.append(fingerprint)
            else:
                series = digest(
                    [
                        tool,
                        item.get("bank"),
                        item.get("title"),
                        item.get("url"),
                        item.get("location"),
                    ]
                )
                current[series].append(fingerprint)
            available = True
    if not available:
        if price_gap:
            return old, False, "Не удалось сверить действующие условия РКО.", True
        if rko_gap:
            return (
                old,
                False,
                "Не удалось сверить историю РКО по обеим редакциям.",
                True,
            )
        if quote_gap:
            return (
                old,
                False,
                "Не хватает подтверждённых предложений для сравнения. Прошлое наблюдение сохранено."
                if old
                else "Пока нет подтверждённых предложений для сравнения.",
                True,
            )
        return old, False, "Пока нет данных для проверки условия.", True
    keys = list(dict.fromkeys(values))
    new = (set(keys) - set(known)) | quote_updates
    series = (old or {}).get("current", {})
    for key, observed in current.items():
        new.update(set(observed) - set(series.get(key, [])))
    merged = {**current, **{k: v for k, v in series.items() if k not in current}}
    stamp = {
        "seen": list(dict.fromkeys(site_ids + keys + known))[:600],
        "current": dict(list(merged.items())[:600]),
    }
    site_gap = any(s.get("gaps") and s["tool"] == "sites" for s in steps)
    if prices:
        stamp["rateSeen"] = prices
    if rko_events is not None:
        stamp["rkoEvents"] = rko_events
    if books:
        stamp["placementSeen"] = books
    if site_counts:
        stamp["siteCounts"] = site_counts
    initial_news = 0
    if news is not None:
        stamp["newsSeen"], additions = news
        initial_news = len(stamp["newsSeen"])
        new.update(additions)
    elif old and "newsSeen" in old:
        stamp["newsSeen"] = old["newsSeen"]
    if old is None:
        return (
            stamp,
            False,
            f"Первое наблюдение. Найдено материалов · {initial_news + price_count + rko_size + quote_count + sum(site_counts.values()) + len(keys) + sum(map(len, current.values()))}.",
            quote_gap or rko_gap or price_gap,
        )
    if quote_gap or rko_gap or price_gap:
        count = len(new) + site_new + rko_fresh
        lead = f"Новых или изменившихся материалов · {count}. " if count else ""
        return (
            stamp,
            bool(count),
            " ".join(
                filter(
                    None,
                    [
                        lead.strip(),
                        "Проверены не все предложения по накоплениям."
                        if quote_gap
                        else "",
                        "Часть изменений РКО требует сверки." if rko_gap else "",
                        "Проверены не все действующие условия РКО."
                        if price_gap
                        else "",
                    ],
                )
            ),
            True,
        )
    if rko_fresh:
        if new or site_new:
            return (
                stamp,
                True,
                f"Новых или изменившихся материалов · {len(new) + site_new + rko_fresh}. Из них изменений РКО · {rko_fresh}.",
                site_gap,
            )
        return stamp, True, f"Новых для задания изменений РКО · {rko_fresh}.", site_gap
    if price_count and "rateSeen" not in old and not new and not site_new:
        return (
            stamp,
            False,
            "Сохранена первая выборка действующих условий РКО.",
            site_gap,
        )
    if rko_events is not None and "rkoEvents" not in old and not new and not site_new:
        return stamp, False, "История РКО сохранена для следующих проверок.", site_gap
    if quote_count and "placementSeen" not in old and not new and not site_new:
        return (
            stamp,
            False,
            "Сохранена первая полная выборка сопоставимых предложений.",
            False,
        )
    if news is not None and "newsSeen" not in old and not site_new and not new:
        return (
            stamp,
            False,
            "Сохранена полная выборка новостей для следующих проверок.",
            False,
        )
    if site_new and not new:
        note = f"Изменений на сайтах банков · {site_new}."
        if recent_sites:
            event = max(recent_sites, key=lambda r: r["observedAt"])
            name = sources.BANKS[event["bank"]][0]
            note += f" {name} · {event['title']}. {event['text']}"
        return stamp, True, note, False
    if not new:
        if site_gap:
            return (
                stamp,
                False,
                "В архиве нет новых совпадений. Проверены не все страницы банков.",
                True,
            )
        return stamp, False, "Новых совпадений нет.", False
    kind = (
        "Новых публикаций"
        if condition.kind == "news"
        else "Новых или изменившихся материалов"
    )
    return stamp, True, f"{kind} · {len(new) + site_new}.", False
