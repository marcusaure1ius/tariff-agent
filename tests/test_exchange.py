"""Parity of published criteria across SDKs, Swagger and the dashboard."""

import json
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI
from pydantic import BaseModel
from test_resolution import confirm

from app import api_keys, auth, exchange, identity, main, research
from app import identity_db as db


@pytest.fixture
def consumer(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    db.initialize()
    with db.connect(write=True) as c:
        admin = identity.account(c, "client-admin", "Владелец", "fake", admin=True)
        member = identity.account(c, "client", "Потребитель", "fake")
        c.run(
            "INSERT INTO membership(team,account,role) VALUES(? ,?,'editor')",
            ("rko", member),
        )
        actor = identity.lookup(c, member)
        owner = identity.lookup(c, admin)
    handle = identity.current.set(actor)
    try:
        yield actor, owner
    finally:
        identity.current.reset(handle)


def test_short_lived_keys_isolated_from_cookie_team_and_each_other(
    consumer, monkeypatch
):
    actor, admin = consumer
    result = api_keys.update(api_keys.Issue(action="create", label="Интеграция"))
    k = result["token"]
    assert k and k not in str(api_keys.keys())
    with db.connect() as c:
        stored = c.one("SELECT * FROM api_clients WHERE id=?", (result["id"],))
        assert k not in str(stored)
        assert k not in str(c.all("SELECT * FROM trail"))
    assert not identity.verify_session(k)
    assert api_keys.validate("Bearer " + k, "data").principal.id == actor.id
    for scope in ("mcp", "agent"):
        with pytest.raises(identity.AccessError) as e:
            api_keys.validate("Bearer " + k, scope)
        assert e.value.status == 403
    identity.current.set(admin)
    assert api_keys.keys()["items"] == []
    with pytest.raises(identity.AccessError):
        api_keys.update(api_keys.Issue(action="revoke", id=result["id"]))
    identity.membership("rko", actor.id, None)
    identity.membership("rko", actor.id, "editor")
    with pytest.raises(identity.AccessError):
        api_keys.validate("Bearer " + k, "data")
    identity.current.set(actor)
    item = api_keys.update(
        api_keys.Issue(action="create", audience="mcp", hours=1, label="MCP")
    )
    monkeypatch.setattr(identity, "now", lambda: item["items"][0]["expires"])
    with pytest.raises(identity.AccessError):
        api_keys.validate("Bearer " + item["token"], "mcp")


def test_price_and_dispute_are_the_same_in_matrix_and_exchange():
    for name in ("old", "page", "future"):
        confirm(name)
    args = dict(as_of="2027-01-15", service="person", region="Москва", segment="ИП")
    display = main.compare(main.Compare(**args, detail=True))
    query = exchange.TariffQuery(**args, bank="alfa", plan="Старт")
    result = json.loads(exchange.tariffs(query).model_dump_json())
    assert result["total"] == len(display["rows"]) == 1
    row = result["items"][0]
    assert float(row["amount"]) == display["rows"][0]["amount"] == 2
    assert row["status"] == "verified" and row["valid_from"] == "2027-01-01"
    assert row["evidence"]["source"] == display["rows"][0]["source"]
    assert (
        row["evidence"]["locator"] == "Стр. 1" and len(row["evidence"]["sha256"]) == 64
    )
    assert (
        exchange.tariffs(query.model_copy(update={"as_of": date(2027, 1, 25)}))
        .items[0]
        .amount
        == "1.5"
    )
    confirm("duplicate", record=("2027-01-01", "3", "other.pdf"))
    ambiguous = exchange.tariffs(query)
    assert not ambiguous.items and ambiguous.gaps[0].status == "unresolved"
    assert not exchange.tariffs(query.model_copy(update={"region": "Томск"})).items


ROOT = "https://testserver"
FILTER = dict(
    as_of="2027-01-15",
    bank="alfa",
    service="person",
    region="Москва",
    segment="ИП",
    plan="Старт",
)


def issue(scope="data"):
    return api_keys.update(
        api_keys.Issue(action="create", label="Тестовый клиент", audience=scope)
    )


def bearer(key):
    return {"Authorization": "Bearer " + key["token"]}


@pytest.fixture
def client(consumer):
    for name in ("old", "page", "future"):
        confirm(name)
    with TestClient(main.app, base_url=ROOT) as c:
        yield c


def test_documentation_and_boundaries(client, consumer, monkeypatch):
    actor, _ = consumer
    assert client.get("/v1/docs").status_code == 401
    key = issue()
    headers = bearer(key)
    assert client.get("/api/state", headers=headers).status_code == 401
    assert client.get("/v1/tariffs", headers={"X-Tariff": "local"}).status_code == 401
    with db.connect(write=True) as c:
        session = identity.session(c, actor.id, None)
    client.cookies.set(auth.COOKIE, session)
    assert client.get("/v1/tariffs").status_code == 401
    assert client.post("/v1/mcp", json={}).status_code == 401
    assert (
        client.post(
            "/api/access/clients", json={"action": "create", "label": "без проверки"}
        ).status_code
        == 403
    )
    assert client.get("/api/access/clients").status_code == 200
    docs = client.get("/v1/docs")
    assert docs.status_code == 200 and "/v1/assets/swagger-ui-bundle.js" in docs.text
    assert (
        "https://cdn" not in docs.text
        and "connect-src 'self'" in docs.headers["content-security-policy"]
    )
    spec = client.get("/v1/openapi.json").json()
    assert spec["servers"] == [{"url": "/v1"}]
    assert len(spec["paths"]) == 8 and not any("/api/" in k for k in spec["paths"])
    endpoint = spec["paths"]["/tariffs"]["get"]
    assert endpoint["security"] == [dict(RadarKey=[])]
    assert {q["name"] for q in endpoint["parameters"]} >= FILTER.keys()
    assert set(endpoint["responses"]) >= {"200", "401", "403", "422", "429"}
    path = next(
        path
        for path, route in spec["paths"].items()
        if route.get("get", {}).get("operationId") == "tariffs"
    )
    res = client.get("/v1" + path, headers=headers, params=FILTER)
    assert res.status_code == 200 and res.json()["items"][0]["amount"] == "2", res.text
    assert "no-store" in res.headers["cache-control"]
    assert (
        client.get("/v1/changes", headers=headers).json()["items"][0]["amount"] == "1.5"
    )
    assert client.get("/v1/news", headers=headers).json()["items"] == []
    assert client.get("/v1/directory", headers=headers).json()["banks"]["alfa"]
    assert client.get("/v1/tariffs?limit=400", headers=headers).status_code == 422
    assert (
        client.get("/v1/tariffs?include_unverified=true", headers=headers).status_code
        == 422
    )
    assert client.post("/v1/responses", headers=headers, json={}).status_code == 403
    assert client.post("/v1/mcp", headers=headers, json={}).status_code == 403
    assert client.post(
        "/v1/indices", headers=headers, json=dict(start="2026-11-11", end="2026-11-12")
    ).json()["series"][0]["gaps"]
    result = client.post(
        "/v1/placements",
        headers=headers,
        json=dict(
            scenario=dict(
                product="deposit", amount="1000000", start="2026-12-30", days=30
            )
        ),
    )
    assert result.status_code == 200 and result.json()["banks"] == 20, result.text
    monkeypatch.setattr(api_keys, "MAX_PER_MINUTE", 1)
    limited = client.get("/v1/tariffs", headers=headers)
    assert limited.status_code == 429 and limited.headers["retry-after"]


class Citation(BaseModel):
    source: str
    locator: str
    sha256: str


class Price(BaseModel):
    amount: str | None
    status: str
    valid_from: str
    evidence: Citation


class Quote(BaseModel):
    total: int
    items: list[Price]


def test_openai_sdk_reads_parses_and_retrieves_same_row(client):
    key = issue("agent")
    sdk = OpenAI(
        base_url=ROOT + "/v1", http_client=client, api_key=key["token"], max_retries=0
    )
    opts = dict(input="Проверь тариф Альфа-Банка", metadata=FILTER, model="radar-local")
    plain = sdk.responses.create(**opts)
    assert (
        plain.status == "completed"
        and "book.pdf" in plain.output_text
        and "2 %" in plain.output_text
    )
    assert sdk.responses.retrieve(plain.id).output_text == plain.output_text
    output = sdk.responses.parse(**opts, text_format=Quote).output_parsed
    expected = client.get("/v1/tariffs", params=FILTER, headers=bearer(key)).json()
    assert output == Quote.model_validate(expected)
    assert (
        client.get(
            "/v1/responses/" + plain.id, headers=bearer(issue("agent"))
        ).status_code
        == 404
    )
    other = sdk.responses.create(
        **opts, text={"format": {"type": "json_object"}}, store=False
    )
    assert json.loads(other.output_text)["tariffs"] == expected
    assert (
        client.get("/v1/responses/" + other.id, headers=bearer(key)).status_code == 404
    )
    confirm("other", record=("2027-01-01", "3", "other.pdf"))
    assert not sdk.responses.parse(**opts, text_format=Quote).output_parsed.items
    assert sdk.responses.retrieve(plain.id).output_text == plain.output_text


def test_research_queue_fallback_and_revocation(client, consumer):
    key = issue("agent")
    sdk = OpenAI(
        base_url=ROOT + "/v1", http_client=client, api_key=key["token"], max_retries=0
    )
    opts = dict(
        input=[
            dict(role="user", content=[dict(type="input_text", text="РКО на дату")])
        ],
        metadata=FILTER,
        model="radar-agent",
        text={"format": {"type": "json_object"}},
        background=True,
    )
    entry = sdk.responses.create(**opts, extra_headers={"Idempotency-Key": "stable"})
    assert entry.status == "queued"
    assert (
        sdk.responses.create(**opts, extra_headers={"Idempotency-Key": "stable"}).id
        == entry.id
    )
    result = client.post(
        "/v1/responses",
        headers={**bearer(key), "Idempotency-Key": "stable"},
        json={**opts, "input": "другое"},
    )
    assert result.status_code == 409
    assert research.once() and not research.once()
    done = sdk.responses.retrieve(entry.id)
    assert done.status == "completed"
    record = json.loads(done.output_text)
    assert record["local"] and "модель выключена" in record["notice"]
    assert record["tariffs"] == exchange.tariffs(
        exchange.TariffQuery(**FILTER)
    ).model_dump(mode="json")
    another = sdk.responses.create(**opts)
    api_keys.update(api_keys.Issue(action="revoke", id=key["id"]))
    assert not research.once()
    with db.connect() as c:
        assert (
            c.one(
                "SELECT status FROM research WHERE origin=?",
                ("response:" + another.id,),
            )["status"]
            == "cancelled"
        )
    assert (
        client.get("/v1/responses/" + entry.id, headers=bearer(key)).status_code == 401
    )


def test_request_and_schema_limits(client):
    headers = bearer(issue("agent"))
    opts = dict(model="radar-local", input="секретная строка")
    for extension in [
        dict(stream=True),
        dict(tools=[{"name": "free"}]),
        dict(background=True, store=False),
        dict(metadata={"as_of": "bad"}),
        dict(
            text={
                "format": {
                    "type": "json_schema",
                    "schema": {"$ref": "https://example.org/unsafe"},
                    "name": "Invalid",
                }
            }
        ),
        dict(
            text={
                "format": {
                    "type": "json_schema",
                    "schema": {
                        "$defs": {"X": {"$ref": "#/$defs/X"}},
                        "$ref": "#/$defs/X",
                    },
                    "name": "Invalid",
                }
            }
        ),
    ]:
        response = client.post(
            "/v1/responses", headers=headers, json={**opts, **extension}
        )
        assert response.status_code == 400 and opts["input"] not in response.text
    assert (
        client.post(
            "/v1/responses", headers=headers, json={**opts, "input": "а" * 66000}
        ).status_code
        == 413
    )


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_official_mcp_client_discovers_and_reads(mode, consumer):
    import asyncio

    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    for name in ("old", "page", "future"):
        confirm(name)
    key = issue("mcp")
    expected = exchange.tariffs(exchange.TariffQuery(**FILTER)).model_dump(mode="json")
    changes = exchange.changes(exchange.EventQuery()).model_dump(mode="json")

    async def connect():
        async with main.app.router.lifespan_context(main.app):
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=main.app), headers=bearer(key)
            ) as session:
                url = ROOT + "/v1/mcp"
                response = await session.get(ROOT + "/v1/tariffs")
                assert response.status_code == 403
                response = await session.post(
                    url, headers={"origin": "https://other.example"}, json={}
                )
                assert response.status_code == 403
                async with Client(
                    streamable_http_client(url, http_client=session),
                    mode=mode,
                    read_timeout_seconds=6,
                ) as consumer:
                    tools = await consumer.list_tools()
                    assert {x.name for x in tools.tools} == {
                        "tariffs",
                        "changes",
                        "news",
                        "cost_indices",
                        "placements",
                    }
                    assert all(
                        x.annotations.read_only_hint and x.output_schema
                        for x in tools.tools
                    )
                    result = await consumer.call_tool("tariffs", {"query": FILTER})
                    assert not result.is_error and result.structured_content == expected
                    event = await consumer.call_tool("changes", {"query": {}})
                    assert event.structured_content == changes
                    confirm("other", record=("2027-01-01", "3", "other.pdf"))
                    conflict = await consumer.call_tool("tariffs", {"query": FILTER})
                    assert (
                        not conflict.structured_content["items"]
                        and conflict.structured_content["gaps"]
                    )

    asyncio.run(connect())


def test_verified_bank_identifier_preserves_reports_but_not_revoked_membership(
    consumer, monkeypatch
):
    from app import federation, research_plan

    member, admin = consumer
    prior = research.create(
        research_plan.Request(question="Изменения условий", steps=1)
    )
    assert research.once()
    verified = federation.Verified("https://id.example.org", "User-123")
    with pytest.raises(identity.AccessError):
        federation.resolve(verified)
    monkeypatch.setenv("RADAR_SSO_ISSUER", verified.issuer)
    with pytest.raises(identity.AccessError):
        federation.provision(member.id, verified)
    identity.current.set(admin)
    identity.membership("rko", member.id, None)
    assert federation.provision(member.id, verified).id == member.id
    assert federation.provision(member.id, verified).id == member.id
    with pytest.raises(identity.AccessError):
        federation.provision(admin.id, verified)
    with pytest.raises(identity.AccessError):
        federation.provision(
            member.id, federation.Verified(verified.issuer, "user-123")
        )
    with pytest.raises(identity.AccessError):
        federation.resolve(federation.Verified(verified.issuer + "/", "User-123"))
    current = federation.resolve(verified)
    assert not current.teams and not current.admin
    identity.current.set(current)
    assert research.details(prior["id"])["status"] == "done"
    with pytest.raises(identity.AccessError):
        issue("agent")
    with db.connect() as c:
        assert len(c.all("SELECT id FROM accounts")) == 2
    identity.current.set(admin)
    identity.set_active(member.id, False)
    with pytest.raises(identity.AccessError):
        federation.resolve(verified)


def test_placement_api_keeps_estimate_dates_separate_from_effective_dates(
    client, monkeypatch
):
    import test_placements as sample

    from app import placements, snapshots

    state = sample.dataset("modul")
    monkeypatch.setattr(snapshots, "read", lambda *keys: state)
    page = sample.help_page()
    page.item.update(first="2026-12-28T21:15:00Z", last=sample.NOW.isoformat())
    monkeypatch.setattr(
        placements, "identify", lambda _, now: sample.reader.extract([page], now=now)
    )
    fn = placements.comparison
    monkeypatch.setattr(placements, "comparison", lambda st, q: fn(st, q, sample.NOW))
    headers = bearer(issue())

    def compare(day):
        payload = sample.request(product="deposit", days=14, start=day).model_dump(
            mode="json", exclude={"hypothesis"}
        )
        payload["banks"] = ["modul"]
        response = client.post("/v1/placements", headers=headers, json=payload)
        assert response.status_code == 200
        return response.json()

    absent = compare("2026-12-28")
    assert not absent["items"] and "29.12.2026" in absent["gaps"][0]["reason"]
    for state_name in ("ok", "error"):
        page.attempt["state"] = state_name
        (row,) = compare("2026-12-30")["items"]
        assert row["estimate_from"] == "2026-12-29" and row["valid_from"] is None
        assert row["income"] is row["rank"] is None and not row["comparable"]
        assert row["status"] == ("undated" if state_name == "ok" else "failed")
        assert row["evidence"]


def test_valid_costs_and_income_publish_only_comparable_quotes(client, monkeypatch):
    import test_placements as sample
    from test_indices import DAY1, DAY2, add, data, query

    from app import placements, snapshots

    s = data()
    add(s, DAY1, "alfa", 1000)
    add(s, DAY2, "alfa", 1200)
    headers = bearer(issue())
    monkeypatch.setattr(snapshots, "read", lambda *keys: s)
    out = client.post(
        "/v1/indices", headers=headers, json=query().model_dump(mode="json")
    )
    assert out.status_code == 200, out.text
    chart = out.json()
    assert chart["series"][-1]["values"]["alfa"]["index"] == "120.00"
    assert chart["quotes"]["alfa"]["evidence"][0]["locations"] == ["Стр. 1"]
    s = sample.dataset("alfa", "sber", "vtb")
    offers = [
        sample.offer("sber", 7),
        sample.offer("alfa", 9, fresh=False),
        sample.offer("vtb", 25, example=True),
    ]
    monkeypatch.setattr(placements, "identify", lambda st, now=None: (offers, []))
    fn = placements.comparison
    monkeypatch.setattr(placements, "comparison", lambda st, q: fn(st, q, sample.NOW))
    payload = sample.request().model_dump(mode="json", exclude={"hypothesis"})
    out = client.post("/v1/placements", headers=headers, json=payload)
    assert out.status_code == 200, out.text
    result = out.json()
    items = {row["bank"]: row for row in result["items"]}
    assert result["as_of"] == sample.NOW.date().isoformat()
    assert result["observed_at"] == max(
        r["observed_at"]
        for row in result["items"]
        for r in row["evidence"]
        if r["observed_at"]
    )
    assert result["compared"] == 1 and "vtb" not in items
    assert (
        float(items["sber"]["income"]) == 700 and items["sber"]["evidence"][0]["sha256"]
    )
    assert items["alfa"]["income"] is None and items["alfa"]["rank"] is None
    offers[-1].sources[0].attempt["state"] = "error"
    failed = client.post("/v1/placements", headers=headers, json=payload).json()
    assert not any(x["bank"] == "vtb" for x in failed["items"])
    assert any(x["bank"] == "vtb" and "пример" in x["reason"] for x in failed["gaps"])
