"""Account continuity boundary for a future bank-verified OpenID Connect adapter.

Nothing here parses identity tokens or authenticates a browser. Never take these
parameters from an HTTP request. Provision rows only after proof of ownership.
"""

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import identity
from . import identity_db as db


@dataclass(frozen=True)
class Verified:
    issuer: str
    subject: str

    def key(self):
        issuer = self.issuer
        if not issuer or issuer != os.environ.get("RADAR_SSO_ISSUER"):
            raise identity.AccessError("Поставщик входа не подключён")
        url = urlsplit(issuer)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.username
            or url.password
            or url.query
            or url.fragment
            or not issuer.isascii()
            or len(issuer) > 512
        ):
            raise identity.AccessError("Проверьте идентификатор поставщика")
        if (
            not 1 <= len(self.subject) <= 255
            or not self.subject.isascii()
            or not self.subject.isprintable()
            or self.subject != self.subject.strip()
        ):
            raise identity.AccessError("Недопустимый идентификатор пользователя")
        return "oidc:" + issuer, self.subject


def provision(account, verified: Verified):
    provider, subject = verified.key()
    with db.connect(write=True) as c:
        admin = identity.require_admin(c)
        member = identity.lookup(c, account)
        matches = c.all(
            "SELECT account,subject FROM credentials WHERE provider=? AND (subject=? OR account=?)",
            (provider, subject, account),
        )
        if matches:
            if (
                len(matches) == 1
                and matches[0]["account"] == account
                and matches[0]["subject"] == subject
            ):
                return member
            raise identity.AccessError("Для одного из профилей уже настроен вход", 409)
        c.run(
            "INSERT INTO credentials(account,provider,subject) VALUES (?,?,?)",
            (account, provider, subject),
        )
        identity.trail(c, admin.id, "oidc.link", account)
        return member


def resolve(verified: Verified):
    with db.connect() as c:
        match = c.one(
            "SELECT account FROM credentials WHERE provider=? AND subject=?",
            verified.key(),
        )
        if not match:
            raise identity.AccessError("Профиль ещё не привязан")
        return identity.lookup(c, match["account"])
