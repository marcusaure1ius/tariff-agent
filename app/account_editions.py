"""Alerts for two separately published business account handbooks.

A newly applicable schedule need not change the bytes at a URL. Compare two
complete editions in a single visit, then require a fresh visit for activation.
"""

import re
from datetime import timedelta
from decimal import Decimal

from . import (
    db,
    delo_balance,
    observations,
    placement_data,
    psb_balance,
    source_map,
    store,
)
from .balance_inputs import percent
from .fingerprints import digest
from .reference_fees import current_receipt

KIND = "savings.edition"
PAIRS = {
    "psb": (source_map.PSB_DECEMBER, source_map.PSB_JANUARY),
    "delo": (source_map.DELO_REFERENCE, source_map.DELO_JANUARY),
}
START = {
    "psb": psb_balance.EDITIONS[source_map.PSB_JANUARY].effective,
    "delo": delo_balance.START,
}
PRODUCT = {"psb": "«Деньги в деле»", "delo": "Филиал «Дело»"}
BANDS = {
    "psb": (
        "Меньше 10 тыс. ₽",
        "Больше 10 тыс. и меньше 1,5 млн ₽",
        "Больше 1,5 млн и меньше 10 млн ₽",
        "Свыше 10 млн ₽",
    ),
    "delo": (
        "До 999 999,99 ₽",
        "От 1 млн до 9 999 999,99 ₽",
        "От 10 млн до 49 999 999,99 ₽",
        "Свыше 50 млн ₽",
    ),
}
GROUPS = {
    "psb": (
        "Первые 60 дней · новые счета",
        "Первые 60 дней · открыты с 28.12.2026 по 10.01.2027",
        "Первые 60 дней · открыты до 28.12.2026",
        "С 61-го дня · все даты открытия",
    ),
    "delo": delo_balance.PACKAGES,
}
SCOPE = {
    "psb": (
        "Показаны базовые годовые ставки без надбавок. В первой группе сравниваем открытие до и после смены редакции. "
        "Для остатков ровно 10 тыс., 1,5 млн и 10 млн ₽ нужно уточнить границы."
    ),
    "delo": (
        "Сопоставлены годовые ставки по приложению 12 для договоров по 09.03.2026 включительно. "
        "Остаток ровно 50 млн ₽ и партнёрские подключения требуют отдельной проверки."
    ),
}


def require(condition):
    if not condition:
        raise ValueError("Нужно проверить редакции накопительного счёта")


def comparison_psb(books, check):
    a, b = PAIRS["psb"]
    old = psb_balance.read(books[a], a, check)
    new = psb_balance.read(books[b], b, check)
    require(old and new)
    proof = [*old[1], *new[1]]
    old, new = old[0], new[0]
    # The approved layout includes all column headings and both sets of band
    # labels. Compare continuing accounts separately from newly opened ones.
    require(len(old["cohorts"]) == 2 and len(new["cohorts"]) == 3)
    groups = [[], [], [], []]
    for x, y in zip(old["rows"], new["rows"], strict=True):
        require(x["band"] == y["band"])
        groups[0].append([x["first"][-1], y["first"][-1]])
        groups[1].append([x["first"][1], y["first"][1]])
        groups[2].append([x["first"][0], y["first"][0]])
        groups[3].append([x["later"], y["later"]])
    return groups, proof


def comparison_delo(books):
    offers, issues = delo_balance.series(list(books.values()))
    require(not issues and len(offers) == 6)
    result = []
    proof = []
    for plan in delo_balance.PACKAGES:
        candidates = [o for o in offers if o.variant["packages"] == [plan]]
        (old,) = [
            o for o in candidates if o.end == delo_balance.START - timedelta(days=1)
        ]
        (new,) = [o for o in candidates if o.start == delo_balance.START]
        require(old.edition_as_of < new.start and new.edition_as_of == new.start)
        if proof:
            require(proof == [*old.proof, *new.proof])
        else:
            proof = [*old.proof, *new.proof]
        pairs = []
        for a, b in zip(old.rules.base.tiers, new.rules.base.tiers, strict=True):
            require(a.until == b.until)
            pairs.append([str(a.rate), str(b.rate)])
        result.append(pairs)
    # All three packages are columns of the same two tables.
    return result, proof


def read_pair(bank, check, docs, at):
    return pair_evidence(bank, check, docs, at)[0]


def pair_evidence(bank, check, docs, at):
    """Retain the exact fragments for chat without expanding stored alerts."""
    urls = PAIRS[bank]
    evidence = placement_data.prepare(
        dict(checks={bank: check}, docs=list(docs)), banks=[bank], product="savings"
    )
    manifest = placement_data.file_manifest(check)
    books = {}
    for m in evidence.files:
        if m.url not in urls or m.bank != bank or not m.item.get("active"):
            continue
        require(m.kind == "book" and m.url not in books)
        require(
            m.item["active"] is True and re.fullmatch("[0-9a-f]{64}", m.item["hash"])
        )
        require(
            re.fullmatch(
                m.item["hash"] + r"(?:\.[0-9a-f]{64})?",
                m.item.get("textKey", m.item["hash"]),
            )
        )
        require(
            m.current_at(m.url, at)
            and not m.item.get("clipped")
            and not m.item.get("removed")
        )
        require(not m.item.get("sensitive") and not m.item.get("ocr"))
        receipt = manifest.get((m.url, "", ""))
        require(receipt and receipt.get("observed") and not receipt.get("areaEvidence"))
        observed = observations.instant(receipt["observed"]).astimezone(store.TZ)
        require(
            not check.get("started")
            or observations.instant(check["started"]) <= observed
        )
        require(
            observed <= at
            and (observed.date() >= START[bank]) == (at.date() >= START[bank])
        )
        require(m.attempt.get("kind") == "file")
        if bank == "delo":
            require(current_receipt(m.item, check, m.url))
        books[m.url] = m
    require(set(books) == set(urls))
    materials = [books[u].item for u in urls]
    require(
        len({m["id"] for m in materials}) == 2
        and len({m["hash"] for m in materials}) == 2
    )
    groups, proof = (
        comparison_psb(books, check) if bank == "psb" else comparison_delo(books)
    )
    return dict(
        docs=[m["id"] for m in materials],
        hashes=[m["hash"] for m in materials],
        values=groups,
    ), proof


def render(values, bank):
    require(isinstance(values, list) and len(values) == len(GROUPS[bank]))

    def label(value):
        if value is None:
            require(bank == "psb")
            return "Без начисления"
        require(
            isinstance(value, str)
            and 1 <= len(value) <= 10
            and value.replace(".", "", 1).isascii()
            and value.replace(".", "", 1).isdigit()
        )
        rate = Decimal(value)
        require(0 <= rate <= 100)
        return percent(rate)

    result = []
    for name, column in zip(GROUPS[bank], values, strict=True):
        require(isinstance(column, list) and len(column) == len(BANDS[bank]))
        require(all(isinstance(cell, list) and len(cell) == 2 for cell in column))
        rows = []
        for band, (a, b) in zip(BANDS[bank], column, strict=True):
            old, new = label(a), label(b)
            rows.append(dict(band=band, before=old, after=new, changed=old != new))
        result.append(
            dict(name=name, rows=rows, changed=sum(r["changed"] for r in rows))
        )
    return result


def edition_id(note):
    return "savings:" + digest(
        [
            KIND,
            note["bank"],
            note["start"],
            note["phase"],
            note["date"],
            note["visit"],
            note["basis"],
        ]
    )


def presentation(note):
    """Reconstruct all public labels and links from the fixed source register."""
    bank = note["bank"]
    old_url, new_url = PAIRS[bank]
    when = START[bank]
    phase = note["phase"]
    observed = observations.instant(note["date"]).astimezone(store.TZ)
    require(note["kind"] == KIND and note["scope"] == "system" and note["visit"])
    require(note["id"] == edition_id(note) and note["start"] == when.isoformat())
    require(phase in {"published", "waiting", "effective"})
    require((phase == "published") == (observed.date() < when))
    proof = note["basis"]
    meta = dict(
        phase=phase,
        product="savings",
        effective=when.isoformat(),
        beforeUrl=old_url,
        afterUrl=new_url,
    )
    if phase == "waiting":
        require(not proof)
        return dict(
            title=f"{PRODUCT[bank]} · нужна повторная проверка",
            body=f"При обходе {observed:%d.%m.%Y в %H:%M} МСК не удалось сверить обе редакции на {when:%d.%m.%Y}. Перед расчётом проверьте условия банка.",
            edition=meta,
            partial=True,
        )
    require(len(proof["docs"]) == len(proof["hashes"]) == 2)
    require(len(set(proof["docs"])) == len(set(proof["hashes"])) == 2)
    require(
        all(
            isinstance(h, str)
            and len(h) == 64
            and all(ch in "0123456789abcdef" for ch in h)
            for h in proof["hashes"]
        )
    )
    blocks = render(proof["values"], bank)
    changed = sum(x["changed"] for x in blocks)
    total = sum(len(x["rows"]) for x in blocks)
    if not changed:
        detail = f"Все {total} базовых ставок совпали. Остальные условия требуют отдельной проверки."
    elif bank == "psb":
        first, prior, early, later = blocks
        later_text = (
            f"С 61-го дня различий в ставках — {later['changed']} из 4."
            if later["changed"]
            else "С 61-го дня базовые ставки совпали."
        )
        detail = (
            f"Ставки на первые 60 дней различаются в {first['changed']} из 4 диапазонов для новых счетов "
            f"и в {prior['changed'] + early['changed']} из 8 для ранее открытых. "
            + later_text
        )
    else:
        detail = f"У трёх пакетов различаются {changed} из {total} базовых ставок. Проверьте остаток на начало дня и пакет."
    label = "Опубликована редакция" if phase == "published" else "Сверена редакция"
    return dict(
        title=f"{PRODUCT[bank]} · {label.lower()} с {when:%d.%m.%Y}",
        body=detail,
        partial=False,
        edition=dict(
            meta, groups=blocks, changed=changed, total=total, scope=SCOPE[bank]
        ),
    )


INVALID = (
    ArithmeticError,
    KeyError,
    IndexError,
    OSError,
    TypeError,
    ValueError,
    AttributeError,
)


def project(note):
    try:
        return presentation(note)
    except INVALID:
        return None


def schedule(bank, check, notes, at):
    start = START[bank]
    seen = set()
    for n in notes:
        if n.get("kind") != KIND or n.get("bank") != bank or not project(n):
            continue
        if n["visit"] == check["captureId"] or observations.instant(n["date"]) >= at:
            return ""
        seen.add(n["phase"])
    if "effective" in seen:
        return ""
    if at.date() < start:
        return "" if "published" in seen else "published"
    # No invented historical transitions on a late first import.
    if at.date() > start and not seen:
        return ""
    return "retry" if "waiting" in seen else "effective"


def event(bank, check, notes, docs):
    at = observations.instant(check["date"]).astimezone(store.TZ)
    phase = schedule(bank, check, notes, at)
    if not phase:
        return None
    candidate = dict(
        scope="system",
        kind=KIND,
        bank=bank,
        start=START[bank].isoformat(),
        date=check["date"],
        visit=check["captureId"],
    )
    materials = docs()
    try:
        basis = read_pair(bank, check, materials, at)
    except INVALID:
        if phase != "effective":
            return None
        phase = "waiting"
        basis = None
    if phase == "retry":
        phase = "effective"
    candidate.update(phase=phase, basis=basis)
    candidate["id"] = edition_id(candidate)
    view = presentation(candidate)
    return dict(candidate, title=view["title"], body=view["body"])


def collect(s, bank, check):
    """Called under the collection lock; do not reload or mutate other banks."""
    if bank not in PAIRS or not check.get("captureId"):
        return
    if not any(
        a.get("url") in PAIRS[bank]
        and a.get("channel") == "tariffs"
        and not a.get("region")
        and not a.get("segment")
        and a.get("state") in {"ok", "error", "parse_error"}
        for a in check.get("attempts", ())
        if isinstance(a, dict)
    ):
        return
    if "notifications" not in s and db.url():
        s.update(store.load("notifications"))
    notes = s.get("notifications", [])

    def docs():
        if "docs" in s or not db.url():
            return [
                m
                for m in s.get("docs", [])
                if m.get("bank") == bank
                and m.get("active")
                and (m.get("url") in PAIRS[bank] or m.get("source") in PAIRS[bank])
            ]
        return db.active_publications(bank, PAIRS[bank])

    try:
        previous = s.get("checks", {}).get(bank, {})
        if previous.get("date") and observations.instant(
            previous["date"]
        ) > observations.instant(check["date"]):
            return
        result = event(bank, check, notes, docs)
    except INVALID:
        # A malformed date or unexpected field must not discard the bank check.
        return
    if result:
        s.setdefault("notifications", []).insert(0, result)
