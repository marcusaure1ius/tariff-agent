"""Explicit one-time cutover. Never infer a personal owner from the shared login."""

import argparse
import getpass
import hashlib
import json
import os
import sys

from . import identity, identity_db, store

LEGACY = {"preferences": {}, "custom_profiles": [], "watch": {}, "profile_insights": {}}


def partition(s):
    private = {k: s[k] for k in LEGACY if s.get(k)}
    shared = {k: v.copy() for k, v in LEGACY.items()}
    personal = {p["id"] for p in s.get("custom_profiles", [])}

    def personal_key(key):
        return key.split("|")[0] in personal or key.startswith("user-")

    prices = s.get("profile_prices", {})
    shared["profile_prices"] = {
        key: r for key, r in prices.items() if not personal_key(key)
    }
    history = s.get("profile_history", [])
    shared["profile_history"] = [r for r in history if not personal_key(r["profile"])]
    days = s.get("profile_days", {})
    shared["profile_days"] = {
        day: {k: v for k, v in rows.items() if not personal_key(k)}
        for day, rows in days.items()
    }
    for key in ("profile_days", "profile_prices", "profile_history"):
        if s.get(key) and s[key] != shared[key]:
            private[key] = s[key]
    return private, shared


def inspect(s):
    personal, _ = partition(s)
    return dict(
        profiles=len(s.get("custom_profiles", [])),
        privateCollections=sorted(personal),
        manualDocuments=sum(
            not d.get("url", "").startswith("https://") for d in s.get("docs", [])
        ),
        publicDocuments=sum(
            d.get("url", "").startswith("https://") for d in s.get("docs", [])
        ),
        history=len(s.get("history", [])),
        activeJobs=sum(
            j.get("status") in {"running", "queued"} for j in s.get("jobs", [])
        ),
    )


def migrate(login, name, password):
    identity.normalize_login(login)
    identity.display_name(name)
    if not 15 <= len(password) <= 256 or not password.strip():
        raise identity.AccessError("Нужен пароль длиной от 15 до 256 символов", 422)
    with store.LOCK:
        s = store.load()
        report = inspect(s)
        if report["manualDocuments"]:
            raise RuntimeError(
                "Разберите файлы без источника до перехода. Материалы оставлены под прежним доступом."
            )
        if report["activeJobs"]:
            raise RuntimeError("Сначала дождитесь завершения фоновых работ")
        private, shared = partition(s)
        payload = json.dumps(
            private, ensure_ascii=False, sort_keys=True, allow_nan=False
        )
        key = hashlib.sha256(payload.encode()).hexdigest()
        identity_db.initialize()
        # Save an immutable copy first. Retrying an interrupted transition is safe.
        with identity_db.connect(write=True) as c:
            if c.one("SELECT 1 FROM accounts LIMIT 1"):
                raise RuntimeError(
                    "Повторный перенос после включения личного входа запрещён"
                )
            if private:
                c.run(
                    "INSERT INTO migration_archive(id,at,payload) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                    (key, identity.now(), payload),
                )
                assert (
                    c.one("SELECT payload FROM migration_archive WHERE id=?", (key,))[
                        "payload"
                    ]
                    == payload
                )
        if private:
            s.update(shared)
        s["personal_access"] = True
        store.commit(s)
    identity.bootstrap(login, name, password)
    return report


def check():
    if os.getenv("RADAR_ACCESS") != "personal":
        raise RuntimeError("Неизвестный режим персонального входа")
    with identity_db.connect() as c:
        if not c.one("SELECT 1 FROM accounts WHERE active=1 AND is_admin=1"):
            raise RuntimeError("Персональный вход ещё не подготовлен")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--login")
    parser.add_argument("--name")
    args = parser.parse_args()
    if args.apply:
        if not args.login or not args.name:
            parser.error("Укажите логин и имя первого администратора")
        password = (
            getpass.getpass("Новый пароль: ")
            if sys.stdin.isatty()
            else sys.stdin.readline().rstrip("\n")
        )
        result = migrate(args.login, args.name, password)
    else:
        result = inspect(store.load())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
