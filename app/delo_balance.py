"""Business branch only. A handbook's as-of date is not an effective date."""

import hashlib
import re
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import unquote

from . import source_map, terms
from .placement_terms import Offer, normalized, required
from .savings import Rules, Scale, Tier

LAYOUT = {
    174: "13ebf5684d9f428803e87c3c1c4e5337326cc481da420cfa98388d941935c8f2",
    187: "fe11b0f4c36142cfb44fd6b0e0654a700a4988c8680618b2957ec7fe6bf39084",
    188: "f629619969da994d7785ddb4a20743fb1a29f834a6a3483a176839262039fd4b",
    271: "960a8511060c3a75ddaf5254b4262969112dee10669822904ae7c1e75a0e6104",
}
RATE = re.compile(r"(\d+,\d)\s*%")
PACKAGES = ("ДелоЛайт", "ДелоПро", "ДелоУльтра")
CEILINGS = ("999999.99", "9999999.99", "49999999.99", None)
LABELS = (
    "до 999 999,99 рублей",
    "от 1 000 000,00 до 9 999 999,99 рублей",
    "от 10 000 000,00 до 49 999 999,99 рублей",
    "свыше 50 000 000,00 рублей",
)


def digest(text):
    return hashlib.sha256(RATE.sub("%", normalized(text)).encode()).hexdigest()


# The dated link on the first page of the December book points at the
# published January handbook. A publication timestamp alone is insufficient.
ANNOUNCED = "fd56145514dc39efd37e394e610c382de1e4dfd108813d2885b3db77a76a5d53"
JANUARY = "f79ec4d4a67b18e929262228478972e0433f2581495a5d7af83bcf089c628730"
START = date(2027, 1, 1)
TRANSITION = "Тарифный справочник с 01.01.2027 по ссылке"
JANUARY_LAYOUT = {
    175: "7bb0af9b9d29211f93e98170c04ac16574e239f88f277e69265a1c95ff478a79",
    188: "84c16fd848880b87d3d89e95c68b52845498b5d8feaeab2325abad2de21c8820",
    189: "841ede5dd07ccecb1ae0c907c62a9773589f21836110b28b84247f2db361fd78",
    272: "960a8511060c3a75ddaf5254b4262969112dee10669822904ae7c1e75a0e6104",
}


def original(m, link, expected, *, root=None):
    from . import fingerprints, store
    from .documents import MAX_BYTES

    root = root if root is not None else store.ROOT
    doc = m.item
    if (
        doc.get("hash") != expected
        or m.bank != "delo"
        or m.kind != "book"
        or doc.get("kind") != "pdf"
        or unquote(m.url) != unquote(link)
        or unquote(doc.get("url", "")) != unquote(link)
        or doc.get("sensitive")
        or doc.get("removed")
        or doc.get("clipped")
        or any((doc.get("profile") or doc).get(k) for k in ("region", "segment"))
        or any(r.get("status") == "rejected" for r in doc.get("rows", ()))
        or not re.fullmatch(
            expected + r"(?:\.[0-9a-f]{64})?", doc.get("textKey", expected) or ""
        )
    ):
        return False
    path = root / "files" / (expected + ".pdf")
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return False
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                return False
        return fingerprints.matches_manifest(root, doc, m.blocks)
    except (OSError, KeyError, TypeError, ValueError):
        return False


def announcement(m, *, root=None):
    if (
        not original(m, source_map.DELO_REFERENCE, ANNOUNCED, root=root)
        or m.blocks.get("Стр. 1", "").splitlines().count(TRANSITION) != 1
    ):
        raise ValueError("Не подтверждена ссылка на следующий справочник")
    return m.evidence("Стр. 1", TRANSITION)


def series(materials, *, root=None):
    """Keep the December and January basis separate, even on a failed reload."""
    offers = []
    issues = []
    current = []
    future = []
    for m in materials:
        if m.url == source_map.DELO_JANUARY:
            if m.item["active"]:
                future.append(m)
            continue
        try:
            batch = list(read(m, root=root))
            if m.item["active"]:
                current.append(m)
            offers.extend(batch)
        except (ValueError, KeyError, ArithmeticError):
            issues.append(m)
    if len(current) != 1 or current[0].item.get("hash") != ANNOUNCED:
        return offers, issues + future
    parent = current[0]
    try:
        proof = announcement(parent, root=root)
    except (ValueError, KeyError):
        return offers, issues + [parent, *future]
    # After a new handbook takes effect an old, superseded copy cannot
    # silently reappear, even if the replacement file failed to download.
    offers = [
        replace(o, end=START - timedelta(days=1), proof=o.proof + (proof,))
        if o.edition_as_of < START
        else o
        for o in offers
    ]
    if len(future) == 1:
        try:
            child = list(read(future[0], parent=parent, root=root))
            return [*offers, *child], issues
        except (ValueError, KeyError, ArithmeticError):
            pass
    return offers, issues + future


def read(m, *, parent=None, root=None):
    upcoming = parent is not None
    offset = int(upcoming)
    layout = JANUARY_LAYOUT if upcoming else LAYOUT
    expected = source_map.DELO_JANUARY if upcoming else source_map.DELO_REFERENCE
    if upcoming and not original(m, expected, JANUARY, root=root):
        raise ValueError("Нужно проверить январский оригинал")
    if (
        m.bank != "delo"
        or m.kind != "book"
        or "savings" not in m.topics
        or unquote(m.url) != unquote(expected)
        or any(
            digest(m.blocks.get(f"Стр. {n}", "")) != expected
            for n, expected in layout.items()
        )
        or any(v.get("status") == "read" for v in (m.item.get("ocr") or {}).values())
    ):
        raise ValueError("Требуется проверка области действия, таблицы и сносок")
    edition = required(m, r"по состоянию на \d{1,2} [а-я]+ 20\d\d")
    observed = date.fromisoformat(
        terms.parse_day(edition["quote"].removeprefix("по состоянию на "))
    )
    if upcoming and observed != START:
        raise ValueError("Не совпала дата январского среза")
    plans = required(m, " ".join(PACKAGES), 271 + offset)
    scope = required(
        m,
        r"17\. Тарифный справочник филиала «Дело»[\s\S]{1,440}?09» марта 2026 года \(включительно\)",
        174 + offset,
    )
    exception = required(
        m, r"С 04\.09\.2023 для клиентов,[\s\S]{1,500}?Приложению № 9", 174 + offset
    )
    section = required(m, r"17\.1\.2\. Тарифные планы .+", 187 + offset)
    note = required(
        m,
        r"Начисление процентов по Накопительному счету тарифицируется согласно Приложения №12 .+",
        188 + offset,
    )
    close = required(
        m,
        r"1 Проценты начисляются на фактический остаток[\s\S]{1,300}?не выплачиваются\.",
        271 + offset,
    )
    contract = required(
        m,
        r"Процентная ставка, начисляемая на остаток денежных средств на счете,[\s\S]{1,640}?месяцем открытия Накопительного счета\.",
        271 + offset,
    )
    account = required(
        m, r"Накопительный счет – дополнительный[\s\S]{1,600}?«LAB_Front»", 271 + offset
    )
    table = required(
        m,
        r"⎯ до 999 999,99 рублей[\s\S]{1,520}?⎯ свыше 50 000 000,00 рублей [^\n]+",
        271 + offset,
    )
    lines = [v for v in table["quote"].splitlines() if v.startswith("⎯")]
    if len(lines) != 4:
        raise ValueError("Неполная тарифная шкала")
    grid = []
    for label, line in zip(LABELS, lines, strict=True):
        if not line.startswith("⎯ " + label + " "):
            raise ValueError("Изменилась граница")
        numbers = tuple(Decimal(x.replace(",", ".")) for x in RATE.findall(line))
        if len(numbers) != 3:
            raise ValueError("Изменилось количество тарифов")
        grid.append(numbers)
    proof = (
        table,
        plans,
        account,
        scope,
        exception,
        section,
        note,
        close,
        contract,
        edition,
    )
    if upcoming:
        proof = proof + (announcement(parent, root=root),)
    for column, title in enumerate(PACKAGES):
        tiers = tuple(
            Tier(until=cap, rate=values[column])
            for cap, values in zip(CEILINGS, grid, strict=True)
        )
        yield Offer(
            f"delo-balance-{column + 1}",
            "delo",
            f"Накопительный счёт · {title}",
            Rules(
                product="savings",
                base=Scale(tiers=tiers),
                method="opening",
                payment="monthly",
                forfeit_closing_month=True,
                uncertain_bounds=(Decimal("50000000"),),
            ),
            START if upcoming else None,
            None,
            proof,
            "Для клиентов филиала «Дело» с договором до 09.03.2026 включительно. Условия партнёрского подключения проверяются отдельно. Ставка зависит от пакета при открытии счёта. При одновременной смене пакета действует новый.",
            (m, parent) if upcoming else (m,),
            "Проценты на входящий остаток, выплата в течение пяти рабочих дней следующего месяца. В конце сценария счёт закрывается. За весь месяц закрытия проценты не начисляются. Оценка без капитализации, 365 или 366 дней в году. Для ровно 50 млн ₽ ставка не определена.",
            conditional=True,
            edition_as_of=observed,
            variant=dict(packages=[title]),
        )
