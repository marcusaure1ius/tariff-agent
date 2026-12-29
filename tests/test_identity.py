import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import identity as access
from app import identity_db

PASS = "пример для теста в памяти"


@pytest.fixture
def admin(monkeypatch):
    monkeypatch.setenv("RADAR_ACCESS", "personal")
    owner = access.bootstrap("owner", "Администратор", PASS)
    with identity_db.connect() as c:
        who = access.lookup(c, owner)
    previous = access.current.set(who)
    try:
        yield who
    finally:
        access.current.reset(previous)


def key(link):
    return link["path"].split("=")[1]


def join(team="rko", role="editor", name="editor"):
    token = key(access.invitation(team, role))
    return access.activate(token, name, "Тестовый участник", PASS)


def test_simultaneous_claim_is_one_use_and_secrets_never_persist(admin):
    token = key(access.invitation("savings", "observer"))

    def hit(i):
        try:
            return access.activate(token, f"user{i}", "Участник", PASS)
        except access.AccessError as exc:
            return exc.status

    with ThreadPoolExecutor(2) as worker:
        answers = list(worker.map(hit, [1, 2]))
    assert answers.count(410) == 1
    session = next(x for x in answers if isinstance(x, str))
    user = access.verify_session(session)
    assert user.teams == {"savings": "observer"} and not user.admin
    with identity_db.connect() as c:
        for table in ("credentials", "sessions", "invitations", "accounts", "trail"):
            data = str(c.all("SELECT * FROM " + table))
            assert PASS not in data and token not in data and session not in data
    assert token not in str(access.directory())
    with pytest.raises(access.AccessError):
        access.bootstrap("other", "Другой", PASS)


def test_revoke_expire_bad_inputs_and_reuse(admin, monkeypatch):
    link = access.invitation("rko", "editor")
    token = key(link)
    access.cancel(link["id"])
    with pytest.raises(access.AccessError) as err:
        access.activate(token, "reader", "Читатель", PASS)
    assert err.value.status == 410
    link = access.invitation("rko", "editor")
    token = key(link)
    for login, name, p in [
        ("radar", "Иван", PASS),
        ("user", "А", PASS),
        ("user", "Иван", "short"),
        ("OWNER", "Иван", PASS),
    ]:
        with pytest.raises(access.AccessError):
            access.activate(token, login, name, p)
    monkeypatch.setattr(access, "now", lambda: link["expires"])
    with pytest.raises(access.AccessError) as err:
        access.activate(token, "user", "Иван", PASS)
    assert err.value.status == 410


def test_role_changes_effective_immediately(admin):
    secret = join(role="lead", name="boss")
    old = access.verify_session(secret)
    other = join(name="employee")
    target = access.verify_session(other)
    access.current.set(old)
    link = access.invitation("rko", "editor")
    assert len(access.directory()["teams"]) == 1
    for op in (
        lambda: access.invitation("savings", "editor"),
        lambda: access.invitation("rko", "lead"),
        lambda: access.membership("rko", old.id, "editor"),
        lambda: access.membership("rko", target.id, "lead"),
        lambda: access.membership("rko", admin.id, "observer"),
        lambda: access.set_active(target.id, False),
        lambda: access.create_team("Новая команда"),
    ):
        with pytest.raises(access.AccessError):
            op()
    access.membership("rko", target.id, "observer")
    assert access.verify_session(other).teams["rko"] == "observer"
    access.current.set(admin)
    access.membership("rko", old.id, None)
    assert not access.verify_session(secret).teams
    access.current.set(old)
    with pytest.raises(access.AccessError):
        access.invitation("rko", "editor")
    with pytest.raises(access.AccessError):
        access.activate(key(link), "replay", "Тестовый", PASS)
    access.current.set(admin)
    access.set_active(target.id, False)
    assert not access.verify_session(other)
    with pytest.raises(access.AccessError):
        access.authenticate(target.login, PASS)
    access.set_active(target.id, True)
    assert not access.verify_session(other)


def test_authentication_revocation_and_rotation(admin, monkeypatch):
    first = access.authenticate("OWNER", PASS)
    assert access.verify_session(first) == admin
    session = access.authenticate("owner", PASS, first)
    assert not access.verify_session(first)
    access.logout(session)
    assert not access.verify_session(session)
    other = access.authenticate("owner", PASS)
    changed = access.change_password(PASS, PASS + "!")
    assert not access.verify_session(other)
    assert access.verify_session(changed) == admin
    with pytest.raises(access.AccessError):
        access.authenticate("owner", PASS)
    monkeypatch.setattr(access, "now", lambda: int(time.time()) + access.LIFETIME + 1)
    assert access.verify_session(changed) is None
