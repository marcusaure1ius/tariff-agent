import json

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app import access_transition as transition
from app import auth, identity, identity_db, main, store

PASSWORD = "пароль для проверки доступа"
HEADERS = {"X-Tariff": "local"}
ROOT = "https://testserver"


@pytest.fixture
def ready(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    monkeypatch.setenv("RADAR_HOST", "testserver")
    monkeypatch.setenv(
        "RADAR_HASH", bcrypt.hashpw(b"old-shared", bcrypt.gensalt(rounds=4)).decode()
    )
    monkeypatch.setattr(auth, "_attempts", auth.deque())
    with store.LOCK:
        s = store.load()
        s.update(
            custom_profiles=[dict(id="user-x", name="Чужая гипотеза")],
            preferences={"city": "old-pref"},
            watch={"group": "old-watch"},
            profile_days={"2026-12-01": {"user-x|bank": [3], "ip0|bank": [2]}},
            profile_history=[{"profile": "user-x", "summary": "old"}],
            profile_prices={"user-x|bank": {"profile": "user-x"}},
        )
        store.commit(s)
    result = transition.migrate("primary", "Владелец", PASSWORD)
    assert result["profiles"] == 1
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as client:
        yield client


def signin(client):
    res = client.post("/api/login", json=dict(username="primary", password=PASSWORD))
    assert res.status_code == 200, res.text


def invite(owner, role="observer"):
    r = owner.post("/api/access/invitations", json=dict(team="rko", role=role))
    assert r.status_code == 200, r.text
    link = r.json()
    return link, link["path"].split("=")[-1]


def activate(other, token, username="guest"):
    return other.post(
        "/api/activate",
        json=dict(username=username, name="Сотрудник", password=PASSWORD, token=token),
    )


def test_cutover_closes_old_entry_and_isolates_unowned_records(ready):
    assert ready.get("/api/access").status_code == 401
    assert (
        ready.post(
            "/api/login", json=dict(username="radar", password="old-shared")
        ).status_code
        == 401
    )
    assert (
        ready.post(
            "/api/activate", json={"token": "guess", "password": PASSWORD}
        ).status_code
        == 410
    )
    signin(ready)
    assert ready.get("/api/access").json()["user"]["admin"] is True
    result = ready.get("/api/profiles").json()
    assert len(result["presets"]) == 12 and result["days"] == {
        "2026-12-01": {"ip0|bank": [2]}
    }
    assert not result["history"]
    state = store.load()
    assert (
        state["custom_profiles"] == []
        and not state["watch"]
        and not state["preferences"]
    )
    assert "Чужая гипотеза" not in str(state)
    with identity_db.connect() as c:
        data = json.loads(c.one("SELECT payload FROM migration_archive")["payload"])
        assert data["custom_profiles"][0]["name"] == "Чужая гипотеза"
        assert data["profile_history"][0]["profile"] == "user-x"
    with pytest.raises(RuntimeError):
        transition.migrate("second", "Второй", PASSWORD)


def test_personal_settings_do_not_leak_to_another_team_or_admin(ready):
    signin(ready)
    link, token = invite(ready)
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as guest:
        response = activate(guest, token)
        assert response.status_code == 200, response.text
        assert token not in response.text
        assert "httponly" in response.headers["set-cookie"].lower()
        assert activate(guest, token, "duplicate").status_code == 410
        info = guest.get("/api/access").json()
        assert info["teams"] == [{"id": "rko", "name": "РКО", "role": "observer"}]
        assert "accounts" not in info
        assert guest.get("/api/state?view=desk").json()["account"] == info["user"]
        assert guest.get("/api/placements").json()["totals"]["pairs"] == 100
        financial = guest.post(
            "/api/placements/compare",
            json={
                "scenario": dict(
                    product="savings", start="2026-12-29", days=10, amount="365000.00"
                ),
                "hypothesis": dict(product="savings", base=dict(tiers=[dict(rate=7)])),
            },
        )
        assert financial.status_code == 200
        assert financial.json()["hypothesis"]["income"] == "700.00"
        assert "no-store" in financial.headers["cache-control"]
        assert (
            guest.post(
                "/api/placements/compare", json={"scenario": {"product": "unknown"}}
            ).status_code
            == 422
        )
        for endpoint in (
            "run/all",
            "schedule",
            "upload",
            "sources",
            "access/teams",
            "approve/test",
            "access/revoke",
            "access/status",
            "access/invitations",
            "access/membership",
        ):
            assert (
                guest.post(
                    "/api/" + endpoint, json={"team": "rko", "role": "lead"}
                ).status_code
                == 403
            )
        assert (
            guest.post(
                "/api/compare", json=dict(remember=True, plan="Только я")
            ).status_code
            == 200
        )
        assert (
            guest.post("/api/watch", json=dict(bank="alfa", enabled=True)).status_code
            == 200
        )
        profile = guest.get("/api/profiles").json()["presets"][0]["profile"]
        assert (
            guest.post(
                "/api/profiles/save", json=dict(profile=profile, name="Мой портрет")
            ).status_code
            == 200
        )
        assert len(guest.get("/api/profiles").json()["presets"]) == 13
        assert len(ready.get("/api/profiles").json()["presets"]) == 12
        assert "Мой портрет" not in str(store.load())
        assert "Только я" not in ready.get("/api/state").text
        assert "Только я" in guest.get("/api/state").text
        assert guest.get("/api/knowledge").json()["watch"]["bank"] == "alfa"
        assert ready.get("/api/knowledge").json()["watch"] == {}
        account = info["user"]["id"]
        assert (
            ready.post(
                "/api/access/membership",
                json=dict(account=account, team="rko", role=None),
            ).status_code
            == 200
        )
        assert guest.get("/api/access").json()["teams"] == []
        assert (
            ready.post(
                "/api/access/status", json=dict(account=account, active=False)
            ).status_code
            == 200
        )
        assert guest.get("/api/profiles").status_code == 401
        assert ready.get("/api/state").status_code == 200


def test_invalid_links_do_not_leak_and_personal_cutover_cannot_reopen(
    ready, monkeypatch
):
    signin(ready)
    link, secret = invite(ready)
    assert ready.post("/api/access/revoke", json={"id": link["id"]}).status_code == 200
    res = activate(ready, secret)
    assert (
        res.status_code == 410 and secret not in res.text and PASSWORD not in res.text
    )
    assert (
        ready.post(
            "/api/activate", json={"token": secret, "password": "a" * 9000}
        ).status_code
        == 401
    )
    assert ready.post("/api/logout").status_code == 200
    monkeypatch.delenv("RADAR_ACCESS")
    with pytest.raises(RuntimeError, match="Общий вход закрыт"), TestClient(main.app):
        pass


def test_transition_refuses_unclassified_files_before_changing_anything():
    with store.LOCK:
        s = store.load()
        s["docs"] = [{"url": "", "title": "Неразобранный документ"}]
        store.commit(s)
    with pytest.raises(RuntimeError, match="без источника"):
        transition.migrate("primary", "Владелец", PASSWORD)
    assert store.load() == s
    assert not identity.current.get()


def test_two_tabs_cannot_mix_browser_choices_and_session(ready):
    signin(ready)
    owner_id = ready.get("/api/access").json()["user"]["id"]
    link, secret = invite(ready)
    choice = {"key": "radar.month.1", "value": json.dumps({"income": 456789})}
    assert (
        ready.post(
            "/api/access/preferences",
            json=choice,
            headers={"X-Radar-Account": owner_id},
        ).status_code
        == 200
    )
    assert ready.get("/api/state?view=desk").json()["personalSettings"] == {
        choice["key"]: choice["value"]
    }
    assert activate(ready, secret).status_code == 200
    assert (
        ready.post(
            "/api/access/preferences",
            json=choice,
            headers={"X-Radar-Account": owner_id},
        ).status_code
        == 401
    )
    assert ready.get("/api/state?view=desk").json()["personalSettings"] == {}
    assert (
        ready.post(
            "/api/access/preferences", json={"key": "other", "value": "{}"}
        ).status_code
        == 422
    )
    assert (
        ready.post("/api/access/preferences", json={**choice, "value": "["}).status_code
        == 422
    )


def test_rate_limit_and_csrf_apply_to_activation(ready):
    signin(ready)
    _, secret = invite(ready)
    r = ready.post(
        "/api/activate",
        json={"token": secret, "password": PASSWORD},
        headers={"x-tariff": ""},
    )
    assert r.status_code == 403
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as guest:
        for _ in range(7):
            assert activate(guest, "mistake").status_code == 410
        assert activate(guest, secret).status_code == 429


def test_migration_preserves_public_history_and_never_creates_an_owner_on_invalid_password():
    with store.LOCK:
        s = store.load()
        s.update(
            docs=[dict(id="public", url="https://example.org/tariffs.pdf")],
            history=[dict(amount=225, bank="alfa")],
            preferences={"choice": "old"},
        )
        store.commit(s)
    with pytest.raises(identity.AccessError):
        transition.migrate("example", "Участник", "short")
    assert store.load() == s
    result = transition.migrate("example", "Участник", PASSWORD)
    assert result["publicDocuments"] == 1 and result["history"] == 1
    public = store.load()
    assert public["history"] == s["history"] and public["docs"] == s["docs"]
    assert not public["preferences"]


def test_research_invitations_require_exact_team_and_lead_cannot_invite_lead(ready):
    signin(ready)
    _, secret = invite(ready, "lead")
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as lead:
        assert activate(lead, secret).status_code == 200
        for team, role in (("savings", "editor"), ("rko", "lead")):
            assert (
                lead.post(
                    "/api/access/invitations", json={"team": team, "role": role}
                ).status_code
                == 403
            )
        assert (
            lead.post(
                "/api/access/invitations", json={"team": "rko", "role": "editor"}
            ).status_code
            == 200
        )
        assert (
            lead.post(
                "/api/access/invitations",
                json={"team": "rko", "role": "editor", "admin": True},
            ).status_code
            == 422
        )
        assert "accounts" not in lead.get("/api/access").json()


def test_model_admin_key_rotation_limits_and_strict_probe(ready, monkeypatch):
    import re

    from cryptography.fernet import Fernet

    from app import model_gateway, model_settings
    from app.public_http import RemoteFailure

    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    signin(ready)
    api = "/api/access/model"
    state = ready.get(api).json()
    assert state["available"] and not state["configured"]
    secret = "private-" + identity.uid()
    profile = dict(
        endpoint="https://models.example.org/v1/chat/completions",
        model="local/test",
        daily=12000,
        key=secret,
    )

    def apply(action, **args):
        res = ready.post(
            api, json=dict(action=action, revision=state["revision"], **args)
        )
        assert secret not in res.text
        if res.status_code == 200:
            state.update(res.json())
        return res

    assert apply("save", **profile).is_success
    assert (
        state["configured"]
        and state["endpoint"] == "https://models.example.org/v1"
        and not state["enabled"]
    )
    assert apply("activate").status_code == 422
    assert (
        apply(
            "save", **(profile | dict(key="", endpoint="https://others.example.org/v1"))
        ).status_code
        == 422
    )
    assert (
        apply(
            "save", **(profile | dict(endpoint="http://127.0.0.1", unexpected=secret))
        ).status_code
        == 422
    )
    assert (
        ready.post(api, json=dict(action="disable", revision="stale")).status_code
        == 409
    )
    with identity_db.connect() as c:
        assert secret not in str(c.one("SELECT * FROM model_runtime"))
        assert secret not in str(c.all("SELECT * FROM trail"))
    called = []

    def respond(url, token, body):
        called.append(url)
        assert (
            url.endswith("/v1/chat/completions")
            and token == secret
            and body["model"] == "local/test"
        )
        msgs = body["messages"]
        assert "private-" not in str(msgs)
        if "tools" in body:
            assert (
                body["tools"][0]["function"]["strict"]
                and body["parallel_tool_calls"] is False
            )
            code = re.search(r"code ([a-f0-9]+)", msgs[0]["content"])[1]
            msg = dict(
                role="assistant",
                tool_calls=[
                    dict(
                        type="function",
                        id="probe1",
                        function=dict(
                            name="check_signal", arguments=json.dumps(dict(code=code))
                        ),
                    )
                ],
            )
        else:
            assert (
                body["response_format"]["json_schema"]["strict"]
                and msgs[-1]["tool_call_id"] == "probe1"
            )
            marker = json.loads(msgs[-1]["content"])["marker"]
            msg = dict(
                role="assistant", content=json.dumps(dict(result="ok", marker=marker))
            )
        return dict(choices=[dict(message=msg)], usage=dict(total_tokens=82))

    monkeypatch.setattr(model_gateway, "post_json", respond)
    assert apply("check").is_success and state["test"]["ok"] and state["spent"] == 164
    assert state["verified"] and not state["enabled"] and len(called) == 2
    assert apply("activate").is_success and state["enabled"]
    assert ready.get("/api/state?view=desk").json()["model"]

    def answer(url, token, body):
        assert token == secret and body["model"] == "local/test"
        assert body["response_format"]["json_schema"]["name"] == "radar_intent"
        return dict(
            choices=[
                dict(
                    message=dict(
                        role="assistant",
                        content=json.dumps(
                            dict(section="news", service=None, order="all")
                        ),
                    )
                )
            ],
            usage=dict(total_tokens=51),
        )

    monkeypatch.setattr(model_gateway, "post_json", answer)
    asked = ready.post("/api/ask", json=dict(text="Дай сводку по рынку")).json()
    assert asked["model"] == "local/test" and asked["tokens"] == 51 and "news" in asked
    monkeypatch.setattr(model_gateway, "post_json", lambda *args: {"choices": []})
    offline = ready.post("/api/ask", json=dict(text="Новости")).json()
    assert "локальный поиск" in offline["warning"] and "news" in offline
    assert apply("disable").is_success and not state["enabled"]
    assert apply("save", **(profile | dict(key="", daily=180))).is_success
    assert apply("check").json()["test"]["code"] == "budget" and len(called) == 2
    assert apply("save", **profile).is_success

    def fail(*args):
        raise RemoteFailure("quota")

    monkeypatch.setattr(model_gateway, "post_json", fail)
    assert apply("check").json()["test"]["code"] == "quota"
    assert not state["verified"] and not state["enabled"]
    assert apply("delete").is_success and not state["configured"]
    assert model_settings.active() is None
    assert state["spent"] >= 164


def test_model_profile_remains_private_for_team_roles(ready):
    signin(ready)
    _, token = invite(ready, "lead")
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as other:
        assert activate(other, token).is_success
        assert other.get("/api/access/model").status_code == 403
        assert (
            other.post("/api/access/model", json={"action": "delete"}).status_code
            == 403
        )


def test_research_routes_separate_staff_even_from_administrators(ready):
    signin(ready)
    _, token = invite(ready)
    path = "/api/research"
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as guest:
        assert activate(guest, token).status_code == 200
        r = guest.post(path, json={"question": "Кто менял условия овернайта?"})
        assert r.status_code == 202
        key = r.json()["id"]
        assert guest.get(path).json()["items"][0]["id"] == key
        assert ready.get(path).json()["items"] == []
        assert ready.get(path + "/" + key).status_code == 404
        assert ready.post(path + "/cancel", json={"id": key}).status_code == 404
        assert guest.get(path + "/" + key).json()["status"] == "queued"
        assert (
            guest.post(path + "/cancel", json={"id": key}).json()["status"]
            == "cancelled"
        )
        assert guest.post(path + "/resume", json={"id": key}).status_code == 409
        assert (
            guest.post(path, json={"question": "Поиск", "owner": "team"}).status_code
            == 422
        )
        assert (
            guest.post(
                path, json={"question": "Поиск", "banks": ["nonexistent"]}
            ).status_code
            == 422
        )


def test_connector_setup_is_admin_only_and_does_not_echo_secrets(ready, monkeypatch):
    from cryptography.fernet import Fernet

    monkeypatch.setenv("RADAR_VAULT_KEY", Fernet.generate_key().decode())
    signin(ready)
    uri = "/api/access/connectors"
    key = identity.uid()
    data = dict(
        action="add",
        name="Сводка",
        team="rko",
        link=dict(
            key=key,
            kind="resource",
            endpoint="https://example.org/mcp",
            target="mcp://provider/terms",
        ),
    )
    response = ready.post(uri, json=data)
    assert (
        response.status_code == 200
        and key not in response.text
        and "example.org" not in response.text
    )
    assert key not in ready.get(uri).text
    for bad in ("https://user:abc@example.org/", "http://localhost"):
        r = ready.post(uri, json={**data, "link": dict(data["link"], endpoint=bad)})
        assert r.status_code == 422 and key not in r.text
    _, token = invite(ready)
    with TestClient(main.app, base_url=ROOT, headers=HEADERS) as guest:
        assert activate(guest, token).status_code == 200
        assert guest.get(uri).status_code == 403
        assert guest.post(uri, json=data).status_code == 403
        [item] = guest.get("/api/research").json()["connectors"]
        assert item["team"] == "rko" and "target" not in item and key not in str(item)
    assert (
        ready.post(uri, json=dict(action="revoke", id=response.json()[0]["id"])).json()
        == []
    )


def test_audio_single_private_recognition_preserves_no_session_or_filename(
    ready, monkeypatch
):
    import httpx

    from app import dictation

    path = "/api/audio/transcriptions"
    data = b"\x00\x01" * 16000
    headers = {"Content-Type": "application/octet-stream"}
    assert ready.post(path, content=data, headers=headers).status_code == 401
    signin(ready)
    assert ready.post(path, content=data, headers=headers).status_code == 503
    monkeypatch.setenv("RADAR_ASR_URL", "http://speech.test:8736")
    key = "x" * 36
    monkeypatch.setenv("RADAR_ASR_TOKEN", key)
    assert ready.post(path, content=data).status_code == 415
    assert ready.post(path, content=b"\0", headers=headers).status_code == 422
    assert (
        ready.post(
            path, content=b"x" * (dictation.MAX_BYTES + 1), headers=headers
        ).status_code
        == 413
    )
    requests = []
    code = 200

    async def receive(self, url, headers, content):
        assert url == "http://speech.test:8736/internal/v1/transcriptions"
        assert content == data
        assert headers == {
            "Authorization": "Bearer " + key,
            "Content-Type": "application/octet-stream",
        }
        requests.append(url)
        return httpx.Response(
            code,
            request=httpx.Request("POST", url),
            json={"text": "Сравни условия", "token": key},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", receive)
    result = ready.post(path, content=data, headers=headers)
    assert result.status_code == 200 and result.json() == {"text": "Сравни условия"}
    assert "no-store" in result.headers["cache-control"]
    for code, expected in [(500, 503), (401, 503), (422, 422), (429, 429)]:
        response = ready.post(path, content=data, headers=headers)
        assert response.status_code == expected and key not in response.text
    monkeypatch.setattr(dictation, "_PENDING", dictation.CAPACITY)
    assert ready.post(path, content=data, headers=headers).status_code == 429
    assert len(requests) == 5
    assert not ready.get("/api/research").json()["items"]
