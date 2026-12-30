"""Optional external B2B payments in one reviewed edition of Sber Business Prime."""

import hashlib

from . import observations, store
from .documents import MAX_BYTES
from .sources import SUPPORT

BOOK = "https://www.sberbank.ru/common/img/uploaded/mmb/tariffs/business_prime.pdf"
PRIME = "ca62c7b7ed05b3aeea2557e7b083f9df1739a7ef9b43122a44910bf93374a906"
APPENDIX = "59195355a16b3421264dc27547b208589aa6c06b7e572648ab7c9bbd4c5f58f5"
FIRST = 5
EXCESS = 129
# Page 3, section 2. Each row below is one column pair read from top to bottom.
# Validate original cells independently with python -m qa.sber_limits.
# fmt: off
FEES = (
    0, 100, 170, 230, 300, 360, 420, 480, 540, 600, 660, 710, 770, 830, 880, 930, 990, 1040, 1090, 1140, 1190, 1240, 1290, 1330, 1380, 1430, 1470, 1510, 1560,
    1600, 1640, 1680, 1720, 1760, 1800, 1840, 1880, 1920, 1950, 1990, 2020, 2060, 2090, 2120, 2160, 2190, 2220, 2250, 2280, 2310, 2340, 2370, 2400, 2420, 2450, 2480, 2500, 2530,
    2550, 2570, 2600, 2620, 2640, 2670, 2690, 2710, 2730, 2750, 2770, 2790, 2810, 2820, 2840, 2860, 2880, 2890, 2910, 2930, 2940, 2960, 2970, 2990, 3000, 3010, 3030, 3040, 3050,
    3060, 3080, 3090, 3100, 3110, 3120, 3130, 3140, 3150, 3160, 3170, 3180, 3190, 3200, 3210, 3220, 3230, 3230, 3240, 3250, 3260, 3260, 3270, 3280, 3290, 3290, 3300, 3310, 3310,
    3320, 3320, 3330, 3340, 3340, 3350, 3350, 3360, 3370, 3370, 3380, 3380, 3390, 3390, 3400, 3410, 3410, 3420, 3420, 3430, 3430, 3440, 3440, 3450, 3460, 3460, 3470, 3470, 3480,
    3490, 3490, 3500, 3510, 3510, 3520, 3530, 3540, 3540, 3550, 3560, 3570, 3570, 3580, 3590, 3600, 3610, 3620, 3630, 3640, 3650, 3660, 3670, 3680, 3690, 3700, 3710, 3720, 3740,
    3750, 3760, 3770, 3790, 3800, 3820, 3830, 3850, 3860, 3880, 3890, 3910, 3930, 3940, 3960, 3980, 4000, 4020, 4030, 4050, 4070, 4090,
)
# fmt: on
LAST = FIRST + len(FEES) - 1
SCOPE = (
    "Только платежи юрлицам за месяц, без платы за подписку и скидок. "
    "По остальным услугам выбраны минимальные лимиты. В итоге за месяц и рейтинге учтён исходный вариант с пятью платежами."
)


def allowance(segment):
    return 500_000 if segment == "ИП" else 300_000


def crossing(profile):
    """Find the single order that straddles the common own/third-party allowance.

    Match the equal instalment convention in portrait_tariffs.running: when
    rubles do not divide evenly the earlier orders receive the remainder.
    Finishing exactly on the boundary and starting exactly there are unambiguous.
    """
    from .scenarios import charge

    free = allowance(profile.segment)
    if profile.own + profile.person <= free:
        return None
    used = 0
    for service, rate in (("own", "2.5"), ("person", "3.5")):
        total = getattr(profile, service)
        if used + total <= free:
            used += total
            continue
        if used == free:
            return None
        count = getattr(profile, service + "_count")
        base, extra = divmod(total, count)
        for number in range(1, count + 1):
            amount = base + int(number <= extra)
            remaining = free - used
            if amount == remaining:
                return None
            if amount > remaining:
                excess = amount - remaining
                return dict(
                    service=service,
                    limit=free,
                    number=number,
                    count=count,
                    rate=rate,
                    amount=amount,
                    used=used,
                    remaining=remaining,
                    excess=excess,
                    excessFee=charge(excess, rate),
                    entireFee=charge(amount, rate),
                )
            used += amount
    return None


def component(payments):
    """Quote the exact requested limit, capped at the last published row."""
    if payments <= FIRST:
        return None
    limit = min(payments, LAST)
    fee = FEES[limit - FIRST]
    baseline = (payments - FIRST) * EXCESS
    excess = payments - limit
    cost = fee + excess * EXCESS
    return dict(
        payments=payments,
        included=FIRST,
        baseline=baseline,
        limit=limit,
        fee=fee,
        extra=excess,
        extraPrice=EXCESS,
        cost=cost,
        difference=baseline - cost,
        scope=SCOPE,
    )


def _verified(state, url, digest, day, pages):
    candidates = [
        d
        for d in state["docs"]
        if d.get("bank") == "sber"
        and d.get("active")
        and d.get("url") == url
        and not d.get("duplicateOf")
        and (d.get("start") or "") <= day <= (d.get("end") or "9999")
    ]
    if len(candidates) != 1:
        return None
    doc = candidates[0]
    if (
        doc.get("hash") != digest
        or not doc.get("date")
        or doc["date"][:10] > day
        # The collector stores the exact appendix as reference-only. It can
        # support a single cost component, never a standalone monthly rate.
        or (doc.get("referenceOnly") and digest != APPENDIX)
        or doc.get("clipped")
        or any(
            r.get("status") == "rejected"
            and r.get("loc") in pages
            and r.get("service") in {"monthly", "subscription", "payment"}
            for r in doc.get("rows", ())
        )
        or observations.document_warning(state, doc)
    ):
        return None
    path = store.ROOT / "files" / (digest + ".pdf")
    try:
        if (
            path.is_symlink()
            or not path.is_file()
            or not 0 < path.stat().st_size <= MAX_BYTES
        ):
            return None
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                return None
    except OSError:
        return None
    return doc


def annotate(state, rows, payments, day):
    """Enrich already eligible rows only. The appendix cannot invalidate a basic quote."""
    if payments <= FIRST or day < "2026-11-14":
        return
    row = next(
        (r for r in rows if r["bank"] == "sber" and r["plan"] == "Бизнес Прайм"), None
    )
    if not row:
        return
    option = component(payments)
    if row.get("costs", row).get("transfers") != option["baseline"]:
        return
    primary = _verified(
        state, BOOK, PRIME, day, {"Стр. 1", "Стр. 3", "Стр. 4", "Стр. 5"}
    )
    if not primary or primary["id"] != row["evidence"][0]["doc"]:
        return
    table = _verified(state, SUPPORT["sber"][0], APPENDIX, day, {"Стр. 3"})
    if not table:
        return
    if "costs" in row and not any(e.get("doc") == table["id"] for e in row["evidence"]):
        return
    row["paymentOption"] = option
    for doc in (primary, table):
        url = f"/api/file/{doc['id']}#page=3"
        if not any(e["url"] == url for e in row["evidence"]):
            row["evidence"].append(
                dict(
                    doc=doc["id"],
                    loc="Стр. 3",
                    title=doc["title"],
                    date=doc["date"][:10],
                    url=url,
                )
            )
