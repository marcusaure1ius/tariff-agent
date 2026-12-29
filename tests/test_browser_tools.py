import hashlib
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import agent_service, identity, identity_db, research, sources, store
from app import browser_grants as grants
from app import research_tools as tools
from app.research_plan import Request

ENTRY = "https://alfabank.ru/sme/tariffs/"
PDF = "https://alfabank.ru/new/tariff.pdf"
DATA = b"%PDF-1.7\nSynthetic public fixture"


@pytest.fixture
def actor(monkeypatch):
    identity_db.initialize()
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    monkeypatch.setenv("RADAR_BROWSER_ENABLED", "1")
    with identity_db.connect(write=True) as c:
        a = identity.account(c, "member", "Тест", "unused")
        c.run(
            "INSERT INTO membership(team,account,role) VALUES('rko',?,'editor')", (a,)
        )
        current = identity.lookup(c, a)
    token = identity.current.set(current)
    yield a
    identity.current.reset(token)


def test_each_of_twenty_banks_has_bounded_known_pages():
    for bank in sources.BANKS:
        for product in ("rko", "deposit", "overnight", "savings", "tax"):
            pages = grants.entries(bank, product)
            assert 1 <= len(pages) <= 3
            assert all(grants.permitted(url, grants.domains_for(bank)) for url in pages)
            assert not any(grants.FILE.search(urlsplit(url).path) for url in pages)
    assert not grants.domains_for("unknown")


@pytest.mark.parametrize(
    "url",
    [
        "http://alfabank.ru/",
        "https://evil.example.org/alfabank.ru/",
        "https://alfabank.ru.evil.org/",
        "https://127.0.0.1/test",
        "https://a:b@alfabank.ru",
        "https://alfabank.ru?token=foo",
        "https://alfabank.ru:8080",
        "https://alfabank.ru/logout",
        "file:///dev/null",
        "https://alfabank.ru\n.example.org",
    ],
)
def test_only_public_banks_and_no_credentialed_requests(url):
    assert not grants.permitted(url, grants.domains_for("alfa"))


def test_browser_uses_revocable_resource_grant(monkeypatch):
    calls = []

    def receive(url, kind, domains, limit):
        calls.append((url, kind))
        return dict(status=200, type="text/html", body=b"<html/>")

    monkeypatch.setattr(grants, "resource", receive)
    grant = grants.Grant(grants.domains_for("alfa"), [ENTRY])
    item = grants.Asset(url=ENTRY, kind="Document")
    with TestClient(agent_service.app) as c, grants.issue(grant) as key:
        url = "/internal/v1/browse/asset"
        body = item.model_dump()
        assert c.post(url, json=body).status_code == 403
        c.headers["Authorization"] = "Bearer " + key
        assert c.post(url, json=body).status_code == 200
        assert (
            c.post(url, json={**body, "url": "https://alfabank.ru/other"}).status_code
            == 422
        )
        assert (
            c.post(
                url, json={**body, "url": "https://somewhere.else/", "kind": "Script"}
            ).status_code
            == 422
        )
        assert c.post(url, json={**body, "kind": "File"}).status_code == 422
        grant.remaining = 0
        assert c.post(url, json=body).status_code == 422
    assert grant.received == {ENTRY} and calls == [(ENTRY, "Document")]
    with pytest.raises(HTTPException) as problem:
        grants.get_asset(item, "Bearer " + key)
    assert problem.value.status_code == 403


def test_browser_relocation_must_match_previous_digest_and_bank(actor, monkeypatch):
    with store.LOCK:
        s = store.load()
        s["docs"] = [
            dict(
                url=ENTRY + "obsolete.pdf",
                bank="alfa",
                hash=hashlib.sha256(DATA).hexdigest(),
            )
        ]
        store.commit(s)

    def fetch(url, kind, domains, limit):
        assert kind == "File" and url == PDF
        return dict(body=DATA)

    monkeypatch.setattr(grants, "resource", fetch)
    monkeypatch.setattr(
        grants,
        "visit",
        lambda *_: [
            dict(
                url=ENTRY,
                links=[
                    [PDF, "Сборник тарифов"],
                    ["https://other.org/rates.pdf", "Ставки"],
                ],
            ),
            dict(
                url="https://example.org/index",
                links=[["https://alfabank.ru/untrusted.pdf", "Тарифы"]],
            ),
        ],
    )
    key = research.create(
        Request(question="Где новый сборник?", browser=True, banks=["alfa"], steps=1)
    )["id"]
    assert research.once()
    r = research.details(key)
    [item] = r["outputs"][0]["items"]
    assert item["kind"] == "relocated" and item["url"] == PDF
    assert item["previous"] == ENTRY + "obsolete.pdf"
    assert item["via"] == ENTRY and not item["known"]
    assert len(store.load()["docs"]) == 1 and not store.load()["sources"]
    other = tools.execute(
        tools.Read(tool="browser", banks=["sber"], question="Проверка")
    )
    assert other["items"] == []


def test_browser_new_content_is_only_a_candidate(monkeypatch):
    monkeypatch.setattr(
        grants, "visit", lambda *_: [dict(url=ENTRY, links=[[PDF, "Сборник тарифов"]])]
    )
    monkeypatch.setattr(grants, "resource", lambda *_: dict(body=DATA))
    found, visited = grants.recover({"docs": []}, "alfa", "")
    assert visited == 1 and not found[0]["moved"] and found[0]["previous"] == ""
    monkeypatch.setattr(
        grants, "resource", lambda *_: dict(body=b"<html>no file</html>")
    )
    found, visited = grants.recover({"docs": []}, "alfa", "")
    assert visited == 1 and not found


def test_browser_does_not_accept_arbitrary_navigation_or_revoked_role(
    actor, monkeypatch
):
    with pytest.raises(ValidationError):
        Request(question="Проверьте адрес", browser=True, banks=["alfa"], url=ENTRY)
    with pytest.raises(ValidationError):
        Request(question="Проверьте банки", browser=True, banks=["sber", "alfa"])
    req = Request(question="Найти сборник", browser=True, banks=["alfa"])
    key = research.create(req)["id"]
    with identity_db.connect(write=True) as c:
        c.run("UPDATE membership SET role='observer' WHERE account=?", (actor,))
    monkeypatch.setattr(
        grants, "visit", lambda *_: pytest.fail("No access after revocation")
    )
    assert not research.once()
    assert (
        research.details(key)["status"] == "cancelled"
        and not research.recent()["browser"]
    )
    with pytest.raises(identity.AccessError):
        research.create(req)


def test_report_keeps_http_error_separate_from_absent_files(actor, monkeypatch):
    def unreachable(bank, product, log):
        log.append(
            dict(url=ENTRY, ok=False, reason=grants.explain(ValueError("http-403")))
        )
        return []

    monkeypatch.setattr(grants, "visit", unreachable)
    key = research.create(
        Request(question="Проверь сборник", steps=1, banks=["alfa"], browser=True)
    )["id"]
    assert research.once()
    r = research.details(key)
    assert r["partial"] and "HTTP 403" in r["report"]["title"]
    assert r["outputs"][0]["attempts"][0]["url"] == ENTRY


def test_same_url_across_cities_keeps_both_labels_and_identifies_edition(monkeypatch):
    monkeypatch.setattr(
        grants,
        "visit",
        lambda *_: [
            dict(url=ENTRY, links=[[PDF, "Тарифы Москва"], [PDF, "Тарифы Казань"]])
        ],
    )
    monkeypatch.setattr(grants, "resource", lambda *_: dict(body=DATA))
    doc = dict(bank="alfa", url=PDF, hash=hashlib.sha256(DATA).hexdigest())
    [row], n = grants.recover({"docs": [doc]}, "alfa", "rko")
    assert n == 1 and row["title"] == "Тарифы Москва · Тарифы Казань"
    assert row["archived"] and not row["moved"]
