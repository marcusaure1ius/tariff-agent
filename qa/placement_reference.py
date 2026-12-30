"""Black-box regression on the isolated stand with previously inspected editions.

Only dates, document IDs, counts and results belong in local evidence. Each reference
comes from a captured original. A missing or replaced edition requires a new review.
This is a regression, not the independently sampled accuracy assessment.
"""

import argparse
import hashlib
import re
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from qa import receipts
from qa.parallel import STAGE

SBER_DOC = "36d2fccf489655a5ef297ec1f526cb5618e53a2ff206f7fb5ff29736e4867f0d"
BSPB_RULES = "2ee9d061b73d1e3ae9eca9f3dcccf2292723ac269c1bf78aea168cd7cd822c02"
BSPB_DOC = "22be90d32d86892b4202526516b65d973d767cc8349ab16d500354b1bd8a70f0"
OVERNIGHT_DOC = "ca0d1ed39be0d66ca0ecb48b163c0e2459cf0ada65eb55d3cdb088fa2a3691a6"
CLASSIC_DOC = "e1a317d7ed92cf5cc5a81baa53ede35530f4535a51327e22d93b2b179b610d9e"
DAILY = "55ddc5ff9668e58308e34233badbc489b12bd3e7cac19a8e1d4bcfa997d8ee33"
SPECIAL = "49aa2c93bdfc3e69103466b896f9763a51fda04d60bad2355e36454ccb9023f3"


def projected(rubles, basis_points, days):
    cents = Fraction(rubles * basis_points * days, 36500)
    return Decimal(int(cents + Fraction(1, 2))) / 100


def validate(page, checks, *, delo=False, extended=False, balances=False):
    def add(product, case, test):
        checks.setdefault(product, []).append(
            dict(case=case, outcome="pass" if test else "fail")
        )
        if not test:
            raise AssertionError(f"{product} · {case}")

    seen = set()

    def quote(product, code, *books, **scenario):
        query = dict(product=product, start="2026-12-29", amount="1000000", days=1)
        query.update(scenario)
        response = page.post(
            "/api/placements/compare", json=dict(scenario=query)
        ).raise_for_status()
        d = response.json()
        matching = [x for x in d["rows"] if x["offer"]["code"] == code]
        add(
            product,
            code + " · предложение с однозначным источником",
            len(matching) == 1,
        )
        item = matching[0]
        evidence = item["offer"]["proof"]
        add(
            product,
            "Доказательства и ссылки",
            bool(item["insight"]["action"])
            and bool(evidence)
            and all(
                x["loc"] and x["quote"].strip() and x["url"].startswith("https://")
                for x in evidence
            ),
        )
        for key in books:
            proof = next(
                (x for x in evidence if x["hash"] == key and x["kind"] == "book"), None
            )
            add(product, "Редакция " + key[:12], proof is not None)
            if key not in seen:
                if not re.fullmatch("[a-f0-9]{32}", proof["id"]):
                    raise ValueError("Некорректный идентификатор документа")
                with page.stream("GET", "/api/file/" + proof["id"]) as stream:
                    stream.raise_for_status()
                    digest = hashlib.sha256()
                    for chunk in stream.iter_bytes():
                        digest.update(chunk)
                add(product, "Сохранённый файл " + key[:12], digest.hexdigest() == key)
                seen.add(key)
        return item

    def savings_window(row, amount):
        """Check both sides of the observation window, separately from the arithmetic."""
        info = row["offer"]
        proof = info["proof"]
        days = [
            datetime.fromisoformat(part["first"])
            .astimezone(ZoneInfo("Europe/Moscow"))
            .date()
            for part in proof
        ]
        day = max(days)
        label = info["code"] + " · " + str(amount)
        add(
            "savings",
            label + " · время сбора не подменяет дату действия",
            info["estimateFrom"] == day.isoformat()
            and not info["validFrom"]
            and not info["verified"]
            and not info["comparable"]
            and not row["history"]
            and row["rank"] is None
            and day <= date(2026, 12, 30),
        )
        # Preserve the original 29 December controls. If the evidence was
        # assembled on 30 December, absence on 29 is mandatory.
        before = (
            page.post(
                "/api/placements/compare",
                json=dict(
                    banks=[info["bank"]],
                    scenario=dict(
                        product="savings", amount=amount, start="2026-12-29", days=1
                    ),
                ),
            )
            .raise_for_status()
            .json()
        )
        if day <= date(2026, 12, 29):
            matching = [x for x in before["rows"] if x["offer"]["code"] == info["code"]]
            valid = (
                len(matching) == 1
                and matching[0]["offer"]["proof"] == proof
                and matching[0]["result"]["income"] == row["result"]["income"]
                and matching[0]["rank"] is None
                and not matching[0]["offer"]["comparable"]
            )
        else:
            valid = (
                not before["rows"]
                and not before["compared"]
                and any(
                    x["bank"] == info["bank"]
                    and day.strftime("%d.%m.%Y") in x["reason"]
                    for x in before["gaps"]
                )
            )
        add("savings", label + " · применимость 29 декабря", valid)

    savings = quote("savings", "sber-demand", SBER_DOC)
    add(
        "savings",
        "Один входящий остаток",
        Decimal(savings["result"]["income"]) == projected(1000000, 700, 1),
    )
    example = quote("savings", "vtb-illustration", start="2026-12-30")
    savings_window(example, 1000000)
    add(
        "savings",
        "Пример прогрессивной шкалы",
        Decimal(example["result"]["income"]) == Decimal("51.37")
        and not example["offer"]["comparable"],
    )
    deposit = quote("deposit", "wb-deposit", CLASSIC_DOC, DAILY, days=7)
    add(
        "deposit",
        "Срок и перенос",
        deposit["result"]["days"] == 13
        and deposit["result"]["returned"] == "2027-01-11"
        and Decimal(deposit["result"]["income"]) == projected(1000000, 1341, 13),
    )
    early = quote(
        "deposit", "wb-deposit", CLASSIC_DOC, DAILY, days=30, early="2027-01-12"
    )
    add(
        "deposit",
        "Досрочное расторжение по согласованию",
        early["result"]["conditional"]
        and not early["offer"]["comparable"]
        and Decimal(early["result"]["income"]) == projected(1000000, 1, 14),
    )
    overnight = quote("overnight", "wb-overnight", OVERNIGHT_DOC, DAILY, time="16:59")
    path = [(x["on"], Decimal(x["rate"])) for x in overnight["history"]]
    add(
        "overnight",
        "Период временной ставки",
        path
        == [
            ("2026-11-16", Decimal("13.27")),
            ("2026-12-30", Decimal("12.50")),
            ("2027-01-11", Decimal("13.27")),
        ],
    )
    late = quote("overnight", "wb-overnight", OVERNIGHT_DOC, DAILY, time="17:00")
    add(
        "overnight",
        "Граница интервала",
        Decimal(late["result"]["income"]) == projected(1000000, 1184, 1),
    )
    holiday = quote(
        "overnight", "wb-overnight", OVERNIGHT_DOC, SPECIAL, start="2026-12-30"
    )
    add(
        "overnight",
        "Через Новый год",
        holiday["result"]["days"] == 12
        and Decimal(holiday["result"]["income"]) == projected(1000000, 1250, 12),
    )
    expired = quote("overnight", "wb-overnight", OVERNIGHT_DOC, DAILY, time="19:01")
    add(
        "overnight",
        "Вне интервала",
        expired["result"]["income"] is None
        and expired["rank"] is None
        and not expired["offer"]["comparable"],
    )
    saved = quote(
        "tax",
        "bspb-tax",
        BSPB_DOC,
        amount=0,
        days=33,
        share=6,
        flows=[
            dict(day="2026-12-29", kind="sales", amount=2000000),
            dict(day="2026-12-29", kind="credit", amount=12000),
        ],
    )
    add(
        "tax",
        "Отчисления и доступные средства",
        Decimal(saved["result"]["transferred"]) == 120000
        and Decimal(saved["result"]["available"]) == 1892000,
    )
    add(
        "tax",
        "Доля не заменяет ставку",
        Decimal(saved["result"]["income"]) == projected(120000, 200, 31)
        and not saved["offer"]["comparable"],
    )
    add(
        "tax",
        "Проверка шкалы сайта",
        any(
            p["kind"] == "page" and "2%" in p["quote"] for p in saved["offer"]["proof"]
        ),
    )
    add(
        "overnight",
        "Смена интервала при той же сумме",
        Decimal(overnight["alternative"]["incomeDelta"])
        == projected(1000000, 1184, 1) - projected(1000000, 1327, 1),
    )
    add(
        "tax",
        "Разница при увеличении доли отчислений",
        Decimal(saved["alternative"]["reserveDelta"]) == 20000
        and Decimal(saved["alternative"]["availableDelta"]) == -20000,
    )
    add(
        "deposit",
        "Лента редакций",
        len({x["hash"] for x in deposit["observations"]}) >= 3,
    )
    add(
        "savings",
        "Изменение исходной суммы",
        Decimal(savings["alternative"]["income"]) == projected(1100000, 700, 1),
    )
    for currency, points in (("RUB", 350), ("CNY", 15)):
        code = "modul-" + currency.lower()
        estimate = quote("deposit", code, currency=currency, days=14)
        add(
            "deposit",
            currency + " · сетка на 14 дней",
            Decimal(estimate["result"]["income"]) == projected(1000000, points, 14)
            and len([p for p in estimate["result"]["periods"] if p["paid"] is not None])
            == 1
            and estimate["result"]["periods"][-1]["paid"]
            == estimate["result"]["income"],
        )
        add(
            "deposit",
            currency + " · недатированное предложение вне рейтинга",
            estimate["offer"]["status"] == "undated"
            and not estimate["offer"]["comparable"]
            and estimate["rank"] is None
            and all(
                e["url"].rstrip("/") == "https://sup.modulbank.ru/deposit"
                for e in estimate["offer"]["proof"]
            ),
        )
    tbank_classic = "40eea26f39b8fe385c98d31f5255940bbe30a471299c296be27cc35b267f1b16"
    tbank_overnight = "19b22add5daa27f734733c856e39bb71ab59d34348fe2c6e849dba908e95b72a"
    for n, (basis, package) in enumerate(
        [(910, "Простой"), (960, "Профессиональный с пакетом «Премиум»")]
    ):
        item = quote("deposit", "tbank-classic-end-1-" + str(n), tbank_classic, days=30)
        add(
            "deposit",
            "Срок 30 дней · " + package,
            package in item["offer"]["variant"]["packages"]
            and Decimal(item["result"]["income"]) == projected(1000000, basis, 30)
            and item["offer"]["status"] == "undated"
            and item["rank"] is None,
        )
    for n, (cutoff, basis) in enumerate(
        [("17:00", 875), ("21:00", 875), ("21:00", 925)], 1
    ):
        code = "tbank-overnight-" + str(n)
        item = quote("overnight", code, tbank_overnight, time="16:59")
        add(
            "overnight",
            "Пакет и размещение до срока · " + code,
            Decimal(item["result"]["income"]) == projected(1000000, basis, 1)
            and item["offer"]["variant"]["deadline"] == cutoff
            and item["rank"] is None,
        )
        blocked = quote("overnight", code, tbank_overnight, time=cutoff)
        add(
            "overnight",
            "Граница времени · " + code,
            not blocked["result"]["availableForPlacement"]
            and blocked["result"]["income"] is None,
        )
    if extended:
        contract = "e789c838046cfab7fd45ab49c8c5510f3d9ad49b2bc91749ddb4d9ae2d5eb1fd"
        yuan = "be7e09e87d6070631607ac2686ab7d8e9337d43ed97beb786bc550475655fe6c"
        for start, end, days in (
            ("2027-01-15", "2027-01-18", 3),
            ("2026-12-30", "2027-01-11", 12),
        ):
            weekend = quote(
                "overnight",
                "tbank-overnight-1",
                tbank_overnight,
                contract,
                start=start,
                time="16:59",
            )
            res = weekend["result"]
            add(
                "overnight",
                "Один рабочий день · " + start,
                res["days"] == days
                and res["returned"] == end
                and res["shifted"]
                and Decimal(res["income"]) == projected(1000000, 875, days)
                and not weekend["offer"]["comparable"]
                and weekend["rank"] is None,
            )
        for cycle in ("end", "monthly"):
            # This particular 181-day interval has six complete monthly periods.
            pay = 1000000
            periods = [31, 28, 31, 30, 31, 30] if cycle == "monthly" else [181]
            for length in periods:
                pay += projected(
                    Fraction(pay), 350 if cycle == "monthly" else 360, length
                )
            item = quote(
                "deposit",
                "tbank-cny-" + cycle,
                yuan,
                start="2027-01-15",
                days=181,
                currency="CNY",
            )
            o, r = item["offer"], item["result"]
            add(
                "deposit",
                "Юани · " + cycle,
                r["returned"] == "2027-07-15"
                and Decimal(r["income"]) == pay - 1000000
                and o["rules"]["currency"] == "CNY"
                and o["status"] == "undated"
                and len(o["variant"]["packages"]) == 4
                and all(
                    x["loc"] == ("Стр. 1" if cycle == "monthly" else "Стр. 2")
                    for x in o["proof"]
                )
                and item["rank"] is None,
            )
        short = quote(
            "deposit",
            "tbank-cny-end",
            yuan,
            start="2027-01-15",
            days=30,
            currency="CNY",
        )
        add(
            "deposit",
            "Не экстраполировать ставку в юанях на 30 дней",
            short["result"]["income"] is None
            and not short["result"]["availableForPlacement"],
        )
    if delo:
        handbook = "fd56145514dc39efd37e394e610c382de1e4dfd108813d2885b3db77a76a5d53"
        january_book = (
            "f79ec4d4a67b18e929262228478972e0433f2581495a5d7af83bcf089c628730"
        )
        for n, basis in enumerate([440, 490, 610], 1):
            item = quote(
                "savings", f"delo-balance-{n}", handbook, start="2026-12-30", days=32
            )
            o, r = item["offer"], item["result"]
            add(
                "savings",
                "Входящий остаток и месяц закрытия · " + o["title"],
                o["validFrom"] is None
                and o["editionAsOf"] == "2026-12-22"
                and not o["comparable"]
                and item["rank"] is None
                and Decimal(r["income"]) == projected(1000000, basis, 1)
                and r["forfeited"][0].get("closingMonth")
                and r["forfeited"][0]["end"] == "2027-01-31"
                and o["proof"][0]["loc"] == "Стр. 271",
            )
            january = quote(
                "savings",
                f"delo-balance-{n}",
                january_book,
                handbook,
                start="2027-01-01",
                days=35,
            )
            replacement = january["offer"]
            add(
                "savings",
                "Переход справочника на 1 января · " + o["title"],
                o["validTo"] == "2026-12-31"
                and replacement["validFrom"] == "2027-01-01"
                and replacement["editionAsOf"] == "2027-01-01"
                and replacement["status"] == "estimate"
                and not replacement["comparable"]
                and january["rank"] is None
                and replacement["proof"][0]["loc"] == "Стр. 272"
                and replacement["proof"][0]["hash"] == january_book
                and any(
                    p["hash"] == handbook
                    and p["loc"] == "Стр. 1"
                    and "01.01.2027" in p["quote"]
                    for p in replacement["proof"]
                )
                and Decimal(january["result"]["income"])
                == projected(1000000, basis, 30),
            )
        missing = quote(
            "savings",
            "delo-balance-1",
            handbook,
            start="2026-12-30",
            days=32,
            amount="50000000",
        )
        add(
            "savings",
            "Ровно 50 млн не включены в следующую ступень",
            missing["result"]["income"] is None
            and bool(missing["result"]["incomeIssue"])
            and missing["rank"] is None,
        )
    if balances:
        meta = saved["offer"]
        add(
            "tax",
            "БСПБ · даты правил и ставки разделены",
            meta["transferFrom"] == "2026-11-05"
            and meta["rateSeen"] == "2026-12-29"
            and meta["rateFrom"] is None
            and meta["validFrom"] is None
            and not meta["verified"]
            and not meta["comparable"]
            and saved["rank"] is None,
        )
        add(
            "tax",
            "БСПБ · три страницы приложения и дата из реестра",
            {p["loc"] for p in meta["proof"] if p["hash"] == BSPB_RULES}
            == {"Стр. 37", "Стр. 38", "Стр. 39"}
            and any(
                p["url"] == "https://www.bspb.ru/business/settlement-service/tariffs"
                and "2026-11-05" in p["quote"]
                for p in meta["proof"]
            ),
        )
        for start in ("2026-11-05", "2026-12-28"):
            reserve_only = quote(
                "tax",
                "bspb-tax",
                BSPB_RULES,
                BSPB_DOC,
                start=start,
                amount=0,
                days=33,
                share=6,
                flows=[dict(day=start, kind="sales", amount=2000000)],
            )
            add(
                "tax",
                f"БСПБ · до получения таблицы ставок {start}",
                Decimal(reserve_only["result"]["transferred"]) == 120000
                and reserve_only["result"]["income"] is None
                and reserve_only["offer"]["rateSeen"] is None
                and reserve_only["rank"] is None
                and not any(
                    p["url"].endswith("/kopilka")
                    for p in reserve_only["offer"]["proof"]
                ),
            )
        earlier = (
            page.post(
                "/api/placements/compare",
                json={
                    "banks": ["bspb"],
                    "scenario": dict(
                        product="tax", start="2026-11-04", amount=0, days=33, share=6
                    ),
                },
            )
            .raise_for_status()
            .json()
        )
        add(
            "tax",
            "БСПБ · до действия редакции",
            not earlier["rows"]
            and not earlier["compared"]
            and any(x["bank"] == "bspb" for x in earlier["gaps"]),
        )
        add(
            "savings",
            "Два источника для базы начисления",
            [p["kind"] for p in savings["offer"]["balanceDifference"]]
            == ["book", "page"]
            and Decimal(savings["balanceEffect"]["difference"]) == 0,
        )

        def moneybox(percent, source="sales", *, withdraw=False):
            flows = [dict(day="2026-12-29", kind=source, amount="100000")]
            if withdraw:
                flows.append(dict(day="2026-12-30", kind="release", amount="4000"))
            return quote(
                "tax",
                "sber-reserve",
                SBER_DOC,
                amount=0,
                share=percent,
                days=1,
                flows=flows,
            )

        box = moneybox(6, withdraw=True)
        result, offer = box["result"], box["offer"]
        add(
            "tax",
            "Сбер · основание отчисления и ставка имеют разную датировку",
            not offer["comparable"]
            and offer["validFrom"] is None
            and offer["rateFrom"] == "2026-04-10"
            and box["rank"] is None
            and not box["history"]
            and any(
                "автопополнение от 1%" in p["quote"]
                and p["url"]
                == "https://www.sberbank.ru/ru/s_m_business/deposits/moneybox"
                for p in offer["proof"]
            ),
        )
        add(
            "tax",
            "Сбер · резерв, возврат и остаток на расчётном счёте",
            Decimal(result["transferred"]) == 6000
            and Decimal(result["released"]) == 4000
            and Decimal(result["available"]) == 98000,
        )
        add(
            "tax",
            "Сбер · применяется входящий остаток за день снятия",
            Decimal(result["income"]) == projected(6000, 700, 1)
            and Decimal(box["balanceEffect"]["dailyMinimum"]) == projected(2000, 700, 1)
            and Decimal(box["balanceEffect"]["difference"]) == Decimal("0.77"),
        )
        add(
            "tax",
            "Сбер · отчисления от одного процента",
            Decimal(moneybox(1)["result"]["transferred"]) == 1000
            and not moneybox("0.99")["result"]["availableForPlacement"],
        )
        add(
            "tax",
            "Сбер · неподтверждённое поступление",
            not moneybox(6, "credit")["result"]["availableForPlacement"],
        )
        for code, url in [
            ("tbank-reserve", "https://www.tbank.ru/business/cashbox"),
            ("raif-reserve", "https://www.raiffeisen.ru/business/dist/piggy-bank"),
        ]:

            def reserve(source):
                return quote(
                    "tax",
                    code,
                    amount=0,
                    share=6,
                    days=3,
                    flows=[dict(day="2026-12-29", kind=source, amount="100000.01")],
                )

            sales = reserve("sales")
            add(
                "tax",
                code + " · отчисление с выручки без обещания дохода",
                Decimal(sales["result"]["transferred"]) == 6000
                and Decimal(sales["result"]["available"]) == Decimal("94000.01")
                and sales["result"]["income"] is None
                and not sales["offer"]["comparable"]
                and sales["rank"] is None
                and all(
                    p["kind"] == "page" and p["url"].rstrip("/") == url
                    for p in sales["offer"]["proof"]
                ),
            )
            credit = reserve("credit")
            add(
                "tax",
                code + " · правила для кредитов не подтверждены",
                not credit["result"]["availableForPlacement"]
                and credit["result"]["income"] is None,
            )
            interest = reserve("interest")
            add(
                "tax",
                code + " · проценты с депозита",
                (
                    Decimal(interest["result"]["transferred"]) == 6000
                    if code == "tbank-reserve"
                    else not interest["result"]["availableForPlacement"]
                ),
            )
        agreements = (
            "9f37b3f068f7b743205e970e99972ce3ec29eac16fcc240a390966cf04fa892f",
            "27d5a18763ea9852aeee49a2fdb4b766d42003967c966d2ccbf4d24a712a83ae",
        )
        for amount, points in [
            (500000, None),
            (500001, 150),
            (1000000, 150),
            (1000001, 200),
            (2000000, 200),
            (2000001, 300),
            (3000000, 300),
            (3000001, 320),
            (5000000, 320),
            (5000001, 350),
        ]:
            example = quote(
                "savings",
                "ubrr-rko-balance",
                *agreements,
                amount=amount,
                start="2026-12-30",
            )
            savings_window(example, amount)
            out = example["result"]
            add(
                "savings",
                f"УБРиР · весь входящий остаток {amount} ₽",
                (
                    out["income"] is None
                    if points is None
                    else Decimal(out["income"]) == projected(amount, points, 1)
                    and Decimal(out["rate"]) == Decimal(points) / 100
                )
                and example["rank"] is None
                and not example["offer"]["comparable"]
                and example["offer"]["variant"]["packages"]
                == ["Бизнес-Класс", "Премиум-Класс"]
                and {
                    p["hash"]
                    for p in example["offer"]["proof"]
                    if p["kind"] == "book" and p["loc"] == "Стр. 1"
                }
                == set(agreements)
                and any(
                    p["kind"] == "page" and "1,50%" in p["quote"]
                    for p in example["offer"]["proof"]
                ),
            )
    return len(seen)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("--delo", action="store_true")
    parser.add_argument("--extended", action="store_true")
    parser.add_argument("--balances", action="store_true")
    parser.add_argument(
        "--release-checks",
        action="store_true",
        help="Включить в техническую приёмку полной сборки",
    )
    args = parser.parse_args()
    if not __debug__ or not re.fullmatch("[a-f0-9]{40}", args.revision):
        raise ValueError("Укажите полный SHA сборки")
    if args.release_checks and (
        not all((args.delo, args.balances, args.extended))
        or receipts.clean_revision() != args.revision
    ):
        raise ValueError("Для приёмки нужны чистая проверяемая версия и все сценарии")
    base = (
        receipts.ROOT
        / ".local"
        / "reports"
        / args.revision
        / ("checks" if args.release_checks else "probes")
    )
    suites = {"savings", "deposit", "overnight", "tax"}
    receipts.write_reports(
        base,
        args.revision,
        {
            p + ".calculations": [receipts.result("Проверка не завершена", "fail")]
            for p in suites
        },
        "placement_reference",
    )
    checks = {}

    def check_build():
        build = client.get("/api/build").raise_for_status().json()
        if not build["test"] or build["commit"] != args.revision[:12]:
            raise ValueError("Версия на тестовом контуре изменилась")

    with httpx.Client(
        base_url=STAGE, headers={"x-tariff": "local"}, timeout=65, trust_env=False
    ) as client:
        check_build()
        u, p = Path(".local/test-stage/access.txt").read_text().splitlines()[:2]
        client.post("/api/login", json=dict(username=u, password=p)).raise_for_status()
        try:
            n = validate(
                client,
                checks,
                delo=args.delo,
                extended=args.extended,
                balances=args.balances,
            )
            check_build()
        finally:
            client.post("/api/logout").raise_for_status()
    if set(checks) != suites or (
        args.release_checks and receipts.clean_revision() != args.revision
    ):
        raise ValueError("Состав испытаний или сборка изменились")
    receipts.write_reports(
        base,
        args.revision,
        {p + ".calculations": cases for p, cases in checks.items()},
        dict(mode="placement_reference", originals=n, acceptance=args.release_checks),
    )
    for name, items in checks.items():
        print(name, len(items), "OK")
    print("Проверено оригиналов", n)


if __name__ == "__main__":
    main()
