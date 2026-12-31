"""One dated decision per tariff, shared by the API, agent and comparison UI."""

import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import urldefrag, urlsplit

from . import fingerprints as fp
from . import observations, progressive_changes, regions, terms
from .sources import placement_only

KIND = {"upload": 0, "page": 1, "book": 2}
NEWS = re.compile(
    r"/(?:news|novosti|press|press-center|presscenter|pressroom|media|blog|sberpress)(?:/|$)",
    re.I,
)


def source_type(doc):
    """Manual uploads stay usable as reviewed evidence but do not outrank official editions."""
    url = doc.get("url") or ""
    if (
        doc.get("referenceOnly")
        or placement_only(doc)
        or doc.get("channel") in ("news", "press", "rss", "catalog")
        or NEWS.search(urlsplit(url).path)
    ):
        return None
    if not url.startswith("https://"):
        return "upload"
    if "#table-" in url:
        return "page"
    if doc.get("kind") in ("pdf", "xls", "xlsx", "docx") or urldefrag(
        url
    ).url.lower().endswith((".pdf", ".xls", ".xlsx", ".docx")):
        return "book"
    return "page"


def label(value):
    return " ".join(str(value or "").casefold().replace("ё", "е").split())


def scope(bank, row):
    return (bank, label(row.get("product") or "rko"), *map(label, terms.signature(row)))


def groups(state, only=None, *, warnings=False):
    grouped = defaultdict(list)
    for order, doc in enumerate(reversed(state["docs"])):
        if doc.get("duplicateOf") or (only and doc["bank"] != only[0]):
            continue
        # A folder may have thousands of candidates but few comparable rows.
        # Classify the source only once there is an approved fact in scope.
        kind = None
        warning = None
        checked = False
        for r in doc["rows"]:
            if not r["approved"] or r.get("status") in ("rejected", "superseded"):
                continue
            key = scope(doc["bank"], r)
            if only and key != only:
                continue
            if kind is None:
                kind = source_type(doc)
                if not kind:
                    break
            if warnings and not checked:
                warning = observations.document_warning(state, doc)
                checked = True
            fact = dict(
                r,
                bank=doc["bank"],
                doc=doc["id"],
                observed=doc["date"],
                source=doc.get("url", ""),
                sourceType=kind,
                digest=doc.get("hash", ""),
            )
            if warning:
                fact["warning"] = warning
            # Storage order matters only for successive corrections to the same manual upload.
            if kind == "upload":
                fact["_order"] = order
                fact["_series"] = doc.get("key", doc["id"])
            grouped[key].append(fact)
    return grouped


def effective(row):
    return row.get("start") or row["observed"][:10]


def cite(r):
    return {
        k: r[k]
        for k in (
            "id",
            "bank",
            "service",
            "plan",
            "variant",
            "region",
            "segment",
            "source",
            "sourceType",
            "doc",
            "loc",
            "quote",
            "cell",
            "cellText",
            "amount",
            "unit",
            "start",
            "end",
            "digest",
            "exception",
            "limit",
            "limitUnit",
            "tiers",
            "footnotes",
            "observed",
        )
        if k in r
    }


def stable(r):
    return (
        r["source"],
        r.get("digest", ""),
        r.get("loc", ""),
        r.get("cell", ""),
        r["id"],
    )


def current(facts, day):
    """Restrict each tier to its latest effective edition before checking expiry.

    A superseded open-ended price cannot come back after a dated successor ends.
    Identically dated official texts are peers, independent of retrieval order.
    """
    levels = defaultdict(list)
    for r in facts:
        if effective(r) <= day:
            levels[r["sourceType"]].append(r)
    for kind in sorted(levels, key=KIND.get, reverse=True):
        rows = levels[kind]
        start = max((bool(r.get("start")), effective(r)) for r in rows)
        same = [
            r
            for r in rows
            if (bool(r.get("start")), effective(r)) == start
            and (not r.get("end") or day <= r["end"])
        ]
        if kind == "upload":
            latest = {}
            for r in sorted(same, key=lambda x: x["_order"]):
                latest[r["_series"]] = r
            same = list(latest.values())
        if same:
            yield sorted(same, key=stable)


def decide(facts, day, decisions=None):
    levels = list(current(facts, day))
    if not levels:
        return None, None
    top = levels[0]
    best = top[0]
    ruling = None
    if len(top) > 1 and len({(fp.rule(f), f.get("end")) for f in top}) > 1:
        question = fp.digest(
            [
                "conflict-v1",
                scope(best["bank"], best),
                effective(best),
                sorted(
                    (r["digest"], r["source"], fp.rule(r), r.get("end") or "")
                    for r in top
                ),
            ]
        )
        ruling = (decisions or {}).get(question)
        choice = next((r for r in top if ruling and r["id"] == ruling.get("row")), None)
        if not choice:
            return None, dict(
                id=question,
                kind="conflict",
                category=best.get("category", ""),
                bank=best["bank"],
                service=best["service"],
                plan=best.get("plan", ""),
                region=best.get("region", ""),
                segment=best.get("segment", ""),
                start=best.get("start", ""),
                variant=best.get("variant", ""),
                reason="У действующих источников одного приоритета расходятся условия",
                options=[cite(r) for r in top],
            )
        best = choice
    row = {k: v for k, v in best.items() if not k.startswith("_")}
    if ruling:
        row["ruling"] = ruling
    lower = [
        cite(r) for level in levels[1:] for r in level if fp.rule(r) != fp.rule(row)
    ]
    if lower:
        row["alternatives"] = lower
        row["selectionReason"] = (
            "Действующий тарифный сборник имеет приоритет"
            if best["sourceType"] == "book"
            else "Использовано подтверждённое условие с тарифной страницы банка"
        )
    return row, None


def view(state, day, region="", segment=""):
    rows, conflicts = [], []
    for _key, facts in sorted(groups(state, warnings=True).items()):
        row, conflict = decide(facts, day, state.get("rulings"))
        if row:
            rows.append(row)
        if conflict:
            conflicts.append(conflict)
    return regions.select(state, rows, conflicts, day, region, segment)


def transition(old, row, day):
    kind = terms.event(old, row)
    if not kind:
        return None
    key = scope(row["bank"], row)
    timestamp = max(
        old.get("verified") or old["observed"], row.get("verified") or row["observed"]
    )
    edits = progressive_changes.changes(old, row)
    return dict(
        row,
        **({"bandChanges": edits} if edits else {}),
        eventKey=fp.digest(["transition-v1", key, day, fp.rule(old), fp.rule(row)]),
        date=timestamp,
        start=day,
        before=old["amount"],
        beforeRules={k: old.get(k) for k in (*terms.RULES, "note")},
        previous=old["doc"],
        previousRow=old["id"],
        beforeQuote=old.get("quote", ""),
        beforeRegion=old.get("region", ""),
        beforeVariant=old.get("variant"),
        beforeLoc=old.get("loc", ""),
        kind=kind,
    )


def refresh_history(s, bank, row, *, prior_upload=None):
    """Recompute only this series. Ingesting a late book retracts provisional page deltas."""
    key = scope(bank, row)
    all_facts = groups(s)
    affected = [key]
    if row.get("region") == regions.NATIONAL:
        affected.extend(
            k
            for k, vs in all_facts.items()
            if k != key
            and k[0] == bank
            and vs[0].get("region")
            and scope(bank, dict(vs[0], region=regions.NATIONAL)) == key
        )
    changes = []
    for affected_key in affected:
        facts = all_facts.get(affected_key, [])
        if not facts:
            continue
        country = scope(bank, dict(facts[0], region=regions.NATIONAL))
        base = (
            all_facts.get(country, [])
            if facts[0].get("region") and affected_key != country
            else []
        )
        changes.extend(refresh_one(s, affected_key, facts, base, row, prior_upload))
    return changes


def refresh_one(s, key, facts, base, row, prior_upload):
    boundaries = {effective(x) for x in facts}
    for x in facts:
        if x.get("end") and x["end"] < "9999-12-31":
            boundaries.add(
                (date.fromisoformat(x["end"]) + timedelta(days=1)).isoformat()
            )
    rest = [
        x for x in s["history"] if scope(x["bank"], x) != key or x.get("correction")
    ]
    changes = []
    previous = None
    for day in sorted(boundaries):
        chosen, conflict = decide(facts, day, s.get("rulings"))
        if chosen and previous is None and base and day > "0001-01-01":
            yesterday = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
            # The first city exception changes only that city's previous national rate.
            if not decide(facts, yesterday, s.get("rulings"))[1]:
                previous = decide(base, yesterday, s.get("rulings"))[0]
        elif previous and not chosen and not conflict and base:
            fallback = decide(base, day, s.get("rulings"))[0]
            if fallback and (
                item := transition(
                    previous, dict(fallback, region=previous["region"]), day
                )
            ):
                changes.append(dict(item, sourceRegion=regions.NATIONAL))
        if chosen and previous and chosen["id"] != previous["id"]:
            if item := transition(previous, chosen, day):
                changes.append(item)
        if (
            prior_upload
            and effective(prior_upload) == day
            and chosen
            and chosen["id"] == row["id"]
            and chosen["sourceType"] == "upload"
        ):
            if item := transition(prior_upload, chosen, day):
                changes.append(dict(item, correction=True))
        previous = chosen
    s["history"] = sorted(
        rest + changes,
        key=lambda x: (x["date"], x.get("start") or "", x.get("eventKey", "")),
        reverse=True,
    )
    return changes


# Product default for attention only. It never decides whether a value is true.
ATTENTION_RATIO = Decimal("0.30")


def noteworthy(before, after):
    if before is None or after is None or before == after:
        return False
    a, b = Decimal(str(before)), Decimal(str(after))
    return not a or abs(b - a) >= abs(a) * ATTENTION_RATIO


def portrait_impact(change):
    """Illustration for a single unconstrained service, never a package price estimate."""
    from .profiles import presets

    if change.get("variant") != "Стандарт" or change.get("service") != "person":
        return []
    old = dict(change, amount=change["before"], **change["beforeRules"])
    examples = []
    for preset in presets():
        profile = preset["profile"]
        if (
            change.get("segment") not in (profile["segment"], "Все")
            or not profile["person"]
        ):
            continue
        volume = Decimal(profile["person"])
        before = terms.charge_for(old, volume)
        after = terms.charge_for(change, volume)
        if before is not None and after is not None:
            examples.append(
                dict(
                    id=preset["id"],
                    segment=profile["segment"],
                    volume=int(volume),
                    before=before,
                    after=after,
                    delta=str(Decimal(after) - Decimal(before)),
                )
            )
    return examples


def notify(s, changes):
    """Derive alerts from resolved transitions. Withdraw a superseded provisional alert."""
    pending = s.get("notifications", [])
    retained = {item["eventKey"] for item in s["history"] if item.get("eventKey")}
    notes = [
        n
        for n in pending
        if n.get("kind") != "tariff.anomaly" or n["event"] in retained
    ]
    index = {n.get("id"): n for n in notes}
    for change in changes:
        bands = change.get("bandChanges", [])
        if not noteworthy(change["before"], change["amount"]) and not any(
            noteworthy(band["before"], band["after"]) for band in bands
        ):
            continue
        change["attention"] = True
        if examples := portrait_impact(change):
            change["examples"] = examples
        change["impact"] = (
            "Для оценки влияния на место банка нужны сопоставимые условия других банков и данные по операциям выбранного портрета."
        )
        summary = (
            progressive_changes.describe(bands)
            if bands
            else f"{change['before']} → {change['amount']} {change.get('unit', '')}"
        )
        if bands:
            change["impact"] = (
                "Ставка действует только на часть суммы в своём диапазоне. Проверьте объём переводов с начала месяца."
            )
        ident = "rate:" + change["eventKey"]
        note = dict(
            id=ident,
            event=change["eventKey"],
            scope="system",
            kind="tariff.anomaly",
            title="Резкое изменение тарифа",
            date=change["date"],
            bank=change["bank"],
            plan=change["plan"],
            region=change.get("region"),
            segment=change.get("segment"),
            start=change["start"],
            doc=change["doc"],
            row=change["id"],
            source=change.get("source"),
            loc=change.get("loc"),
            body=f"{change['plan']} · {summary} · с {change['start']}",
        )
        if ident in index:
            index[ident].update(note)
        else:
            notes.insert(0, note)
            index[ident] = note
    if pending or notes:
        s["notifications"] = notes
