"""Independent checks of first observations on the December regression cases.

The replay and the staging collector did not receive all documents on the
same side of midnight. Require the advertised date to match the underlying
receipt. Keep a fixed reference for the terms being checked.
"""

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo


def projected(rubles, basis_points, days):
    cents = Fraction(rubles * basis_points * days, 36500)
    return Decimal(int(cents + Fraction(1, 2))) / 100


MODUL_FIRST = "4820601b4c2527374ef06916d2782cb11d181f502f82dba171a5aaf6ca2a79b5"
# All six evidence locations and exact quotations from the pinned 29 December
# page. The HTML surrounding the tariff grid can change independently.
MODUL_TERMS = "292489cff1452811837e1ceab7af84de4109ac407964d4356ae266fef41520ef"
MODUL_SOURCE = "https://sup.modulbank.ru/deposit"


RESERVE_TERMS = {
    "raif": "5211cb0a9161ae3024cb38ef72e4e4fcdc64d220cd6e4861edc9ed43672cba98",
    "tbank": "891a9cd20dbfe009c7669977f2a35700b1855e3d66d34e1a3352e58ca5226111",
}


def terms_digest(proof):
    terms = json.dumps(
        [(item["loc"], item["quote"]) for item in proof],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(terms.encode()).hexdigest()


def observation_day(stamp):
    moment = datetime.fromisoformat(stamp)
    if moment.tzinfo is None:
        raise ValueError("Для наблюдения нужен часовой пояс")
    return moment.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat()


def query_bank(page, bank, product, start, *, amount="1000000", days=1, **options):
    query = dict(product=product, start=start, amount=amount, days=days, **options)
    return (
        page.post("/api/placements/compare", json=dict(banks=[bank], scenario=query))
        .raise_for_status()
        .json()
    )


def before_first(data, bank, date):
    return (
        not data["rows"]
        and not data["compared"]
        and any(g["bank"] == bank and date in g["reason"] for g in data["gaps"])
    )


def modul_reference(row, code, observation, *, current):
    """A retired edition remains historical evidence, never an active quote."""
    info = row["offer"]
    proof = info["proof"]
    active = observation["active"]
    return (
        info["code"] == code
        and info["bank"] == "modul"
        and not info["validFrom"]
        and not info["validTo"]
        and not info["editionAsOf"]
        and info["estimateFrom"] == observation_day(observation["first"])
        and observation["kind"] == "page"
        and observation["url"].rstrip("/") == MODUL_SOURCE
        and active is current
        and info["status"] == ("undated" if current else "archive")
        and not info["verified"]
        and not info["comparable"]
        and row["rank"] is None
        and len(proof) == 6
        and terms_digest(proof) == MODUL_TERMS
        and all(
            item["bank"] == "modul"
            and all(
                item[key] == observation[key]
                for key in ("id", "hash", "url", "kind", "first", "last", "active")
            )
            for item in proof
        )
    )


def check_modul(page, quote, add, currency, points):
    code = "modul-" + currency.lower()
    early = query_bank(
        page, "modul", "deposit", "2026-12-28", days=14, currency=currency
    )
    add(
        "deposit",
        currency + " · нет оценки до первого наблюдения",
        before_first(early, "modul", "29.12.2026"),
    )
    prior = quote("deposit", code, currency=currency, days=14)
    visits = prior["observations"]
    first = [r for r in visits if observation_day(r["first"]) == "2026-12-29"]
    current = [r for r in visits if r["active"]]
    add(
        "deposit",
        currency + " · исходная редакция и единственная активная",
        len(first) == 1
        and first[0]["hash"] == MODUL_FIRST
        and len(current) == 1
        and all(observation_day(r["first"]) >= "2026-12-29" for r in visits),
    )
    same = first[0]["id"] == current[0]["id"]
    examples = [(prior, first[0], same)]
    if not same:
        start = observation_day(current[0]["first"])
        latest = quote("deposit", code, currency=currency, days=14, start=start)
        examples.append((latest, current[0], True))
    for estimate, observation, live in examples:
        label = currency + " · " + observation_day(observation["first"])
        add(
            "deposit",
            label + " · недатированное предложение вне рейтинга",
            modul_reference(estimate, code, observation, current=live),
        )
        result = estimate["result"]
        add(
            "deposit",
            label + " · сетка на 14 дней",
            Decimal(result["income"]) == projected(1000000, points, 14)
            and len([p for p in result["periods"] if p["paid"] is not None]) == 1
            and result["periods"][-1]["paid"] == result["income"],
        )


def tbank_window(page, row, tariff, add):
    """Do not backdate a PDF acquired after midnight Moscow time."""
    docs = [x for x in row["observations"] if x["hash"] == tariff]
    add(
        "overnight",
        "Т-Банк · исходная редакция овернайта",
        len(docs) == 1 and docs[0]["active"] and docs[0]["kind"] == "book",
    )
    day = observation_day(docs[0]["first"])
    add(
        "overnight",
        "Т-Банк · дата наблюдения документа",
        day in {"2026-12-29", "2026-12-30"},
    )
    dec = query_bank(page, "tbank", "overnight", "2026-12-29", time="16:59")
    if day == "2026-12-30":
        valid = before_first(dec, "tbank", "30.12.2026")
    else:
        versions = {x["offer"]["code"]: x for x in dec["rows"]}
        valid = (
            len(versions) == len(dec["rows"]) == 3
            and not dec["compared"]
            and all(
                (item := versions.get("tbank-overnight-" + str(i)))
                and (offer := item["offer"])["estimateFrom"] == day
                and not offer["comparable"]
                and not offer["validFrom"]
                and item["rank"] is None
                and {p["hash"] for p in offer["proof"]} == {tariff}
                and Decimal(item["result"]["income"]) == projected(1000000, basis, 1)
                for i, basis in enumerate((875, 875, 925), 1)
            )
        )
    add("overnight", "Т-Банк · доступность трёх пакетов 29 декабря", valid)


def reserve_window(page, sales, code, add):
    bank = code.split("-")[0]
    prior = query_bank(
        page,
        bank,
        "tax",
        "2026-12-29",
        amount=0,
        share=6,
        days=3,
        flows=[dict(day="2026-12-29", kind="sales", amount="100000.01")],
    )
    obs = sales["observations"]
    first_day = min(observation_day(x["first"]) for x in obs)
    if first_day == "2026-12-29":
        first_rows = prior["rows"]
        valid = (
            len(first_rows) == 1
            and first_rows[0]["offer"]["code"] == code
            and first_rows[0]["offer"]["estimateFrom"] == first_day
            and terms_digest(first_rows[0]["offer"]["proof"]) == RESERVE_TERMS[bank]
            and Decimal(first_rows[0]["result"]["transferred"]) == 6000
            and first_rows[0]["rank"] is None
            and not first_rows[0]["offer"]["comparable"]
            and first_rows[0]["result"]["income"] is None
        )
    else:
        valid = first_day == "2026-12-30" and before_first(prior, bank, "30.12.2026")
    add(
        "tax",
        code + " · граница наблюдений 29 декабря",
        valid and not prior["compared"],
    )
    add(
        "tax",
        code + " · актуальная страница не задаёт дату действия",
        sales["offer"]["status"] == "undated"
        and not sales["offer"]["validFrom"]
        and all(
            p["active"]
            and sales["offer"]["estimateFrom"] == observation_day(p["first"])
            for p in sales["offer"]["proof"]
        )
        and terms_digest(sales["offer"]["proof"]) == RESERVE_TERMS[bank],
    )
