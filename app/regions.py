"""Geographic scope comes from a bank label, explicit header or verified selection."""

import re
from collections import defaultdict
from itertools import chain
from urllib.parse import urldefrag

from . import fingerprints as fp
from . import territories
from .sources import placement_only

NATIONAL = "Россия"
COMMON = (
    "Москва|Санкт-Петербург|Новосибирск|Казань|Екатеринбург|Нижний Новгород|Самара|Краснодар|Пермь|"
    "Омск|Ростов-на-Дону|Воронеж|Волгоград|Уфа|Красноярск|Челябинск|Калининград|Псков|Тюмень|"
    "Владивосток|Хабаровск|Сочи|Иркутск|Ярославль|Тула|Белгород|Рязань|Чебоксары|Саратов|Архангельск"
).split("|")
# These labels help select an explicit registration zone only. A known name
# by itself never turns an undated or unscoped tariff into a local price.
REGISTRATION = tuple(sorted(set(COMMON).union(territories.LABELS)))
NAMES = {name.casefold(): name for name in REGISTRATION}
NAMES.update(territories.ALIASES)
NAMES.update(
    {
        k: NATIONAL
        for k in (
            "рф",
            "вся россия",
            "российская федерация",
            "по всей россии",
            "все регионы",
            "россия",
            "все регионы рф",
        )
    }
)
NAMES.update({"спб": "Санкт-Петербург", "москва г.": "Москва"})
LOC = re.compile(r"(?:г(?:ород)?[. ]+|гор[.] )", re.I)
EXPLICIT = re.compile(
    r"^(территория действия|регион(?:ы| действия)?|город(?:а)?|тарифная зона(?: [а-яa-z0-9-]{1,6})?)\s*[:|—–-]\s*(.+)",
    re.I,
)
HEADING = re.compile(r"^тариф(?:ы|ный сборник)\s*(?:[:—–-]\s*)?(.+)$", re.I)
ADMIN = re.compile(r"\b(?:область|обл\.|край|республика|автономн\w+ округ|ао)\b", re.I)
UNSAFE = re.compile(
    r"кроме|исключ|только при|за предел|если|по договор|банка|офис|пакет|для (?:ип|юл|юридич)|действу|другие|прочие|без регион|отделени|не указан|все остальны",
    re.I,
)


def canonical(value):
    value = " ".join((value or "").replace("\u00a0", " ").split()).strip(" ;,")
    value = LOC.sub("", value, count=1) if LOC.match(value) else value
    return NAMES.get(value.casefold(), value)


def declaration(text, *, heading=False):
    """No inference from addresses, file names, URLs or unlabelled marketing copy."""
    clean = " ".join(text.strip().split())
    match = EXPLICIT.fullmatch(clean)
    if not match and heading and (m := HEADING.fullmatch(clean)):
        tail = m[1]
        match = EXPLICIT.fullmatch(tail)
        if not match and (
            canonical(tail).casefold() in NAMES or LOC.match(tail) or ADMIN.search(tail)
        ):
            match = EXPLICIT.fullmatch("Регион: " + tail)
    if not match or len(clean) > 380 or UNSAFE.search(clean):
        return []
    raw = re.split(r"\s*(?:[,;|/]|\s+и\s+)\s*", match[2])
    places = []
    for part in raw:
        name = canonical(part)
        if not re.fullmatch(r"[А-ЯЁ][а-яёА-ЯЁ. -]{1,74}", name):
            return []
        if name not in places:
            places.append(name)
    if NATIONAL in places and len(places) > 1:
        return []
    return places


def expand(row, area_headers, profile):
    """Split one explicit tariff zone without guessing the applicability of multiple headings."""
    selected = canonical((profile or {}).get("region"))
    row_area = canonical(row.get("region"))
    if row_area:
        row["region"] = row_area
    if selected:
        row["region"] = selected
        row["regionSource"] = "selection"
        if (
            row_area
            and row_area not in (NATIONAL, selected)
            and selected not in declaration("Регион: " + row_area)
        ):
            row["needsContext"] = "Регион документа расходится с выбранной территорией"
        return [row]
    if not area_headers or (
        row_area and row_area not in {canonical(x[0]) for x in area_headers}
    ):
        return [row]
    choices = [declaration(x[2]) for x in area_headers]
    if not all(choices) or len({tuple(x) for x in choices}) > 1:
        row.update(
            region="", needsContext="Неясна область действия регионального исключения"
        )
        return [row]
    zone = choices[0]
    _label, where, quote = area_headers[0]
    evidence = dict(field="region", loc=where, quote=quote)
    context = row.get("context", [])
    if evidence not in context:
        row["context"] = [*context, evidence]
    return [dict(row, region=name, regionSource="header", zone=zone) for name in zone]


def slot(r, region, segment):
    return (
        r["bank"],
        r.get("product") or "rko",
        r["service"],
        " ".join(r.get("plan", "").casefold().replace("ё", "е").split()),
        r.get("variant", ""),
        r.get("unit", ""),
        r.get("currency", ""),
        r.get("period", ""),
        "" if region else r.get("region", ""),
        "" if segment else r.get("segment", ""),
    )


def matches_region(r, region):
    if not region or canonical(r.get("region")) in (region, NATIONAL):
        return True
    if r.get("regionSource") == "branch" and r.get("bank") == "uralsib":
        from . import ural_packages

        return bool(
            r.get("approved")
            and r.get("readerRule") == ural_packages.METHOD
            and "branch" in (r.get("proof") or {}).get("checked", [])
            and r.get("region") == ural_packages.OUTSIDE
            and region in COMMON
            and region not in ural_packages.CENTRAL
        )
    # An account's operating city is not automatically the registration
    # district. Apply this rule only as a labelled registration scenario.
    if (
        r.get("regionSource") != "registration"
        or r.get("bank") != "vtb"
        or not r.get("approved")
    ):
        return False
    from . import vtb_packages

    if r.get("readerRule") != vtb_packages.METHOD or "registration" not in (
        r.get("proof") or {}
    ).get("checked", []):
        return False
    if region.casefold() in {x.casefold() for x in vtb_packages.AREA}:
        return r["region"] == vtb_packages.SOUTH
    if region in REGISTRATION:
        return r["region"] == vtb_packages.MAIN
    return False


def same_area(r, region, segment):
    return matches_region(r, region) and (
        not segment or r.get("segment") in (segment, "Все")
    )


def issues(state, day, region, segment):
    """A known local exception under review blocks a national substitute for this plan."""
    blocked = set()
    failed = {}
    if not region or region == NATIONAL:
        return blocked, failed
    for d in state["docs"]:
        if (
            not d.get("active")
            or d.get("referenceOnly")
            or placement_only(d)
            or d.get("duplicateOf")
        ):
            continue
        for r in d["rows"]:
            if (
                r.get("approved")
                or r.get("status") in ("rejected", "superseded")
                or not r.get("plan")
                or canonical(r.get("region")) != region
            ):
                continue
            if segment and r.get("segment") and r["segment"] not in ("Все", segment):
                continue
            if (r.get("start") or d["date"][:10]) <= day and (
                not r.get("end") or r["end"] >= day
            ):
                blocked.add(slot(dict(r, bank=d["bank"]), region, segment))
    verified = {
        (d["bank"], urldefrag(d.get("url", "")).url)
        for d in state["docs"]
        if not d.get("referenceOnly")
        and not placement_only(d)
        and any(
            r.get("approved")
            and r.get("region") == region
            and (not segment or r.get("segment") in ("Все", segment))
            for r in d["rows"]
        )
    }
    seen = set()
    for check in chain(
        (dict(item, key=bank) for bank, item in state.get("checks", {}).items()),
        reversed(state.get("check_history", [])),
    ):
        bank = check.get("key")
        if (check.get("date") or "")[:10] > day:
            continue
        for attempt in check.get("attempts", []):
            if (
                attempt.get("channel") != "tariffs"
                or canonical(attempt.get("region")) != region
            ):
                continue
            if (
                segment
                and attempt.get("segment")
                and attempt["segment"] not in ("Все", segment)
            ):
                continue
            key = (bank, attempt.get("url"), attempt.get("segment"))
            if key in seen or attempt["state"] == "deferred":
                continue
            seen.add(key)
            if attempt["state"] in ("error", "parse_error"):
                failed.setdefault(bank, attempt)
            elif (
                attempt["state"] == "ok"
                and (bank, urldefrag(attempt["url"]).url) not in verified
            ):
                # A recovered download alone cannot prove that no exception exists.
                failed.setdefault(
                    bank,
                    dict(
                        attempt,
                        state="unconfirmed",
                        reason="Региональный источник получен. Применимость условий ещё не подтверждена.",
                    ),
                )
    return blocked, failed


def select(state, rows, conflicts, day, region="", segment=""):
    region = canonical(region)
    if not region and not segment:
        return rows, conflicts
    blocked, failed = issues(state, day, region, segment)
    ranked = defaultdict(list)
    for kind, items in [("row", rows), ("conflict", conflicts)]:
        for item in items:
            r = item if kind == "row" else item["options"][0]
            if not same_area(r, region, segment):
                continue
            key = slot(r, region, segment)
            score = (
                int(bool(region and r.get("region") == region)),
                int(bool(segment and r.get("segment") == segment)),
            )
            ranked[key].append((score, kind, item))
    result = []
    gaps = []
    for key, choices in ranked.items():
        best = max(pair[0] for pair in choices)
        for score, kind, row in choices:
            if score != best:
                continue
            if kind == "conflict":
                gaps.append(row)
                continue
            attempt = failed.get(row["bank"])
            if region and row.get("region") != region and (attempt or key in blocked):
                gaps.append(
                    dict(
                        id=fp.digest(["missing-area", key, region]),
                        kind="area",
                        category=row.get("category", ""),
                        bank=row["bank"],
                        service=row["service"],
                        plan=row["plan"],
                        segment=row.get("segment", ""),
                        region=region,
                        reason="Местные условия не подтверждены. Общая ставка исключена из сравнения.",
                        source=attempt.get("url") if attempt else None,
                    )
                )
                continue
            if region:
                row = dict(
                    row,
                    requestedRegion=region,
                    geographicRule=row["regionSource"]
                    if row.get("regionSource") in ("registration", "branch")
                    else "national"
                    if row["region"] == NATIONAL
                    else "local",
                )
                if attempt and not row.get("warning"):
                    row["warning"] = dict(
                        status=attempt["state"],
                        attemptedAt=attempt.get("at"),
                        observed=row["observed"],
                        reason=attempt.get("reason")
                        or "Не удалось проверить местные условия",
                    )
            result.append(row)
    return result, gaps


def zones(rows):
    """Group equal regional prices, keeping every citation and the underlying geography."""
    grouped = {}
    for r in rows:
        if not r.get("region"):
            continue
        key = (*slot(r, True, False), fp.rule(r), r.get("start", ""), r.get("end", ""))
        group = grouped.setdefault(
            key,
            dict(
                bank=r["bank"],
                plan=r.get("plan", ""),
                service=r["service"],
                segment=r.get("segment", ""),
                variant=r.get("variant"),
                amount=r.get("amount"),
                unit=r.get("unit"),
                start=r.get("start"),
                end=r.get("end"),
                regions=[],
                sources=[],
            ),
        )
        group["regions"].append(r["region"])
        group["sources"].append(
            dict(
                region=r["region"],
                id=r["id"],
                doc=r["doc"],
                loc=r.get("loc"),
                url=r.get("source"),
                warning=r.get("warning"),
            )
        )
    return list(grouped.values())


def _common_words():
    words = {
        word.casefold(): name
        for name in sorted(
            set(REGISTRATION).union(territories.CITIES, territories.RAIF)
        )
        for word in territories.forms(name)
    }
    words.update(territories.ALIASES)
    words.update(territories.MENTIONS)
    for alias, target in tuple(words.items()):
        words.setdefault(alias.replace("ё", "е"), target)
    words.update({"щёлково": "Щелково", "щёлкове": "Щелково", "щёлкова": "Щелково"})
    return words


def _matcher(words):
    return re.compile(
        r"(?<!\w)(?:"
        + "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
        + r")(?!\w)",
        re.I,
    )


_WORDS = _common_words()
_MATCH = _matcher(_WORDS)


# Share the exact span with the bank filter. Another bank's name followed
# by a city (e.g. «Т-Банк Санкт-Петербург») has no second bank in it.
BSPB_NAME = (
    r"(?<![\w-])(?<!\bт )(?<!\bвб )(?<!\bфора )(?<!\bальфа )"
    r"(?:банк(?:а|е|у|ом)?|пао)\s+[«\"“„]?санкт[- ]петербург(?!\w)"
)


def question_areas(text, state):
    # A bank name is not a request for the city's rates.
    query = re.sub(
        BSPB_NAME,
        " ",
        text.casefold().replace("‑", "-").replace("–", "-"),
        flags=re.I,
    )
    # Keep the clock zone separate from the region in a spoken assignment.
    # Only strip the city when it directly qualifies an actual time.
    query = re.sub(
        r"(?<![\d.])(?:[01]?\d|2[0-3]):[0-5]\d\s+по\s+москве\b"
        r"|\b(?:в|к)\s+(?:[01]?\d|2[0-3])(?:\s*час\w*(?:\s+[0-5]?\d\s*мин\w*)?)?"
        r"(?:\s+(?:утра|вечера))?\s+по\s+москве\b",
        " ",
        query,
    )
    found = set()
    for m in _MATCH.finditer(query):
        place = _WORDS[m[0].casefold()]
        if place in {
            "Видное",
            "Удельная",
            "Железнодорожный",
            "Юбилейный",
        } and not re.search(
            r"(?:\b(?:в|из|для|по|город|посёлок|поселок|регион)\s+|\bг\.\s*)$",
            query[: m.start()],
        ):
            continue
        found.add(place)
    if re.search(
        r"\b(?:по (?:всей )?россии|вся россия|всех регионах|все регионы|по (?:всей )?рф)\b",
        query,
    ):
        found.add(NATIONAL)
    seen = set()
    for doc in state.get("docs", ()):
        for row in doc.get("rows", ()):
            area = canonical(row.get("region"))
            if not area or area in seen or len(area) > 90:
                continue
            seen.add(area)
            if area in REGISTRATION or area == NATIONAL:
                continue
            if _matcher(territories.forms(area)).search(query):
                found.add(area)
    return found


def question_area(text, state):
    found = question_areas(text, state)
    return next(iter(found)) if len(found) == 1 else ""


def group_events(items):
    """Compact equal transitions only at presentation time, retaining all geographic evidence."""
    result = []
    groups = {}
    for item in items:
        if not (item.get("eventKey") and item.get("region") and item.get("digest")):
            result.append(item)
            continue
        key = fp.digest(
            [
                slot(item, True, False),
                item.get("product"),
                item["digest"],
                item.get("loc"),
                item.get("cell"),
                item.get("start"),
                item.get("end"),
                item.get("before"),
                item.get("beforeRules"),
                item.get("bandChanges"),
                item.get("beforeQuote"),
                item.get("beforeLoc"),
                fp.rule(item),
                item.get("kind"),
                item.get("type"),
                item.get("correction"),
            ]
        )
        source = dict(
            region=item["region"],
            doc=item["doc"],
            row=item.get("id"),
            previous=item.get("previous"),
            beforeLoc=item.get("beforeLoc"),
            loc=item.get("loc"),
            date=item.get("date"),
            eventKey=item["eventKey"],
        )
        if key not in groups:
            groups[key] = dict(item, areas=[source])
            result.append(groups[key])
        else:
            groups[key]["areas"].append(source)
    return result
