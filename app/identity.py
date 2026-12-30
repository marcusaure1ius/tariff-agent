"""Identity, invitation and membership policy, also used by background work."""

import hashlib
import os
import re
import secrets
import threading
import time
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4

from . import identity_db as repository

DAY = 86400
LIFETIME = 12 * 3600
ROLES = {"lead": "Руководитель", "editor": "Редактор", "observer": "Наблюдатель"}
INVALID_LINK = "Ссылка недействительна или истекла. Попросите новое приглашение."
NO_ACCESS = "У вас нет доступа к этому действию"
SIGN_IN = "Неверный логин или пароль"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
# Bound memory and CPU cost on the shared test host.
_hash_slot = threading.BoundedSemaphore(2)


class AccessError(Exception):
    def __init__(self, detail=NO_ACCESS, status=403):
        self.detail, self.status = detail, status
        super().__init__(detail)


@dataclass(frozen=True)
class Principal:
    id: str
    login: str
    name: str
    admin: bool
    teams: dict

    def public(self):
        return dict(
            id=self.id,
            login=self.login,
            name=self.name,
            admin=self.admin,
            teams=self.teams,
        )


current: ContextVar[Principal | None] = ContextVar("radar_user", default=None)


def enabled():
    return os.getenv("RADAR_ACCESS", "legacy") != "legacy"


def user():
    actor = current.get()
    if actor is None:
        raise AccessError("Войдите в Тарифный радар", 401)
    return actor


def uid():
    return uuid4().hex


def now():
    return int(time.time())


def normalize_login(value):
    name = value.strip().lower() if isinstance(value, str) else ""
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{2,47}", name) or name == "radar":
        raise AccessError(
            "Логин от 3 до 48 символов. Используйте латинские буквы, цифры, точку, дефис или подчёркивание.",
            422,
        )
    return name


def display_name(value):
    raw = " ".join(value.split()) if isinstance(value, str) else ""
    if not 2 <= len(raw) <= 64 or any(
        unicodedata.category(ch).startswith("C") for ch in raw
    ):
        raise AccessError("Укажите имя длиной от 2 до 64 символов", 422)
    return raw


def digest(token):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return ""
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _derive(password, salt):
    with _hash_slot:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=2**14, r=8, p=5, dklen=32
        )


def verifier(password):
    if (
        not isinstance(password, str)
        or not 15 <= len(password) <= 256
        or not password.strip()
    ):
        raise AccessError("Придумайте пароль длиной от 15 до 256 символов", 422)
    salt = secrets.token_bytes(16)
    return "scrypt-v1$" + salt.hex() + "$" + _derive(password, salt).hex()


def valid_password(password, saved):
    # Keep nonexistent and disabled accounts on the same verification path.
    if not isinstance(password, str) or len(password) > 256:
        return False
    version, salt, expected = (
        saved or ("scrypt-v1$" + "00" * 16 + "$" + "00" * 32)
    ).split("$")
    match = secrets.compare_digest(
        _derive(password, bytes.fromhex(salt)), bytes.fromhex(expected)
    )
    return bool(saved and version == "scrypt-v1" and match)


def trail(c, actor, event, subject, team=None, detail=""):
    c.run(
        "INSERT INTO trail(id,at,actor,event,subject,team,detail) VALUES(?,?,?,?,?,?,?)",
        (uid(), now(), actor, event, subject, team, detail),
    )


def account(c, login, name, password_hash, *, admin=False):
    ident = uid()
    if c.one("SELECT 1 FROM accounts WHERE login=?", (login,)):
        raise AccessError("Этот логин уже занят", 409)
    c.run(
        "INSERT INTO accounts(id,login,display_name,is_admin,created) VALUES(?,?,?,?,?)",
        (ident, login, name, int(admin), now()),
    )
    c.run(
        "INSERT INTO credentials(account,provider,subject,verifier) VALUES(?,'local',?,?)",
        (ident, login, password_hash),
    )
    return ident


def bootstrap(login, name, password):
    """Offline only. The former shared password cannot mint individual identities."""
    login, name, secret = normalize_login(login), display_name(name), verifier(password)
    repository.initialize()
    with repository.connect(write=True) as c:
        if c.one("SELECT 1 FROM accounts LIMIT 1"):
            raise AccessError("Администратор уже создан", 409)
        ident = account(c, login, name, secret, admin=True)
        trail(c, ident, "bootstrap", ident)
        return ident


def lookup(c, ident):
    row = c.one(
        "SELECT id,login,display_name,is_admin FROM accounts WHERE id=? AND active=1",
        (ident,),
    )
    if not row:
        raise AccessError("Войдите в Тарифный радар", 401)
    teams = {
        r["team"]: r["role"]
        for r in c.all("SELECT team,role FROM membership WHERE account=?", (ident,))
    }
    return Principal(
        ident, row["login"], row["display_name"], bool(row["is_admin"]), teams
    )


def verify_session(token):
    key = digest(token)
    if not key:
        return None
    with repository.connect() as c:
        hit = c.one(
            "SELECT account FROM sessions WHERE digest=? AND expires>?", (key, now())
        )
        if hit:
            try:
                return lookup(c, hit["account"])
            except AccessError:
                return None
    return None


def session(c, ident, previous):
    token = secrets.token_urlsafe(32)
    stamp = now()
    c.run(
        "DELETE FROM sessions WHERE expires<=? OR digest=?", (stamp, digest(previous))
    )
    old = c.all(
        "SELECT digest FROM sessions WHERE account=? ORDER BY created DESC,digest",
        (ident,),
    )
    for item in old[7:]:
        c.run("DELETE FROM sessions WHERE digest=?", (item["digest"],))
    c.run(
        "INSERT INTO sessions(digest,account,created,expires) VALUES(?,?,?,?)",
        (digest(token), ident, stamp, stamp + LIFETIME),
    )
    return token


def authenticate(login, password, previous=None):
    try:
        name = normalize_login(login)
    except AccessError:
        name = ""
    with repository.connect() as c:
        row = c.one(
            "SELECT account,verifier FROM credentials WHERE provider='local' AND subject=?",
            (name,),
        )
    if not valid_password(password, row["verifier"] if row else None):
        raise AccessError(SIGN_IN, 401)
    with repository.connect(write=True) as c:
        found = c.one(
            """SELECT a.active,p.verifier FROM credentials p JOIN accounts a ON p.account=a.id
                       WHERE p.account=? AND p.provider='local'""",
            (row["account"],),
        )
        if not found or not found["active"] or found["verifier"] != row["verifier"]:
            raise AccessError(SIGN_IN, 401)
        trail(c, row["account"], "login", row["account"])
        return session(c, row["account"], previous)


def logout(token):
    if digest(token):
        with repository.connect(write=True) as c:
            c.run("DELETE FROM sessions WHERE digest=?", (digest(token),))


def change_password(old, new):
    ident = user().id
    with repository.connect() as c:
        known = c.one(
            "SELECT verifier FROM credentials WHERE account=? AND provider='local'",
            (ident,),
        )
    if not known or not valid_password(old, known["verifier"]):
        raise AccessError("Проверьте текущий пароль", 403)
    secret = verifier(new)
    with repository.connect(write=True) as c:
        lookup(c, ident)
        if (
            c.run(
                "UPDATE credentials SET verifier=? WHERE account=? AND provider='local' AND verifier=?",
                (secret, ident, known["verifier"]),
            ).rowcount
            != 1
        ):
            raise AccessError("Пароль уже изменён. Войдите заново.", 409)
        c.run("DELETE FROM sessions WHERE account=?", (ident,))
        c.run(
            "UPDATE api_clients SET revoked=? WHERE owner=? AND revoked IS NULL",
            (now(), ident),
        )
        trail(c, ident, "password.changed", ident)
        return session(c, ident, None)


def require_admin(c):
    actor = lookup(c, user().id)
    if not actor.admin:
        raise AccessError()
    return actor


def manage(c, actor, team, role):
    if role not in ROLES or not c.one("SELECT 1 FROM teams WHERE id=?", (team,)):
        raise AccessError()
    if not actor.admin and (actor.teams.get(team) != "lead" or role == "lead"):
        raise AccessError()


def create_team(name):
    title = display_name(name)
    with repository.connect(write=True) as c:
        actor = require_admin(c)
        if c.one("SELECT 1 FROM teams WHERE name_key=?", (title.casefold(),)):
            raise AccessError("Такое пространство уже есть", 409)
        team = uid()
        c.run(
            "INSERT INTO teams(id,name,name_key) VALUES(?,?,?)",
            (team, title, title.casefold()),
        )
        trail(c, actor.id, "team.created", team, team)
        return dict(id=team, name=title)


def invitation(team, role):
    with repository.connect(write=True) as c:
        actor = lookup(c, user().id)
        manage(c, actor, team, role)
        token = secrets.token_urlsafe(32)
        key, stamp = uid(), now()
        c.run(
            """INSERT INTO invitations(id,digest,team,role,issuer,created,expires)
                 VALUES(?,?,?,?,?,?,?)""",
            (key, digest(token), team, role, actor.id, stamp, stamp + DAY),
        )
        trail(c, actor.id, "invited", key, team, role)
        return dict(id=key, expires=stamp + DAY, path="/#join=" + token)


def cancel(key):
    with repository.connect(write=True) as c:
        actor = lookup(c, user().id)
        item = c.one(
            "SELECT team,role FROM invitations WHERE id=? AND claimed_by IS NULL",
            (key,),
        )
        if not item:
            raise AccessError("Приглашение недоступно", 404)
        manage(c, actor, item["team"], item["role"])
        c.run(
            "UPDATE invitations SET revoked=? WHERE id=? AND revoked IS NULL",
            (now(), key),
        )
        trail(c, actor.id, "invite.revoked", key, item["team"])


def pending(c, token):
    item = c.one(
        """SELECT id,issuer,team,role FROM invitations
                  WHERE digest=? AND revoked IS NULL AND claimed_by IS NULL AND expires>?""",
        (digest(token), now()),
    )
    if item:
        try:
            grantor = lookup(c, item["issuer"])
            manage(c, grantor, item["team"], item["role"])
            return item
        except AccessError:
            pass
    raise AccessError(INVALID_LINK, 410)


def activate(token, login, name, password, previous=None):
    with repository.connect() as c:
        pending(c, token)
    login = normalize_login(login)
    name = display_name(name)
    secret = verifier(password)
    with repository.connect(write=True) as c:
        # Recheck after scrypt. Exactly one claimant can commit.
        item = pending(c, token)
        ident = account(c, login, name, secret)
        c.run("UPDATE invitations SET claimed_by=? WHERE id=?", (ident, item["id"]))
        c.run(
            "INSERT INTO membership(team,account,role) VALUES(?,?,?)",
            (item["team"], ident, item["role"]),
        )
        trail(c, ident, "joined", item["id"], item["team"], item["role"])
        return session(c, ident, previous)


def membership(team, ident, role):
    """Only admins can move members between teams or change the lead role."""
    with repository.connect(write=True) as c:
        actor = lookup(c, user().id)
        manage(c, actor, team, role or "observer")
        previous = c.one(
            "SELECT role FROM membership WHERE account=? AND team=?", (ident, team)
        )
        if not actor.admin and (not previous or previous["role"] == "lead"):
            raise AccessError()
        target = c.one("SELECT active FROM accounts WHERE id=?", (ident,))
        if not target or (role and not target["active"]):
            raise AccessError("Активная учётная запись не найдена", 404)
        if previous and previous["role"] == "lead" and role != "lead":
            c.run(
                "UPDATE invitations SET revoked=? WHERE issuer=? AND team=? AND claimed_by IS NULL AND revoked IS NULL",
                (now(), ident, team),
            )
        if role:
            c.run(
                """INSERT INTO membership(team,account,role) VALUES(?,?,?)
                     ON CONFLICT(team,account) DO UPDATE SET role=excluded.role""",
                (team, ident, role),
            )
        else:
            c.run("DELETE FROM membership WHERE team=? AND account=?", (team, ident))
            c.run(
                "UPDATE api_clients SET revoked=? WHERE owner=? AND revoked IS NULL",
                (now(), ident),
            )
        trail(c, actor.id, "membership", ident, team, role or "removed")


def set_active(ident, active):
    with repository.connect(write=True) as c:
        actor = require_admin(c)
        hit = c.one("SELECT is_admin FROM accounts WHERE id=?", (ident,))
        if not hit or hit["is_admin"] or ident == actor.id:
            raise AccessError()
        c.run("UPDATE accounts SET active=? WHERE id=?", (int(active), ident))
        if not active:
            c.run(
                "UPDATE api_clients SET revoked=? WHERE owner=? AND revoked IS NULL",
                (now(), ident),
            )
            c.run("DELETE FROM sessions WHERE account=?", (ident,))
            c.run(
                "UPDATE invitations SET revoked=? WHERE issuer=? AND claimed_by IS NULL AND revoked IS NULL",
                (now(), ident),
            )
        trail(c, actor.id, "account.enabled" if active else "account.disabled", ident)


def directory():
    with repository.connect() as c:
        actor = lookup(c, user().id)
        teams = []
        for row in c.all("SELECT id,name FROM teams ORDER BY name"):
            team = row["id"]
            role = actor.teams.get(team)
            if not role and not actor.admin:
                continue
            row["role"] = role
            if role == "lead" or actor.admin:
                row["members"] = c.all(
                    """SELECT a.id,a.display_name AS name,a.login,m.role,a.active
                  FROM accounts a JOIN membership m ON a.id=m.account WHERE m.team=? ORDER BY a.login""",
                    (team,),
                )
                row["invitations"] = [
                    r
                    for r in c.all(
                        """SELECT id,role,created,expires
                    FROM invitations WHERE team=? AND claimed_by IS NULL AND revoked IS NULL AND expires>?
                    ORDER BY created DESC""",
                        (team, now()),
                    )
                    if actor.admin or r["role"] != "lead"
                ]
            teams.append(row)
        data = dict(user=actor.public(), teams=teams, roles=ROLES)
        if actor.admin:
            data["accounts"] = c.all(
                "SELECT id,display_name AS name,login,active,is_admin FROM accounts ORDER BY login"
            )
        return data
