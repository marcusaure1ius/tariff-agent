"""Prove contract parity on a test build. Always revoke the short-lived keys."""

import argparse
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from openai import OpenAI
from pydantic import BaseModel

from qa.parallel import STAGE

BASE = STAGE + "/v1"
FILTER = dict(
    as_of="2027-01-01",
    region="Москва",
    bank="bspb",
    plan="Деловой.Мобильный",
    segment="ЮЛ",
    service="person",
)


class Source(BaseModel):
    source: str
    sha256: str
    cell: str
    locator: str


class Row(BaseModel):
    bank: str
    plan: str
    service: str
    region: str
    segment: str
    amount: str
    unit: str
    status: str
    valid_from: str
    valid_to: str | None
    freshness: str
    evidence: Source


class Matrix(BaseModel):
    as_of: str
    total: int
    items: list[Row]


def bearer(token):
    return {"authorization": "Bearer " + token}


def discrepancies(a, b, path=""):
    if type(a) is not type(b):
        yield path or "$"
    elif isinstance(a, dict):
        for k in a.keys() | b.keys():
            if k not in a or k not in b:
                yield path + "." + k
            else:
                yield from discrepancies(a[k], b[k], path + "." + k)
    elif isinstance(a, list):
        if len(a) != len(b):
            yield path + ".length"
        for index, (x, y) in enumerate(zip(a, b, strict=False)):
            yield from discrepancies(x, y, path + f"[{index}]")
    elif a != b:
        yield path or "$"


async def from_mcp(token, expected, changes, more):
    async with httpx2.AsyncClient(
        headers=bearer(token), timeout=45, trust_env=False, follow_redirects=False
    ) as transport:
        async with Client(
            streamable_http_client(BASE + "/mcp", http_client=transport),
            read_timeout_seconds=45,
        ) as consumer:
            tools = await consumer.list_tools()
            assert all(t.annotations.read_only_hint for t in tools.tools)
            result = await consumer.call_tool("tariffs", {"query": FILTER})
            assert not result.is_error and result.structured_content == expected
            changes_result = await consumer.call_tool(
                "changes", {"query": {"bank": "bspb"}}
            )
            assert changes_result.structured_content == changes
            assert {t.name for t in tools.tools} == {"tariffs", "changes", *more.keys()}
            for name, (query, data) in more.items():
                actual = await consumer.call_tool(name, {"query": query})
                assert not actual.is_error, name
                differences = list(discrepancies(data, actual.structured_content))
                assert not differences, (
                    name,
                    differences[:6],
                    data.get("preview") if isinstance(data, dict) else "",
                )
            print("MCP · совпали все результаты ·", len(tools.tools), "инструментов")


def check_cities(data, route):
    digest = "797c81374632751129cb700cedc4db3b83e0439144de0682167bf9051596c823"

    def rates(**inputs):
        params = dict(as_of="2026-12-31", bank="raif", plan="Оптимум", segment="ИП")
        return (
            data.get(route, params={**params, **inputs})
            .raise_for_status()
            .json()["items"]
        )

    for city, monthly, limit, amount, start in (
        ("Москва", "2900", 60, "25", 5),
        ("Казань", "1990", 100, "49", 9),
    ):
        values = rates(region=city)
        assert len(values) == 3
        by = {item["service"]: item for item in values}
        assert {q["region"] for q in values} == {city}
        for q in values:
            assert q["evidence"]["sha256"] == digest and q["valid_from"] == "2026-11-01"
            assert q["conditions"]["footnotes"]
            assert q["conditions"]["packagePrice"]["details"]
        assert by["monthly"]["amount"] == monthly
        assert by["monthly"]["evidence"]["locator"] == f"Стр. {start}"
        p = by["payment"]
        assert p["amount"] == amount and p["evidence"]["locator"] == f"Стр. {start + 1}"
        assert p["conditions"]["limit"] == limit and p["conditions"]["supplements"]
        transfer = by["person"]
        assert transfer["evidence"]["locator"] == f"Стр. {start + 1}"
        assert transfer["unit"] == "%" and transfer["amount"] is None
        rule = transfer["conditions"]
        assert rule["packagePrice"]["kind"] == "progressive"
        assert rule["packagePrice"]["capRub"] == 3_000_000
        assert [
            (item["lower"], item["upper"], item["percent"]) for item in rule["tiers"]
        ] == [
            (0, 500000, 0),
            (500000, 1500000, 2.5),
            (1500000, 6000000, 4.5),
            (6000000, None, 10),
        ]
        assert [s["loc"] for s in rule["supplements"]] == (
            ["Стр. 7"] if city == "Москва" else []
        )
    assert not rates(region="Тверь")
    assert not rates(region="Москва", as_of="2026-10-31")
    rows = []
    for offset in range(0, 600, 100):
        rows.extend(rates(plan="", offset=offset, limit=100))
    assert len(rows) == len({q["id"] for q in rows}) == 552
    assert len([q for q in rows if q["service"] == "person"]) == 207
    assert len([q for q in rows if q["service"] in {"monthly", "payment"}]) == 345
    assert len({q["region"] for q in rows}) == 69
    assert {q["evidence"]["sha256"] for q in rows} == {digest}
    print(
        "Региональный сборник · 69 городов · суммы, ступени, лимиты, сноски, даты и 6 страниц выдачи совпали",
        flush=True,
    )


def check_registration(data, route):
    index = "https://www.vtb.ru/malyj-biznes/tarify-i-komissii/"

    def rates(day, place=""):
        params = dict(as_of=day, bank="vtb", region=place, segment="ИП")
        rows = data.get(route, params=params).raise_for_status().json()["items"]
        return [
            r
            for r in rows
            if r["conditions"].get("packagePrice", {}).get("registration")
        ]

    assert not rates("2026-12-20")
    for day, start, digest in [
        (
            "2026-12-27",
            "2026-12-21",
            "0412476198bacd434ce0edb08394938441a574713398fa2ce55a3ec88859a8ae",
        ),
        (
            "2026-12-28",
            "2026-12-28",
            "e0264b9ddc05880b9e8d56c5cd5ae3bc7fd6a3ee31dc0ff95fe4839fc8ca67a9",
        ),
    ]:
        rows = rates(day)
        assert len(rows) == 12, (day, len(rows))
        for r in rows:
            assert r["valid_from"] == start and r["evidence"]["sha256"] == digest
            evidence = r["conditions"]["effectiveSource"]
            assert evidence["source"] == index and len(evidence["pageDigest"]) == 64
            assert evidence["quote"] == "Действует с " + ".".join(
                reversed(start.split("-"))
            )
        for place, south in [("Москва", False), ("Севастополь", True)]:
            results = rates(day, place)
            assert len(results) == 6
            by = {(r["service"], r["plan"]): r for r in results}
            for name, normal, alternate, count, price, loc, alt in [
                ("Самое важное", 1680, 1160, 30, 60, 140, 794),
                ("Всё включено", 3000, 1880, 60, 55, 208, 890),
                ("Большие обороты", 5500, 4000, 120, 50, 276, 986),
            ]:
                plan = name + (". Юг" if south else "")
                n = alt if south else loc
                monthly, payment = by["monthly", plan], by["payment", plan]
                assert monthly["amount"] == str(alternate if south else normal)
                assert monthly["evidence"]["cell"] == f"E{n}"
                assert (
                    payment["amount"] == str(price)
                    and payment["conditions"]["limit"] == count
                )
                assert payment["evidence"]["cell"] == f"E{n + 28}"
                for q in [monthly, payment]:
                    scope = q["conditions"]["packagePrice"]["registration"]
                    assert scope["listed"] is south and len(scope["areas"]) == 6
                    assert (place in scope["areas"]) is south
                    assert (
                        q["conditions"]["footnotes"] and q["conditions"]["supplements"]
                    )
    assert not rates("2026-12-28", "Россия")
    print(
        "Сборник ВТБ · 2 редакции, 6 пакетов, 24 ячейки, даты, регистрация и лимиты совпали",
        flush=True,
    )


def check_branch(data, route, outside):
    cases = [
        (
            "Москва",
            "ce3843c79aa0c8dd3019f5b44b67d0091c3eb4a3ab44591fcdf35983b9e50c87",
            "c19c6d1a4bb3eea624a9ded60ccf6a71bc10b5d0549ab97e4f8f6ac85eeb215d",
        ),
    ]
    if outside:
        cases.append(
            (
                "Казань",
                "1ea47fb1b58d3fd793daca5bb85b834ef8a67173bc4bd57ea42ee68dbb3e9d9c",
                "dc264c9bc638b85fbe21ff47e45fb7116714cb09fcb6e84b09ad28d63ff5d5b1",
            )
        )
    for place, older, newer in cases:
        for day, edition in [
            ("2026-11-01", ""),
            ("2026-11-29", older),
            ("2026-11-30", newer),
        ]:
            params = dict(
                bank="uralsib", region=place, segment="ИП", as_of=day, limit=100
            )
            values = data.get(route, params=params).raise_for_status().json()["items"]
            items = [
                r
                for r in values
                if r["conditions"].get("packagePrice", {}).get("kind") == "branch"
            ]
            assert len(items) == (12 if edition else 0), (place, day, len(items))
            if not edition:
                continue
            by = {r["evidence"]["cell"]: r for r in items}
            assert set(r["evidence"]["sha256"] for r in items) == {edition}
            assert {r["valid_from"] for r in items} == {
                "2026-11-02" if edition == older else "2026-11-30"
            }
            assert {r["valid_to"] for r in items} == {
                "2026-11-29" if edition == older else None
            }
            for col, fee, count, amt in [
                ("C", 490, 5, 199),
                ("E", 690, 10, 99),
                ("G", 1990, 50, 59),
                ("I", 3690, 70, 39),
            ]:
                assert by[col + ("5" if col == "C" else "4")]["amount"] == str(fee)
                assert by[col + "25"]["amount"] == "0"
                payment = by[col + "13"]
                condition = payment["conditions"]
                assert condition["limit"] == count and payment["amount"] == str(amt)
                effective = condition["effectiveSource"]
                assert effective["loc"] == "Титул.лист · G6" and (
                    "until" in effective
                ) == (edition == older)
                assert "receipt" not in effective and "branch" not in effective
                foot = [
                    q["quote"]
                    for q in condition["footnotes"]
                    if q["loc"].endswith("строка 84")
                ]
                assert len(foot) == 1 and ("Цифровая зарплата" in foot[0]) == (
                    edition == newer
                )
        print(
            "Уралсиб ·",
            place,
            "· две редакции, 12 ячеек на дату и исключение в сноске 6 подтверждены",
            flush=True,
        )


def run(browser, revision, cities=False, vtb=False, ural=False, outside=False):
    def build():
        b = browser.get("/api/build").raise_for_status().json()
        assert b["test"] and len(revision) >= 12 and b["commit"] == revision[:12]

    def manage(**data):
        return browser.post("/api/access/clients", json=data).raise_for_status().json()

    build()
    user, secret = Path(".local/test-stage/access.txt").read_text().splitlines()[:2]
    browser.post(
        "/api/login", json=dict(username=user, password=secret)
    ).raise_for_status()
    created = {}
    try:
        for scope in ("data", "agent", "mcp"):
            created[scope] = manage(
                action="create",
                label="Проверка API " + revision[:12],
                audience=scope,
                hours=1,
            )
        with httpx.Client(
            base_url=BASE + "/",
            headers=bearer(created["data"]["token"]),
            trust_env=False,
            timeout=50,
        ) as data:
            spec = data.get("openapi.json").raise_for_status().json()
            assert spec["servers"] == [{"url": "/v1"}]
            urls = {
                path.get("get", {}).get("operationId"): route
                for route, path in spec["paths"].items()
                if "get" in path
            }
            assert FILTER.keys() <= {
                p["name"] for p in spec["paths"][urls["tariffs"]]["get"]["parameters"]
            }
            directory = data.get(urls["directory"]).raise_for_status().json()
            assert len(directory["banks"]) == 20 and "bspb" in directory["banks"]
            assert data.get("responses/resp_" + "a" * 32).status_code == 403
            assert browser.get("/v1/directory").status_code == 401
            if cities:
                check_cities(data, urls["tariffs"])
            if vtb:
                check_registration(data, urls["tariffs"])
            if ural or outside:
                check_branch(data, urls["tariffs"], outside)
            values = data.get(urls["tariffs"], params=FILTER).raise_for_status().json()
            expected = Matrix.model_validate(values)
            assert expected.total == 1 and expected.items[0].amount == "1.9"
            row = expected.items[0]
            assert (
                row.unit == "%"
                and row.evidence.cell == "F31"
                and row.status == "verified"
            )
            reference = (
                browser.post(
                    "/api/compare",
                    json={k: v for k, v in FILTER.items() if k != "bank"},
                )
                .raise_for_status()
                .json()
            )
            [ui] = [
                item
                for item in reference
                if item["bank"] == "bspb" and item.get("cell") == "F31"
            ]
            assert ui["approved"] and ui["digest"] == row.evidence.sha256
            assert (
                ui["source"],
                ui["start"],
                ui.get("end") or None,
                ui["amount"],
                ui["unit"],
            ) == (
                row.evidence.source,
                row.valid_from,
                row.valid_to,
                float(row.amount),
                row.unit,
            )
            print(
                "Матрица и OpenAPI ·",
                row.bank,
                row.evidence.cell,
                row.valid_from,
                "совпадают",
                flush=True,
            )
            changes = (
                data.get(urls["changes"], params={"bank": "bspb"})
                .raise_for_status()
                .json()
            )
            assert any(
                x["previous"] == "1.8" and x["amount"] == "1.9" and x["unit"] == "%"
                for x in changes["items"]
            )
            pricing = dict(FILTER, service="monthly")
            row_prices = (
                data.get(urls["tariffs"], params=pricing).raise_for_status().json()
            )
            fees = [x for x in row_prices["items"] if x["evidence"]["cell"] == "F7"]
            [fee] = fees
            assert (
                fee["amount"] == "590"
                and fee["conditions"]["packagePrice"]["preferential"] == "1"
            )
            assert any(
                x["previous"] == "540"
                and x["amount"] == "590"
                and x["conditions"]["packagePrice"]["preferential"] == "1"
                for x in changes["items"]
                if x["plan"] == FILTER["plan"] and x["service"] == "monthly"
            )
            print("Матрица и API · F7 · базовая сумма и льгота различимы", flush=True)
            news = data.get(urls["news"]).raise_for_status().json()
            assert all(item["status"] == "signal" for item in news["items"])
            day = datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()
            index_query = dict(
                start=day, end=day, terms={"region": "Москва", "customer": "existing"}
            )
            chart = data.post("indices", json=index_query).raise_for_status().json()
            assert len(chart["members"]) == 20
            more = {"news": ({}, news), "cost_indices": (index_query, chart)}
            for product, days in (
                ("savings", 30),
                ("deposit", 30),
                ("overnight", 1),
                ("tax", 30),
            ):
                scenario = dict(product=product, days=days, start=day, amount="1000000")
                if product == "tax":
                    scenario.update(share="6")
                results = (
                    data.post("placements", json=dict(scenario=scenario))
                    .raise_for_status()
                    .json()
                )
                assert results["banks"] == 20 and all(
                    r["comparable"] or r["income"] is None for r in results["items"]
                )
                if product == "deposit":
                    more["placements"] = (dict(scenario=scenario), results)
                print(product, results["compared"], "из", results["banks"])
            print(
                "Data API ·",
                len(spec["paths"]),
                "операций,",
                len(chart["quotes"]),
                "котировок,",
                news["total"],
                "публикаций",
                flush=True,
            )
        with OpenAI(
            api_key=created["agent"]["token"],
            base_url=BASE,
            timeout=50,
            max_retries=0,
            http_client=httpx2.Client(trust_env=False, follow_redirects=False),
        ) as sdk:
            req = dict(
                model="radar-local",
                input="Какие условия в пакете на указанную дату?",
                metadata=FILTER,
            )
            result = sdk.responses.parse(**req, text_format=Matrix, store=False)
            assert result.output_parsed == expected
            entry = sdk.responses.create(
                **req,
                text={"format": {"type": "json_object"}},
                background=True,
                extra_headers={"Idempotency-Key": "acceptance-" + revision[:12]},
            )
            until = time.monotonic() + 120
            while (
                entry.status in ("queued", "in_progress") and time.monotonic() < until
            ):
                time.sleep(1)
                entry = sdk.responses.retrieve(entry.id)
            entry = sdk.responses.retrieve(entry.id)
            assert entry.status == "completed", entry.status
            found = json.loads(entry.output_text)
            assert found["local"] and found["tariffs"] == values
            print("OpenAI · синхронный и фоновый ответы совпадают", flush=True)
        asyncio.run(from_mcp(created["mcp"]["token"], values, changes, more))
        build()
    finally:
        try:
            failures = 0
            for key in created.values():
                try:
                    manage(action="revoke", id=key["id"])
                    assert (
                        browser.get(
                            "/v1/directory", headers=bearer(key["token"])
                        ).status_code
                        == 401
                    )
                except Exception:
                    failures += 1
            assert not failures, "Проверьте отзыв ключей в разделе «Профиль и доступ»"
            print("Временные ключи отозваны ·", len(created), flush=True)
        finally:
            browser.post("/api/logout").raise_for_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("revision")
    parser.add_argument("--cities", action="store_true")
    parser.add_argument("--vtb", action="store_true")
    parser.add_argument("--ural", action="store_true")
    parser.add_argument("--outside", action="store_true")
    args = parser.parse_args()
    with httpx.Client(
        base_url=STAGE, headers={"x-tariff": "local"}, trust_env=False, timeout=50
    ) as client:
        run(client, args.revision, args.cities, args.vtb, args.ural, args.outside)
